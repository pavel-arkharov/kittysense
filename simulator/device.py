"""Simulated Pico W: implements the device side of docs/CONTRACT.md v1.2."""
from __future__ import annotations

import csv
import json
import logging
import random
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt

from . import payload as P
from .scenarios import Scenario

log = logging.getLogger("simulator")


class CsvLog:
    def __init__(self, path: Path, header: list[str]):
        self._f = open(path, "w", newline="")
        self._w = csv.writer(self._f)
        self._w.writerow(header)
        self._lock = threading.Lock()

    def row(self, *vals) -> None:
        with self._lock:
            self._w.writerow(vals)
            self._f.flush()

    def close(self) -> None:
        self._f.close()


class SimDevice:
    def __init__(self, scenario: Scenario, cfg: P.Config, out_dir: Path, *,
                 host: str, port: int, user: str | None = None, password: str | None = None,
                 speed: float = 1.0, client_id: str | None = None,
                 device: str = P.DEFAULT_DEVICE):
        self.device = device
        self.t = P.Topics(device)  # validates the device id
        self.client_id = client_id or P.client_id(device)
        self.sc, self.cfg, self.speed = scenario, cfg, speed
        self.out = out_dir
        self.out.mkdir(parents=True, exist_ok=True)
        self.host, self.port = host, port
        self.avg = P.MovingAverage(cfg.avg_n)
        self._last = None  # last sensor sample (scenarios.Sample)
        self.seq = 0
        self.led = "OFF"
        self.boot = time.monotonic()
        self.pub_ts: dict[int, float] = {}
        self.connected = threading.Event()
        self.online = True
        self.rng = random.Random(scenario.seed + 7)

        self.readings = CsvLog(out_dir / "readings.csv",
                               ["wall_ts", "sim_t", "seq", "raw_t", "avg_t", "true_t",
                                "occupied", "published", "mode", "qos", "interval_s"])
        self.rtt = CsvLog(out_dir / "rtt.csv", ["seq", "publish_ts", "echo_ts", "rtt_ms"])
        self.netlog = CsvLog(out_dir / "network.csv", ["wall_ts", "sim_t", "event"])
        self.ledlog = CsvLog(out_dir / "led.csv", ["wall_ts", "command"])

        self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                             client_id=self.client_id)
        if user:
            self.c.username_pw_set(user, password or None)
        self.c.will_set(self.t.avail, "offline", qos=1, retain=True)
        self.c.on_connect = self._on_connect
        self.c.on_disconnect = self._on_disconnect
        self.c.on_message = self._on_message

    # ---- MQTT callbacks -------------------------------------------------
    def _on_connect(self, c, ud, flags, rc, props=None):
        if rc.is_failure:
            log.error("connect failed: %s", rc)
            return
        log.info("connected to %s:%s", self.host, self.port)
        c.publish(self.t.avail, "online", qos=1, retain=True)
        c.publish(self.t.led_state, self.led, qos=1, retain=True)
        c.subscribe([(self.t.led_set, 1), (self.t.config, 1), (self.t.echo, 0)])
        self.connected.set()

    def _on_disconnect(self, c, ud, flags, rc, props=None):
        self.connected.clear()
        log.info("disconnected: %s", rc)

    def _on_message(self, c, ud, msg):
        now = time.time()
        try:
            if msg.topic == self.t.echo:
                self.handle_echo(msg.payload, now)
            elif msg.topic == self.t.led_set:
                self.handle_led(msg.payload.decode().strip(), now)
            elif msg.topic == self.t.config:
                self.handle_config(msg.payload)
        except Exception as e:  # never let a bad message kill the loop
            log.warning("bad message on %s: %r (%s)", msg.topic, msg.payload[:200], e)

    # ---- handlers (also unit-testable without a broker) ----------------
    def handle_echo(self, raw: bytes, now: float) -> None:
        seq = json.loads(raw)["seq"]
        sent = self.pub_ts.pop(seq, None)
        if sent is None:
            log.debug("echo for unknown seq %s", seq)
            return
        self.rtt.row(seq, f"{sent:.6f}", f"{now:.6f}", f"{(now - sent) * 1000:.3f}")

    def handle_led(self, cmd: str, now: float) -> None:
        cmd = cmd.upper()
        if cmd not in ("ON", "OFF"):
            log.warning("ignoring led/set %r", cmd)
            return
        self.led = cmd
        log.info("LED -> %s", cmd)
        self.ledlog.row(f"{now:.6f}", cmd)
        self.c.publish(self.t.led_state, cmd, qos=1, retain=True)

    def handle_config(self, raw: bytes) -> None:
        changed = self.cfg.apply(raw)
        if "avg_n" in changed:
            self.avg.resize(self.cfg.avg_n)
        if changed:
            log.info("config %s -> %s", changed, self.cfg)

    # ---- network control ------------------------------------------------
    def connect(self) -> None:
        self.c.connect(self.host, self.port, keepalive=15)
        self.c.loop_start()
        if not self.connected.wait(10):
            raise TimeoutError(f"could not connect to MQTT broker {self.host}:{self.port}")

    def drop(self, sim_t: float) -> None:
        """Ungraceful disconnect (socket closed, no DISCONNECT) => broker fires LWT."""
        log.info("dropout: killing connection")
        self.netlog.row(f"{time.time():.6f}", f"{sim_t:.3f}", "drop")
        self.c.loop_stop()
        sock = self.c.socket()
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        self.connected.clear()
        self.online = False

    def restore(self, sim_t: float) -> None:
        log.info("dropout: reconnecting")
        self.netlog.row(f"{time.time():.6f}", f"{sim_t:.3f}", "reconnect")
        self.online = True
        try:
            self.c.reconnect()
        except OSError as e:
            log.warning("reconnect failed: %s", e)
        self.c.loop_start()
        self.connected.wait(10)

    # ---- main loop ------------------------------------------------------
    # Like the firmware (contract v1.1+): sample every SAMPLE_PERIOD_S of real time,
    # publish the mean of the last avg_n samples every interval_s.
    SAMPLE_PERIOD_S = 2.0

    def sample(self, sim_t: float) -> None:
        """Take one sensor sample (and apply scripted connection drops)."""
        s = self.sc.sample(sim_t)
        if s.online and not self.online:
            self.restore(sim_t)
        elif not s.online and self.online:
            self.drop(sim_t)
        self.avg.add(s.t)
        self._last = s

    def publish(self, sim_t: float) -> None:
        """Publish tick: one reading (seq counts readings taken, also while offline)."""
        s = self._last
        if s is None:
            return
        avg = self.avg.value()
        truth, _ = self.sc.truth(sim_t)
        now = time.time()
        published = self.online and self.connected.is_set()
        # v1.1: seq counts readings *taken*; a reading taken while offline is
        # dropped (not queued), so the outage shows up as a gap in seq.
        seq = self.seq
        self.seq = (self.seq + 1) % P.SEQ_MAX
        if published:
            body = P.build_state(seq, avg, self.cfg.mode, raw=self.avg.raw(), p=s.p,
                                 rssi=self.rng.randint(-72, -55),
                                 up_ms=int((time.monotonic() - self.boot) * 1000))
            if self.cfg.test:
                self.pub_ts[seq] = now
                if len(self.pub_ts) > 10000:  # bound memory if echoes never come
                    self.pub_ts.pop(next(iter(self.pub_ts)))
            self.c.publish(self.t.state, body, qos=self.cfg.qos)
        self.readings.row(f"{now:.6f}", f"{sim_t:.3f}", seq, f"{s.t:.3f}", f"{avg:.3f}",
                          f"{truth:.3f}", int(s.occupied), int(published),
                          self.cfg.mode, self.cfg.qos, self.cfg.interval_s)

    def step(self, sim_t: float) -> None:
        """One sample immediately followed by one publish (used by tests)."""
        self.sample(sim_t)
        self.publish(sim_t)

    def run(self, duration_s: float) -> None:
        start = time.time()
        self._write_ground_truth(start, duration_s)
        self.connect()
        t0 = time.monotonic()
        next_sample = t0
        next_publish = t0 + self.SAMPLE_PERIOD_S / 2  # first publish after the first sample
        try:
            while True:
                now = time.monotonic()
                if now - t0 >= duration_s:
                    break
                if now >= next_sample:
                    self.sample((now - t0) * self.speed)
                    next_sample += self.SAMPLE_PERIOD_S
                    if next_sample < now:  # fell behind; don't burst
                        next_sample = now + self.SAMPLE_PERIOD_S
                if now >= next_publish:
                    self.publish((now - t0) * self.speed)
                    next_publish += self.cfg.interval_s
                    if next_publish < now:
                        next_publish = now + self.cfg.interval_s
                wake = min(next_sample, next_publish, t0 + duration_s)
                delay = wake - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        if self.online and self.connected.is_set():
            self.c.publish(self.t.avail, "offline", qos=1, retain=True).wait_for_publish(2)
            self.c.disconnect()
        self.c.loop_stop()
        for f in (self.readings, self.rtt, self.netlog, self.ledlog):
            f.close()

    def _write_ground_truth(self, start: float, duration_s: float) -> None:
        sim_end = duration_s * self.speed
        with open(self.out / "ground_truth.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["wall_ts", "sim_t", "event"])
            for ev_t, ev in self.sc.events():
                if ev_t <= sim_end:
                    w.writerow([f"{start + ev_t / self.speed:.6f}", f"{ev_t:.3f}", ev])
        meta = {"scenario": self.sc.name, "seed": self.sc.seed, "speed": self.speed,
                "start_ts": start, "duration_s": duration_s,
                "initial_config": vars(self.cfg).copy(), "device": self.device,
                "client_id": self.client_id,
                "contract": "v1.2"}
        (self.out / "meta.json").write_text(json.dumps(meta, indent=2))

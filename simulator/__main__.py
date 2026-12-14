"""CLI: python -m simulator [--device bed1|bed2] --scenario <name> --rate 1|10 --mode compact|verbose --duration S"""
from __future__ import annotations

import argparse
import logging
import os
import time
from pathlib import Path

from .payload import DEFAULT_DEVICE, DEVICES, Config
from .scenarios import SCENARIOS, make


def load_dotenv(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines); never overrides existing env."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def default_out(device: str, scenario: str, ts: str | None = None) -> Path:
    ts = ts or time.strftime("%Y%m%d-%H%M%S")
    return Path(__file__).parent / "runs" / f"{device}-{scenario}-{ts}"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="python -m simulator", description="kittysense Pico W simulator")
    ap.add_argument("--device", choices=DEVICES, default=DEFAULT_DEVICE,
                    help="device id: sets topics kittysense/<device>/..., client id and default --out")
    ap.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    ap.add_argument("--rate", type=int, default=10, help="publish interval seconds (1 or 10; 1-3600 accepted)")
    ap.add_argument("--mode", choices=("compact", "verbose"), default="compact")
    ap.add_argument("--duration", type=float, required=True, help="run length in wall-clock seconds")
    ap.add_argument("--test", action="store_true", help="start with test (echo/RTT) mode on")
    ap.add_argument("--avg-n", type=int, default=5, help="moving-average window (clamped to 1-32)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--speed", type=float, default=1.0,
                    help="scenario time multiplier (e.g. 10 => 10 s of curve per wall second)")
    ap.add_argument("--out", type=Path, default=None, help="output dir (default simulator/runs/<device>-<scenario>-<ts>)")
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--env", type=Path, default=Path(".env"))
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    if not 1 <= a.rate <= 3600:
        ap.error("--rate must be 1..3600")
    if a.speed <= 0:
        ap.error("--speed must be > 0")
    return a


def main(argv=None) -> None:
    a = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(a.env)
    from .device import SimDevice  # import here so --help works without paho

    out = a.out or default_out(a.device, a.scenario)
    cfg = Config(interval_s=a.rate, mode=a.mode, test=a.test, avg_n=a.avg_n)
    dev = SimDevice(make(a.scenario, a.seed), cfg, out,
                    host=a.host or os.environ.get("MQTT_HOST", "localhost"),
                    port=a.port or int(os.environ.get("MQTT_PORT", "1883")),
                    user=os.environ.get("MQTT_USER") or None,
                    password=os.environ.get("MQTT_PASS") or None,
                    speed=a.speed, device=a.device)
    logging.info("device %s, output -> %s", a.device, out)
    try:
        dev.run(a.duration)
    except KeyboardInterrupt:
        logging.info("interrupted")


if __name__ == "__main__":
    main()

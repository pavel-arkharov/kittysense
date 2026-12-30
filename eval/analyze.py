"""Analysis of recorded runs.

    python -m eval.analyze RUN [RUN ...] [--device bed1|bed2] [--ground-truth gt.csv]
                           [--influx | --influx-csv f.csv] [--out DIR]

The device of each run is taken from its meta.json ("device"); --device is only needed for
old runs that do not record it (default bed1). A --device that contradicts a run's meta is refused.

Per run writes RUN/analysis/{summary.md, *.png}. With 2+ runs also writes a comparison
(DIR, default eval/runs/compare-<names>/) with an overlaid RTT CDF and a side-by-side table.
All tables are GitHub/pandoc markdown (convert for LaTeX with `pandoc -t latex`).
"""
from __future__ import annotations

import argparse
import json
import os
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from .common import DEFAULT_DEVICE, DEVICES, Topics, load_run, parse_json  # noqa: E402

ECHO_MATCH_WINDOW_S = 30.0
INFLUX_MATCH_WINDOW_S = 60.0  # seq values repeat after a reboot: only join an Influx point to a recent state


# ---------------------------------------------------------------- extraction
def states(df: pd.DataFrame, device: str = DEFAULT_DEVICE) -> pd.DataFrame:
    """State messages of `device` -> columns rx, seq, t, qos, bytes (sorted by rx)."""
    s = df[df.topic == Topics(device).state]
    rows = []
    for r in s.itertuples():
        p = parse_json(r.payload)
        if not p or not isinstance(p.get("seq"), int):
            continue
        rows.append({"rx": r.rx, "seq": p["seq"], "t": p.get("t"), "qos": r.qos,
                     "bytes": len(r.payload.encode())})
    return pd.DataFrame(rows, columns=["rx", "seq", "t", "qos", "bytes"]).sort_values("rx", kind="stable").reset_index(drop=True)


def echoes(df: pd.DataFrame, device: str = DEFAULT_DEVICE) -> pd.DataFrame:
    e = df[df.topic == Topics(device).echo]
    rows = [{"rx": r.rx, "seq": p["seq"]} for r in e.itertuples()
            if (p := parse_json(r.payload)) and isinstance(p.get("seq"), int)]
    return pd.DataFrame(rows, columns=["rx", "seq"]).sort_values("rx", kind="stable").reset_index(drop=True)


# ---------------------------------------------------------------- loss
def loss_stats(st: pd.DataFrame) -> dict:
    """Loss from seq gaps. A seq decrease starts a new segment (reboot, contract: reset to 0).
    Loss before the first / after the last received message of a run is unobservable."""
    seqs = st.seq.tolist()
    segments, gaps, dup = [], [], 0
    cur, seen = [], set()
    for s in seqs:
        if cur and s < cur[-1]:
            if s in seen and cur[-1] - s < 5:  # late / duplicated delivery, not a reboot
                dup += 1
                continue
            segments.append(cur)
            cur, seen = [], set()
        if s in seen:
            dup += 1
            continue
        if cur and s > cur[-1] + 1:
            gaps.append({"after_seq": cur[-1], "missing": s - cur[-1] - 1})
        cur.append(s)
        seen.add(s)
    if cur:
        segments.append(cur)
    expected = sum(seg[-1] - seg[0] + 1 for seg in segments)
    received = sum(len(seg) for seg in segments)
    lost = expected - received
    return {"received": received, "expected": expected, "lost": lost,
            "loss_pct": 100.0 * lost / expected if expected else float("nan"),
            "duplicates": dup, "reboots": max(len(segments) - 1, 0), "gaps": gaps,
            "max_gap": max((g["missing"] for g in gaps), default=0)}


# ---------------------------------------------------------------- RTT
def rtt(st: pd.DataFrame, ec: pd.DataFrame) -> pd.DataFrame:
    """Pair each state with the first echo of the same seq arriving within the window after it.
    Returns columns seq, state_rx, echo_rx, rtt_ms."""
    if st.empty or ec.empty:
        return pd.DataFrame(columns=["seq", "state_rx", "echo_rx", "rtt_ms"])
    out = []
    by_seq = {k: g.rx.to_numpy() for k, g in ec.groupby("seq")}
    for r in st.drop_duplicates("seq", keep="first").itertuples():
        cand = by_seq.get(r.seq)
        if cand is None:
            continue
        c = cand[(cand >= r.rx) & (cand <= r.rx + ECHO_MATCH_WINDOW_S)]
        if len(c):
            out.append({"seq": r.seq, "state_rx": r.rx, "echo_rx": c[0], "rtt_ms": (c[0] - r.rx) * 1000})
    return pd.DataFrame(out, columns=["seq", "state_rx", "echo_rx", "rtt_ms"])


def describe_ms(x: pd.Series) -> dict:
    if len(x) == 0:
        return {k: float("nan") for k in ("n", "mean", "p50", "p95", "p99", "max")} | {"n": 0}
    return {"n": int(len(x)), "mean": float(x.mean()), "p50": float(x.quantile(.5)),
            "p95": float(x.quantile(.95)), "p99": float(x.quantile(.99)), "max": float(x.max())}


# ---------------------------------------------------------------- throughput
def throughput(st: pd.DataFrame, meta: dict) -> dict:
    dur = (meta.get("end") or (st.rx.max() if len(st) else 0)) - (meta.get("start") or (st.rx.min() if len(st) else 0))
    ia = st.rx.diff().dropna()
    return {"duration_s": dur, "msgs": len(st),
            "msg_per_s": len(st) / dur if dur > 0 else float("nan"),
            "bytes_per_s": st.bytes.sum() / dur if dur > 0 else float("nan"),
            "mean_payload_B": float(st.bytes.mean()) if len(st) else float("nan"),
            "interarrival_mean_s": float(ia.mean()) if len(ia) else float("nan"),
            "interarrival_std_s": float(ia.std()) if len(ia) > 1 else float("nan")}


# ---------------------------------------------------------------- occupancy
def _to_epoch(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return pd.Timestamp(v).timestamp() if pd.Timestamp(v).tzinfo else pd.Timestamp(v, tz="UTC").timestamp()


def events_to_intervals(events, start: float | None = None, end: float | None = None
                        ) -> list[tuple[float, float]]:
    """Convert (epoch, 'arrive'|'leave') events to presence intervals.
    A leading `leave` starts at `start` (or at the leave itself if unknown); a trailing
    `arrive` stays open until `end` (or +inf; closed later at the run end)."""
    out, cur = [], None
    for i, (ts, ev) in enumerate(sorted(events)):
        ev = str(ev).strip().lower()
        if ev == "arrive":
            if cur is None:
                cur = ts
        elif ev == "leave":
            if cur is not None:
                out.append((cur, ts))
            elif not out and i == 0:
                out.append((start if start is not None else ts, ts))
            cur = None
        else:
            raise ValueError(f"unknown ground-truth event {ev!r}")
    if cur is not None:
        out.append((cur, end if end is not None else float("inf")))
    return out


def load_ground_truth(path, end: float | None = None) -> list[tuple[float, float]]:
    """Ground truth CSV in either format (docs/CONTRACT.md v1.1):
    - intervals: header `start,end` (epoch s or ISO-8601; naive ISO = UTC), one row per presence;
    - events (simulator ground_truth.csv): header `wall_ts,sim_t,event`, event arrive/leave.
      A leading leave starts at `start_ts` of a sibling meta.json (simulator run), if present."""
    path = Path(path)
    g = pd.read_csv(path)
    if {"start", "end"} <= set(g.columns):
        return sorted((_to_epoch(a), _to_epoch(b)) for a, b in zip(g["start"], g["end"]))
    if {"wall_ts", "event"} <= set(g.columns):
        start = None
        meta = path.parent / "meta.json"
        if meta.is_file():
            start = json.loads(meta.read_text()).get("start_ts")
        return events_to_intervals([(_to_epoch(t), e) for t, e in zip(g["wall_ts"], g["event"])],
                                   start=start, end=end)
    raise ValueError(f"{path}: expected columns start,end or wall_ts,event; got {list(g.columns)}")


def occupancy_intervals(df: pd.DataFrame, end: float, device: str = DEFAULT_DEVICE,
                        start_ts: float | None = None) -> list[tuple[float, float]]:
    """HA's occupied intervals from the occupancy topic (receive times); open interval closed at `end`.

    HA publishes occupancy on change and sometimes re-asserts the current state, so only a
    change of value starts or ends an interval. The state at the start of the window comes from
    the recorder's initial snapshot (or a retained message); if neither is present the bed is
    assumed vacant at the start, because a leading `vacant` may be a re-assertion, not a change.
    """
    o = df[df.topic == Topics(device).occ].sort_values("rx")
    out, start = [], None
    if start_ts is not None and len(o):
        first = o.iloc[0]
        # a retained message counts as the start state only if it arrived at subscribe time
        known = bool(getattr(first, "initial", False)) or (
            bool(first.retain) and first.rx - start_ts < 2.0)
        if known and first.payload.strip().lower() == "occupied":
            start = start_ts
    for r in o.itertuples():
        v = r.payload.strip().lower()
        if v == "occupied" and start is None:
            start = r.rx
        elif v == "vacant" and start is not None:
            out.append((start, r.rx))
            start = None
    if start is not None:
        out.append((start, end))
    return out


def occupancy_accuracy(truth, pred, tol_s: float = 300.0, end: float | None = None) -> dict:
    """Event-level match of true presence intervals to HA's occupied intervals.

    Each true interval is matched to the first predicted interval overlapping [start-tol, end+tol].
    If that predicted interval already covers an earlier visit, the visit is *merged* (HA stayed
    occupied through a short absence), not missed. Entry delay = pred.start - first true start;
    exit delay = pred.end - last true end of the group (positive = late). Predicted intervals that
    cover no true interval are false detections. With `end` (the window end), a visit or an HA
    occupied period still open at the end has no exit delay (unknown), instead of a false 0 s.
    """
    groups: dict[int, list[tuple[float, float]]] = {}
    rows = []
    for ts, te in truth:
        # pair with the HA period that overlaps this visit most; only if none overlaps,
        # fall back to the nearest period within the tolerance
        ov = [(min(te, pe) - max(ts, ps), i) for i, (ps, pe) in enumerate(pred)]
        best = max(ov, default=(0.0, None))
        if best[0] > 0:
            m = best[1]
        else:
            near = [(min(abs(ps - te), abs(ts - pe)), i) for i, (ps, pe) in enumerate(pred)
                    if ps <= te + tol_s and pe >= ts - tol_s]
            m = min(near)[1] if near else None
        if m is None:
            rows.append({"true_start": ts, "true_end": te, "detected": False, "merged": False})
            continue
        merged = m in groups
        groups.setdefault(m, []).append((ts, te))
        rows.append({"true_start": ts, "true_end": te, "detected": True, "merged": merged, "pred": m})
    for m, g in groups.items():
        ps, pe = pred[m]
        first = next(r for r in rows if r.get("pred") == m)
        first["entry_delay_s"] = ps - g[0][0]
        last = [r for r in rows if r.get("pred") == m][-1]
        open_at_end = end is not None and (pe >= end - 1e-6 or g[-1][1] >= end - 1e-6)
        if not open_at_end:
            last["exit_delay_s"] = pe - g[-1][1]
    false = [p for i, p in enumerate(pred) if i not in groups]
    det = [r for r in rows if r["detected"]]
    return {"true_events": len(truth), "detected": len(det) - sum(r["merged"] for r in det),
            "merged": sum(r["merged"] for r in det), "missed": len(truth) - len(det),
            "false_detections": len(false), "rows": rows,
            "entry_delay": describe_s([r["entry_delay_s"] for r in rows if "entry_delay_s" in r]),
            "exit_delay": describe_s([r["exit_delay_s"] for r in rows if "exit_delay_s" in r])}


def _clip(iv, start, end):
    return [(max(a, start), min(b, end)) for a, b in iv if b > start and a < end]


def time_accuracy(truth, pred, start: float, end: float) -> dict:
    """Time-level agreement over [start, end]: share of time where HA's state equals the truth.

    Complements event counts: a visit can be 'detected' while HA is wrong for minutes at
    its start and end.
    """
    truth, pred = _clip(truth, start, end), _clip(pred, start, end)
    pts = sorted({start, end, *[x for iv in truth + pred for x in iv]})
    inside = lambda iv, t: any(a <= t < b for a, b in iv)  # noqa: E731
    both = t_only = p_only = 0.0
    for a, b in zip(pts, pts[1:]):
        mid = (a + b) / 2
        ti, pi = inside(truth, mid), inside(pred, mid)
        d = b - a
        if ti and pi:
            both += d
        elif ti:
            t_only += d
        elif pi:
            p_only += d
    window = end - start
    correct = window - t_only - p_only
    return {"window_s": window, "correct_s": correct,
            "correct_pct": 100.0 * correct / window if window > 0 else float("nan"),
            "true_occupied_s": both + t_only, "ha_occupied_s": both + p_only,
            "ha_occupied_cat_absent_s": p_only, "cat_present_ha_vacant_s": t_only}


def describe_s(v) -> dict:
    a = np.asarray(v, dtype=float)
    if a.size == 0:
        return {"n": 0, "mean": float("nan"), "p50": float("nan"), "max": float("nan")}
    return {"n": int(a.size), "mean": float(a.mean()), "p50": float(np.median(a)), "max": float(a.max())}


# ---------------------------------------------------------------- Influx
def influx_query_seq(start: float, end: float, device: str = DEFAULT_DEVICE) -> pd.DataFrame:
    """Query HA-written seq diagnostic points (tag entity_id kittysense_<device>_seq) from InfluxDB v2.
    Env: INFLUX_URL, INFLUX_TOKEN, INFLUX_ORG, INFLUX_BUCKET (default kittysense)."""
    import io

    import requests
    ent = Topics(device).seq_entity
    bucket = os.environ.get("INFLUX_BUCKET", "kittysense")
    flux = (f'from(bucket:"{bucket}") |> range(start: {int(start) - 60}, stop: {int(end) + 120}) '
            f'|> filter(fn:(r) => r.entity_id == "{ent}" and r._field == "value") '
            f'|> keep(columns:["_time","_value"])')
    r = requests.post(os.environ["INFLUX_URL"].rstrip("/") + "/api/v2/query",
                      params={"org": os.environ["INFLUX_ORG"]},
                      headers={"Authorization": "Token " + os.environ["INFLUX_TOKEN"],
                               "Content-Type": "application/vnd.flux", "Accept": "application/csv"},
                      data=flux, timeout=60)
    r.raise_for_status()
    return pd.read_csv(io.StringIO(r.text), comment="#")[["_time", "_value"]]


def influx_latency(st: pd.DataFrame, influx: pd.DataFrame) -> pd.DataFrame:
    """Join Influx points (_time, _value=seq) to state rx by seq (nearest state rx before _time).
    latency_ms = Influx _time - MQTT receive time at the eval subscriber."""
    if influx.empty or st.empty:
        return pd.DataFrame(columns=["seq", "state_rx", "influx_time", "latency_ms"])
    inf = influx.copy()
    inf["influx_time"] = pd.to_datetime(inf["_time"], utc=True).map(lambda t: t.timestamp())
    inf["seq"] = inf["_value"].astype(float).round().astype(int)
    out = []
    by_seq = {k: g.rx.to_numpy() for k, g in st.groupby("seq")}
    for r in inf.itertuples():
        c = by_seq.get(r.seq)
        if c is None:
            continue
        c = c[(c <= r.influx_time + 5) & (c >= r.influx_time - INFLUX_MATCH_WINDOW_S)]  # ±skew, no stale seq
        if len(c):
            rx = c[-1]
            out.append({"seq": r.seq, "state_rx": rx, "influx_time": r.influx_time,
                        "latency_ms": (r.influx_time - rx) * 1000})
    return pd.DataFrame(out, columns=["seq", "state_rx", "influx_time", "latency_ms"])


# ---------------------------------------------------------------- report
def _fmt(v, nd=1):
    if isinstance(v, float):
        return "–" if np.isnan(v) else f"{v:.{nd}f}"
    return str(v)


def md_table(rows: list[tuple], header=("metric", "value")) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_fmt(c) if not isinstance(c, str) else c for c in r) + " |" for r in rows]
    return "\n".join(lines)


def label(meta: dict, run_dir: Path) -> str:
    return meta.get("variant") or run_dir.name


def run_device(meta: dict, device: str | None, run_dir=None) -> str:
    """Device to analyse: the run's recorded device; else `device`; else bed1.
    Raises ValueError when `device` contradicts the recorded one."""
    rec = meta.get("device")
    if rec and device and rec != device:
        raise ValueError(f"{run_dir}: run was recorded for device {rec!r}, but --device {device!r} was given")
    return rec or device or DEFAULT_DEVICE


def check_ground_truth_device(path, device: str) -> None:
    """Warn when the ground truth sits next to a meta.json (simulator run) of another device."""
    meta = Path(path).parent / "meta.json"
    if not meta.is_file():
        return
    try:
        gt_dev = json.loads(meta.read_text()).get("device")
    except ValueError:
        return
    if gt_dev and gt_dev != device:
        warnings.warn(f"ground truth {path} comes from a {gt_dev} run, but the run analysed is {device}; "
                      f"use the ground_truth.csv of the simulator started with --device {device}",
                      stacklevel=2)


def analyze_run(run_dir, ground_truth=None, influx_df=None, use_influx=False, occ_tol=300.0,
                device: str | None = None) -> dict:
    run_dir = Path(run_dir)
    meta, df = load_run(run_dir)
    device = run_device(meta, device, run_dir)
    out = run_dir / "analysis"
    out.mkdir(exist_ok=True)
    st, ec = states(df, device), echoes(df, device)
    res = {"label": label(meta, run_dir), "device": device, "meta": meta, "loss": loss_stats(st),
           "throughput": throughput(st, meta)}
    interval = (meta.get("config") or {}).get("interval_s") if isinstance(meta.get("config"), dict) else None
    res["expected_by_duration"] = (int(res["throughput"]["duration_s"] // interval)
                                   if interval and res["throughput"]["duration_s"] > 0 else None)
    r = rtt(st, ec)
    res["rtt_df"] = r
    res["rtt"] = describe_ms(r.rtt_ms)
    res["echo_coverage_pct"] = 100.0 * len(r) / st.seq.nunique() if len(st) else float("nan")
    r.to_csv(out / "rtt.csv", index=False)

    L, T, R = res["loss"], res["throughput"], res["rtt"]
    md = [f"# Run `{run_dir.name}`", "",
          f"Device **{device}**, scenario **{meta.get('scenario')}**, variant **{res['label']}**, config `{meta.get('config')}`, "
          f"broker `{meta.get('broker')}`.", "", "## Delivery and throughput", "",
          md_table([("duration (s)", T["duration_s"]), ("state msgs received", L["received"]),
                    ("expected (seq span, first to last received)", L["expected"]),
                    ("expected from duration / interval", res["expected_by_duration"]),
                    ("lost (gaps inside the seq span)", L["lost"]),
                    ("loss (%)", _fmt(L["loss_pct"], 3)), ("duplicates", L["duplicates"]),
                    ("reboots (seq resets)", L["reboots"]), ("largest gap (msgs)", L["max_gap"]),
                    ("msg/s", _fmt(T["msg_per_s"], 3)), ("payload mean (B)", T["mean_payload_B"]),
                    ("goodput (B/s, payload only)", T["bytes_per_s"]),
                    ("inter-arrival mean (s)", _fmt(T["interarrival_mean_s"], 3)),
                    ("inter-arrival std (s)", _fmt(T["interarrival_std_s"], 3))]),
          "", "## Echo RTT (state rx → echo rx at eval subscriber, ms)", "",
          md_table([("echoes matched", R["n"]), ("echo coverage (%)", res["echo_coverage_pct"]),
                    ("mean", R["mean"]), ("p50", R["p50"]), ("p95", R["p95"]), ("p99", R["p99"]),
                    ("max", R["max"])])]

    # plots
    if len(r):
        fig, ax = plt.subplots(figsize=(6, 3.5))
        ax.hist(r.rtt_ms, bins=min(60, max(10, len(r) // 10)), color="#3b6ea5")
        for q, ls in (("p50", "--"), ("p95", ":")):
            ax.axvline(R[q], color="k", ls=ls, lw=1, label=f"{q} = {R[q]:.1f} ms")
        ax.set_xlabel("RTT (ms)"); ax.set_ylabel("count"); ax.set_title(f"Echo RTT ({describe_run(meta, res['label'])})")
        ax.legend(); fig.tight_layout(); fig.savefig(out / "rtt_hist.png", dpi=150); plt.close(fig)
    if len(st):
        fig, ax = plt.subplots(figsize=(6, 3.5))
        ax.plot(st.rx - st.rx.iloc[0], st.seq, ".", ms=2, color="#3b6ea5")
        for g in L["gaps"]:
            ax.axhspan(g["after_seq"] + .5, g["after_seq"] + g["missing"] + .5, color="r", alpha=.3)
        ax.set_xlabel("time since first msg (s)"); ax.set_ylabel("seq")
        ax.set_title(f"Sequence, red = lost ({describe_run(meta, res['label'])})")
        fig.tight_layout(); fig.savefig(out / "seq.png", dpi=150); plt.close(fig)

    # Influx
    if influx_df is None and use_influx:
        influx_df = influx_query_seq(meta["start"], meta["end"], device)
    if influx_df is not None:
        il = influx_latency(st, influx_df)
        il.to_csv(out / "influx_latency.csv", index=False)
        res["influx"] = describe_ms(il.latency_ms)
        I = res["influx"]
        md += ["", "## MQTT receive → InfluxDB `_time` (ms)", "",
               md_table([("points matched", I["n"]), ("mean", I["mean"]), ("p50", I["p50"]),
                         ("p95", I["p95"]), ("max", I["max"])]),
               "", "_Method and limits: see eval/README.md (Influx timing)._"]

    # occupancy
    if ground_truth is not None:
        check_ground_truth_device(ground_truth, device)
        run_end = meta.get("end") or df.rx.max()
        run_start = meta.get("start") or df.rx.min()
        # keep only presence that overlaps the recorded window, clipped to it
        truth = [(max(a, run_start), min(b, run_end))
                 for a, b in load_ground_truth(ground_truth, end=run_end) if a < run_end and b > run_start]
        pred = occupancy_intervals(df, run_end, device, start_ts=run_start)
        oc = occupancy_accuracy(truth, pred, occ_tol, end=run_end)
        oc["time"] = time_accuracy(truth, pred, run_start, run_end)
        res["occupancy"] = oc
        pd.DataFrame(oc["rows"]).to_csv(out / "occupancy_events.csv", index=False)
        E, X = oc["entry_delay"], oc["exit_delay"]
        md += ["", f"## Occupancy vs ground truth (match tolerance {occ_tol:.0f} s)", "",
               md_table([("true visits", oc["true_events"]),
                         ("detected (own HA occupied period)", oc["detected"]),
                         ("merged into the previous detection (short absence)", oc["merged"]),
                         ("missed", oc["missed"]), ("false detections", oc["false_detections"]),
                         ("time classified correctly (%)", _fmt(oc["time"]["correct_pct"], 1)),
                         ("cat present, HA vacant (s)", oc["time"]["cat_present_ha_vacant_s"]),
                         ("HA occupied, cat absent (s)", oc["time"]["ha_occupied_cat_absent_s"]),
                         ("true occupied / HA occupied (s)",
                          f"{_fmt(oc['time']['true_occupied_s'])} / {_fmt(oc['time']['ha_occupied_s'])}"),
                         ("entry delay mean / p50 / max (s)", f"{_fmt(E['mean'])} / {_fmt(E['p50'])} / {_fmt(E['max'])}"),
                         ("exit delay mean / p50 / max (s)", f"{_fmt(X['mean'])} / {_fmt(X['p50'])} / {_fmt(X['max'])}")])]
        _plot_occupancy(st, truth, pred, out / "occupancy.png", describe_run(meta, res["label"]))

    (out / "summary.md").write_text("\n".join(md) + "\n")
    return res



def describe_run(meta: dict, fallback: str) -> str:
    """Human-readable run settings for chart titles, e.g. 'sending interval 10 s, compact, QoS 0'.

    A bare variant label like '10s' reads as a duration on a chart, so titles spell it out.
    """
    cfg = meta.get("config") or {}
    if not isinstance(cfg, dict) or "interval_s" not in cfg:
        return fallback
    mode = cfg.get("mode", "compact")
    qos = 1 if mode == "verbose" else 0
    return f"sending interval {cfg['interval_s']} s, {mode}, QoS {qos}"

def _plot_occupancy(st, truth, pred, path, title):
    starts = ([st.rx.min()] if len(st) else []) + [a for a, _ in truth] + [a for a, _ in pred]
    t0 = min(starts) if starts else 0.0
    fig, ax = plt.subplots(figsize=(7, 3.5))
    if len(st):
        ax.plot(st.rx - t0, st.t, lw=.8, color="#3b6ea5", label="t (°C)")
    for i, (a, b) in enumerate(truth):
        ax.axvspan(a - t0, b - t0, ymin=0, ymax=.5, color="g", alpha=.25, label="ground truth" if i == 0 else None)
    for i, (a, b) in enumerate(pred):
        ax.axvspan(a - t0, b - t0, ymin=.5, ymax=1, color="orange", alpha=.3, label="HA occupied" if i == 0 else None)
    ax.set_xlabel("time (s)"); ax.set_title(f"Occupancy ({title})"); ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout(); fig.savefig(path, dpi=150); plt.close(fig)


def compare(results: list[dict], out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    hdr = ("metric",) + tuple(r["label"] for r in results)
    def row(name, f, nd=1):
        return (name,) + tuple(_fmt(f(r), nd) for r in results)
    rows = [row("msgs received", lambda r: r["loss"]["received"]),
            row("loss (%)", lambda r: r["loss"]["loss_pct"], 3),
            row("msg/s", lambda r: r["throughput"]["msg_per_s"], 3),
            row("payload mean (B)", lambda r: r["throughput"]["mean_payload_B"]),
            row("goodput (B/s)", lambda r: r["throughput"]["bytes_per_s"]),
            row("RTT p50 (ms)", lambda r: r["rtt"]["p50"]),
            row("RTT p95 (ms)", lambda r: r["rtt"]["p95"]),
            row("RTT max (ms)", lambda r: r["rtt"]["max"]),
            row("echo coverage (%)", lambda r: r["echo_coverage_pct"])]
    if all("influx" in r for r in results):
        rows.append(row("Influx latency p50 (ms)", lambda r: r["influx"]["p50"]))
    (out / "compare.md").write_text("# Comparison\n\n" + md_table(rows, hdr) + "\n")
    fig, ax = plt.subplots(figsize=(6, 3.5))
    for r in results:
        x = np.sort(r["rtt_df"].rtt_ms.to_numpy())
        if len(x):
            ax.step(x, np.arange(1, len(x) + 1) / len(x), where="post", label=r["label"])
    ax.set_xlabel("RTT (ms)"); ax.set_ylabel("CDF"); ax.set_title("Echo RTT CDF"); ax.legend()
    ax.grid(alpha=.3); fig.tight_layout(); fig.savefig(out / "rtt_cdf.png", dpi=150); plt.close(fig)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--device", choices=DEVICES, default=None,
                    help="bed to analyse; default = device in each run's meta.json, else bed1")
    ap.add_argument("--ground-truth", help="CSV: start,end intervals or simulator ground_truth.csv (wall_ts,sim_t,event)")
    ap.add_argument("--occ-tolerance", type=float, default=300.0)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--influx", action="store_true", help="query InfluxDB (env INFLUX_URL/TOKEN/ORG)")
    g.add_argument("--influx-csv", help="pre-exported Influx CSV with _time,_value (seq)")
    ap.add_argument("--out", help="comparison output dir")
    a = ap.parse_args(argv)
    idf = pd.read_csv(a.influx_csv, comment="#") if a.influx_csv else None
    try:
        res = [analyze_run(r, a.ground_truth, idf, a.influx, a.occ_tolerance, a.device) for r in a.runs]
    except ValueError as e:
        ap.error(str(e))
    for r, d in zip(res, a.runs):
        print(f"{d}/analysis/summary.md  [{r['device']}]  loss={_fmt(r['loss']['loss_pct'], 3)}%  "
              f"rtt p50={_fmt(r['rtt']['p50'])}ms p95={_fmt(r['rtt']['p95'])}ms")
    if len(res) > 1:
        out = Path(a.out) if a.out else Path(a.runs[0]).parent / ("compare-" + "-vs-".join(r["label"] for r in res))
        print(compare(res, out) / "compare.md")


if __name__ == "__main__":
    main()

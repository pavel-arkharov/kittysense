# kittysense evaluation data

Raw recordings behind the live results in the report. Recorded on the deployed system:
Mosquitto and Home Assistant on a Raspberry Pi 3B+ in a home network, recorder (`eval.run`)
on a laptop in the same network. The broker's LAN address is replaced with `broker.lan`.
All temperature data is synthetic (no BMP280 wired yet).

| Folder | What | Sender |
|---|---|---|
| `live-24h-2026-12-29/` | 24 h, both beds, 10 s interval, compact, QoS 0, HA test mode on | bed1: real Pico W firmware with synthetic sensor; bed2: simulator, `visits` scenario (59 visits), seed 24 |
| `live-2h-2026-12-28/` | 4 × 30 min back to back: 1 s vs 10 s; compact QoS 0 vs verbose QoS 1 | simulator (bed1), `visits` scenario, seed 1 |
| `pico-check-2026-12-28/` | 2 × 5 min, 1 s interval, compact QoS 0 vs verbose QoS 1 | real Pico W firmware (bed1), synthetic sensor |

## Files
- `<run>/messages.jsonl`: every MQTT message the recorder received: `rx` (receive time, Unix s),
  `topic`, `qos`, `retain`, `payload`.
- `<run>/meta.json`: device, scenario, variant, config sent, start/end time.
- simulator folders: `ground_truth.csv` (true arrive/leave times), `readings.csv` (every reading
  with true temperature and presence), `rtt.csv` (sender-side round trip per reading),
  `network.csv`, `led.csv`, `meta.json`.

## Reproduce the report numbers
From the repo root, after `python3 -m venv .venv && .venv/bin/pip install -r eval/requirements.txt`:

```sh
# 24 h, Table 4
.venv/bin/python -m eval.analyze data/live-24h-2026-12-29/20261229-224920-24h-bed1-10s
.venv/bin/python -m eval.analyze data/live-24h-2026-12-29/20261229-224920-24h-bed2-10s \
    --ground-truth data/live-24h-2026-12-29/bed2-visits24h-20261229-224920/ground_truth.csv
# 2 h, scenario pairs
D=data/live-2h-2026-12-28
.venv/bin/python -m eval.analyze $D/20261228-155442-rate-1s $D/20261228-155442-rate-10s
.venv/bin/python -m eval.analyze $D/20261228-155442-payload-compact-qos0 $D/20261228-155442-payload-verbose-qos1
# real Pico check
.venv/bin/python -m eval.analyze data/pico-check-2026-12-28/pico-live-compact-qos0 data/pico-check-2026-12-28/pico-live-verbose-qos1
```

Results are written to `<run>/analysis/summary.md` (not tracked).

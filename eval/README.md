# eval/ — evaluation runner and analysis

Contract: `docs/CONTRACT.md` v1. Coordinates with other components only via MQTT topics.

## Setup
```sh
python3 -m venv .venv && .venv/bin/pip install -r eval/requirements.txt   # .venv is gitignored
```
Broker credentials (if any) via env `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASSWORD` (from `.env`, never args/commits).

## 1. Record a scenario
```sh
python -m eval.run --scenario rate    --duration 1800   # variants 1s, 10s      (compact, test=true)
python -m eval.run --scenario payload --duration 1800   # compact-qos0, verbose-qos1 (1 s, test=true)
# options: --variant 1s (only one), --settle 5, --id myrun, --host/--port, --runs-dir
```
Per variant: publish `config/set` (QoS 1, retained), wait `--settle` s, record **every** message on
`kittysense/bed1/#` with the local receive timestamp for `--duration` s into
`eval/runs/<id>-<variant>/` (`meta.json`, `messages.jsonl`; gitignored). Afterwards the runner
publishes `{"interval_s":10,"mode":"compact","test":false}` to leave test mode off.
Total wall time = variants × (settle + duration).

## 2. Analyse
```sh
python -m eval.analyze eval/runs/<id>-1s eval/runs/<id>-10s \
    [--ground-truth gt.csv] [--occ-tolerance 300] [--influx | --influx-csv export.csv] [--out DIR]
```
Per run → `RUN/analysis/`: `summary.md` (markdown tables), `rtt_hist.png`, `seq.png`, `rtt.csv`,
optionally `occupancy.png`, `occupancy_events.csv`, `influx_latency.csv`.
With ≥2 runs → `compare.md` + `rtt_cdf.png` (default `eval/runs/compare-<a>-vs-<b>/`).
For LaTeX: include PNGs directly; convert tables with `pandoc compare.md -t latex`.

Demo without hardware: `python -m eval.synth /tmp/s1 --interval 1 --duration 1800` then analyse it.

## Metrics and method
- **Loss**: from `seq`. Per segment (a decrease in `seq` = reboot ⇒ new segment) expected =
  last−first+1; lost = expected − unique received. A small step back to an already-seen seq is
  counted as a duplicate/out-of-order, not a reboot. Losses before the first or after the last
  received message of a run are invisible.
- **RTT**: `echo_rx − state_rx`, both stamped by the eval subscriber, pairing a state with the first
  echo of the same seq within 30 s. This is the *broker → HA → broker* leg plus subscriber
  dispatch; it excludes the Pico → broker uplink. The contract's RTT (echo arrival − publish
  time on the sender) must be measured by the firmware/simulator; this tool reports the
  observable part. All timestamps come from one clock, so no clock-sync issue.
- **Throughput**: state msgs/s, payload bytes/s (MQTT payload only, no header/TCP overhead),
  inter-arrival mean/std (jitter).
- **Occupancy accuracy**: ground-truth CSV header `start,end` (epoch s or ISO-8601; naive = UTC),
  one row per real presence interval. Predicted intervals come from the `occupancy` topic receive
  times (`occupied`→`vacant`). A true interval is detected if a not-yet-matched predicted interval
  overlaps `[start − tol, end + tol]`; entry delay = pred.start − true.start, exit delay =
  pred.end − true.end. Unmatched true = missed, unmatched predicted = false detection. Delays
  include the HA hold times (default 30 s / 120 s) and sensor thermal lag by design.
- **Influx timing** (HA → InfluxDB): queries points of the seq diagnostic entity
  (`entity_id == kittysense_bed_seq`, field `value`; override with `INFLUX_SEQ_ENTITY`) from
  bucket `kittysense` (env `INFLUX_URL`, `INFLUX_TOKEN`, `INFLUX_ORG`, `INFLUX_BUCKET`), joins on
  seq and reports `influx _time − state_rx`. **Limits**: HA's InfluxDB integration stamps `_time`
  with the HA state-change time, not the server ingest time, so this measures MQTT → HA state
  update (+ clock offset between HA host and eval host), *not* the batching/network delay to
  Influx Cloud; Influx v2 exposes no per-point ingest time. HA only writes on state *change*, so
  only seqs that changed the sensor appear (all of them, since seq always increments). For a true
  write-delay estimate, poll Influx for the latest point and record when it first becomes visible
  (not implemented). Keep both hosts NTP-synced and report the offset.

## Tests
```sh
.venv/bin/python -m pytest eval -q                 # unit + synthetic end-to-end
docker run --rm -d -p 18835:1883 eclipse-mosquitto:2 mosquitto -c /mosquitto-no-auth.conf
EVAL_MQTT_PORT=18835 .venv/bin/python -m pytest eval -q   # + live-broker smoke test
```

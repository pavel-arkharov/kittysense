# simulator — Pico W simulator

Python stand-in for the firmware. Implements the device side of [`docs/CONTRACT.md`](../docs/CONTRACT.md) v1.2 and writes ground-truth / timing CSVs for `eval/`.

## Setup
```sh
python3 -m venv simulator/.venv
simulator/.venv/bin/pip install -r simulator/requirements.txt
```
Broker settings come from `--host/--port` or `.env` (`MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASS`; see `.env.example`). Run from the repo root.

## Run
```sh
simulator/.venv/bin/python -m simulator [--device bed1|bed2] --scenario <name> --rate 1|10 --mode compact|verbose --duration S
# e.g.
python -m simulator --scenario cat_arrives --rate 10 --duration 600
python -m simulator --scenario visits --rate 1 --duration 3600 --speed 4 --seed 42
python -m simulator --scenario dropout --rate 1 --test --duration 120
python -m simulator --device bed2 --scenario cat_leaves --rate 10 --duration 600
```

### Two beds at once
Each instance is one device. Start one per bed, in two terminals (or with `&`):
```sh
python -m simulator --device bed1 --scenario visits --rate 10 --duration 3600 --seed 1 &
python -m simulator --device bed2 --scenario visits --rate 10 --duration 3600 --seed 2 &
wait
```
They use different topics (`kittysense/bed1/…`, `kittysense/bed2/…`), different MQTT client ids
(`kittysense-sim-bed1`, `kittysense-sim-bed2`; the broker would kick one off if they were equal)
and different output folders. Do not start two instances with the same `--device`.
| flag | meaning |
|---|---|
| `--device` | `bed1` (default) or `bed2`: topic prefix `kittysense/<device>/`, client id `kittysense-sim-<device>`, default `--out` |
| `--scenario` | `empty_bed`, `cat_arrives`, `cat_leaves`, `visits`, `noisy`, `dropout` |
| `--rate` | publish interval in s (initial `interval_s`) |
| `--mode` | `compact` (QoS 0) / `verbose` (QoS 1) |
| `--duration` | wall-clock seconds |
| `--test` | start with test mode on (record echo RTT) |
| `--avg-n` | moving-average window (default 5, clamped 1–32) |
| `--seed` | RNG seed (noise + visit schedule); same seed ⇒ same ground truth |
| `--speed` | scenario-time multiplier; 4 ⇒ curves run 4× faster than wall clock |
| `--out` | output dir (default `simulator/runs/<device>-<scenario>-<timestamp>/`, gitignored) |

A **retained** `config/set` on the broker overrides the CLI flags as soon as the simulator connects — same as the real device.

## Scenarios
| name | curve | ground truth |
|---|---|---|
| `empty_bed` | 22 °C + Gaussian noise (σ 0.05) | always vacant |
| `cat_arrives` | 22 °C, cat arrives at t=30 s, first-order rise to 30 °C (τ 60 s ⇒ ~95 % in 3 min), stays | `arrive` @30 s |
| `cat_leaves` | 30 °C, cat leaves at t=30 s, exponential cooldown to 22 °C (τ 180 s) | `leave` @30 s |
| `visits` | random arrive/leave schedule (stay 4–30 min, absence 2–15 min), temperature continuous across events | every event |
| `noisy` | `visits` + 3 % single-sample spikes of ±1–4 °C | every event |
| `dropout` | `cat_arrives` + network down 20 s of every 60 s (socket killed ⇒ broker fires LWT `offline`, then reconnect ⇒ `online`) | `arrive` @30 s |

## Contract behaviour
- `state`: `{"seq","t"}` compact / + `raw,p,rssi,up` verbose; `t` = mean of last `avg_n` raw samples, 2 decimals; seq uint32 from 0, +1 per reading *taken* (also while offline, so a dropout shows as a seq gap). Simplification vs firmware: the simulator takes one sample per publish tick (the Pico samples every 2 s), so `avg_n` averages over publish ticks.
- `availability`: `online` retained on (re)connect; LWT `offline` (retained, QoS 1); clean shutdown publishes `offline` too.
- `led/set` `ON`/`OFF` → logged + `led/state` retained confirm. Invalid commands ignored.
- `config/set` merged live (missing keys keep value, invalid values ignored, empty payload = cleared retained message, ignored): `interval_s`, `mode` (switches QoS), `test`, `avg_n` (clamped 1–32).
- `echo` `{"seq"}` matched to the publish time of that seq ⇒ RTT row.

## Output files (`--out` dir)
| file | columns | notes |
|---|---|---|
| `ground_truth.csv` | `wall_ts,sim_t,event` | `event` ∈ `arrive`/`leave`; `wall_ts` = run start + sim_t/speed. **Use for occupancy accuracy.** Written before the run. |
| `readings.csv` | `wall_ts,sim_t,seq,raw_t,avg_t,true_t,occupied,published,mode,qos,interval_s` | one row per reading taken; `published=0` while offline (that `seq` is never sent) |
| `rtt.csv` | `seq,publish_ts,echo_ts,rtt_ms` | only when test mode on |
| `network.csv` | `wall_ts,sim_t,event` | `drop` / `reconnect` (dropout) |
| `led.csv` | `wall_ts,command` | received `led/set` |
| `meta.json` | device, client_id, scenario, seed, speed, start_ts, duration, initial config | `eval.analyze` reads `device` to check a ground truth matches the bed |

All timestamps are Unix epoch seconds (local clock of the simulator host).

## Tests
```sh
simulator/.venv/bin/python -m pytest simulator/tests -q
```
Covers curve shapes (rise/cooldown time constants, monotonicity, visit schedule reproducibility & continuity, spikes, dropout pattern), payload format, moving average, config merge/validation, device step/echo/LED/ground-truth logging (broker stubbed), per-device topics, client ids and default output folder.

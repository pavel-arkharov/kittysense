# eval/ — measuring how well kittysense works

## What this is for
The course asks us to compare two setups of the system and back the comparison with numbers.
This folder does that. It listens to the MQTT messages of one cat bed, records them with
a timestamp, and turns the recording into tables and plots for the report.

It measures four things:
- **Loss**: how many sensor readings never arrived.
- **Round-trip time (RTT)**: how fast Home Assistant (HA) reacts to a reading.
- **Throughput**: how many messages and bytes per second the bed sends.
- **Occupancy accuracy**: whether HA said "occupied" when a cat was really there, and how late.

Words used below:
- **MQTT broker**: the server all parts send messages through (Mosquitto).
- **QoS** (quality of service): QoS 0 = send once, may be lost. QoS 1 = resend until the
  broker confirms, may arrive twice.
- **Retained**: the broker keeps the last message on a topic and gives it to anyone who
  subscribes later.
- **seq**: a counter in every reading. It goes up by 1 per reading. A **seq gap** (5 then 8)
  means readings 6 and 7 were lost.
- **Echo**: in test mode HA sends every reading's seq straight back on the `echo` topic.
  The time between the reading and its echo is the RTT.
- **Device**: one Pico per bed, named `bed1` or `bed2`. Every topic starts with
  `kittysense/<device>/`. The tools look at one device per run (`--device`, default `bed1`).

## The two scenarios
`eval.run` changes the bed's settings by sending a `config/set` message, records, then
changes to the next setting. Each setting is a **variant**.

| scenario | variant | interval | mode | QoS |
|---|---|---|---|---|
| `rate` | `1s` | 1 reading/s | compact | 0 |
| `rate` | `10s` | 1 reading/10 s | compact | 0 |
| `payload` | `compact-qos0` | 1 reading/s | compact `{"seq","t"}` | 0 |
| `payload` | `verbose-qos1` | 1 reading/s | verbose (+ raw samples, pressure, RSSI, uptime) | 1 |

All variants turn test mode on, so RTT is measured. `rate` asks: does sending 10× more often
cost loss or delay? `payload` asks: do bigger messages with QoS 1 lose less, and what do they cost?

## Setup (once)
```sh
python3 -m venv .venv && .venv/bin/pip install -r eval/requirements.txt
```
Run everything from the repo root. Broker settings come from the environment, the same names
as in `.env`: `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASS`. Never put passwords in commands.

## Step by step: one evaluation
1. **Check the bed is sending.** Real Pico: powered and online. No Pico: start the simulator
   (see below). HA must be running on the same broker: it sends the echoes and the
   occupancy messages.
2. **Turn on HA test mode** for that bed: `input_boolean.kittysense_bed1_test_mode`
   (or `_bed2_`). Without it there are no echoes and no RTT. Do this before step 3.
3. **Record** (30 min per variant, so `rate` takes about 1 h):
   ```sh
   .venv/bin/python -m eval.run --scenario rate --device bed1 --duration 1800
   ```
   It prints the folders it wrote, e.g. `eval/runs/20261215-140000-bed1-rate-1s`.
   Options: `--variant 1s` (only one variant), `--settle 5` (seconds to wait after the
   settings change), `--id NAME`, `--host`/`--port`, `--runs-dir`.
   When it ends, even after an error or Ctrl-C, it sets the bed back to defaults
   (10 s, compact, test off) and deletes the retained `config/set`.
4. **Turn HA test mode off** again.
5. **Analyse** both variants together:
   ```sh
   .venv/bin/python -m eval.analyze eval/runs/20261215-140000-bed1-rate-1s \
       eval/runs/20261215-140000-bed1-rate-10s
   ```
6. Put the PNGs in the report. Convert tables with `pandoc compare.md -t latex`.

### With the simulator (no Pico)
Use two terminals. The simulator also writes the true arrival and leave times, so you get
occupancy accuracy.
```sh
.venv/bin/python -m simulator --device bed1 --scenario visits --rate 10 --duration 3900 --seed 1
.venv/bin/python -m eval.run --scenario rate --device bed1 --duration 1800
.venv/bin/python -m eval.analyze eval/runs/<id>-1s eval/runs/<id>-10s \
    --ground-truth simulator/runs/bed1-visits-<ts>/ground_truth.csv
```
Start the simulator first and let it run longer than the whole recording.
The ground truth must come from the simulator run with the **same** `--device`.
If the `meta.json` next to it names another device, analyse prints a warning.

### With a real Pico and real ground truth
Write down when the cat really got in and out, in a CSV with header `start,end`, one row per
visit. Times are Unix seconds or ISO-8601 (no timezone = UTC). Pass it with `--ground-truth`.

### Second bed
Add `--device bed2` to `eval.run`. `eval.analyze` reads the device from each run's
`meta.json`. A `--device` that contradicts it is refused. Old runs without a device use
`--device`, or `bed1`.

### Try it without any hardware
`eval.synth` makes a fake recording, good for checking the tools and the plots:
```sh
.venv/bin/python -m eval.synth /tmp/s1 --interval 1
.venv/bin/python -m eval.synth /tmp/s10 --interval 10
.venv/bin/python -m eval.analyze /tmp/s1 /tmp/s10 --ground-truth /tmp/s1/ground_truth.csv
```

## Output files
Each recording folder `eval/runs/<id>-<variant>/` (not committed to git):
- `meta.json`: device, scenario, variant, settings sent, broker, start and end time.
- `messages.jsonl`: one line per message: receive time `rx`, `topic`, `qos`, `retain`, `payload`.

`eval.analyze` writes into `<run>/analysis/`:
- `summary.md`: the tables explained below.
- `seq.png`: seq over time. Red bands are lost readings.
- `rtt_hist.png`: RTT histogram with median and 95th percentile lines.
- `rtt.csv`: one row per matched echo: `seq,state_rx,echo_rx,rtt_ms`.
- With `--ground-truth`: `occupancy.png` (temperature, true presence in green, HA "occupied"
  in orange) and `occupancy_events.csv` (`true_start,true_end,detected,entry_delay_s,exit_delay_s`).
- With `--influx` or `--influx-csv`: `influx_latency.csv`.

With two or more runs it also writes `compare.md` (side-by-side table) and `rtt_cdf.png`
(RTT curves on one plot) into `eval/runs/compare-<a>-vs-<b>/`, or `--out DIR`.

## The numbers in summary.md
Delivery and throughput:
- **duration**: recording length in seconds.
- **state msgs received / expected / lost / loss (%)**: expected = seqs from first to last
  received. Lost = expected − received.
- **duplicates**: the same seq arrived twice (possible with QoS 1).
- **reboots**: seq went backwards (the bed restarted). Counting starts again there.
- **largest gap**: most readings lost in a row.
- **msg/s**, **payload mean (B)**, **goodput (B/s)**: message rate, average message size,
  bytes per second of message content (MQTT and TCP headers not counted).
- **inter-arrival mean / std**: time between readings and how much it varies (jitter).

Echo RTT: **echoes matched**, **echo coverage** (% of readings that got an echo), and
mean, p50 (median), p95, p99, max in ms. p95 = 95 % of RTTs were below this.

Occupancy: **true events** (real visits), **detected**, **missed**, **false detections**
(HA said occupied with no cat), and **entry / exit delay** (how late HA switched, in seconds).
A match allows ±`--occ-tolerance` s (default 300).

Influx (optional): time from the MQTT reading to its point in InfluxDB, for seq entity
`kittysense_<device>_seq`. Needs env `INFLUX_URL`, `INFLUX_TOKEN`, `INFLUX_ORG`
(`INFLUX_BUCKET`, default `kittysense`).

## Known limits
- RTT here is broker → HA → broker, timed by the eval computer. It does not include the
  Pico → broker hop. The simulator's own `rtt.csv` has the full round trip.
- Loss before the first or after the last received reading cannot be seen.
- Entry and exit delays include HA's hold times on purpose (30 s on, 120 s off by default)
  and the time the bed takes to warm up and cool down.
- The Influx time is when HA saw the change, not when Influx stored it. Clock differences
  between the HA computer and the eval computer add to it. Keep both clocks synced (NTP).
- One device per run. Two beds = two `eval.run` commands, one per `--device`.
- A retained `config/set` overrides the bed's start settings, so `eval.run` always clears it.

## Tests
```sh
.venv/bin/python -m pytest eval -q
docker run --rm -d -p 18835:1883 eclipse-mosquitto:2 mosquitto -c /mosquitto-no-auth.conf
EVAL_MQTT_PORT=18835 .venv/bin/python -m pytest eval -q   # adds tests against a real broker
```

# kittysense MQTT contract — v1.1

Single source of truth for every component. Change only via PR that bumps the version and updates all consumers.

Device id: `bed1`. Prefix: `kittysense/bed1/`.

Changes since v1: `seq` counts readings *taken* (offline drops show as gaps); sampling vs publishing
cadence and `avg_n` range fixed; RTT is measured by the sender; `led/state` published on every connect;
InfluxDB naming spelled out; HA InfluxDB/Telegram setup is UI-only; eval config hygiene; ground-truth format.

## Topics

| Topic | Direction | QoS | Retain | Payload |
|---|---|---|---|---|
| `kittysense/bed1/state` | Pico → | 0 (compact) / 1 (verbose) | no | JSON reading, see below |
| `kittysense/bed1/availability` | Pico → | 1 | yes | `online` / `offline` (LWT = `offline`) |
| `kittysense/bed1/led/set` | HA → Pico | 1 | no | `ON` / `OFF` |
| `kittysense/bed1/led/state` | Pico → | 1 | yes | `ON` / `OFF` — after applying a `led/set`, **and on every (re)connect** |
| `kittysense/bed1/config/set` | HA/tools → Pico | 1 | yes | JSON config, see below. Empty payload = "clear retained", ignored by the device |
| `kittysense/bed1/echo` | HA → Pico/tools | 0 | no | `{"seq": <int>}` — only when test mode on |
| `kittysense/bed1/occupancy` | HA → | 1 | yes | `occupied` / `vacant` (HA republishes its decision, for tools) |

## Sampling and publishing
- The device **samples** the sensor every **2 s**, independent of the publish interval.
- It **publishes** one reading every `interval_s`. `t` is the mean of the last `avg_n` samples
  (`avg_n` 1–32; out-of-range values are clamped to 1 or 32).
- A reading is *taken* at each publish tick, whether or not the network is up.

## Reading payload (`state`)

Compact (default):
```json
{"seq": 1234, "t": 24.37}
```
Verbose:
```json
{"seq": 1234, "t": 24.37, "raw": [24.31, 24.40, 24.39, 24.38, 24.37], "p": 1008.42, "rssi": -61, "up": 3605123}
```
- `seq` uint32, starts at 0 on boot, **+1 per reading taken** (every publish tick), also while
  offline. Readings that could not be sent are dropped, not queued, so an outage shows up as a
  gap in `seq` (gap ⇒ loss); reset to 0 ⇒ reboot. Wraps at 2³².
- `t` °C, mean of last `avg_n` raw samples, 2 decimals.
- `raw` raw samples in the window (°C), `p` hPa, `rssi` dBm, `up` ms since boot.
- Unknown fields must be ignored by consumers.

## Config payload (`config/set`)
```json
{"interval_s": 10, "mode": "compact", "test": false, "avg_n": 5}
```
- `interval_s` ∈ {1, 10} (any int 1–3600 accepted). `mode` ∈ {compact, verbose}; verbose ⇒ state QoS 1.
- `avg_n` int, clamped to 1–32.
- `test`: when true HA answers every reading on `echo` with the same `seq`. HA's side is driven by its own helper `input_boolean.kittysense_test_mode` (toggling it publishes this config with `test`); HA does not subscribe to `config/set`, so a tool that publishes `test: true` must also have HA's test mode on.
- Missing keys keep current value; invalid values are ignored; an empty or non-JSON payload is ignored.

## RTT
RTT = echo arrival − publish time of the same `seq`, **measured and logged by the sender** (the
device / simulator; the simulator writes `rtt.csv` with `seq,publish_ts,echo_ts,rtt_ms`). A passive
subscriber (eval) can only observe the broker → HA → broker leg.

## Occupancy (HA side, reference behaviour)
- Hysteresis: occupied when `t ≥ T_on` for `hold_on_s`; vacant when `t ≤ T_off` for `hold_off_s`. T_on > T_off. All four are HA `input_number` helpers (defaults T_on 27.0, T_off 25.5, hold_on 30 s, hold_off 120 s). The helpers have no forced `initial`, so UI changes survive restarts; the defaults apply on first install.
- On HA start, occupancy is re-evaluated from the current temperature (`t ≥ T_on` ⇒ occupied, `t ≤ T_off` ⇒ vacant, in between ⇒ keep last state) and republished retained.
- On change: publish `occupancy`, send `led/set` (occupied=ON), Telegram notify.

## Storage (InfluxDB v2, bucket `kittysense`)
Written by the HA InfluxDB integration with **`default_measurement` not set** and the default
`measurement_attr` (`unit_of_measurement`):
- entities **with a unit** → measurement = the unit (`°C`, `dBm`, `hPa`);
- entities **without a unit** → measurement = full `entity_id` (`sensor.kittysense_bed_seq`, `binary_sensor.kittysense_bed_occupied`);
- tag `entity_id` = object id without domain (`kittysense_bed_temperature`), field `value` (on/off ⇒ 1/0).

| entity | measurement | tag `entity_id` |
|---|---|---|
| `sensor.kittysense_bed_temperature` | `°C` | `kittysense_bed_temperature` |
| `binary_sensor.kittysense_bed_occupied` | `binary_sensor.kittysense_bed_occupied` | `kittysense_bed_occupied` |
| `sensor.kittysense_bed_seq` | `sensor.kittysense_bed_seq` | `kittysense_bed_seq` |
| `sensor.kittysense_bed_rssi` / `_pressure` | `dBm` / `hPa` | `kittysense_bed_rssi` / `_pressure` |

Grafana queries these (InfluxQL via DBRP `kittysense`).

**Setup (HA 2026.12):** the InfluxDB *connection* (URL, org, bucket, token) and the Telegram bot
are configured in the HA UI (config flow) only. YAML holds only the InfluxDB `include`/`tags`
filter (`ha/influxdb.yaml`).

## Evaluation runs
- `eval` publishes `config/set` (retained, QoS 1) before each recorded variant.
- After the run it publishes the default config (`{"interval_s":10,"mode":"compact","test":false}`,
  not retained) and then **clears the retained `config/set`** (empty retained payload), so no
  test config is left on the broker for a later boot to pick up.

## Ground truth (occupancy accuracy)
`eval.analyze --ground-truth FILE` accepts either:
- **events** (simulator `ground_truth.csv`): header `wall_ts,sim_t,event`, `event` ∈ `arrive`/`leave`,
  `wall_ts` epoch seconds. A trailing `arrive` is open until the end of the run; a leading `leave`
  starts at the run start (`start_ts` of a `meta.json` next to the file, if present).
- **intervals**: header `start,end` (epoch s or ISO-8601; naive = UTC), one row per presence interval.

## Secrets
Never committed. Firmware: `firmware/secrets.h` (template `secrets.h.example`). Everything else: `.env` (template `.env.example`), HA: `secrets.yaml` keys prefixed `kittysense_`.

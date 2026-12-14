# kittysense MQTT contract — v1.2

Single source of truth for every component. Change only via PR that bumps the version and updates all consumers.

Devices: one Pico per cat bed. Device ids `bed1` and `bed2` (`<device>` below). Prefix: `kittysense/<device>/`.
Each device is independent: own topics, own HA entities, own thresholds, own test mode.

Changes since v1.1: two devices (`bed1`, `bed2`); every topic, HA entity, helper and Influx name carries
the device id (`kittysense_<device>_*`); new aggregate `binary_sensor.kittysense_any_bed_occupied`;
Telegram names the bed; firmware device id from `KS_DEVICE_ID`; robust first-install seeding of defaults.

Changes in v1.1 (since v1): `seq` counts readings *taken* (offline drops show as gaps); sampling vs publishing
cadence and `avg_n` range fixed; RTT is measured by the sender; `led/state` published on every connect;
InfluxDB naming spelled out; HA InfluxDB/Telegram setup is UI-only; eval config hygiene; ground-truth format.

## Topics

| Topic | Direction | QoS | Retain | Payload |
|---|---|---|---|---|
| `kittysense/<device>/state` | Pico → | 0 (compact) / 1 (verbose) | no | JSON reading, see below |
| `kittysense/<device>/availability` | Pico → | 1 | yes | `online` / `offline` (LWT = `offline`) |
| `kittysense/<device>/led/set` | HA → Pico | 1 | no | `ON` / `OFF` |
| `kittysense/<device>/led/state` | Pico → | 1 | yes | `ON` / `OFF` — after applying a `led/set`, **and on every (re)connect** |
| `kittysense/<device>/config/set` | HA/tools → Pico | 1 | yes | JSON config, see below. Empty payload = "clear retained", ignored by the device |
| `kittysense/<device>/echo` | HA → Pico/tools | 0 | no | `{"seq": <int>}` — only when test mode on |
| `kittysense/<device>/occupancy` | HA → | 1 | yes | `occupied` / `vacant` (HA republishes its decision, for tools) |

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
- `test`: when true HA answers every reading on `echo` with the same `seq`. HA's side is driven by its own per-device helper `input_boolean.kittysense_<device>_test_mode` (toggling it publishes this config with `test`); HA does not subscribe to `config/set`, so a tool that publishes `test: true` must also have HA's test mode on.
- Missing keys keep current value; invalid values are ignored; an empty or non-JSON payload is ignored.

## RTT
RTT = echo arrival − publish time of the same `seq`, **measured and logged by the sender** (the
device / simulator; the simulator writes `rtt.csv` with `seq,publish_ts,echo_ts,rtt_ms`). A passive
subscriber (eval) can only observe the broker → HA → broker leg.

## Device identity
- Firmware: `KS_DEVICE_ID` in `firmware/secrets.h` (default `"bed1"`). It sets the topic prefix, the MQTT
  client id `kittysense-<device>` and the LWT topic. Simulator: `--device bed1|bed2` (default `bed1`).
- Two devices with the same id would kick each other off the broker (same client id): flash each Pico with its own id.

## HA entity naming (per device, generated from one template)
| what | entity id |
|---|---|
| temperature / seq / rssi / pressure | `sensor.kittysense_<device>_temperature` / `_seq` / `_rssi` / `_pressure` |
| online, occupied | `binary_sensor.kittysense_<device>_online`, `binary_sensor.kittysense_<device>_occupied` |
| LED | `switch.kittysense_<device>_led` |
| thresholds, holds, avg_n | `input_number.kittysense_<device>_t_on` / `_t_off` / `_hold_on_s` / `_hold_off_s` / `_avg_n` |
| rate, mode | `input_select.kittysense_<device>_rate` / `_mode` |
| test mode; internal latch / seeded flag | `input_boolean.kittysense_<device>_test_mode`; `_occupied_latch` / `_defaults_seeded` |

Shared (not per device): `input_boolean.kittysense_notify_enabled` (Telegram on/off) and
`binary_sensor.kittysense_any_bed_occupied` (on while at least one bed is occupied).

## Occupancy (HA side, reference behaviour, per device)
- Hysteresis: occupied when `t ≥ T_on` for `hold_on_s`; vacant when `t ≤ T_off` for `hold_off_s`. T_on > T_off. All four are per-device HA `input_number` helpers (defaults T_on 27.0, T_off 25.5, hold_on 30 s, hold_off 120 s). The helpers have no forced `initial`, so UI changes survive restarts. The defaults are written once, while `input_boolean.kittysense_<device>_defaults_seeded` is off; that check runs on HA start, on automation reload and every minute, so it also works when the package is added with a YAML reload instead of a restart.
- On HA start, occupancy is re-evaluated from the current temperature (`t ≥ T_on` ⇒ occupied, `t ≤ T_off` ⇒ vacant, in between ⇒ keep last state) and republished retained.
- On change: publish `occupancy`, send `led/set` (occupied=ON), Telegram notify naming the bed (`Kittysense: bed1 is OCCUPIED (27.4 °C)`).

## Storage (InfluxDB v2, bucket `kittysense`)
Written by the HA InfluxDB integration with **`default_measurement` not set** and the default
`measurement_attr` (`unit_of_measurement`):
- entities **with a unit** → measurement = the unit (`°C`, `dBm`, `hPa`);
- entities **without a unit** → measurement = full `entity_id` (`sensor.kittysense_bed1_seq`, `binary_sensor.kittysense_bed1_occupied`);
- tag `entity_id` = object id without domain (`kittysense_bed1_temperature`), field `value` (on/off ⇒ 1/0).

| entity | measurement | tag `entity_id` |
|---|---|---|
| `sensor.kittysense_<device>_temperature` | `°C` | `kittysense_<device>_temperature` |
| `binary_sensor.kittysense_<device>_occupied` | `binary_sensor.kittysense_<device>_occupied` | `kittysense_<device>_occupied` |
| `sensor.kittysense_<device>_seq` | `sensor.kittysense_<device>_seq` | `kittysense_<device>_seq` |
| `sensor.kittysense_<device>_rssi` / `_pressure` | `dBm` / `hPa` | `kittysense_<device>_rssi` / `_pressure` |
| `binary_sensor.kittysense_any_bed_occupied` | `binary_sensor.kittysense_any_bed_occupied` | `kittysense_any_bed_occupied` |

The device id is not a separate tag: filter by the `entity_id` tag (regex `^kittysense_(bed1|bed2)_temperature$`)
or, for unit-less entities, by a regex measurement (`/^binary_sensor\.kittysense_(bed1|bed2)_occupied$/`).
Grafana queries these (InfluxQL via DBRP `kittysense`).

**Setup (HA 2026.12):** the InfluxDB *connection* (URL, org, bucket, token) and the Telegram bot
are configured in the HA UI (config flow) only. YAML holds only the InfluxDB `include`/`tags`
filter (`ha/influxdb.yaml`).

## Evaluation runs
- `eval.run` / `eval.analyze` take `--device bed1|bed2` (default `bed1`) and only use that device's topics.
- `eval` publishes `config/set` (retained, QoS 1) before each recorded variant.
- After the run it publishes the default config (`{"interval_s":10,"mode":"compact","test":false}`,
  not retained) and then **clears the retained `config/set`** (empty retained payload), so no
  test config is left on the broker for a later boot to pick up.

## Ground truth (occupancy accuracy)
`eval.analyze --ground-truth FILE` accepts either:
- Ground truth is per device: use the `ground_truth.csv` of the simulator run with the same `--device`.
- **events** (simulator `ground_truth.csv`): header `wall_ts,sim_t,event`, `event` ∈ `arrive`/`leave`,
  `wall_ts` epoch seconds. A trailing `arrive` is open until the end of the run; a leading `leave`
  starts at the run start (`start_ts` of a `meta.json` next to the file, if present).
- **intervals**: header `start,end` (epoch s or ISO-8601; naive = UTC), one row per presence interval.

## Secrets
Never committed. Firmware: `firmware/secrets.h` (template `secrets.h.example`). Everything else: `.env` (template `.env.example`), HA: `secrets.yaml` keys prefixed `kittysense_`.

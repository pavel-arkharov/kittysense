# kittysense MQTT contract — v1

Single source of truth for every component. Change only via PR that bumps the version and updates all consumers.

Device id: `bed1`. Prefix: `kittysense/bed1/`.

## Topics

| Topic | Direction | QoS | Retain | Payload |
|---|---|---|---|---|
| `kittysense/bed1/state` | Pico → | 0 (compact) / 1 (verbose) | no | JSON reading, see below |
| `kittysense/bed1/availability` | Pico → | 1 | yes | `online` / `offline` (LWT = `offline`) |
| `kittysense/bed1/led/set` | HA → Pico | 1 | no | `ON` / `OFF` |
| `kittysense/bed1/led/state` | Pico → | 1 | yes | `ON` / `OFF` (confirm after applying) |
| `kittysense/bed1/config/set` | HA/tools → Pico | 1 | yes | JSON config, see below |
| `kittysense/bed1/echo` | HA → Pico/tools | 0 | no | `{"seq": <int>}` — only when test mode on |
| `kittysense/bed1/occupancy` | HA → | 1 | yes | `occupied` / `vacant` (HA republishes its decision, for tools) |

## Reading payload (`state`)

Compact (default):
```json
{"seq": 1234, "t": 24.37}
```
Verbose:
```json
{"seq": 1234, "t": 24.37, "raw": [24.31, 24.40, 24.39, 24.38, 24.37], "p": 1008.42, "rssi": -61, "up": 3605123}
```
- `seq` uint32, starts at 0 on boot, +1 per published reading (gap ⇒ loss; reset to 0 ⇒ reboot).
- `t` °C, moving average of last N raw samples, 2 decimals.
- `raw` raw samples in the window (°C), `p` hPa, `rssi` dBm, `up` ms since boot.
- Unknown fields must be ignored by consumers.

## Config payload (`config/set`)
```json
{"interval_s": 10, "mode": "compact", "test": false, "avg_n": 5}
```
- `interval_s` ∈ {1, 10} (any int 1–3600 accepted). `mode` ∈ {compact, verbose}; verbose ⇒ state QoS 1.
- `test`: when true HA answers every reading on `echo` with the same `seq`; RTT = echo arrival − publish time measured on the sender.
- Missing keys keep current value.

## Occupancy (HA side, reference behaviour)
- Hysteresis: occupied when `t ≥ T_on` for `hold_on_s`; vacant when `t ≤ T_off` for `hold_off_s`. T_on > T_off. All four are HA `input_number` helpers (defaults T_on 27.0, T_off 25.5, hold_on 30 s, hold_off 120 s).
- On change: publish `occupancy`, send `led/set` (occupied=ON), Telegram notify.

## Storage (InfluxDB, bucket `kittysense`)
Written by HA InfluxDB integration: measurement per unit, entities `sensor.kittysense_bed_temperature`, `binary_sensor.kittysense_bed_occupied`, plus diagnostic sensors (rssi, pressure, seq). Grafana queries these.

## Secrets
Never committed. Firmware: `firmware/secrets.h` (template `secrets.h.example`). Everything else: `.env` (template `.env.example`), HA: `secrets.yaml` keys prefixed `kittysense_`.

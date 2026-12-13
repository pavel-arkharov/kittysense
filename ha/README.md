# ha/ — Home Assistant package for kittysense

Implements the HA side of `docs/CONTRACT.md` (v1.1) for device `bed1`.

| File | Purpose |
|---|---|
| `packages/kittysense.yaml` | MQTT sensors, helpers, occupancy entity, automations |
| `influxdb.yaml` | InfluxDB export filter (kittysense entities only) |
| `secrets.yaml.example` | `kittysense_*` keys to add to the live `secrets.yaml` |
| `INSTALL.md` | Step-by-step install on the live HA |
| `test/run_test.sh` | Throwaway docker validation (check_config + occupancy run) |
| `test/occupancy_test.py` | Minimal paho publisher/asserter (stand-in for `simulator/`) |

## Entities
- `sensor.kittysense_bed_temperature` (state `t`, full reading as attributes), availability from `availability`
- Diagnostic: `sensor.kittysense_bed_seq`, `sensor.kittysense_bed_rssi`, `sensor.kittysense_bed_pressure` (rssi/p keep last value in compact mode), `binary_sensor.kittysense_bed_online`
- `switch.kittysense_bed_led` (`led/set` command, `led/state` confirm)
- `binary_sensor.kittysense_bed_occupied` (device_class occupancy)
- Helpers: `input_number.kittysense_t_on|t_off|hold_on_s|hold_off_s|avg_n`, `input_select.kittysense_rate|mode`, `input_boolean.kittysense_test_mode|notify_enabled`, internal `input_boolean.kittysense_occupied_latch` and `input_boolean.kittysense_defaults_seeded`

## How occupancy works
Two template triggers: `t >= T_on` held for `hold_on_s`, and `t <= T_off` held for `hold_off_s`. The `for:` durations are templates that read the helpers, so changing a hold in the UI takes effect the next time the condition starts. They set a latch `input_boolean`; the occupancy binary_sensor mirrors it. Between T_off and T_on nothing changes (hysteresis).
On a change: `occupancy` is published retained (QoS 1), `led/set` ON/OFF (QoS 1), and if `kittysense_notify_enabled` is on, `telegram_bot.send_message` to `!secret kittysense_telegram_chat_id`. On HA start (`kittysense_startup`): contract defaults are written to the threshold/hold helpers once (first install; the helpers have no `initial:` so UI changes persist), occupancy is re-evaluated from the current temperature without hold (≥ T_on occupied, ≤ T_off vacant, else the restored latch is kept; waits up to 30 s for a reading) and republished retained.

## Other automations
- Test mode: with `input_boolean.kittysense_test_mode` on, every `state` message is answered on `echo` with `{"seq": <same>}`.
- Changing rate / mode / test mode / avg_n publishes the full config JSON to `config/set` (retained, QoS 1).

## Test
```
ha/test/run_test.sh      # needs docker; ~2 min; cleans up after itself
```
It runs `check_config`, then boots HA `stable` + mosquitto on a private network with a test copy of the package (holds pinned to 3 s with `initial:`, default seeding off, test mode on), and asserts: echo works, a short spike is ignored, sustained 28 °C → `occupied` + `led/set ON`, 26 °C stays occupied, 25 °C → `vacant` + `led/set OFF`, occupancy is retained, and HA logs no kittysense errors.

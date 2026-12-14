# ha/ — Home Assistant packages for kittysense

Implements the HA side of `docs/CONTRACT.md` (v1.2) for two bed devices, `bed1` and `bed2`.

| File | Purpose |
|---|---|
| `templates/kittysense_bed.yaml.tmpl` | The one source for a bed: MQTT sensors, helpers, occupancy entity, automations (`@DEV@` = device id) |
| `generate.py` | Writes the packages below from the template (HA YAML cannot loop). `--check` fails if they are stale |
| `packages/kittysense_bed1.yaml`, `packages/kittysense_bed2.yaml` | GENERATED, committed. Copy these to the live HA |
| `packages/kittysense_common.yaml` | GENERATED: shared Telegram switch + `binary_sensor.kittysense_any_bed_occupied` |
| `influxdb.yaml` | InfluxDB export filter (kittysense entities only) |
| `secrets.yaml.example` | `kittysense_*` keys to add to the live `secrets.yaml` |
| `INSTALL.md` | Install / upgrade steps for the live HA |
| `test/run_test.sh` | Throwaway docker validation (check_config, seeding, both beds, restart) |

To change the HA logic: edit the template, run `python3 ha/generate.py`, commit template and packages together.
To add a bed: add its id to `DEVICES` in `generate.py` and regenerate.

## Entities (per bed, `<d>` = bed1 / bed2)
- `sensor.kittysense_<d>_temperature` (state `t`, full reading as attributes), availability from `availability`
- Diagnostic: `sensor.kittysense_<d>_seq`, `_rssi`, `_pressure` (rssi/p keep last value in compact mode), `binary_sensor.kittysense_<d>_online`
- `switch.kittysense_<d>_led` (`led/set` command, `led/state` confirm)
- `binary_sensor.kittysense_<d>_occupied` (device_class occupancy)
- Helpers: `input_number.kittysense_<d>_t_on|t_off|hold_on_s|hold_off_s|avg_n`, `input_select.kittysense_<d>_rate|mode`, `input_boolean.kittysense_<d>_test_mode`, internal `input_boolean.kittysense_<d>_occupied_latch` and `_defaults_seeded`

Shared: `input_boolean.kittysense_notify_enabled`, `binary_sensor.kittysense_any_bed_occupied` (on while either bed is occupied).

unique_ids are `kittysense_v12_<d>_*`. The v1.1 package used `kittysense_bed1_*`; a new unique_id makes HA create
fresh entities with the new ids instead of keeping the old `kittysense_bed_*` ids from its entity registry.

## How occupancy works (per bed)
Two template triggers: `t >= T_on` held for `hold_on_s`, and `t <= T_off` held for `hold_off_s`. The `for:` durations are templates that read the helpers, so changing a hold in the UI takes effect the next time the condition starts. They set a latch `input_boolean`; the occupancy binary_sensor mirrors it. Between T_off and T_on nothing changes (hysteresis).
On a change: `occupancy` is published retained (QoS 1), `led/set` ON/OFF (QoS 1), and if `kittysense_notify_enabled` is on, Telegram gets `Kittysense: bed1 is OCCUPIED (27.4 °C)`.
On HA start (`kittysense_<d>_startup`): occupancy is re-evaluated from the current temperature without hold (≥ T_on occupied, ≤ T_off vacant, else the restored latch is kept; waits up to 30 s for a reading) and republished retained.

## Default thresholds (seeding)
The threshold/hold helpers have no `initial:`, so values set in the UI survive restarts. The defaults
(T_on 27.0, T_off 25.5, hold_on_s 30, hold_off_s 120) are written by `kittysense_<d>_seed_defaults`:
- It runs on HA start, **after every automation reload**, and **every minute**, but only while
  `input_boolean.kittysense_<d>_defaults_seeded` is off. So it also works when the package is added with a YAML
  reload, or when the start event was missed (the v1.1 bug: helpers stayed at 15 / 0).
- It writes the defaults only if the values still look new (`T_on <= T_off`, e.g. the 15/15 a fresh helper starts with).
  If the values are real (say the flag was lost), it only turns the flag on and keeps the values.
- The occupancy start-up automation waits for the flag, so it never decides with 15/15.
- To go back to the defaults: type them into the helpers.

## Other automations
- Test mode: with `input_boolean.kittysense_<d>_test_mode` on, every `state` message of that bed is answered on its `echo` with `{"seq": <same>}`.
- Changing that bed's rate / mode / test mode / avg_n publishes the full config JSON to its `config/set` (retained, QoS 1).

## Test
```
ha/test/run_test.sh                                                        # HA stable; ~4 min
HA_IMAGE=ghcr.io/home-assistant/home-assistant:2026.2.3 ha/test/run_test.sh # the live HA version
```
Uses the real generated packages, no test tweaks. Fresh HA (empty `.storage`):
defaults seeded on both beds; a never-seeded bed is seeded after `automation.reload` without restart, and a bed with
real values but no flag keeps its values; echo per bed; bed1 occupied while bed2 stays vacant (and the other way),
spike ignored, band keeps state, `any_bed_occupied` follows; retained occupancy per bed. Then bed1 T_on is set to 28.5
and HA is restarted: 28.5 is kept (also after the every-minute check ran), bed2 still 27, start-up evaluation per bed.

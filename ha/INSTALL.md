# Installing / upgrading the kittysense packages on the live Home Assistant

Tested with HA 2026.2.3 (the live version) and `stable` in docker (`ha/test/run_test.sh`). Paths assume the HA config dir is `/config`.

## 0. Back up first
Settings > System > Backups > Create backup (full). Or at least copy `/config/configuration.yaml`, `/config/secrets.yaml` and `/config/packages/`.

## 1. Prerequisites
- MQTT integration connected to the broker the Picos use (Settings > Devices & services > MQTT).
- `configuration.yaml` loads packages:
  ```yaml
  homeassistant:
    packages: !include_dir_named packages
  ```

## 2. Copy files
```
mkdir -p /config/packages
rm -f /config/packages/kittysense.yaml           # old single-bed package (v1.1), if present
cp ha/packages/kittysense_bed1.yaml ha/packages/kittysense_bed2.yaml ha/packages/kittysense_common.yaml /config/packages/
cp ha/influxdb.yaml /config/influxdb.yaml         # unchanged in v1.2; globs already match kittysense_bed1_*, _bed2_*
```
All three package files are needed (the bed packages use the Telegram switch from `kittysense_common.yaml`).

## 3. Secrets
Append the keys from `ha/secrets.yaml.example` to `/config/secrets.yaml` (skip if already there). `kittysense_telegram_chat_id` must exist (any number until Telegram is set up).

## 4. InfluxDB v2
- Connection (URL, org, bucket `kittysense`, token): Settings > Devices & services > Add integration > InfluxDB, API v2. HA no longer accepts these keys in YAML.
- Filter: `influxdb: !include influxdb.yaml` in `configuration.yaml`. If an `influxdb:` block already exists, merge the two globs into its `include.entity_globs`.

## 5. Check config, then restart
Developer tools > YAML > Check configuration, then Settings > System > Restart (a full restart, not "Quick reload").
Even if only a YAML reload is done, the defaults are seeded within a minute.

## 6. Verify
- Developer tools > States, filter `kittysense_bed`: `input_number.kittysense_bed1_t_on` = 27, `_t_off` = 25.5, `_hold_on_s` = 30, `_hold_off_s` = 120 (same for bed2) within a minute of the restart.
- `sensor.kittysense_bed1_temperature` updates when the bed1 Pico publishes (bed2 likewise; flash each Pico with its own `KS_DEVICE_ID`).
- Warm one sensor above T_on for hold_on_s: only that bed's `binary_sensor.kittysense_<bed>_occupied` turns on, `kittysense/<bed>/occupancy` = `occupied` (retained), its LED turns on, `binary_sensor.kittysense_any_bed_occupied` turns on.

## 7. Clean up after upgrading from v1.1
The old entities (`sensor.kittysense_bed_temperature`, `binary_sensor.kittysense_bed_occupied`, ...) stay in the entity registry as "not provided".
Settings > Devices & services > Entities, search `kittysense_bed_`, select them, Remove. Old helpers (`input_number.kittysense_t_on`, ...) disappear by themselves.
Dashboards / automations of your own that used the old ids must be pointed at the `kittysense_bed1_*` ids.
Old InfluxDB points keep their old names; Grafana only queries the new names.

## 8. Telegram (when the bot token is available)
Settings > Devices & services > Add integration > Telegram bot, paste `kittysense_telegram_bot_token`, allow the chat id. Then turn on `input_boolean.kittysense_notify_enabled`. Messages name the bed: `Kittysense: bed2 is OCCUPIED (27.4 °C)`.

## Notes
- Threshold/hold helpers have no `initial:`, so UI changes persist across restarts. See README "Default thresholds" for how seeding works.
- Rollback: delete the three `kittysense_*.yaml` packages, put back the backup's `kittysense.yaml`, restart.

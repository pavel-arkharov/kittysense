# Installing the kittysense package on the live Home Assistant

Tested against HA 2026.12.2 (container `stable`). Paths assume the HA config dir is `/config`.

## 0. Back up first
Settings > System > Backups > Create backup (full). Or at least copy `/config/configuration.yaml`, `/config/secrets.yaml`, and `/config/packages/` somewhere safe.

## 1. Prerequisites
- MQTT integration installed and connected to the broker the Pico uses (Settings > Devices & services > MQTT).
- `configuration.yaml` loads packages. If it doesn't yet, add:
  ```yaml
  homeassistant:
    packages: !include_dir_named packages
  ```

## 2. Copy files
```
mkdir -p /config/packages
cp ha/packages/kittysense.yaml /config/packages/kittysense.yaml
cp ha/influxdb.yaml /config/influxdb.yaml
```

## 3. Secrets
Append the keys from `ha/secrets.yaml.example` to `/config/secrets.yaml` with real values. `kittysense_telegram_chat_id` must exist (any placeholder number is fine until Telegram is set up) because the package references it.

## 4. InfluxDB v2
- Connection (URL/host, port, SSL, org, bucket `kittysense`, token): Settings > Devices & services > Add integration > InfluxDB, API v2, using the `kittysense_influxdb_*` values. HA 2026.x no longer accepts these keys in YAML.
- Filter: add `influxdb: !include influxdb.yaml` to `configuration.yaml`. If an `influxdb:` block already exists, merge the two globs into its `include.entity_globs` instead. Careful: if the existing block has no `include`, adding one restricts export to kittysense entities only.

## 5. Check config, then restart
Developer tools > YAML > Check configuration (or `ha core check` on HA OS, or `docker exec homeassistant python -m homeassistant --script check_config -c /config`). Fix anything reported, then Settings > System > Restart.

## 6. Verify
- Developer tools > States: filter `kittysense` — temperature updates when the Pico publishes.
- Toggle `input_boolean.kittysense_test_mode`: a retained JSON appears on `kittysense/bed1/config/set`, and `echo` messages start flowing.
- Warm the sensor above T_on for hold_on_s: `binary_sensor.kittysense_bed_occupied` turns on, `kittysense/bed1/occupancy` = `occupied` (retained), LED turns on.

## 7. Telegram (when the bot token is available)
Settings > Devices & services > Add integration > Telegram bot (polling or webhook), paste `kittysense_telegram_bot_token`, allow the chat id. Then turn on `input_boolean.kittysense_notify_enabled`. Until then notifications are skipped.

## Notes
- The threshold/hold helpers have no `initial:`, so changes made in the UI persist across restarts. On the first start the package writes the contract defaults (T_on 27.0, T_off 25.5, hold_on_s 30, hold_off_s 120) and turns on `input_boolean.kittysense_defaults_seeded`. To go back to the defaults, turn that boolean off and restart HA.
- On every HA start, occupancy is re-evaluated from the current temperature (waits up to 30 s for a reading; ≥ T_on occupied, ≤ T_off vacant, in between the restored state is kept) and republished retained.
- Rollback: delete `/config/packages/kittysense.yaml` and the `influxdb:` line, restart (or restore the backup).

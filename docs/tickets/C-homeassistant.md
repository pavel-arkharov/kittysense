# Ticket C-homeassistant

Scope dir: `ha/` (touch other dirs only if the ticket says so).
Contract: `docs/CONTRACT.md` — follow exactly; if it is wrong, note it in your PR, do not silently diverge.

## Task
Home Assistant package `ha/packages/kittysense.yaml` for the LIVE instance (HA reads packages via `homeassistant: packages: !include_dir_named packages`). All entities prefixed kittysense_. Contents: MQTT sensors (temperature from state.t, seq, rssi, pressure as diagnostic, json_attributes), availability topic; input_number helpers T_on/T_off/hold_on_s/hold_off_s; occupancy as template binary_sensor or trigger-based automation implementing hysteresis+hold per contract (be careful: delay_on/off must be dynamic from helpers — use automations + input_boolean if needed); automations: occupancy change → publish occupancy (retained), led/set, Telegram notify (telegram_bot integration via secrets kittysense_telegram_bot_token/chat_id — leave notify wiring ready, token comes later); test-mode echo automation (input_boolean kittysense_test_mode; on state message publish echo {seq}); input_select for rate/mode that publishes config/set. InfluxDB v2 integration snippet (`ha/influxdb.yaml`, api_version 2, ssl, organization/bucket/token from secrets, include only kittysense entities). `ha/secrets.yaml.example`. `ha/INSTALL.md` with exact steps: backup first, copy files, check config, restart. Validate YAML: run a throwaway HA container (`ghcr.io/home-assistant/home-assistant:stable`) with the package + a mosquitto container and `hass --script check_config`; ideally drive it with the simulator (simulator/ may not exist yet — write a minimal paho publisher in the test script) to prove occupancy toggles.

## Done when
- Code + README in `ha/`, tests pass locally, commands documented.
- Branch `feat/c-homeassistant` pushed, PR opened to `main` with summary, test evidence, and open questions.
- No secrets committed.

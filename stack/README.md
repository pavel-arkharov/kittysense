# stack/ — local dev stack

Docker Compose stack for developing and evaluating kittysense without the live
Home Assistant. Mosquitto always runs; HA, InfluxDB and Grafana are opt-in profiles.

| service | profile | port(s) | notes |
|---|---|---|---|
| `mosquitto` (eclipse-mosquitto:2) | always | 1883 (MQTT), 9001 (websockets) | anonymous access disabled; one user from `.env` |
| `homeassistant` | `ha` | 8123 | mounts `../ha` read-only (ticket C) |
| `influxdb` (influxdb:2) | `influx`, `grafana` | 8086 | auto-setup: org/bucket/token from `.env` |
| `grafana` (grafana-oss) | `grafana` | 3000 | mounts `../grafana/provisioning` + `../grafana/dashboards` (ticket D) |

## Setup

```sh
cp .env.example .env
cat stack/.env.example >> .env      # then fill MQTT_PASS (and LOCAL_* if using influx/grafana)
make up                             # generates stack/mosquitto/config/passwd, starts mosquitto, waits healthy
make smoke                          # auth + contract-topic smoke test
make down
```

All commands run from the repo root. Requires Docker (Compose v2) and bash; no local
mosquitto install is needed (the scripts use the broker image/container).

## Commands (root `Makefile`)

| command | what |
|---|---|
| `make up` | start mosquitto; `make up PROFILES="ha influx grafana"` adds profiles (or `make up-all`) |
| `make down` | stop all services (volumes kept; `docker volume rm kittysense_*` to wipe) |
| `make passwd` | regenerate the passwd file after changing `MQTT_USER`/`MQTT_PASS` (then `make down up`) |
| `make smoke` | run `stack/scripts/smoke-test.sh` |
| `make sim SCENARIO=cat_arrives RATE=10 MODE=compact DURATION=300` | run `python -m simulator` with `.env` exported |
| `make test` | pytest over `simulator/` and `eval/`, skipping whichever has no tests yet |
| `make logs`, `make ps` | compose logs / status |

## Auth

`stack/scripts/gen-passwd.sh` reads `MQTT_USER`/`MQTT_PASS` (env, else `.env`) and writes
`stack/mosquitto/config/passwd` (gitignored) using `mosquitto_passwd` inside the image.
Clients (simulator, eval, HA, Pico) use the same credentials. Host clients connect to
`localhost:1883`; containers in the stack use `mosquitto:1883`.

## Smoke test

`stack/scripts/smoke-test.sh` runs inside the mosquitto container and checks:
anonymous and wrong-password clients are rejected; every topic of `docs/CONTRACT.md` v1
round-trips with its QoS/retain flags; retained topics (`availability`, `led/state`,
`config/set`, `occupancy`) reach a late subscriber. Retained test messages are cleared
afterwards. Exit code 0 = pass. CI runs it too (`.github/workflows/ci.yml`).

## Home Assistant profile

`stack/ha/configuration.yaml` loads `ha/packages/*.yaml` as packages. `!secret` lookups
resolve to `ha/secrets.yaml` (create from `ha/secrets.yaml.example`). The MQTT integration
cannot be configured in YAML: on first start open http://localhost:8123, onboard, then add
MQTT with broker `mosquitto`, port 1883, and the `.env` credentials. HA state lives in the
`kittysense_ha-config` volume.

## InfluxDB / Grafana profiles

InfluxDB is initialised with `LOCAL_INFLUX_ORG`, bucket `INFLUX_BUCKET` (default
`kittysense`) and admin token `LOCAL_INFLUX_TOKEN`; set `LOCAL_INFLUX_PASSWORD`
(8+ chars) and the token before the first start. Grafana receives `INFLUX_URL`
(`http://influxdb:8086`), `INFLUX_ORG`, `INFLUX_BUCKET`, `INFLUX_TOKEN` as env vars for
provisioning files to reference, and admin password `LOCAL_GRAFANA_PASSWORD`.

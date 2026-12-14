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
| `make test` | pytest over `simulator/` and `eval/` + `grafana/tests` (unittest) |
| `make test-ha` | `ha/test/run_test.sh`: HA check_config + occupancy run in throwaway containers |
| `make e2e` | `stack/scripts/e2e.sh`: full end-to-end test (see below) |
| `make logs`, `make ps` | compose logs / status |

## Auth

`stack/scripts/gen-passwd.sh` reads `MQTT_USER`/`MQTT_PASS` (env, else `.env`) and writes
`stack/mosquitto/config/passwd` (gitignored) using `mosquitto_passwd` inside the image.
Clients (simulator, eval, HA, Pico) use the same credentials. Host clients connect to
`localhost:1883`; containers in the stack use `mosquitto:1883`.

## Smoke test

`stack/scripts/smoke-test.sh` runs inside the mosquitto container and checks:
anonymous and wrong-password clients are rejected; every topic of `docs/CONTRACT.md` v1.2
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
(8+ chars) and the token before the first start. The init also creates the DBRP mapping
`kittysense` → bucket that Grafana's InfluxQL datasource needs.

Grafana gets the env vars that `grafana/provisioning/datasources/influxdb.yaml` reads:
`INFLUX_URL` (`http://influxdb:8086`), `INFLUX_DB` (= `INFLUX_BUCKET`) and `INFLUX_TOKEN`
(= `LOCAL_INFLUX_TOKEN`), plus admin password `LOCAL_GRAFANA_PASSWORD`. Dashboards are mounted at
`/var/lib/grafana/dashboards/kittysense` (the path the dashboard provider expects).

HA writes to InfluxDB only after the InfluxDB integration is added in the HA UI (since 2026.12
the connection is config-flow only): Settings > Devices & services > Add integration > InfluxDB >
v2, URL `http://influxdb:8086`, org `LOCAL_INFLUX_ORG`, bucket `kittysense`, token
`LOCAL_INFLUX_TOKEN`. The entity filter comes from `ha/influxdb.yaml` (included by
`stack/ha/configuration.yaml`).

## End-to-end test

```sh
make e2e          # or stack/scripts/e2e.sh [--keep]
```
Self-contained: it does **not** use `.env` or the compose stack above. It starts its own
throwaway containers (`kse2e-*`, private network, host ports 18xxx, generated credentials):
mosquitto (auth on), HA `stable` with the `ha/` package, influxdb:2 and Grafana with the
`grafana/` provisioning. HA is onboarded through its REST API, MQTT is pre-seeded as a config
entry, and the InfluxDB integration is added through HA's REST config-flow API (the same flow
as the UI). It then drives two simulators (`--device bed1` and `--device bed2`) and asserts:

1. HA defaults seeded on first start for both beds (T_on 27, T_off 25.5, holds 30/120);
2. test-mode echo: the simulator logs RTT rows (`rtt.csv`) and eval sees echoes;
3. occupancy toggles occupied → vacant on HA, `led/set` ON/OFF reaches the simulator (`led.csv`)
   and `led/state` confirms it; the beds are independent: bed1 is visited while bed2 stays
   vacant (no `led/set`, retained `vacant`), and after the HA restart bed2 is occupied while
   bed1 is vacant; `binary_sensor.kittysense_any_bed_occupied` follows;
4. HA's points land in InfluxDB with the contract naming (`°C`, `sensor.kittysense_bed1_seq`,
   `binary_sensor.kittysense_bed1_occupied`, both beds);
5. every Grafana panel query returns rows (`grafana/check_panels.py`);
6. `eval.analyze` produces `summary.md` (loss, RTT, occupancy vs the simulator's
   `ground_truth.csv`, Influx timing) on the recorded run;
7. eval left no retained `config/set` on the broker.

Python deps (`paho-mqtt`, `pandas`, `matplotlib`, `requests`) are installed into a throwaway venv
under the run directory unless `E2E_PYTHON` points at an interpreter that has them. Everything
is removed on exit (`--keep` leaves the containers running for inspection). Takes ~6-8 min.

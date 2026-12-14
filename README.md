# kittysense
IoT cat-bed occupancy tracker for two beds (`bed1`, `bed2`; one Pico W each) (Pico W + BMP280 → MQTT → Home Assistant → InfluxDB Cloud → Grafana, Telegram).
Contract: [docs/CONTRACT.md](docs/CONTRACT.md). Tickets: [docs/tickets](docs/tickets).

| dir | what |
|---|---|
| firmware/ | Pico W C++ firmware (Pico SDK) |
| simulator/ | Python Pico simulator |
| stack/ | local docker-compose (Mosquitto) for dev/eval |
| ha/ | Home Assistant packages (generated per bed from one template; live instance) |
| grafana/ | Grafana dashboards + datasource provisioning |
| eval/ | evaluation runner + analysis |

## Quick checks
```sh
make test     # simulator + eval pytest, grafana unit tests (no docker)
make test-ha  # HA package: check_config + occupancy run (docker)
make e2e      # simulator -> mosquitto -> HA -> InfluxDB -> Grafana + eval, throwaway containers (docker, ~7 min)
```

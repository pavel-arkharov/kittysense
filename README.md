# kittysense
IoT cat-bed occupancy tracker (Pico W + BMP280 → MQTT → Home Assistant → InfluxDB Cloud → Grafana, Telegram).
Contract: [docs/CONTRACT.md](docs/CONTRACT.md). Tickets: [docs/tickets](docs/tickets).

| dir | what |
|---|---|
| firmware/ | Pico W C++ firmware (Pico SDK) |
| simulator/ | Python Pico simulator |
| stack/ | local docker-compose (Mosquitto) for dev/eval |
| ha/ | Home Assistant package (live instance) |
| grafana/ | Grafana dashboards + datasource provisioning |
| eval/ | evaluation runner + analysis |

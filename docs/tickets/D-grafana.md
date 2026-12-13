# Ticket D-grafana

Scope dir: `grafana/` (touch other dirs only if the ticket says so).
Contract: `docs/CONTRACT.md` — follow exactly; if it is wrong, note it in your PR, do not silently diverge.

## Task
Grafana dashboards as JSON + provisioning for InfluxDB Cloud (v2 API). Target Grafana Cloud free tier but also provide stack/ compatible provisioning for a local grafana container for dev. Panels: current temp + occupancy stat, temperature timeseries with T_on/T_off thresholds, occupancy state-timeline, hours in bed per day (bar), visits count per day, availability/RSSI diagnostics, message seq gap panel. Decide query language: InfluxDB Cloud Serverless supports InfluxQL (via DBRP mapping) and SQL; Flux may be unavailable on new Serverless orgs — research and document; prefer InfluxQL datasource. Document HA InfluxDB measurement/field naming (measurement = unit_of_measurement e.g. '°C', tag entity_id, field value) and build queries on that. Include a script `grafana/seed_influx.py` that writes synthetic HA-shaped data to a bucket (or local influxdb:2 container) so dashboards can be verified without real data; verify with local influxdb:2 + grafana containers and screenshot.

## Done when
- Code + README in `grafana/`, tests pass locally, commands documented.
- Branch `feat/d-grafana` pushed, PR opened to `main` with summary, test evidence, and open questions.
- No secrets committed.

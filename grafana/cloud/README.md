# Grafana Cloud setup (live system)

InfluxDB Cloud no longer accepts new free accounts, so the live system stores its
history in **Grafana Cloud's metrics database** instead. Grafana Cloud accepts the
InfluxDB line-protocol format, so Home Assistant's normal InfluxDB integration can
write to it unchanged.

## How data gets there
HA `configuration.yaml` (InfluxDB v1 API, pointed at Grafana Cloud):

```yaml
influxdb:
  api_version: 1
  host: influx-prod-39-prod-eu-north-0.grafana.net   # your stack's Influx push host
  port: 443
  ssl: true
  path: /api/v1/push/influx
  database: kittysense
  username: !secret kittysense_gc_metrics_user       # Prometheus instance id
  password: !secret kittysense_gc_metrics_token      # access policy token, scope metrics:write
  include:
    entity_globs: [sensor.kittysense_*, binary_sensor.kittysense_*]
  tags:
    source: kittysense
```

Grafana Cloud turns each point into a Prometheus series. The metric name is the
sanitised HA measurement (`°C` becomes `__C`, `binary_sensor.kittysense_bed1_occupied`
becomes `binary_sensor_kittysense_bed1_occupied`), and HA's `entity_id` tag is kept as a
label. The dashboard finds series by those names and labels.

## Token
grafana.com → Administration → Cloud access policies → create policy with
**metrics: Write** only → Add token. The instance id is the `basicAuthUser` of the
stack's `grafanacloud-prom` data source.

## Dashboard
`build_dashboard.py` writes `kittysense_cloud.json` (PromQL, `bed` selector).
Upload:

```sh
python3 grafana/cloud/build_dashboard.py > grafana/cloud/kittysense_cloud.json
curl -H "Authorization: Bearer $GRAFANA_TOKEN" -H 'Content-Type: application/json' \
     -d @grafana/cloud/kittysense_cloud.json $GRAFANA_URL/api/dashboards/db
```

HA writes occupancy and online status only when they change, so those queries use
`last_over_time(...[1d])` to carry the last value forward.

## Akira's bed diary

`kittysense-home` is a separate dashboard for the owner and the demo. It uses
Grafana's Canvas, State timeline and Time series panels. The sleeping cat
(`nap.svg`) is embedded in the dashboard, so it needs no image host. Both
beds can show as occupied because the Pico's synthetic temperature and the
simulator's visits are independent.

The default period is today so far in Helsinki. Changing the time picker
updates the totals and charts; the headline, clocks and sensor check refer
to the **end** of the selected period.

- A bed needs a sequence reading within 90 seconds, no explicit offline
  status and an occupancy report in the past day. Otherwise its state is
  unknown, not empty. The clock uses the last HA occupancy report, not a
  measured arrival. When both beds are empty, the banner names the last
  one used only if both have a recorded transition in the past day.
- Time in bed sums known occupied samples at 10-second intervals, rounded
  to minutes. It excludes unknown intervals. Arrivals and departures count
  HA transitions, not actual cat visits. The first state is compared with
  the last known state before the period, if available. A visit spanning
  midnight can therefore add a departure without adding an arrival.
- The sensor check counts sequence points received by Grafana Cloud over
  five minutes. This is a freshness check, not a packet-loss measurement.

Regenerate from the repository root and check it locally:

```sh
python3 grafana/cloud/build_home_dashboard.py > grafana/cloud/kittysense_home.json
python3 -m unittest discover -s grafana/tests
```

The generated request is create-only (`overwrite: false`). For an update,
fetch `/api/dashboards/uid/kittysense-home`, verify the UID, copy its current
`dashboard.id` and `dashboard.version` into the request in memory and POST to
`/api/dashboards/db`. Do not commit instance-specific IDs or tokens.

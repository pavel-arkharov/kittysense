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

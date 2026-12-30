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

`kittysense-home` is a separate dashboard for the owner and the demo.
**Only bed 2 simulates Akira's visits.** Bed 1 is a Pico W hardware test
with a synthetic temperature cycle. Its signal appears only in the device
check, never in the headline, diary, timeline, visit counts or rest time.
The original sleeping cat illustration (`nap.svg`) is embedded in the
dashboard. No image host or extra panel installation is needed.

The default period is today so far in Helsinki. Changing the time picker
updates the totals, activity log and timeline; the headline, clocks and
signal check refer to the **end** of the selected period.

- A bed needs a sequence reading within 90 seconds, no explicit offline
  status and an occupancy report in the past day. Otherwise its state is
  unknown, not empty. The clock uses the last HA occupancy report, not a
  measured arrival.
- Time in bed sums known occupied samples at 10-second intervals, rounded
  to minutes. It excludes unknown intervals. Visits started counts HA
  transitions from empty to occupied, comparing the first state with the
  last known state before the period if available. A visit spanning midnight
  can therefore contribute time without adding another visit.
- Recent activity uses a Prometheus instant range vector, not a resampled
  graph. Grafana pairs the original timestamps and states before sorting
  newest first and keeping five reports. A departure shows the elapsed
  minutes since its paired arrival. First or repeated states have no
  inferred duration. Times are HA detections, not actual movements.
- The temperature chart zooms to 90 minutes on relative ranges; absolute
  selections keep the chosen range. Orange shows HA occupancy, not just
  temperature above a threshold. The dashed lines show contract defaults,
  not live HA helper settings.
- Signal check uses recent sequence points and explicit offline reports.
  The clocks and five-minute counts indicate data freshness, not packet loss.

Regenerate from the repository root and check it locally:

```sh
python3 grafana/cloud/build_home_dashboard.py > grafana/cloud/kittysense_home.json
python3 -m unittest discover -s grafana/tests
```

The generated request is create-only (`overwrite: false`). For an update,
fetch `/api/dashboards/uid/kittysense-home`, verify the UID, copy its current
`dashboard.id` and `dashboard.version` into the request in memory and POST to
`/api/dashboards/db`. Do not commit instance-specific IDs or tokens.

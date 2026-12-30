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
**Bed 2 simulates Akira's visits.** Bed 1 is a Pico W running the firmware
with synthetic temperature readings. Its cycles stay out of the diary.
The headline and illustration use the same occupancy value. Grafana shows
the original tabby on a cushion during a visit, an empty cushion between
visits and just the night sky while waiting for readings. The generator
embeds all three scenes from `nap.svg` and uses only built-in panels.

The time picker defaults to today so far in Helsinki. The totals and
timeline cover that period. Current readings and the headline refer to
the selected end time.

- A fresh sequence reading within 90 seconds, no explicit offline status
  and an occupancy report in the past day are needed to show a bed state.
  The clock measures time since the last HA occupancy report.
- **Time in bed** sums occupied samples every 10 seconds, rounded to minutes.
  **Of tracked time** is the occupied share of samples with a known state.
  Unknown intervals contribute to neither the time nor the denominator.
  **Visits started** counts empty-to-occupied transitions, using the last
  state before the period when available. A visit spanning midnight can
  contribute time without adding another arrival.
- **Recent visits** shows the latest five visits starting in the 24 hours
  before the selected end. This keeps overnight visits visible after midnight.
  Grafana pairs the original HA timestamps in reverse order. A query-only
  end marker distinguishes an ongoing visit from a missing departure after
  signal loss. **Last visit** uses the most recent completed pair in that
  window. These durations measure elapsed time between HA reports. The
  diary cannot confirm sleep, identify a cat or observe movement during gaps.
- The temperature chart zooms to 90 minutes on relative ranges. Absolute
  selections keep the chosen range. Orange shows HA occupancy. The dashed
  lines reflect the default thresholds in the contract.
- **Hardware demo** always shows bed 1. The expected LED follows the HA
  occupancy automation in `ha/packages/kittysense_bed1.yaml`. The metrics
  store lacks `led/state`, so the panel cannot verify delivery, manual
  overrides or the physical LED. The signal check below shows the last
  sequence timestamp and read count for each source.

### Switch the diary to bed 1

Once the Pico W on bed 1 is reading a real BMP280, change **only**
`DIARY_BED = 2` to `DIARY_BED = 1` in `build_home_dashboard.py`. Regenerate,
test and update `kittysense-home` as described below. The switch moves all
diary queries and labels to bed 1, describes its readings as estimates and
updates the hardware panel's sensor label. Bed 2 remains the simulator.
The dashboard cannot distinguish earlier synthetic readings stored under
the same metric names. Allow 24 hours of real data for the visit history
and select a period after the switch when interpreting totals.

Regenerate from the repository root and check it locally:

```sh
python3 grafana/cloud/build_home_dashboard.py > grafana/cloud/kittysense_home.json
python3 -m unittest discover -s grafana/tests
```

The generated request is create-only (`overwrite: false`). For an update,
fetch `/api/dashboards/uid/kittysense-home`, verify the UID, copy its current
`dashboard.id` and `dashboard.version` into the request in memory and POST to
`/api/dashboards/db`. Do not commit instance-specific IDs or tokens.

# grafana/ — kittysense dashboards

Grafana dashboard and provisioning for the cat-bed data that Home Assistant writes to InfluxDB (bucket `kittysense`, contract v1).
The queries use **InfluxQL** through InfluxDB's v1-compatible `/query` endpoint. The same dashboard therefore works on a local `influxdb:2` and on InfluxDB Cloud Serverless.

![dashboard on local stack with seeded data](docs/dashboard-local.png)

| file | what |
|---|---|
| `dashboards/kittysense.json` | the dashboard (uid `kittysense-bed`), uses datasource uid `kittysense-influxql` |
| `provisioning/datasources/influxdb.yaml` | InfluxQL datasource, configured from env `INFLUX_URL`, `INFLUX_DB`, `INFLUX_TOKEN` |
| `provisioning/dashboards/kittysense.yaml` | file provider; expects `dashboards/` mounted at `/var/lib/grafana/dashboards/kittysense` |
| `seed_influx.py` | writes synthetic data shaped like HA's output (stdlib only) |
| `check_panels.py` | runs every panel query through Grafana `/api/ds/query`; fails if any query returns no rows |
| `verify_local.sh` | throwaway influxdb:2 (port 18086) + grafana (port 13000), seed, check, clean up |
| `tests/test_grafana.py` | unit tests (seed shape, dashboard sanity, secret scan) |

## Panels

| panel | query idea |
|---|---|
| Bed temperature now | `last(value)` of the temperature sensor |
| Occupancy now | `last(value)` of the binary sensor. No time filter, because HA writes only when the state changes. |
| Last reading age | time of the last temperature point |
| Lost messages (range) | sum of `difference(seq)-1` where that is > 0 |
| Temperature with T_on / T_off | `mean(value)`, with dashed threshold lines at 25.5 / 27.0 (contract defaults) |
| Occupancy (state timeline) | `last(value) GROUP BY time fill(previous)`; 0 = vacant, 1 = occupied |
| Hours in bed per day | resample to 1 min with `fill(previous)`, sum per day, divide by 60; days are Europe/Helsinki |
| Visits per day | count of 0→1 transitions per day |
| RSSI & readings per 5 min | RSSI, plus a count of readings per 5 min. A count of 0 means the device is offline; at a 10 s interval the normal count is 30. |
| Message seq gaps | bars of lost messages per reading; a red bar marks a seq reset (reboot) |

## How HA stores the data (what the queries assume)

HA's `influxdb` integration (`api_version: 2`) writes one point per state change:
- **measurement** = the entity's `unit_of_measurement` (`°C`, `dBm`, `hPa`). An entity **without a unit** goes to the measurement named in `default_measurement`. If that option is not set, the measurement is the full `entity_id`.
- **tags**:
  - `entity_id` = the object id **without the domain**, for example `kittysense_bed_temperature`
  - `domain`
  - `friendly_name`
- **field** `value` = the numeric state; on/off is stored as 1/0. Attributes become extra fields, and string attributes get a `_str` suffix.

| entity | measurement | tag `entity_id` |
|---|---|---|
| `sensor.kittysense_bed_temperature` | `°C` | `kittysense_bed_temperature` |
| `binary_sensor.kittysense_bed_occupied` | `binary_sensor.kittysense_bed_occupied` (no unit) | `kittysense_bed_occupied` |
| `sensor.kittysense_bed_rssi` | `dBm` | `kittysense_bed_rssi` |
| `sensor.kittysense_bed_pressure` | `hPa` | `kittysense_bed_pressure` |
| `sensor.kittysense_bed_seq` | `sensor.kittysense_bed_seq` (no unit) | `kittysense_bed_seq` |
| `input_number.kittysense_t_on` / `_t_off` | `°C` | `kittysense_t_on` / `kittysense_t_off` |

Every query filters on `entity_id`. If `ha/` sets `default_measurement`, or gives seq or occupancy a unit, change the `FROM` of those queries to match.

## Query language research (checked 2026-12-13)

- **New InfluxDB Cloud organizations run on InfluxDB 3 ("Cloud Serverless").** This applies to orgs created on cloud2.influxdata.com from 2023-01-31 on. Serverless supports **SQL and InfluxQL**. It does **not support Flux**, nor the v2 `/api/v2/query` endpoint. Flux is in maintenance mode. Sources: [Cloud Serverless docs](https://docs.influxdata.com/influxdb3/cloud-serverless/), [execute queries](https://docs.influxdata.com/influxdb/cloud-serverless/query-data/execute-queries/), [The future of Flux](https://docs.influxdata.com/flux/v0/future-of-flux/).
- InfluxQL on Serverless needs a **DBRP mapping** (database/retention policy → bucket). Source: [v1 API compatibility](https://docs.influxdata.com/influxdb3/cloud-serverless/guides/api-compatibility/v1/).
  - Create it with `influx v1 dbrp create` or `POST /api/v2/dbrps`.
  - Writes through the v1 `/write` endpoint create a mapping automatically. HA writes through v2, so its writes do **not** create one.
  - Query auth: header `Authorization: Token <token>`, or basic auth with the token as the password.
- Local `influxdb:2` started with `DOCKER_INFLUXDB_INIT_*` already has a DBRP mapping for the initial bucket; `verify_local.sh` confirmed this. `seed_influx.py --ensure-dbrp` creates the mapping if it is missing.
- **Decision:** the Grafana `influxdb` datasource in InfluxQL mode.
  - It works on both targets, and Grafana's InfluxQL support is mature.
  - SQL would need FlightSQL ("InfluxDB SQL" mode), which local influxdb:2 does not offer.

### InfluxDB Cloud Serverless free plan limits

Source: [Serverless plan limits](https://docs.influxdata.com/influxdb3/cloud-serverless/admin/billing/limits/).

| limit | free |
|---|---|
| writes | 5 MB per 5 min (about 17 kB/s, measured as uncompressed line protocol) |
| query response | 300 MB per 5 min |
| buckets | 2 (not counting `_monitoring` and `_tasks`) |
| retention | 30 days |
| tables (measurements) per database / columns per table | 500 / 200 |
| per query | 500 partitions, 1000 parquet files |

When a limit is exceeded, requests error until the 5-minute window resets.

What this means for kittysense:
- Normal load is tiny. One reading every 10 s, at about 150 bytes per HA point, is a few kB per 5 minutes.
- Retention limits the "hours per day" history to about one month.
- Seeding a week of data at once (about 138k lines, roughly 13 MB) exceeds 5 MB per 5 min. On Cloud, seed with `--days 1`, or add `--pause 60`.

## Run locally

```sh
python3 -m unittest discover -s grafana/tests      # unit tests, no deps
grafana/verify_local.sh                            # containers -> seed -> query check -> cleanup
grafana/verify_local.sh --keep                     # keep running; http://localhost:13000/d/kittysense-bed (admin/admin)
```

The script uses containers `ks-dgraf-*` and ports `IPORT=18086` / `GPORT=13000`; override the ports through env. The local token is a throwaway value.

For `stack/` (ticket G), mount the provisioning into the grafana service:
```yaml
grafana:
  image: grafana/grafana-oss
  environment: [INFLUX_URL=http://influxdb:8086, INFLUX_DB=kittysense, INFLUX_TOKEN=${INFLUX_TOKEN}]
  volumes:
    - ../grafana/provisioning:/etc/grafana/provisioning:ro
    - ../grafana/dashboards:/var/lib/grafana/dashboards/kittysense:ro
```

Screenshot (stack kept running, Chrome installed):
`"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --window-size=1600,1420 --virtual-time-budget=20000 --screenshot=grafana/docs/dashboard-local.png "http://localhost:13000/d/kittysense-bed?orgId=1&kiosk&theme=dark"`

## Point it at InfluxDB Cloud + Grafana Cloud (free tiers)

1. **InfluxDB Cloud:** sign up at cloud2.influxdata.com on the Free plan and choose a region. Note the region URL (for example `https://eu-central-1-1.aws.cloud2.influxdata.com`) and the org name.
2. Create the bucket `kittysense`. Its retention is at most 30 days on the free plan.
3. Under Load Data → API Tokens → Custom, create two tokens:
   - a **write** token for `kittysense`, for HA (`ha/secrets.yaml`)
   - a **read** token for `kittysense`, for Grafana
4. Create the DBRP mapping. Use either of these:
   - `influx v1 dbrp create --host <URL> --token <all-access token> --org <org> --db kittysense --rp autogen --bucket-id <bucket id> --default`
   - `INFLUX_TOKEN=<token> python3 grafana/seed_influx.py --url <URL> --org <org> --days 0 --ensure-dbrp`. The token needs bucket read and dbrp write permission.
5. Optional demo data: `INFLUX_TOKEN=... python3 grafana/seed_influx.py --url <URL> --org <org> --bucket <demo bucket> --days 1 --pause 60`. Use the second free bucket, so demo data does not mix with real data.
6. **Grafana Cloud:** create a free stack at grafana.com. Add an InfluxDB datasource with uid `kittysense-influxql`, so the dashboard binds without edits. The UI cannot set a uid, so create it through the API with a service-account token:
   ```sh
   curl -H "Authorization: Bearer $GRAFANA_SA_TOKEN" -H 'Content-Type: application/json' \
     https://<stack>.grafana.net/api/datasources -d '{"name":"kittysense InfluxDB (InfluxQL)",
     "uid":"kittysense-influxql","type":"influxdb","access":"proxy","url":"<URL>",
     "jsonData":{"version":"InfluxQL","dbName":"kittysense","httpMode":"POST","httpHeaderName1":"Authorization"},
     "secureJsonData":{"httpHeaderValue1":"Token <read token>"}}'
   ```
   To use the UI instead, go to Connections → Data sources → InfluxDB and set:
   - Query language: InfluxQL
   - URL: the region URL
   - Custom header `Authorization`: `Token <read token>`
   - Database: `kittysense`
   - HTTP method: POST

   Then pick that datasource when you import the dashboard. Either way, run **Save & test** on the datasource.
7. Dashboards → New → Import → upload `grafana/dashboards/kittysense.json`.
8. Keep tokens out of git: locally only in `.env` (gitignored), in the cloud only in the Grafana UI.

## Known limitations

- The T_on/T_off lines are fixed at the contract defaults. If you change the HA helpers, edit the panel thresholds as well. A "Config from query results" transform could drive them live, but in a test it overwrote one threshold with the other, so it was left out.
- Hours and visits per day are computed from a 1-minute resample, so each transition can be off by up to 1 minute.
- A visit that is already in progress when the time range starts does not show until its next change. `fill(previous)` does not carry a value in from before the range.
- "Occupancy now" shows the last change HA wrote. It goes stale if HA stops writing.

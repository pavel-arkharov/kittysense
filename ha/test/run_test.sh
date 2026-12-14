#!/usr/bin/env bash
# Throwaway validation: mosquitto + HA on a private docker network, using the
# REAL generated packages (ha/packages/*.yaml, no test tweaks).
#   0) generated packages up to date with the template (ha/generate.py --check)
#   1) hass --script check_config
#   2) fresh HA (empty .storage): defaults seeded for bed1 + bed2, seeding also
#      works after an automation reload, independent occupancy per bed,
#      any-bed sensor; then a UI change (bed1 T_on 28.5)
#   3) docker restart: the change is kept, nothing re-seeded, start-up evaluation per bed
# HA_IMAGE=ghcr.io/home-assistant/home-assistant:2026.2.3 ha/test/run_test.sh  (other HA version)
# Never touches the live HA. Cleans up containers/network on exit.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; HA_DIR="$(dirname "$HERE")"
HA_IMAGE="${HA_IMAGE:-ghcr.io/home-assistant/home-assistant:stable}"
ID="kstest-$$"; NET="$ID-net"; WORK="$(mktemp -d)"; CFG="$WORK/config"
cleanup() {
  docker logs "$ID-ha" > "$WORK/ha.log" 2>&1 || true
  docker rm -f "$ID-ha" "$ID-mq" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
  echo "HA log kept at $WORK/ha.log"
}
trap cleanup EXIT

echo "== generated packages up to date ($HA_IMAGE)"
python3 "$HA_DIR/generate.py" --check

mkdir -p "$CFG/packages" "$CFG/.storage" "$WORK/mq" "$WORK/state"
cat > "$CFG/configuration.yaml" <<'YAML'
homeassistant:
  name: kittysense-test
  packages: !include_dir_named packages
http:
api:
config:
onboarding:
influxdb: !include influxdb.yaml
logger:
  default: warning
  logs:
    homeassistant.components.automation: info
YAML
cp "$HA_DIR"/packages/*.yaml "$CFG/packages/"
cp "$HA_DIR/influxdb.yaml" "$CFG/influxdb.yaml"
# dummy secrets from the template (influx host unreachable; that's fine)
cp "$HA_DIR/secrets.yaml.example" "$CFG/secrets.yaml"
# pre-seeded MQTT config entry (broker is UI-only in modern HA)
cat > "$CFG/.storage/core.config_entries" <<'JSON'
{"version":1,"minor_version":1,"key":"core.config_entries","data":{"entries":[
 {"entry_id":"kittysensetestmqtt0000000000000","version":1,"minor_version":1,"domain":"mqtt",
  "title":"mosquitto","data":{"broker":"mosquitto","port":1883,"discovery":false},
  "options":{},"pref_disable_new_entities":false,"pref_disable_polling":false,
  "source":"user","unique_id":null,"disabled_by":null}]}}
JSON
printf 'listener 1883\nallow_anonymous true\n' > "$WORK/mq/mosquitto.conf"

echo "== check_config"
docker run --rm -v "$CFG:/config" "$HA_IMAGE" python -m homeassistant --script check_config -c /config \
  2>&1 | tee "$WORK/check_config.log"
if grep -qE "ERROR|Failed config|Invalid config" "$WORK/check_config.log"; then
  echo "check_config FAILED"; exit 1; fi
echo "check_config OK"

echo "== boot (fresh .storage: no restored helper states)"
docker network create "$NET" >/dev/null
docker run -d --name "$ID-mq" --network "$NET" --network-alias mosquitto \
  -v "$WORK/mq/mosquitto.conf:/mosquitto/config/mosquitto.conf:ro" eclipse-mosquitto:2 >/dev/null
docker run -d --name "$ID-ha" --network "$NET" --network-alias ha -v "$CFG:/config" "$HA_IMAGE" >/dev/null

tester() {
  docker run --rm --network "$NET" -v "$HERE:/t:ro" -v "$WORK/state:/state" python:3.12-slim \
    sh -c "pip install -q --root-user-action=ignore paho-mqtt==2.1.0 2>/dev/null && python -u /t/occupancy_test.py $1 mosquitto http://ha:8123 /state"
}
echo "== phase 1: first start"
tester fresh
echo "== phase 2: restart HA, values must be kept"
sleep 3   # let the recorder / restore-state write out
docker restart "$ID-ha" >/dev/null
tester restart
echo "== HA runtime errors mentioning kittysense (expect none)"
docker logs "$ID-ha" 2>&1 | grep -E "ERROR" | grep -i kittysense && exit 1 || echo "none"
echo "ALL OK ($HA_IMAGE)"

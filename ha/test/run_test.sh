#!/usr/bin/env bash
# Throwaway validation: mosquitto + HA (stable) on a private docker network.
# 1) hass --script check_config on the package + influxdb snippet
# 2) boot HA, drive it with occupancy_test.py, assert occupancy toggles.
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

mkdir -p "$CFG/packages" "$CFG/.storage" "$WORK/mq"
cat > "$CFG/configuration.yaml" <<'YAML'
homeassistant:
  name: kittysense-test
  packages: !include_dir_named packages
http:
influxdb: !include influxdb.yaml
logger:
  default: warning
  logs:
    homeassistant.components.automation: info
YAML
cp "$HA_DIR/influxdb.yaml" "$CFG/influxdb.yaml"
# dummy secrets from the template (influx host unreachable; that's fine)
cp "$HA_DIR/secrets.yaml.example" "$CFG/secrets.yaml"
# test copy: short holds, test mode on so echo signals readiness
sed -e 's/initial: 30$/initial: 3/' -e 's/initial: 120$/initial: 3/' \
    "$HA_DIR/packages/kittysense.yaml" > "$CFG/packages/kittysense.yaml"
python3 - "$CFG/packages/kittysense.yaml" <<'PY'
import sys; p=sys.argv[1]; s=open(p).read()
s=s.replace('  kittysense_test_mode:\n    name:', '  kittysense_test_mode:\n    initial: true\n    name:')
open(p,'w').write(s)
PY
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

echo "== boot"
docker network create "$NET" >/dev/null
docker run -d --name "$ID-mq" --network "$NET" --network-alias mosquitto \
  -v "$WORK/mq/mosquitto.conf:/mosquitto/config/mosquitto.conf:ro" eclipse-mosquitto:2 >/dev/null
docker run -d --name "$ID-ha" --network "$NET" -v "$CFG:/config" "$HA_IMAGE" >/dev/null

echo "== occupancy test"
docker run --rm --network "$NET" -v "$HERE:/t:ro" python:3.12-slim \
  sh -c "pip install -q paho-mqtt==2.1.0 2>/dev/null && python -u /t/occupancy_test.py mosquitto"
echo "== HA runtime errors mentioning kittysense (expect none)"
docker logs "$ID-ha" 2>&1 | grep -E "ERROR" | grep -i kittysense && exit 1 || echo "none"

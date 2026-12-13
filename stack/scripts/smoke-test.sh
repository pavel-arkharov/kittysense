#!/usr/bin/env bash
# Smoke test for the local broker: auth enforcement + contract v1 topics.
# Runs mosquitto_pub/sub inside the running mosquitto container (no host deps).
# Usage: stack/scripts/smoke-test.sh   (expects `make up` to have been run)
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
if [[ -z "${MQTT_USER:-}" || -z "${MQTT_PASS:-}" ]] && [[ -f "$ROOT_DIR/.env" ]]; then
  set -a; source "$ROOT_DIR/.env"; set +a
fi
: "${MQTT_USER:?MQTT_USER not set}" "${MQTT_PASS:?MQTT_PASS not set}"
C="${MOSQUITTO_CONTAINER:-kittysense-mosquitto}"
P="kittysense/bed1"
fail=0
pass() { echo "PASS  $*"; }
bad()  { echo "FAIL  $*"; fail=1; }
x()    { docker exec -e U="$MQTT_USER" -e PW="$MQTT_PASS" "$C" sh -c "$1"; }
AUTH='-h localhost -u "$U" -P "$PW"'

docker inspect -f '{{.State.Running}}' "$C" 2>/dev/null | grep -q true || { echo "container $C not running (make up)"; exit 1; }

# 1. auth enforcement
if x "mosquitto_pub -h localhost -t $P/state -m x -q 1" 2>/dev/null; then bad "anonymous publish accepted"; else pass "anonymous publish rejected"; fi
if x "mosquitto_pub -h localhost -u \"\$U\" -P wrong-pass -t $P/state -m x -q 1" 2>/dev/null; then bad "wrong password accepted"; else pass "wrong password rejected"; fi

# 2. live pub/sub of every contract topic (topic|qos|retain|payload)
MSGS=(
  "$P/state|0||{\"seq\": 0, \"t\": 22.10}"
  "$P/state|1||{\"seq\": 1, \"t\": 22.11, \"raw\": [22.1, 22.12], \"p\": 1008.42, \"rssi\": -61, \"up\": 1000}"
  "$P/availability|1|-r|online"
  "$P/led/set|1||ON"
  "$P/led/state|1|-r|ON"
  "$P/config/set|1|-r|{\"interval_s\": 10, \"mode\": \"compact\", \"test\": false, \"avg_n\": 5}"
  "$P/echo|0||{\"seq\": 1}"
  "$P/occupancy|1|-r|occupied"
)
OUT=$(mktemp)
docker exec -e U="$MQTT_USER" -e PW="$MQTT_PASS" "$C" sh -c \
  "mosquitto_sub $AUTH -t '$P/#' -v -q 1 -C ${#MSGS[@]} -W 10" > "$OUT" &
SUB=$!
sleep 1
for m in "${MSGS[@]}"; do
  IFS='|' read -r t q r pl <<< "$m"
  docker exec -e U="$MQTT_USER" -e PW="$MQTT_PASS" -e T="$t" -e M="$pl" "$C" \
    sh -c "mosquitto_pub $AUTH -t \"\$T\" -m \"\$M\" -q $q $r" || bad "publish $t"
done
wait $SUB
for m in "${MSGS[@]}"; do
  IFS='|' read -r t q r pl <<< "$m"
  if grep -qxF "$t $pl" "$OUT"; then pass "roundtrip $t (qos $q${r:+, retained}): $pl"; else bad "missing $t $pl"; fi
done

# 3. retained topics delivered to a late subscriber
RET=$(x "mosquitto_sub $AUTH -t '$P/#' -v -W 2 --retained-only" 2>/dev/null)
for t in availability led/state config/set occupancy; do
  if grep -q "^$P/$t " <<< "$RET"; then pass "retained $P/$t"; else bad "retained $P/$t not delivered"; fi
done

# cleanup retained messages
for t in availability led/state config/set occupancy; do x "mosquitto_pub $AUTH -t $P/$t -r -n"; done
rm -f "$OUT"

[[ $fail -eq 0 ]] && echo "SMOKE TEST OK" || echo "SMOKE TEST FAILED"
exit $fail

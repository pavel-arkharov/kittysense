#!/usr/bin/env bash
# End-to-end test: simulator -> mosquitto -> HA (ha/ package) -> InfluxDB -> Grafana, + eval.
# Self-contained throwaway containers on a private network; never touches .env, the compose
# stack or the live HA. Usage: stack/scripts/e2e.sh [--keep]   (see stack/README.md)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT"
KEEP=0; [[ "${1:-}" == "--keep" ]] && KEEP=1
ID="kse2e"; NET="$ID-net"
MQ_PORT=${E2E_MQTT_PORT:-18884}; HA_PORT=${E2E_HA_PORT:-18124}
IFX_PORT=${E2E_INFLUX_PORT:-18087}; GF_PORT=${E2E_GRAFANA_PORT:-13002}
HA_IMAGE=${HA_IMAGE:-ghcr.io/home-assistant/home-assistant:stable}
WORK="${E2E_WORK:-$(mktemp -d "${TMPDIR:-/tmp}/kse2e.XXXXXX")}"
MQ_USER=e2e; MQ_PASS="$(openssl rand -hex 12)"
IFX_TOKEN="$(openssl rand -hex 24)"; GF_PASS="$(openssl rand -hex 12)"
HA="http://localhost:$HA_PORT"
fails=0; t_begin=$(date +%s)

log()  { echo "[$(date +%H:%M:%S)] $*"; }
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; fails=$((fails + 1)); }
check() { local name="$1"; shift; if "$@"; then pass "$name"; else fail "$name"; fi; }

cleanup() {
  local rc=$?
  set +e
  docker logs "$ID-ha" > "$WORK/ha.log" 2>&1
  [[ -n "${SIM_PID:-}" ]] && kill "$SIM_PID" 2>/dev/null
  if [[ $KEEP -eq 0 ]]; then
    docker rm -f "$ID-mq" "$ID-ha" "$ID-influx" "$ID-grafana" >/dev/null 2>&1
    docker network rm "$NET" >/dev/null 2>&1
  else
    echo "kept: HA $HA (e2e / e2e-not-secret-pw), Grafana http://localhost:$GF_PORT (admin / $GF_PASS)"
  fi
  echo "artifacts (logs, runs): $WORK"
  exit $rc
}
trap cleanup EXIT
docker rm -f "$ID-mq" "$ID-ha" "$ID-influx" "$ID-grafana" >/dev/null 2>&1 || true
docker network rm "$NET" >/dev/null 2>&1 || true

# ---------------------------------------------------------------- python env
if [[ -n "${E2E_PYTHON:-}" ]]; then PY="$E2E_PYTHON"; else
  log "python venv ($WORK/venv)"
  python3 -m venv "$WORK/venv"
  "$WORK/venv/bin/pip" install -q --disable-pip-version-check \
    -r simulator/requirements.txt -r eval/requirements.txt
  PY="$WORK/venv/bin/python"
fi
"$PY" -c 'import paho.mqtt, pandas, matplotlib, requests' || { echo "python deps missing"; exit 1; }
HAPY=("$PY" stack/scripts/e2e_ha.py)

# ---------------------------------------------------------------- containers
log "containers ($NET; ports mqtt $MQ_PORT, ha $HA_PORT, influx $IFX_PORT, grafana $GF_PORT)"
docker network create "$NET" >/dev/null
mkdir -p "$WORK/mq" "$WORK/ha/packages" "$WORK/ha/.storage" "$WORK/runs"
printf 'listener 1883\nallow_anonymous false\npassword_file /mosquitto/config/passwd\n' > "$WORK/mq/mosquitto.conf"
docker run --rm -v "$WORK/mq:/mosquitto/config" -e U="$MQ_USER" -e P="$MQ_PASS" eclipse-mosquitto:2 \
  sh -c 'mosquitto_passwd -b -c /mosquitto/config/passwd "$U" "$P" && chown mosquitto /mosquitto/config/passwd && chmod 0700 /mosquitto/config/passwd'
docker run -d --name "$ID-mq" --network "$NET" --network-alias mosquitto -p "$MQ_PORT:1883" \
  -v "$WORK/mq:/mosquitto/config" eclipse-mosquitto:2 >/dev/null

docker run -d --name "$ID-influx" --network "$NET" --network-alias influxdb -p "$IFX_PORT:8086" \
  -e DOCKER_INFLUXDB_INIT_MODE=setup -e DOCKER_INFLUXDB_INIT_USERNAME=e2e \
  -e DOCKER_INFLUXDB_INIT_PASSWORD=e2e-not-secret -e DOCKER_INFLUXDB_INIT_ORG=kittysense \
  -e DOCKER_INFLUXDB_INIT_BUCKET=kittysense -e DOCKER_INFLUXDB_INIT_ADMIN_TOKEN="$IFX_TOKEN" \
  influxdb:2 >/dev/null

# same mounts / env names as stack/docker-compose.yml
docker run -d --name "$ID-grafana" --network "$NET" -p "$GF_PORT:3000" \
  -e GF_SECURITY_ADMIN_PASSWORD="$GF_PASS" \
  -e INFLUX_URL=http://influxdb:8086 -e INFLUX_DB=kittysense -e INFLUX_TOKEN="$IFX_TOKEN" \
  -v "$ROOT/grafana/provisioning:/etc/grafana/provisioning:ro" \
  -v "$ROOT/grafana/dashboards:/var/lib/grafana/dashboards/kittysense:ro" \
  grafana/grafana-oss:latest >/dev/null

# HA: the real package + influx filter (no test tweaks); MQTT pre-seeded as a config entry
cp ha/packages/kittysense.yaml "$WORK/ha/packages/"
cp ha/influxdb.yaml "$WORK/ha/influxdb.yaml"
cp ha/secrets.yaml.example "$WORK/ha/secrets.yaml"
cat > "$WORK/ha/configuration.yaml" <<'YAML'
homeassistant:
  name: kittysense-e2e
  packages: !include_dir_named packages
http:
api:
config:
onboarding:
history:
recorder:
  commit_interval: 1
influxdb: !include influxdb.yaml
logger:
  default: warning
YAML
cat > "$WORK/ha/.storage/core.config_entries" <<JSON
{"version":1,"minor_version":1,"key":"core.config_entries","data":{"entries":[
 {"entry_id":"kittysensee2emqtt00000000000000","version":1,"minor_version":1,"domain":"mqtt",
  "title":"mosquitto","data":{"broker":"mosquitto","port":1883,"username":"$MQ_USER","password":"$MQ_PASS","discovery":false},
  "options":{},"pref_disable_new_entities":false,"pref_disable_polling":false,
  "source":"user","unique_id":null,"disabled_by":null}]}}
JSON
docker run -d --name "$ID-ha" --network "$NET" -p "$HA_PORT:8123" -v "$WORK/ha:/config" "$HA_IMAGE" >/dev/null

wait_http() { for _ in $(seq "$2"); do curl -sf -o /dev/null "$1" && return 0; sleep 2; done; echo "timeout waiting for $1"; return 1; }
wait_http "http://localhost:$IFX_PORT/health" 60
log "waiting for HA"
wait_http "$HA/api/onboarding" 120
TOKEN="$("${HAPY[@]}" onboard "$HA")"
log "HA onboarded (owner user e2e)"

# ---------------------------------------------------------------- HA checks / setup
export MQTT_HOST=localhost MQTT_PORT="$MQ_PORT" MQTT_USER="$MQ_USER" MQTT_PASS="$MQ_PASS"
export INFLUX_URL="http://localhost:$IFX_PORT" INFLUX_ORG=kittysense INFLUX_BUCKET=kittysense INFLUX_TOKEN="$IFX_TOKEN"

log "1. contract defaults seeded on first start"
seeded=1
for kv in t_on=27.0 t_off=25.5 hold_on_s=30.0 hold_off_s=120.0; do
  "${HAPY[@]}" wait "$HA" "$TOKEN" "input_number.kittysense_${kv%%=*}" "${kv#*=}" 60 >/dev/null || seeded=0
done
check "HA seeded T_on 27 / T_off 25.5 / holds 30 / 120 (no initial:)" test $seeded -eq 1

log "2. InfluxDB integration via HA config-flow REST API"
if entry="$("${HAPY[@]}" influx-flow "$HA" "$TOKEN" http://influxdb:8086 kittysense kittysense "$IFX_TOKEN")"; then
  pass "influxdb config entry created ($entry)"
else fail "influxdb config flow"; fi

call() { "${HAPY[@]}" call "$HA" "$TOKEN" "$1" "$2"; }
# like a user in the UI: short holds, 1 s verbose, test mode (=> HA publishes config/set retained)
call input_number.set_value '{"entity_id":"input_number.kittysense_hold_on_s","value":5}'
call input_number.set_value '{"entity_id":"input_number.kittysense_hold_off_s","value":5}'
call input_select.select_option '{"entity_id":"input_select.kittysense_rate","option":"1"}'
call input_select.select_option '{"entity_id":"input_select.kittysense_mode","option":"verbose"}'
call input_boolean.turn_on '{"entity_id":"input_boolean.kittysense_test_mode"}'
sleep 2

# ---------------------------------------------------------------- main run
SEED=${E2E_SEED:-0}; SPEED=${E2E_SPEED:-10}; REC=${E2E_RECORD_S:-200}
SIM1="$WORK/runs/sim-visits"
log "3. simulator visits seed=$SEED speed=$SPEED + eval.run payload/verbose-qos1 for ${REC}s"
T0=$(date +%s)
"$PY" -m simulator --scenario visits --seed "$SEED" --speed "$SPEED" --rate 1 --mode verbose --test \
  --duration $((REC + 15)) --out "$SIM1" --env /dev/null > "$WORK/sim-visits.log" 2>&1 &
SIM_PID=$!
sleep 3
"$PY" -m eval.run --scenario payload --variant verbose-qos1 --duration "$REC" --settle 2 \
  --id e2e --runs-dir "$WORK/runs" --host localhost --port "$MQ_PORT" > "$WORK/eval-run.log" 2>&1
wait "$SIM_PID"; SIM_PID=""
EVAL_RUN="$WORK/runs/e2e-verbose-qos1"
tail -2 "$WORK/eval-run.log"

occ_hist="$("${HAPY[@]}" history "$HA" "$TOKEN" binary_sensor.kittysense_bed_occupied "$T0")"
echo "      HA binary_sensor.kittysense_bed_occupied history: $occ_hist"
check "HA occupancy toggled off -> on -> off" grep -Eq "off on( unavailable| unknown)* off" <<< "$occ_hist"
occ_topic="$("$PY" - "$EVAL_RUN" <<'PY'
import sys, json
print(" ".join(m["payload"] for m in map(json.loads, open(sys.argv[1] + "/messages.jsonl"))
               if m["topic"] == "kittysense/bed1/occupancy"))
PY
)"
echo "      occupancy topic: $occ_topic"
check "occupancy topic: occupied then vacant" grep -Eq "occupied( occupied)* vacant" <<< "$occ_topic"
led="$(tail -n +2 "$SIM1/led.csv" | cut -d, -f2 | tr -d '\r' | tr '\n' ' ')"
echo "      simulator led.csv: $led"
check "led/set ON then OFF received by the device (simulator)" grep -Eq "ON( ON)* OFF" <<< "$led"
check "led/state confirms (retained OFF)" \
  sh -c "docker exec $ID-mq mosquitto_sub -u '$MQ_USER' -P '$MQ_PASS' -t kittysense/bed1/led/state --retained-only -W 2 2>/dev/null | grep -qx OFF"
rtt_rows=$(($(wc -l < "$SIM1/rtt.csv") - 1))
check "test-mode echo: simulator rtt.csv has $rtt_rows rows" test "$rtt_rows" -gt 50
check "retained config/set cleared after eval run" \
  sh -c "[ -z \"\$(docker exec $ID-mq mosquitto_sub -u '$MQ_USER' -P '$MQ_PASS' -t kittysense/bed1/config/set --retained-only -W 2 2>/dev/null)\" ]"

log "4. dropout run (seq gaps while offline, seq reset = reboot)"
SIM2="$WORK/runs/sim-dropout"
"$PY" -m simulator --scenario dropout --speed 2 --rate 1 --mode verbose --duration 45 \
  --out "$SIM2" --env /dev/null > "$WORK/sim-dropout.log" 2>&1
gaps="$("$PY" - "$SIM2/readings.csv" <<'PY'
import csv, sys
r = list(csv.DictReader(open(sys.argv[1])))
sent = [int(x["seq"]) for x in r if x["published"] == "1"]
print(sum(b - a - 1 for a, b in zip(sent, sent[1:]) if b > a + 1))
PY
)"
check "simulator: $gaps readings dropped while offline show as seq gaps" test "$gaps" -gt 0

log "5. persistence + start-up evaluation (HA restart)"
call input_number.set_value '{"entity_id":"input_number.kittysense_hold_on_s","value":3600}'
call input_boolean.turn_off '{"entity_id":"input_boolean.kittysense_occupied_latch"}'
SIM3="$WORK/runs/sim-hot"
"$PY" -m simulator --scenario cat_arrives --speed 60 --rate 1 --duration 150 \
  --out "$SIM3" --env /dev/null > "$WORK/sim-hot.log" 2>&1 &
SIM_PID=$!
sleep 15
check "hold_on_s=3600 keeps vacant while hot (t=$("${HAPY[@]}" state "$HA" "$TOKEN" sensor.kittysense_bed_temperature))" \
  test "$("${HAPY[@]}" state "$HA" "$TOKEN" binary_sensor.kittysense_bed_occupied)" = off
sleep 2   # let the recorder commit before the restart
docker restart "$ID-ha" >/dev/null
sleep 5; wait_http "$HA/api/onboarding" 90
for _ in $(seq 60); do "${HAPY[@]}" state "$HA" "$TOKEN" input_number.kittysense_hold_on_s >/dev/null 2>&1 && break; sleep 2; done
check "UI change survived restart (hold_on_s still 3600)" \
  "${HAPY[@]}" wait "$HA" "$TOKEN" input_number.kittysense_hold_on_s 3600 30
check "T_on not re-seeded (still 27)" "${HAPY[@]}" wait "$HA" "$TOKEN" input_number.kittysense_t_on 27.0 5
check "start-up evaluation: occupied from current temperature without hold" \
  "${HAPY[@]}" wait "$HA" "$TOKEN" binary_sensor.kittysense_bed_occupied on 60
check "occupancy republished retained (occupied)" \
  sh -c "docker exec $ID-mq mosquitto_sub -u '$MQ_USER' -P '$MQ_PASS' -t kittysense/bed1/occupancy --retained-only -W 2 2>/dev/null | grep -qx occupied"
wait "$SIM_PID"; SIM_PID=""

# ---------------------------------------------------------------- influx + grafana
log "6. InfluxDB contents (contract naming, default_measurement unset)"
sleep 3
"$PY" - <<'PY' > "$WORK/influx.txt"
import os, requests
q = lambda s: requests.post(os.environ["INFLUX_URL"] + "/query", params={"db": "kittysense", "q": s},
    headers={"Authorization": "Token " + os.environ["INFLUX_TOKEN"]}, timeout=30).json()
for meas, ent in [("°C", "kittysense_bed_temperature"), ("sensor.kittysense_bed_seq", "kittysense_bed_seq"),
                  ("binary_sensor.kittysense_bed_occupied", "kittysense_bed_occupied"),
                  ("dBm", "kittysense_bed_rssi"), ("hPa", "kittysense_bed_pressure")]:
    r = q(f'SELECT count("value") FROM "{meas}" WHERE "entity_id" = \'{ent}\'')
    s = r["results"][0].get("series")
    print(meas, ent, s[0]["values"][0][1] if s else 0)
r = q("SHOW MEASUREMENTS")
print("measurements:", ",".join(v[0] for v in r["results"][0]["series"][0]["values"]))
PY
cat "$WORK/influx.txt" | sed 's/^/      /'
while read -r meas ent n; do
  [[ "$meas" == measurements: ]] && continue
  check "influx $meas / $ent has points ($n)" test "${n:-0}" -gt 0
done < "$WORK/influx.txt"

log "7. Grafana panels (grafana/check_panels.py)"
wait_http "http://localhost:$GF_PORT/api/health" 60
if "$PY" grafana/check_panels.py --grafana "http://localhost:$GF_PORT" --user "admin:$GF_PASS" | tee "$WORK/panels.txt" | sed 's/^/      /'; then
  pass "every Grafana panel query returns rows"; else fail "Grafana panel queries"; fi

log "8. eval.analyze on the recorded run"
if "$PY" -m eval.analyze "$EVAL_RUN" --ground-truth "$SIM1/ground_truth.csv" --occ-tolerance 120 --influx \
    > "$WORK/analyze.log" 2>&1; then
  cat "$WORK/analyze.log" | sed 's/^/      /'
  sed 's/^/      /' "$EVAL_RUN/analysis/summary.md"
  check "eval summary.md written" test -s "$EVAL_RUN/analysis/summary.md"
  check "eval: RTT measured" grep -Eq '^\| echoes matched \| [1-9]' "$EVAL_RUN/analysis/summary.md"
  check "eval: occupancy detected vs simulator ground truth" grep -Eq '^\| detected \| [1-9]' "$EVAL_RUN/analysis/summary.md"
  check "eval: Influx points matched" grep -Eq '^\| points matched \| [1-9]' "$EVAL_RUN/analysis/summary.md"
else cat "$WORK/analyze.log"; fail "eval.analyze"; fi

log "HA errors mentioning kittysense (expect none)"
if docker logs "$ID-ha" 2>&1 | grep -E "ERROR" | grep -i kittysense; then fail "HA logged kittysense errors"; else pass "no kittysense errors in HA log"; fi

echo; echo "e2e finished in $(( $(date +%s) - t_begin )) s: $fails failure(s)"
[[ $fails -eq 0 ]]

#!/usr/bin/env bash
# Local-only MQTT bridge: runs ONLY on your local machine to connect the Wokwi
# web simulator to a remote/private prod MQTT broker (no simulator or bridge
# ever needs to be installed on the prod server).
#
#   Wokwi (browser) --[test.mosquitto.org]--> local bridge (this laptop) --> Prod MQTT broker
#
# Usage:
#   TARGET_MQTT_HOST=mqtt.prod.example.com TARGET_MQTT_USER=u TARGET_MQTT_PASS=p wokwi/bridge.sh up
#   wokwi/bridge.sh [up|down|status|logs]
#
# Unset target values fall back to .env (MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASS) when present.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck disable=SC1091
source wokwi/common.sh

CMD="${1:-up}"
NAME="ksbridge-wokwi"
STATE="${ROOT}/wokwi/.bridge_state"

# Preserve explicit CLI env vars before reading .env as fallback only.
_cli_host="${TARGET_MQTT_HOST:-${MQTT_HOST:-}}"
_cli_port="${TARGET_MQTT_PORT:-${MQTT_PORT:-}}"
_cli_user="${TARGET_MQTT_USER:-${MQTT_USER:-}}"
_cli_pass="${TARGET_MQTT_PASS:-${MQTT_PASS:-}}"
if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

DEMO_PREFIX="${DEMO_PREFIX:-$DEFAULT_DEMO_PREFIX}"
BRIDGE_HOST="${BRIDGE_HOST:-$DEFAULT_BRIDGE_HOST}"
BRIDGE_PORT="${BRIDGE_PORT:-$DEFAULT_BRIDGE_PORT}"

TARGET_HOST="${_cli_host:-${MQTT_HOST:-}}"
TARGET_PORT="${_cli_port:-${MQTT_PORT:-1883}}"
TARGET_USER="${_cli_user:-${MQTT_USER:-}}"
TARGET_PASS="${_cli_pass:-${MQTT_PASS:-}}"
TARGET_ROOT="${TARGET_TOPIC_ROOT:-kittysense}"

case "$CMD" in
  down)
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    rm -rf "$STATE"
    echo "Stopped local Wokwi bridge ($NAME)."
    exit 0
    ;;
  status)
    docker ps --filter "name=^/${NAME}$" --format "table {{.Names}}\t{{.Status}}"
    exit 0
    ;;
  logs)
    docker logs -f "$NAME"
    exit 0
    ;;
  up)
    ;;
  *)
    echo "Usage: $0 [up|down|status|logs]" >&2
    exit 1
    ;;
esac

if [[ -z "$TARGET_HOST" ]]; then
  echo "ERROR: set TARGET_MQTT_HOST (or MQTT_HOST in .env) to your target/prod MQTT broker." >&2
  exit 1
fi

DOCKER_TARGET_HOST="$TARGET_HOST"
if [[ "$TARGET_HOST" == "localhost" || "$TARGET_HOST" == "127.0.0.1" ]]; then
  DOCKER_TARGET_HOST="host.docker.internal"
fi

docker rm -f "$NAME" >/dev/null 2>&1 || true
rm -rf "$STATE"
mkdir -p "$STATE"

(
  umask 077
  {
    cat <<CONF
log_dest stdout
log_type error
log_type warning
log_type notice

# Local listener inside container only (not published to host)
listener 1883 127.0.0.1
allow_anonymous true
CONF

    emit_wokwi_bridge_conf "$BRIDGE_HOST" "$BRIDGE_PORT" "$DEMO_PREFIX" "ksbridge-pub"

    cat <<PROD

connection prod-broker
address ${DOCKER_TARGET_HOST}:${TARGET_PORT}
clientid ksbridge-prod-$(openssl rand -hex 4)
cleansession true
try_private false
notifications false
restart_timeout 5
PROD
    [[ -n "$TARGET_USER" ]] && printf 'remote_username %s\n' "$TARGET_USER"
    [[ -n "$TARGET_PASS" ]] && printf 'remote_password %s\n' "$TARGET_PASS"
    cat <<TOPICS
topic +/state out 0 kittysense/ ${TARGET_ROOT}/
topic +/availability out 1 kittysense/ ${TARGET_ROOT}/
topic +/led/state out 1 kittysense/ ${TARGET_ROOT}/
topic +/led/set in 1 kittysense/ ${TARGET_ROOT}/
topic +/config/set in 1 kittysense/ ${TARGET_ROOT}/
topic +/echo in 0 kittysense/ ${TARGET_ROOT}/
TOPICS
  } > "$STATE/mosquitto.conf"
)

docker run -d --name "$NAME" \
  --add-host=host.docker.internal:host-gateway \
  -v "$STATE/mosquitto.conf:/mosquitto/config/mosquitto.conf:ro" \
  eclipse-mosquitto:2 >/dev/null

echo "Local Wokwi bridge started ($NAME):"
echo "  Wokwi relay : ${BRIDGE_HOST}:${BRIDGE_PORT} (${DEMO_PREFIX}/+)"
echo "  Target/prod : ${TARGET_HOST}:${TARGET_PORT} (${TARGET_ROOT}/+)"
echo "  Logs        : wokwi/bridge.sh logs"
echo "  Stop        : make wokwi-bridge-down"

#!/usr/bin/env bash
# Generate stack/mosquitto/config/passwd from MQTT_USER / MQTT_PASS.
# Values come from the environment, else from the repo-root .env.
# Uses the mosquitto image itself, so no local mosquitto install is needed.
set -euo pipefail

STACK_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ROOT_DIR="$(cd "$STACK_DIR/.." && pwd)"
CONF_DIR="$STACK_DIR/mosquitto/config"
IMAGE="${MOSQUITTO_IMAGE:-eclipse-mosquitto:2}"

if [[ -z "${MQTT_USER:-}" || -z "${MQTT_PASS:-}" ]] && [[ -f "$ROOT_DIR/.env" ]]; then
  set -a; source "$ROOT_DIR/.env"; set +a
fi
if [[ -z "${MQTT_USER:-}" || -z "${MQTT_PASS:-}" ]]; then
  echo "error: MQTT_USER and MQTT_PASS must be set (in env or $ROOT_DIR/.env)" >&2
  exit 1
fi

rm -f "$CONF_DIR/passwd"
docker run --rm \
  -e U="$MQTT_USER" -e P="$MQTT_PASS" \
  -v "$CONF_DIR:/mosquitto/config" \
  "$IMAGE" sh -c 'mosquitto_passwd -b -c /mosquitto/config/passwd "$U" "$P" \
    && chown mosquitto:mosquitto /mosquitto/config/passwd \
    && chmod 0700 /mosquitto/config/passwd'
echo "wrote $CONF_DIR/passwd for user '$MQTT_USER'"

#!/usr/bin/env bash
# Builds the real C++ Pico W firmware (SENSOR=bmp280) inside Docker so no local
# ARM toolchain or pico-sdk checkout is required.
# Output: wokwi/build/kittysense-bmp280.uf2 (+ .elf)
#
# Config priority:
#   1. Env overrides (MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASS,
#      KS_TOPIC_ROOT, KS_DEVICE_ID, MQTT_CLIENT_ID, WIFI_SSID, WIFI_PASSWORD)
#      -> written to gitignored wokwi/build/gen_secrets.h (never touches tracked files)
#   2. wokwi/secrets.h (gitignored, if present)
#   3. wokwi/secrets.h.example (default demo/bridge config)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck disable=SC1091
source wokwi/common.sh

IMAGE="kittysense-pico-builder:2.1.1"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  echo "Building Pico SDK builder image ($IMAGE) — one-time setup..."
  docker build -t "$IMAGE" -f wokwi/Dockerfile.builder wokwi
fi

mkdir -p wokwi/build

if [[ -n "${MQTT_HOST:-}${MQTT_PORT:-}${MQTT_USER:-}${MQTT_PASS:-}${KS_TOPIC_ROOT:-}${KS_DEVICE_ID:-}${MQTT_CLIENT_ID:-}${WIFI_SSID:-}${WIFI_PASSWORD:-}" ]]; then
  _ssid="${WIFI_SSID:-Wokwi-GUEST}"
  _wpass="${WIFI_PASSWORD:-}"
  _host="${MQTT_HOST:-$DEFAULT_BRIDGE_HOST}"
  _port="${MQTT_PORT:-$DEFAULT_BRIDGE_PORT}"
  _dev="${KS_DEVICE_ID:-bed1}"
  if [[ -n "${KS_TOPIC_ROOT:-}" ]]; then
    _root="$KS_TOPIC_ROOT"
  elif [[ "$_host" == "$DEFAULT_BRIDGE_HOST" ]]; then
    _root="$DEFAULT_DEMO_PREFIX"
  else
    _root="kittysense"
  fi
  _cid="${MQTT_CLIENT_ID:-ks-${_root}-${_dev}}"

  rm -f wokwi/build/gen_secrets.h
  (
    umask 077
    {
      echo "#pragma once"
      printf '#define WIFI_SSID "%s"\n' "$(c_escape "$_ssid")"
      printf '#define WIFI_PASSWORD "%s"\n' "$(c_escape "$_wpass")"
      printf '#define MQTT_HOST "%s"\n' "$(c_escape "$_host")"
      printf '#define KS_MQTT_PORT %s\n' "$_port"
      printf '#define KS_TOPIC_ROOT "%s"\n' "$(c_escape "$_root")"
      printf '#define KS_DEVICE_ID "%s"\n' "$(c_escape "$_dev")"
      printf '#define MQTT_CLIENT_ID "%s"\n' "$(c_escape "$_cid")"
      [[ -n "${MQTT_USER:-}" ]] && printf '#define MQTT_USER "%s"\n' "$(c_escape "$MQTT_USER")"
      [[ -n "${MQTT_PASS:-}" ]] && printf '#define MQTT_PASS "%s"\n' "$(c_escape "$MQTT_PASS")"
    } > wokwi/build/gen_secrets.h
  )
  SECRETS="/repo/wokwi/build/gen_secrets.h"
  echo "Using env config: broker=${_host}:${_port} topic=${_root}/${_dev}/# client_id=${_cid}"
elif [[ -f wokwi/secrets.h ]]; then
  SECRETS="/repo/wokwi/secrets.h"
  echo "Using wokwi/secrets.h"
else
  SECRETS="/repo/wokwi/secrets.h.example"
  echo "Using wokwi/secrets.h.example (demo bridge defaults)"
fi

echo "Compiling firmware (PICO_BOARD=pico_w, SENSOR=bmp280)..."
docker run --rm \
  -e SECRETS="$SECRETS" \
  -v "$ROOT:/repo" \
  -w /repo \
  "$IMAGE" \
  bash -lc 'cmake -S firmware -B wokwi/build -G Ninja \
              -DPICO_BOARD=pico_w \
              -DSENSOR=bmp280 \
              -DSECRETS_FILE="$SECRETS" \
            && cmake --build wokwi/build -j'

ls -lh wokwi/build/kittysense-bmp280.uf2 wokwi/build/kittysense-bmp280.elf
echo
echo "Built: wokwi/build/kittysense-bmp280.uf2"
echo "Upload to Wokwi web: click editor -> press F1 -> 'Upload Firmware and Start Simulation...'"

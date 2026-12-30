# Shared defaults and helpers for wokwi/*.sh (sourced, not executed directly).

DEFAULT_DEMO_PREFIX="kittysense-demo-7c4e91"
DEFAULT_BRIDGE_HOST="test.mosquitto.org"
DEFAULT_BRIDGE_PORT="1883"

# Escape \ and " for C string literals.
c_escape() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  printf '%s' "$s"
}

# Print the directional Mosquitto bridge stanza connecting Wokwi's public relay
# to local kittysense/<device>/... topics (strictly one-way per topic -> no loops).
emit_wokwi_bridge_conf() {
  local host="$1" port="$2" prefix="$3" cid_prefix="$4"
  cat <<BRIDGE

connection wokwi-public
address ${host}:${port}
clientid ${cid_prefix}-$(openssl rand -hex 4)
cleansession true
try_private false
notifications false
restart_timeout 5
topic +/state in 0 kittysense/ ${prefix}/
topic +/availability in 1 kittysense/ ${prefix}/
topic +/led/state in 1 kittysense/ ${prefix}/
topic +/led/set out 1 kittysense/ ${prefix}/
topic +/config/set out 1 kittysense/ ${prefix}/
topic +/echo out 0 kittysense/ ${prefix}/
BRIDGE
}

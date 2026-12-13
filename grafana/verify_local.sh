#!/usr/bin/env bash
# Spin up throwaway influxdb:2 + grafana, seed synthetic HA data, check every panel query.
# Usage: grafana/verify_local.sh [--keep]   (ports 18086 influx, 13000 grafana)
set -euo pipefail
cd "$(dirname "$0")"
NET=ks-dgraf-net; IFX=ks-dgraf-influx; GRF=ks-dgraf-grafana
IPORT=${IPORT:-18086}; GPORT=${GPORT:-13000}
TOKEN=${INFLUX_TOKEN:-local-dev-token-not-secret}
cleanup() { docker rm -f $IFX $GRF >/dev/null 2>&1 || true; docker network rm $NET >/dev/null 2>&1 || true; }
[[ "${1:-}" == "--keep" ]] || trap cleanup EXIT
cleanup
docker network create $NET >/dev/null
docker run -d --name $IFX --network $NET -p $IPORT:8086 \
  -e DOCKER_INFLUXDB_INIT_MODE=setup -e DOCKER_INFLUXDB_INIT_USERNAME=admin \
  -e DOCKER_INFLUXDB_INIT_PASSWORD=adminadmin -e DOCKER_INFLUXDB_INIT_ORG=kittysense \
  -e DOCKER_INFLUXDB_INIT_BUCKET=kittysense -e DOCKER_INFLUXDB_INIT_ADMIN_TOKEN="$TOKEN" \
  influxdb:2 >/dev/null
docker run -d --name $GRF --network $NET -p $GPORT:3000 \
  -e INFLUX_URL=http://$IFX:8086 -e INFLUX_DB=kittysense -e INFLUX_TOKEN="$TOKEN" \
  -e GF_AUTH_ANONYMOUS_ENABLED=true -e GF_AUTH_ANONYMOUS_ORG_ROLE=Viewer \
  -v "$PWD/provisioning:/etc/grafana/provisioning:ro" \
  -v "$PWD/dashboards:/var/lib/grafana/dashboards/kittysense:ro" \
  grafana/grafana-oss:latest >/dev/null
for i in $(seq 60); do curl -sf localhost:$IPORT/health >/dev/null && break; sleep 1; done
sleep 3
python3 seed_influx.py --url http://localhost:$IPORT --token "$TOKEN" --days 7 --ensure-dbrp
for i in $(seq 60); do curl -sf localhost:$GPORT/api/health >/dev/null && break; sleep 1; done
python3 check_panels.py --grafana http://localhost:$GPORT
echo "Grafana: http://localhost:$GPORT/d/kittysense-bed (admin/admin)"

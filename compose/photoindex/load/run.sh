#!/bin/bash
# load/run.sh USERS [BASE]: k6 (Docker image grafana/k6) with USERS people browsing at once against BASE
# (default http://localhost:8792, a copy started on the made-up library, see CHECKS.md), and every 2 s the
# server's health check, its time and the warmest temperature, into load/out/. Reads only: nothing changed.
# PASSWORD: the copy's account (user test).
set -eu
V=$1; BASE=${2:-http://localhost:8792}; HERE=$(cd "$(dirname "$0")" && pwd); OUT=$HERE/out; mkdir -p "$OUT"
( while true; do echo "$(date +%s) $(sort -n /sys/class/thermal/thermal_zone*/temp | tail -1) $(curl -s -o /dev/null -m 5 -w '%{http_code} %{time_total}' "$BASE/api/v1/health")"; sleep 2; done > "$OUT/health-$V.txt" ) & MON=$!
trap 'kill $MON; docker rm -f pi-k6 >/dev/null 2>&1' EXIT
docker rm -f pi-k6 >/dev/null 2>&1 || true
docker run --name pi-k6 -u "$(id -u):$(id -g)" --network host -v "$HERE":/s -e VUS="$V" -e BASE="$BASE" -e HOLD="${HOLD:-60s}" \
  -e PASSWORD="${PASSWORD:?the account password}" grafana/k6 run --quiet --summary-export "/s/out/sum-$V.json" /s/browse.js | tee "$OUT/k6-$V.txt"

#!/usr/bin/env bash
# Посекундно (насколько позволяет docker stats) пишет CPU/RAM контейнеров в CSV.
OUT=${1:?usage: monitor.sh out.csv}
echo "ts,name,cpu_pct,mem" >"$OUT"
while true; do
  ts=$(date +%s.%N)
  docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}' lab2-postgres lab2-redis 2>/dev/null \
    | sed -e "s/^/$ts,/" -e 's/%//' >>"$OUT"
done

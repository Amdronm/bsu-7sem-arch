#!/usr/bin/env bash
OUT=${1:?usage: monitor.sh out.csv}
REDIS_OUT="$(dirname "$OUT")/redis_stats.csv"
echo "ts,name,cpu_pct,mem" >"$OUT"
echo "ts,used_memory,keys,evicted_keys" >"$REDIS_OUT"
while true; do
  ts=$(date +%s.%N)
  docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}' lab2_0-postgres lab2_0-redis 2>/dev/null \
    | sed -e "s/^/$ts,/" -e 's/%//' >>"$OUT"
  docker exec lab2_0-redis redis-cli INFO 2>/dev/null | tr -d '\r' | awk -F'[:=,]' -v ts="$ts" '
    $1=="used_memory"{m=$2} $1=="evicted_keys"{e=$2} $1=="db0"{k=$3}
    END{if (m!="") print ts "," m "," (k==""?0:k) "," e}' >>"$REDIS_OUT"
done

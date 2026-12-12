#!/usr/bin/env bash
# Env: VUS, HOLD, CHAOS_AT, CHAOS_DUR, NAME (results dir), API_ARGS
set -euo pipefail

SCENARIO=${1:?usage: run.sh baseline|cache|redis-stop|redis-flush|redis-restart}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT/results/${NAME:-$SCENARIO}"
API_URL=http://127.0.0.1:8080
REDIS_C=lab2_0-redis

case "$SCENARIO" in
  baseline) CACHE=false; HOLD=${HOLD:-90s} ;;
  cache) CACHE=true; HOLD=${HOLD:-90s} ;;
  redis-stop|redis-flush|redis-restart) CACHE=true; HOLD=${HOLD:-90s} ;;
  *) echo "unknown scenario: $SCENARIO" >&2; exit 1 ;;
esac
export VUS=${VUS:-400} HOLD
CHAOS_AT=${CHAOS_AT:-40}
CHAOS_DUR=${CHAOS_DUR:-30}

rm -rf "$OUT" && mkdir -p "$OUT"
log() { echo "[$(date +%T)] $*"; }
event() { echo "$(date +%s.%N),$1" >>"$OUT/events.csv"; log "EVENT: $1"; }
echo "ts,event" >"$OUT/events.csv"

PIDS=()
cleanup() {
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done
  wait 2>/dev/null || true
  docker start "$REDIS_C" >/dev/null 2>&1 || true
}
trap cleanup EXIT

log "infra up"
docker compose -f "$ROOT/docker-compose.yml" up -d --wait >/dev/null
docker start "$REDIS_C" >/dev/null
docker exec "$REDIS_C" redis-cli FLUSHALL >/dev/null

log "build api"
(cd "$ROOT/app" && go build -o "$ROOT/bin/api" .)

"$ROOT/scripts/monitor.sh" "$OUT/docker_stats.csv" &
PIDS+=($!)

"$ROOT/bin/api" -cache="$CACHE" ${API_ARGS:-} -stats "$OUT/app_stats.csv" >"$OUT/api.log" 2>&1 &
PIDS+=($!)
for _ in $(seq 50); do curl -sf "$API_URL/health" >/dev/null && break; sleep 0.2; done
curl -sf "$API_URL/health" >/dev/null || { echo "api did not start"; cat "$OUT/api.log"; exit 1; }

if [[ "$CACHE" == true ]]; then
  log "warmup cache (all ids)"
  event warmup_start
  k6 run --quiet "$ROOT/k6/warmup.js" >"$OUT/warmup.txt" 2>&1
  event warmup_end
  log "redis keys after warmup: $(docker exec "$REDIS_C" redis-cli DBSIZE)"
  sleep 3
fi

case "$SCENARIO" in
  redis-stop)
    ( sleep "$CHAOS_AT"; event redis_stop; docker stop -t 0 "$REDIS_C" >/dev/null
      sleep "$CHAOS_DUR"; event redis_start; docker start "$REDIS_C" >/dev/null ) &
    PIDS+=($!) ;;
  redis-restart)
    ( sleep "$CHAOS_AT"; event redis_stop; docker stop -t 0 "$REDIS_C" >/dev/null
      docker start "$REDIS_C" >/dev/null; event redis_start ) &
    PIDS+=($!) ;;
  redis-flush)
    ( sleep "$CHAOS_AT"; event redis_flushall; docker exec "$REDIS_C" redis-cli FLUSHALL >/dev/null ) &
    PIDS+=($!) ;;
esac

log "k6 load: VUS=$VUS HOLD=$HOLD"
event load_start
k6 run \
  --summary-trend-stats "avg,min,med,p(90),p(95),p(99),max" \
  --summary-export "$OUT/summary.json" \
  "$ROOT/k6/load.js" 2>&1 | tee "$OUT/k6.txt" || true  # non-zero exit on failed thresholds
event load_end
docker exec "$REDIS_C" redis-cli INFO >"$OUT/redis_info.txt" 2>&1 || true
sleep 2
log "done -> $OUT"

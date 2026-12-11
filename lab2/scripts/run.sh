#!/usr/bin/env bash
# Прогон одного сценария эксперимента.
#
#   scripts/run.sh baseline      — без кэша (только Postgres)
#   scripts/run.sh cache         — cache-aside с прогретым Redis
#   scripts/run.sh redis-stop    — кэш, на CHAOS_AT сек `docker stop redis`, через CHAOS_DUR сек `docker start`
#   scripts/run.sh redis-flush   — кэш, на CHAOS_AT сек `redis-cli FLUSHALL`
#
# Env: VUS (400), HOLD (2m; для chaos-сценариев 3m), CHAOS_AT (60), CHAOS_DUR (60),
#      NAME (имя папки результатов, по умолчанию = сценарий), API_ARGS (доп. флаги для api)
set -euo pipefail

SCENARIO=${1:?usage: run.sh baseline|cache|redis-stop|redis-flush}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT="$ROOT/results/${NAME:-$SCENARIO}"
API_URL=http://127.0.0.1:8080
REDIS_C=lab2-redis

case "$SCENARIO" in
  baseline) CACHE=false; HOLD=${HOLD:-2m} ;;
  cache) CACHE=true; HOLD=${HOLD:-2m} ;;
  redis-stop|redis-flush) CACHE=true; HOLD=${HOLD:-3m} ;;
  *) echo "unknown scenario: $SCENARIO" >&2; exit 1 ;;
esac
export VUS=${VUS:-400} HOLD
CHAOS_AT=${CHAOS_AT:-60}
CHAOS_DUR=${CHAOS_DUR:-60}

rm -rf "$OUT" && mkdir -p "$OUT"
log() { echo "[$(date +%T)] $*"; }
event() { echo "$(date +%s.%N),$1" >>"$OUT/events.csv"; log "EVENT: $1"; }
echo "ts,event" >"$OUT/events.csv"

PIDS=()
cleanup() {
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done
  wait 2>/dev/null || true
  # если упали посреди redis-stop — поднимем Redis обратно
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
  redis-flush)
    ( sleep "$CHAOS_AT"; event redis_flushall; docker exec "$REDIS_C" redis-cli FLUSHALL >/dev/null ) &
    PIDS+=($!) ;;
esac

log "k6 load: VUS=$VUS HOLD=$HOLD"
event load_start
k6 run \
  --summary-trend-stats "avg,min,med,p(90),p(95),p(99),max" \
  --summary-export "$OUT/summary.json" \
  "$ROOT/k6/load.js" 2>&1 | tee "$OUT/k6.txt" || true   # exit!=0 при нарушении thresholds — это ок
event load_end
sleep 2
log "done -> $OUT"

#!/usr/bin/env bash
# Полный эксперимент: все сценарии подряд (~17 минут).
set -euo pipefail
cd "$(dirname "$0")"
for s in baseline cache redis-stop redis-flush; do
  ./run.sh "$s"
  sleep 10   # даём системе остыть между прогонами
done
# Доп. опыт: тот же отказ Redis, но без ретраев go-redis
NAME=redis-stop-noretry API_ARGS="-redis-retries=-1" ./run.sh redis-stop

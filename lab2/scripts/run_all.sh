#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
for s in baseline cache redis-stop redis-flush; do
  ./run.sh "$s"
  sleep 10
done
# same outage without go-redis retries
NAME=redis-stop-noretry API_ARGS="-redis-retries=-1" ./run.sh redis-stop

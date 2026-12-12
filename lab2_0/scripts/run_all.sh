#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
for s in baseline cache redis-stop redis-flush redis-restart; do
  ./run.sh "$s"
  sleep 5
done

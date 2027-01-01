#!/usr/bin/env bash
# Build and start the Amnezia Tower via Docker Compose.
set -euo pipefail
cd "$(dirname "$0")"
make start
echo
docker compose ps
echo
echo "Open the tower: http://localhost:8080"
echo "Logs: make logs"

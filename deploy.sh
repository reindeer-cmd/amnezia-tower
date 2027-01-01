#!/usr/bin/env bash
# Build and run the dashboard locally as a Docker container.
# The dashboard manages your AmneziaWG servers over SSH from this machine.
set -euo pipefail
cd "$(dirname "$0")"
docker compose up -d --build
echo
docker compose ps
echo
echo "Open the dashboard: http://localhost:8080"
echo "Logs: docker compose logs -f vpn-dashboard"

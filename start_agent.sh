#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
read -rp "Guvenlik PIN'i belirleyin [Enter=1234]: " PIN
PIN="${PIN:-1234}"
exec python3 remote_agent.py --pin "$PIN" --port 24800

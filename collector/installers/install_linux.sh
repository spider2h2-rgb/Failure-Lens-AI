#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "Usage: $0 <DEVICE_UUID> [BACKEND_URL] [INTERVAL_SECONDS]"
  exit 1
fi

DEVICE_ID="$1"
BACKEND_URL="${2:-http://127.0.0.1:8000}"
INTERVAL="${3:-5}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
VENV_DIR="${REPO_ROOT}/.collector-venv"

if [ ! -d "${VENV_DIR}" ]; then
  python3 -m venv "${VENV_DIR}"
fi

"${VENV_DIR}/bin/python" -m pip install --upgrade pip
"${VENV_DIR}/bin/python" -m pip install -r "${REPO_ROOT}/collector/requirements.txt"

echo "Probing local hardware sensors..."
"${VENV_DIR}/bin/python" -m collector probe

cat <<EOF

Collector installed. Start manually with:
  export FAILURELENS_DEVICE_TOKEN='<your-device-token>'
  "${VENV_DIR}/bin/python" -m collector run --device "${DEVICE_ID}" --url "${BACKEND_URL}" --interval "${INTERVAL}"

Optional user systemd service (~/.config/systemd/user/failurelens-collector.service):
[Unit]
Description=FailureLens AI Device Collector
After=network-online.target

[Service]
WorkingDirectory=${REPO_ROOT}
EnvironmentFile=%h/.config/failurelens.env
ExecStart=${VENV_DIR}/bin/python -m collector run --device ${DEVICE_ID} --url ${BACKEND_URL} --interval ${INTERVAL}
Restart=on-failure

[Install]
WantedBy=default.target
EOF

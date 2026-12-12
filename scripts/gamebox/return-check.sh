#!/usr/bin/env bash
# Read-only diagnostic. Do not source .env, install dependencies, or start jobs.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
if [[ "$(uname -s)" != Linux || "$(hostname)" != danny-serv ]]; then
  printf '%s\n' '{"state":"hold","blockers":["GAMEBOX_REQUIRED"],"render_authorized":false}'
  exit 2
fi
if [[ ! -x .venv/bin/python ]]; then
  printf '%s\n' '{"state":"hold","blockers":["LOCAL_VENV_UNAVAILABLE"],"render_authorized":false}'
  exit 2
fi
export AUDIOBOOK_DEVICE=cpu HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1
export HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1 PYTHONUTF8=1
exec .venv/bin/python -I -B -c 'import sys; sys.path.insert(0,"src"); from audiobook.gamebox_return import main; raise SystemExit(main())' "$@"

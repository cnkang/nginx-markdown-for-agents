#!/usr/bin/env bash
# Entry point for the ten-target operator lifecycle matrix.
#
# Every destructive step runs in a disposable Docker container; this wrapper
# only resolves its own directory and delegates to matrix.py.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec python3 "${SCRIPT_DIR}/matrix.py" "$@"

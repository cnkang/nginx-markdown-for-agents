#!/usr/bin/env bash
# Append one candidate-bound observation row to the ledger.
#
# Thin wrapper: it resolves the repository root so the default --ledger path
# works from any working directory, then hands every argument to the Python
# recorder unchanged.  The pinned SHA check lives in the recorder and is not
# bypassable from here.
#
# Usage:
#   tools/release/observation/run_record_observation.sh \
#     --tag v1.0.0-rc.2 \
#     --sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd \
#     --expected-sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd \
#     --run-id 49208643082 \
#     --workflow weekly-observation.yml \
#     --scope "14 fuzz targets"

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
PYTHON_BIN="${PYTHON:-python3}"

if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
    printf 'ERROR: %s was not found on PATH\n' "${PYTHON_BIN}" >&2
    exit 1
fi
if [[ ! -x "$(command -v "${PYTHON_BIN}")" ]]; then
    printf 'ERROR: %s is not executable\n' "${PYTHON_BIN}" >&2
    exit 1
fi

cd "${REPO_ROOT}"
exec "${PYTHON_BIN}" "${SCRIPT_DIR}/record_observation.py" "$@"

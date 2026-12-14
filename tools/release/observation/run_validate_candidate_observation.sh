#!/usr/bin/env bash
# Validate a candidate observation ledger.
#
# Thin wrapper: it resolves the repository root so the default --ledger path
# works from any working directory, then hands every argument to the Python
# validator unchanged.
#
# Usage:
#   tools/release/observation/run_validate_candidate_observation.sh \
#     --candidate-tag v1.0.0-rc.2 \
#     --expected-sha fe484b4a1ad3bf44f1c64828dc419a43a74efafd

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
exec "${PYTHON_BIN}" "${SCRIPT_DIR}/validate_candidate_observation.py" "$@"

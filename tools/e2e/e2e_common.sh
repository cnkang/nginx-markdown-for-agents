#!/usr/bin/env bash
#
# Shared E2E helpers for URL construction, HTTP requests and load checks.
#
# Provides centralized URL helpers to eliminate duplicated
# "http://127.0.0.1:${PORT}" patterns across E2E scripts.
#
# Contract:
#   - Callers must source this file.
#   - All functions print results to stdout; diagnostics to stderr.
#   - Functions return 0 on success.
#   - PORT must be set before calling URL-construction helpers.

# e2e_base_url — Construct the base URL from the PORT environment variable.
#
# Arguments:
#   (none; reads PORT from environment)
#
# Outputs:
#   Writes "http://127.0.0.1:${PORT}" to stdout.
#
# Returns:
#   0 always.
e2e_base_url() {
  printf 'http://127.0.0.1:%s' "${PORT:?PORT is not set}"
  return 0
}

# e2e_metrics_url — Construct the metrics endpoint URL from PORT.
#
# Arguments:
#   (none; reads PORT from environment)
#
# Outputs:
#   Writes "http://127.0.0.1:${PORT}/markdown-metrics" to stdout.
#
# Returns:
#   0 always.
e2e_metrics_url() {
  printf 'http://127.0.0.1:%s/markdown-metrics' "${PORT:?PORT is not set}"
  return 0
}

# e2e_curl_get — Perform a curl GET with standard E2E options.
#
# Wraps curl -sS with optional headers and max-time.  Additional
# curl flags may be passed before the URL argument.
#
# Arguments:
#   $1        — URL (required)
#   remaining — forwarded to curl before the URL (e.g. -D, -o, -H, --max-time)
#
# Outputs:
#   curl stdout and stderr are passed through.
#
# Returns:
#   curl exit status.
e2e_curl_get() {
  curl -sS "$@"
  return $?
}

# Select Cargo's repository toolchain and retain caller-relative binary paths.
e2e_enter_rust_workspace() {
  local workspace_root="$1"
  if [[ -n "${NGINX_BIN:-}" && "${NGINX_BIN}" != /* ]]; then
    export NGINX_BIN="${PWD}/${NGINX_BIN}"
  fi
  if [[ -n "${MODULE_SO:-}" && "${MODULE_SO}" != /* ]]; then
    export MODULE_SO="${PWD}/${MODULE_SO}"
  fi
  cd "${workspace_root}" || return 1
  return 0
}

# Restrict both native fixtures to the same hey executable policy as the soak.
e2e_hey_path() {
  python3 -I - "${WORKSPACE_ROOT:?}/tools" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
from lib.executable_validation import resolve_approved_executable

path = resolve_approved_executable("hey")
if not path:
    raise SystemExit("A trusted hey executable is required")
print(path)
PY
  return $?
}

# Run one Markdown load and report throughput only for complete, successful CSV.
e2e_hey_rps() {
  local url="$1" requests="$2" concurrency="$3" output="$4"
  local hey_path
  shift 4
  hey_path="$(e2e_hey_path)" || return 1
  "${hey_path}" -n "${requests}" -c "${concurrency}" -o csv -disable-redirects \
    -H 'Accept: text/markdown' "$@" "${url}" > "${output}" || return 1
  python3 -I - "${WORKSPACE_ROOT:?}/tools/perf" "${output}" "${requests}" <<'PY'
import math
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from benchmark_validation import _hey_performance, parse_hey_result

content = Path(sys.argv[2]).read_text(encoding="utf-8")
result = parse_hey_result(content, int(sys.argv[3]))
if result["verdict"] != "pass":
    raise SystemExit(f"{sys.argv[2]}: {result['failure_reason']}")
metrics = _hey_performance(content)
if not metrics or not math.isfinite(metrics[0]) or metrics[0] <= 0:
    raise SystemExit(f"{sys.argv[2]}: invalid hey throughput")
print(f"{metrics[0]:.2f}")
PY
  return $?
}

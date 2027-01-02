#!/bin/bash
# Run a three-round alternating paired module benchmark on one host.
#
# Execution order is balanced to cancel warm-up and thermal drift:
#   Round 1: reference, candidate
#   Round 2: candidate, reference
#   Round 3: reference, candidate
#
# Round 3 is copied verbatim as module-{role}.json / module-{role}-raw.json
# (never cherry-picking the fastest round), while compare_module_pair.py
# evaluates the median of all three rounds against unchanged thresholds.
#
# macOS bash 3.2 compatible (Rule 11); no GNU-only flags.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

NGINX_BIN="${NGINX_BIN:-}"
CANDIDATE_MODULE_SO="${CANDIDATE_MODULE_SO:-}"
REFERENCE_MODULE_SO="${REFERENCE_MODULE_SO:-}"
CANDIDATE_SHA="${CANDIDATE_SHA:-}"
REFERENCE_SHA="${REFERENCE_SHA:-}"
SOURCE_RUN="${SOURCE_RUN:-}"
REPORTS_DIR="${REPORTS_DIR:-perf/reports}"
ROUNDS="${ROUNDS:-3}"

die() {
  echo >&2 "[paired-bench] ERROR: $*"
  exit 1
  return 1
}

log() {
  echo >&2 "[paired-bench] $*"
  return 0
}

record_load() {
  local label="$1"
  local env_file="$2"
  {
    printf '%s_utc=%s\n' "${label}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    if [[ -r /proc/loadavg ]]; then
      printf '%s_loadavg=%s\n' "${label}" "$(cat /proc/loadavg)"
    else
      printf '%s_uptime=%s\n' "${label}" "$(uptime)"
    fi
  } >> "${env_file}"
  return 0
}

validate_inputs() {
  [[ -n "${NGINX_BIN}" && -x "${NGINX_BIN}" ]] \
    || die "NGINX_BIN must point to an executable nginx binary"
  [[ -n "${CANDIDATE_MODULE_SO}" && -f "${CANDIDATE_MODULE_SO}" ]] \
    || die "CANDIDATE_MODULE_SO does not exist: ${CANDIDATE_MODULE_SO}"
  [[ -n "${REFERENCE_MODULE_SO}" && -f "${REFERENCE_MODULE_SO}" ]] \
    || die "REFERENCE_MODULE_SO does not exist: ${REFERENCE_MODULE_SO}"
  [[ -n "${CANDIDATE_SHA}" && -n "${REFERENCE_SHA}" ]] \
    || die "CANDIDATE_SHA and REFERENCE_SHA are required"
  [[ "${CANDIDATE_SHA}" != "${REFERENCE_SHA}" ]] \
    || die "self-comparison is forbidden: CANDIDATE_SHA == REFERENCE_SHA"
  [[ -n "${SOURCE_RUN}" ]] \
    || die "SOURCE_RUN is required"
  [[ "${ROUNDS}" =~ ^[0-9]+$ && "${ROUNDS}" -ge 3 ]] \
    || die "ROUNDS must be an integer >= 3, got: ${ROUNDS}"
  return 0
}

run_single_round() {
  local role="$1"
  local round="$2"
  local module_so=""
  local sha=""
  local raw_path="${REPORTS_DIR}/module-${role}-r${round}-raw.json"
  local probe_dir="${REPORTS_DIR}/module-${role}-r${round}-raw-probes"
  local final_path="${REPORTS_DIR}/module-${role}-r${round}.json"

  case "${role}" in
    reference)
      module_so="${REFERENCE_MODULE_SO}"
      sha="${REFERENCE_SHA}"
      ;;
    candidate)
      module_so="${CANDIDATE_MODULE_SO}"
      sha="${CANDIDATE_SHA}"
      ;;
    *)
      die "unknown paired role: ${role}"
      ;;
  esac

  log "Round ${round}/${ROUNDS}: measuring ${role} (${sha})"
  NGINX_BIN="${NGINX_BIN}" \
  MODULE_SO="${module_so}" \
    "${REPO_ROOT}/tools/perf/run_module_benchmark.sh" \
    --output "${raw_path}"
  python3 "${REPO_ROOT}/tools/perf/validate_module_probe_artifacts.py" \
    --probe-dir "${probe_dir}"
  python3 "${REPO_ROOT}/tools/perf/finalize_module_baseline.py" \
    --raw-input "${raw_path}" \
    --output "${final_path}" \
    --source-git-commit "${sha}" \
    --source-run "${SOURCE_RUN}"
  python3 "${REPO_ROOT}/tools/perf/validate_module_probe_artifacts.py" \
    --probe-dir "${probe_dir}" \
    --baseline "${final_path}"
  return 0
}

replace_probe_dir() {
  local src_dir="$1"
  local dst_dir="$2"
  if [[ -L "${dst_dir}" ]]; then
    rm -f "${dst_dir}"
  elif [[ -d "${dst_dir}" ]]; then
    rm -rf "${dst_dir}"
  fi
  mkdir -p "${dst_dir}"
  cp -R "${src_dir}/." "${dst_dir}/"
  return 0
}

materialize_verbatim_round() {
  local role="$1"
  local round="$2"
  local sha=""
  local src_raw="${REPORTS_DIR}/module-${role}-r${round}-raw.json"
  local src_probes="${REPORTS_DIR}/module-${role}-r${round}-raw-probes"
  local dst_raw="${REPORTS_DIR}/module-${role}-raw.json"
  local dst_probes="${REPORTS_DIR}/module-${role}-raw-probes"
  local dst_final="${REPORTS_DIR}/module-${role}.json"

  case "${role}" in
    reference) sha="${REFERENCE_SHA}" ;;
    candidate) sha="${CANDIDATE_SHA}" ;;
    *) die "unknown paired role: ${role}" ;;
  esac

  log "Materializing deterministic round ${round} as verbatim ${role} evidence"
  cp "${src_raw}" "${dst_raw}"
  replace_probe_dir "${src_probes}" "${dst_probes}"
  python3 "${REPO_ROOT}/tools/perf/finalize_module_baseline.py" \
    --raw-input "${dst_raw}" \
    --output "${dst_final}" \
    --source-git-commit "${sha}" \
    --source-run "${SOURCE_RUN}"
  python3 "${REPO_ROOT}/tools/perf/validate_module_probe_artifacts.py" \
    --probe-dir "${dst_probes}" \
    --baseline "${dst_final}"
  return 0
}

main() {
  validate_inputs
  mkdir -p "${REPORTS_DIR}"
  local env_file="${REPORTS_DIR}/paired-environment.txt"
  if [[ ! -f "${env_file}" ]]; then
    : > "${env_file}"
  fi

  record_load "pre_paired" "${env_file}"
  local round=1
  while [[ "${round}" -le "${ROUNDS}" ]]; do
    if (( round % 2 == 1 )); then
      run_single_round "reference" "${round}"
      run_single_round "candidate" "${round}"
    else
      run_single_round "candidate" "${round}"
      run_single_round "reference" "${round}"
    fi
    round=$((round + 1))
  done
  record_load "post_paired" "${env_file}"

  # Deterministic round selection: never cherry-pick the best round.
  materialize_verbatim_round "reference" "${ROUNDS}"
  materialize_verbatim_round "candidate" "${ROUNDS}"

  log "Evaluating ${ROUNDS}-round alternating paired comparison..."
  python3 "${REPO_ROOT}/tools/perf/compare_module_pair.py" \
    --rounds "${ROUNDS}" \
    --reports-dir "${REPORTS_DIR}" \
    --candidate-sha "${CANDIDATE_SHA}" \
    --reference-sha "${REFERENCE_SHA}" \
    --source-run "${SOURCE_RUN}"
  return $?
}

main "$@"

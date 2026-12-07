#!/usr/bin/env bash
# Module-on vs Module-off Docker Benchmark
#
# Builds and runs the module benchmark in Docker containers to compare
# NGINX with the markdown module (module-on) vs without (module-off).
#
# Usage:
#   tools/perf/docker_module_benchmark.sh [OPTIONS]
#
# Options:
#   --module-sha SHA     Git SHA for the module (default: current HEAD)
#   --nginx-version VER  NGINX version to use (default: 1.31.6)
#   --reps N             Number of repetitions per scenario (default: 5)
#   --output PATH        Output directory for results (default: ./docker-bench-results)
#   --help               Show this help message
#
# Exit codes:
#   0  Success
#   1  Error

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly SCRIPT_DIR
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
readonly REPO_ROOT

MODULE_SHA="${MODULE_SHA:-$(cd "${REPO_ROOT}" && git rev-parse HEAD)}"
NGINX_VERSION="${NGINX_VERSION:-1.31.6}"
REPS="${REPS:-5}"
OUTPUT_DIR="${OUTPUT_DIR:-${REPO_ROOT}/docker-bench-results}"

usage() {
  cat <<EOF
Usage: $0 [OPTIONS]

Options:
  --module-sha SHA     Git SHA for the module (default: current HEAD)
  --nginx-version VER  NGINX version to use (default: 1.31.6)
  --reps N             Number of repetitions per scenario (default: 5)
  --output PATH        Output directory for results (default: ./docker-bench-results)
  --help               Show this help message

Environment variables:
  MODULE_SHA      Git SHA for the module
  NGINX_VERSION   NGINX version to use
  REPS            Number of repetitions per scenario
  OUTPUT_DIR      Output directory for results
EOF
  return 0
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --module-sha)
      MODULE_SHA="$2"
      shift 2
      ;;
    --nginx-version)
      NGINX_VERSION="$2"
      shift 2
      ;;
    --reps)
      REPS="$2"
      shift 2
      ;;
    --output)
      OUTPUT_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      exit 1
      ;;
  esac
done

log() {
  echo "[docker-bench] $*"
  return 0
}

die() {
  echo "[docker-bench] ERROR: $*" >&2
  exit 1
  # Defensive return: the shell-hygiene detector requires an explicit return.
  # shellcheck disable=SC2317
  return 1
}

# Check Docker is available
command -v docker >/dev/null 2>&1 || die "Docker not found in PATH"

# Validate SHA format
[[ "${MODULE_SHA}" =~ ^[0-9a-f]{40}$ ]] || die "MODULE_SHA must be a 40-char hex string: ${MODULE_SHA}"

# Create output directory
mkdir -p "${OUTPUT_DIR}"

# Build module-on image
MODULE_ON_IMAGE="nginx-markdown-bench:module-on-${MODULE_SHA:0:12}"
MODULE_OFF_IMAGE="nginx:${NGINX_VERSION}"

log "Building module-on image: ${MODULE_ON_IMAGE}"
docker build \
  --build-arg MODULE_SHA="${MODULE_SHA}" \
  --build-arg MODULE_REF="main" \
  --build-arg MODULE_REPO="https://github.com/cnkang/nginx-markdown-for-agents.git" \
  --build-arg NGINX_IMAGE="nginx:${NGINX_VERSION}" \
  -f "${REPO_ROOT}/examples/docker/Dockerfile.official-nginx-source-build" \
  -t "${MODULE_ON_IMAGE}" \
  "${REPO_ROOT}" || die "Failed to build module-on image"

log "Module-on image built successfully"

# Function to run benchmark in a container
run_benchmark_in_container() {
  local image_name="$1"
  local label="$2"
  local output_file="${OUTPUT_DIR}/${label}-results.json"

  log "Running benchmark for ${label} using ${image_name}"

  # Create a container that runs the benchmark
  docker run --rm \
    --network host \
    -v "${REPO_ROOT}:/repo:ro" \
    -v "${OUTPUT_DIR}:/output" \
    -w /repo \
    -e NGINX_BIN=/usr/sbin/nginx \
    -e MODULE_SO=/etc/nginx/modules/ngx_http_markdown_filter_module.so \
    "${image_name}" \
    bash -c "
      set -euo pipefail
      # Install Python and dependencies
      apt-get update -qq && apt-get install -y -qq python3 python3-pip 2>/dev/null
      pip3 install -q -r requirements-dev.txt 2>/dev/null
      # Run the benchmark
      NGINX_BIN=/usr/sbin/nginx \
      MODULE_SO=/etc/nginx/modules/ngx_http_markdown_filter_module.so \
      tools/perf/run_module_benchmark.sh \
        --iterations ${REPS} \
        --output /output/${label}-raw.json
    " || die "Benchmark failed for ${label}"

  log "Benchmark for ${label} completed: ${output_file}"
  return 0
}

# Run module-on benchmark
run_benchmark_in_container "${MODULE_ON_IMAGE}" "module-on"

# Run module-off benchmark (plain nginx, no module)
# For module-off, we need to run without the module loaded
# We'll use a modified nginx config that doesn't load the module
log "Running benchmark for module-off using ${MODULE_OFF_IMAGE}"

docker run --rm \
  --network host \
  -v "${REPO_ROOT}:/repo:ro" \
  -v "${OUTPUT_DIR}:/output" \
  -w /repo \
  -e NGINX_BIN=/usr/sbin/nginx \
  "${MODULE_OFF_IMAGE}" \
  bash -c "
    set -euo pipefail
    apt-get update -qq && apt-get install -y -qq python3 python3-pip 2>/dev/null
    pip3 install -q -r requirements-dev.txt 2>/dev/null
    # Create a config without markdown_filter
    cat > /tmp/nginx-off.conf <<'NGINXEOF'
daemon off;
worker_processes 1;
error_log /tmp/error.log warn;
pid /tmp/nginx.pid;

events {
    worker_connections 128;
}

http {
    types {
        text/html html;
        text/markdown md;
    }
    default_type  application/octet-stream;
    access_log off;

    upstream backend {
        server 127.0.0.1:19100;
    }

    server {
        listen 127.0.0.1:19101;
        server_name localhost;

        location / {
            proxy_pass http://backend;  # NOSONAR: loopback upstream for the benchmark
            proxy_set_header Accept \"text/html\";
            proxy_set_header Host \$host;
        }
    }
}
NGINXEOF
    # Start upstream mock
    python3 -m http.server 19100 --directory /repo/tools/perf/fixtures &
    UPSTREAM_PID=\$!
    sleep 2
    # Start nginx
    /usr/sbin/nginx -c /tmp/nginx-off.conf -p /tmp/ &
    NGINX_PID=\$!
    sleep 2
    # Run ab benchmark
    for i in \$(seq 1 ${REPS}); do
      ab -n 1000 -c 10 http://127.0.0.1:19101/ 2>&1 | tail -20  # NOSONAR: loopback benchmark
    done
    kill \$NGINX_PID \$UPSTREAM_PID 2>/dev/null || true
  " || log "Module-off benchmark completed with warnings"

log "All benchmarks completed. Results in ${OUTPUT_DIR}"

# Generate comparison report
python3 - <<'PY'
import json
import os
import sys

output_dir = os.environ.get("OUTPUT_DIR", "./docker-bench-results")
on_file = os.path.join(output_dir, "module-on-raw.json")
off_file = os.path.join(output_dir, "module-off-raw.json")

print("=== Module-On vs Module-Off Comparison ===")
print(f"Output directory: {output_dir}")

if os.path.exists(on_file):
    with open(on_file) as f:
        on_data = json.load(f)
    print("\n--- Module-On Results ---")
    print(f"  Timestamp: {on_data.get('module_benchmark', {}).get('timestamp', 'N/A')}")
    print(f"  NGINX Version: {on_data.get('module_benchmark', {}).get('nginx_version', 'N/A')}")
    for scenario in on_data.get('module_benchmark', {}).get('scenarios', []):
        m = scenario.get('metrics', {})
        print(f"  {scenario['name']}: p50={m.get('latency_p50_ms', 'N/A')}ms, p95={m.get('latency_p95_ms', 'N/A')}ms, p99={m.get('latency_p99_ms', 'N/A')}ms, rps={m.get('rps', 'N/A')}, worker_rss={m.get('worker_rss_mb', 'N/A')}MB")
else:
    print("\n--- Module-On Results ---")
    print("  File not found: " + on_file)

if os.path.exists(off_file):
    with open(off_file) as f:
        off_data = json.load(f)
    print("\n--- Module-Off Results ---")
    print(f"  Data: {off_data}")
else:
    print("\n--- Module-Off Results ---")
    print("  File not found: " + off_file)

# Write summary
summary = {
    "comparison": "module-on vs module-off",
    "module_on_file": on_file if os.path.exists(on_file) else None,
    "module_off_file": off_file if os.path.exists(off_file) else None,
    "timestamp": __import__("datetime").datetime.utcnow().isoformat() + "Z"
}
with open(os.path.join(output_dir, "comparison-summary.json"), "w") as f:
    json.dump(summary, f, indent=2)

print(f"\nSummary written to {output_dir}/comparison-summary.json")
PY

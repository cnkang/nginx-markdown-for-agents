#!/usr/bin/env bash
# Disposable verifier branch. Stage fixtures for the installed Debian module.
set -euo pipefail
out=tools/release/lifecycle/build
mkdir -p "$out"
python3 - "$out" <<'PY'
import gzip
from pathlib import Path
import random
import sys
import zlib

root = Path(sys.argv[1])
html = b"<html><body>" + b"".join(
    b"<p>" + random.Random(i).randbytes(64).hex().encode() * 8 + b"</p>"
    for i in range(3800)
) + b"</body></html>"
(root / "identity").write_bytes(html)
(root / "gzip").write_bytes(gzip.compress(html, mtime=0))
(root / "deflate").write_bytes(zlib.compress(html))
PY
if ! command -v brotli >/dev/null 2>&1; then
    sudo apt-get update -qq
    sudo apt-get install -y --no-install-recommends brotli
fi
brotli -q 1 -w 22 -c "$out/identity" > "$out/br"
docker run --rm -i --network none \
    rust:1.98.1-alpine3.24@sha256:7cc1c22d77d9432f7fe012a70e6d3e555af54c2a6832700ed7d553f1769ae89f \
    sh -ec 'rustc --edition 2024 -D warnings - -o /tmp/probe && cat /tmp/probe' \
    <tools/e2e-harness/src/scenarios/installed_brotli.rs > "$out/probe"
chmod 755 "$out/probe"

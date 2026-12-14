#!/usr/bin/env bash
# Minimal operator demo against the published v1.0.0-rc.2 module artifact.
#
# The script verifies the signed release metadata before it loads anything, then
# serves one documentation page as HTML and as Markdown from the same URL. It
# prints the observed media types, byte counts, and one explicitly labelled
# token estimate. It makes no claim about a production deployment.
#
# Requirements: docker, curl, gpg, shasum (or sha256sum), python3.
# Exit codes: 0 success, 1 assertion or dependency failure, 2 usage error.
set -euo pipefail

TAG="${TAG:-v1.0.0-rc.2}"
REPO="${REPO:-cnkang/nginx-markdown-for-agents}"
IMAGE="${IMAGE:-nginx:1.26.3}"
PORT="${DEMO_PORT:-18080}"
CONTAINER="nginx-markdown-demo-$$"
WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/nginx-markdown-demo.XXXXXX")"
GNUPGHOME="${WORKDIR}/gnupg"
export GNUPGHOME

cleanup() {
    docker rm -f "${CONTAINER}" >/dev/null 2>&1 || true
    rm -rf "${WORKDIR}"
    return 0
}
trap cleanup EXIT INT TERM

die() {
    printf 'ERROR: %s\n' "$*" >&2
    exit 1
}

need() {
    command -v "$1" >/dev/null 2>&1 || die "missing dependency: $1"
}

case "$(uname -m)" in
    x86_64|amd64) ARCH="x86_64"; PLATFORM="linux/amd64" ;;
    arm64|aarch64) ARCH="aarch64"; PLATFORM="linux/arm64" ;;
    *) die "unsupported architecture: $(uname -m)" ;;
esac

need docker
need curl
need gpg
need python3
if command -v sha256sum >/dev/null 2>&1; then
    SHA_CHECK="sha256sum -c -"
else
    need shasum
    SHA_CHECK="shasum -a 256 -c -"
fi

mkdir -p "${GNUPGHOME}"
chmod 700 "${GNUPGHOME}"

printf '== 1. Fetch signed release metadata ==\n'
for name in SHA256SUMS SHA256SUMS.asc nginx-markdown-for-agents-release.asc; do
    curl -fsSL --retry 3 -o "${WORKDIR}/${name}" \
        "https://github.com/${REPO}/releases/download/${TAG}/${name}"
done
gpg --batch --quiet --import "${WORKDIR}/nginx-markdown-for-agents-release.asc"
gpg --batch --quiet --verify "${WORKDIR}/SHA256SUMS.asc" "${WORKDIR}/SHA256SUMS"
printf 'signature: valid\n'

TARBALL="ngx_http_markdown_filter_module-1.26.3-glibc-${ARCH}.tar.gz"
curl -fsSL --retry 3 -o "${WORKDIR}/${TARBALL}" \
    "https://github.com/${REPO}/releases/download/${TAG}/${TARBALL}"
( cd "${WORKDIR}" && grep " ${TARBALL}\$" SHA256SUMS | ${SHA_CHECK} )
printf 'artifact: %s sha256 verified\n' "${TARBALL}"

printf '\n== 2. Start an isolated NGINX ==\n'
docker pull "${IMAGE}" >/dev/null
docker run -d --name "${CONTAINER}" --platform "${PLATFORM}" \
    -p "127.0.0.1:${PORT}:8080" "${IMAGE}" sleep infinity >/dev/null
docker exec "${CONTAINER}" mkdir -p /etc/nginx/modules /demo
docker cp "${WORKDIR}/${TARBALL}" "${CONTAINER}:/tmp/module.tar.gz"
docker exec "${CONTAINER}" tar -xzf /tmp/module.tar.gz -C /tmp
docker exec "${CONTAINER}" sh -c \
    'find /tmp -name ngx_http_markdown_filter_module.so -exec cp {} /etc/nginx/modules/ \;'
cp tests/corpus/complex/documentation.html "${WORKDIR}/documentation.html"
docker cp "${WORKDIR}/documentation.html" "${CONTAINER}:/demo/index.html"
docker exec "${CONTAINER}" sh -c 'cat > /etc/nginx/nginx.conf <<EOF
load_module /etc/nginx/modules/ngx_http_markdown_filter_module.so;
worker_processes 1;
pid /tmp/nginx.pid;
error_log /dev/stderr;
events { worker_connections 256; }
http {
    access_log off;
    include /etc/nginx/mime.types;
    server {
        listen 8080;
        root /demo;
        location / { markdown_filter on; }
    }
}
EOF
nginx -t'
docker exec "${CONTAINER}" nginx
sleep 1

printf '\n== 3. Same URL, two representations ==\n'
curl -fsS -D "${WORKDIR}/html.headers" -o "${WORKDIR}/page.html" \
    -H 'Accept: text/html' "http://127.0.0.1:${PORT}/"
curl -fsS -D "${WORKDIR}/md.headers" -o "${WORKDIR}/page.md" \
    -H 'Accept: text/markdown' "http://127.0.0.1:${PORT}/"

grep -i '^content-type:' "${WORKDIR}/html.headers" | tail -1
grep -i '^content-type:' "${WORKDIR}/md.headers" | tail -1
grep -i '^vary:' "${WORKDIR}/md.headers" | tail -1

HTML_BYTES="$(wc -c < "${WORKDIR}/page.html" | tr -d ' ')"
MD_BYTES="$(wc -c < "${WORKDIR}/page.md" | tr -d ' ')"
python3 - "${WORKDIR}/page.html" "${WORKDIR}/page.md" "${HTML_BYTES}" "${MD_BYTES}" <<'PY'
import pathlib
import sys

html_path, md_path, html_bytes, md_bytes = sys.argv[1:5]
html = pathlib.Path(html_path).read_text(encoding="utf-8", errors="replace")
markdown = pathlib.Path(md_path).read_text(encoding="utf-8", errors="replace")
if not markdown.strip():
    raise SystemExit("Markdown body is empty")
lower = markdown.lower()
if "<!doctype html" in lower or "<html" in lower:
    raise SystemExit("Markdown body is still the original HTML document")
if not any(line.startswith("# ") for line in markdown.splitlines()):
    raise SystemExit("Markdown body has no level-one heading")

def tokens(text):
    try:
        import tiktoken  # type: ignore
    except ImportError:
        return max(1, round(len(text.encode("utf-8")) / 4)), "bytes/4 heuristic"
    return len(tiktoken.get_encoding("cl100k_base").encode(text)), "tiktoken cl100k_base"

html_tokens, method = tokens(html)
md_tokens, _ = tokens(markdown)
print(f"HTML bytes: {html_bytes}")
print(f"Markdown bytes: {md_bytes}")
print(f"byte reduction: {100 * (1 - int(md_bytes) / int(html_bytes)):.1f}%")
print(f"token estimate ({method}): HTML {html_tokens}, Markdown {md_tokens}")
print(f"token reduction: {100 * (1 - md_tokens / html_tokens):.1f}%")
print("Markdown head:")
for line in markdown.splitlines()[:4]:
    print(f"  {line}")
PY
printf '\nPASS: same URL served HTML and Markdown from %s\n' "${TAG}"

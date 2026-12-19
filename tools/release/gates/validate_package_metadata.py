#!/usr/bin/env python3
"""
Package metadata validator for the release gates.

Validates that the package metadata files used by the release workflows exist
and contain required fields/paths:

1. packaging/nfpm/nfpm.yaml - Required nFPM metadata and install layout paths
2. packaging/rpm/SPECS/nginx-module-markdown.spec - Required sections:
   Name, Version, Requires, %post, %changelog

Exit codes:
  0 - All checks passed
  1 - One or more checks failed

Security: All file reads use Path.resolve() within PROJECT_ROOT.
No user-supplied patterns are compiled at runtime.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Iterable
from pathlib import Path

# The names the validators compare against repeat across the spec, workflow, and
# packaging checks, so each one lives here once.
DOCKERFILE_GLIBC = "Dockerfile.glibc"
DOCKERFILE_MUSL = "Dockerfile.musl"
MODULE_SNIPPET_NAME = "mod-markdown.conf"
RPM_SECTION_INSTALL = "%install"
RPM_SECTION_PREUN = "%preun"

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent

NFPM_CONFIG = PROJECT_ROOT / "packaging" / "nfpm" / "nfpm.yaml"
RPM_SPEC = (
    PROJECT_ROOT
    / "packaging"
    / "rpm"
    / "SPECS"
    / "nginx-module-markdown.spec"
)
GITHUB_WORKFLOWS_DIR = PROJECT_ROOT / ".github" / "workflows"
RELEASE_PACKAGES_WORKFLOW = GITHUB_WORKFLOWS_DIR / "release-packages.yml"
RELEASE_RPM_WORKFLOW = GITHUB_WORKFLOWS_DIR / "release-rpm.yml"
RELEASE_BINARIES_WORKFLOW = GITHUB_WORKFLOWS_DIR / "release-binaries.yml"
CHECKSUMS_FILE = PROJECT_ROOT / "packaging" / "checksums.sha256"
RELEASE_MATRIX = PROJECT_ROOT / "tools" / "release-matrix.json"
INSTALLATION_DOC = PROJECT_ROOT / "docs" / "guides" / "INSTALLATION.md"
PACKAGE_INSTALLATION_DOC = PROJECT_ROOT / "docs" / "guides" / "PACKAGE_INSTALLATION.md"
PACKAGE_DISTRIBUTION_DOC = PROJECT_ROOT / "docs" / "guides" / "PACKAGE_DISTRIBUTION.md"
GPG_KEY_MANAGEMENT_DOC = PROJECT_ROOT / "docs" / "guides" / "GPG_KEY_MANAGEMENT.md"
SMOKE_TEST_BASIC_NAME = "smoke-test-basic.sh"
NFPM_POSTINSTALL_NAME = "postinstall.sh"
SMOKE_TEST_BASIC = PROJECT_ROOT / "packaging" / "scripts" / SMOKE_TEST_BASIC_NAME
GATE3_LOCAL_PACKAGE_SMOKE = PROJECT_ROOT / "tools" / "release" / "gates" / (
    "gate3_local_package_smoke.sh"
)
NFPM_POSTINSTALL = (
    PROJECT_ROOT / "packaging" / "nfpm" / "scripts" / NFPM_POSTINSTALL_NAME
)
NFPM_PREREMOVE = (
    PROJECT_ROOT / "packaging" / "nfpm" / "scripts" / "preremove.sh"
)
PACKAGE_REMOVAL_GUARD_TEST = (
    PROJECT_ROOT / "packaging" / "tests" / "test-package-removal-guard.sh"
)
RELEASE_DOCKERFILES = [
    PROJECT_ROOT / "tools" / "build_release" / DOCKERFILE_GLIBC,
    PROJECT_ROOT / "tools" / "build_release" / DOCKERFILE_MUSL,
    PROJECT_ROOT / "tools" / "build_release" / "Dockerfile.install-example",
]
CANONICAL_MODULE_SO = "ngx_http_markdown_filter_module.so"
LEGACY_MODULE_SO = "ngx_http_markdown_module.so"
CANONICAL_PACKAGE_NAME = "nginx-module-markdown-for-agents"
_NGINX_VERSION_ASSIGNMENT = "NGINX_VERSION="

NFPM_REQUIRED_SNIPPETS = [
    'name: "nginx-module-markdown-for-agents"',
    'version: "${PKG_VERSION}"',
    'arch: "${NFPM_ARCH}"',
    "nginx-r${NGINX_VERSION}",
    "nginx >= ${NGINX_VERSION}",
    "/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so",
    "packager: deb",
    "/usr/lib64/nginx/modules/ngx_http_markdown_filter_module.so",
    "packager: rpm",
    "/usr/share/doc/nginx-markdown-for-agents/README.md",
    "/usr/share/doc/nginx-markdown-for-agents/INSTALL.md",
    "/usr/share/doc/nginx-markdown-for-agents/INSTALLATION.md",
    "/usr/share/doc/nginx-markdown-for-agents/PACKAGE_INSTALLATION.md",
    "/usr/share/doc/nginx-markdown-for-agents/PACKAGE_COMPATIBILITY.md",
    "/usr/share/licenses/nginx-markdown-for-agents/LICENSE",
]
# Semantic DEB dependency contract: the exact upstream NGINX version expressed
# as a closed interval `[X.Y.Z, X.Y.(Z+1))`.  The floor accepts distro
# revisions of the pinned version (`1.28.3-1~bookworm`), while the exclusive
# ceiling refuses any next-patch NGINX upgrade that would break the dynamic
# module ABI.  The validator parses the constraints and probes the interval
# with dpkg-compatible version comparisons instead of matching literal text.
_NGINX_UPSTREAM_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_DEB_DEP_LINE_RE = re.compile(r'^\s*-\s+"?(nginx[^"]*)"?')
_NGINX_DEP_RELATION_RE = re.compile(
    r"^nginx\s*\(\s*(>=|<<|<=|=|>>|>)\s*([^)\s]+)\s*\)$"
)
NFPM_DEB_ONLY_MODULES_AVAILABLE_PATTERN = (
    r'src: "\./packaging/nfpm/modules-available/mod-markdown\.conf"\n'
    r'\s+dst: "/usr/share/nginx/modules-available/mod-markdown\.conf"\n'
    r"\s+type: config\|noreplace\n"
    r"\s+packager: deb"
)
RPM_REQUIRED_FIELDS = ["Name", "Version", "Requires"]
RPM_REQUIRED_SECTIONS = ["%post", RPM_SECTION_PREUN, "%changelog"]
MODULE_NAME_SURFACES = [
    NFPM_CONFIG,
    RPM_SPEC,
    PROJECT_ROOT / "packaging" / "rpm" / "nginx-markdown-module.spec",
    PROJECT_ROOT / "packaging" / "snippets" / "mod-markdown-for-agents.conf",
    PROJECT_ROOT / "packaging" / "nfpm" / "modules-available" / MODULE_SNIPPET_NAME,
    PROJECT_ROOT / "packaging" / "nfpm" / "modules" / MODULE_SNIPPET_NAME,
    NFPM_POSTINSTALL,
    SMOKE_TEST_BASIC,
    PROJECT_ROOT / "packaging" / "scripts" / "smoke-test-diagnostics.sh",
    PROJECT_ROOT / "tools" / "release" / "gates" / "check_install_layout.sh",
    PROJECT_ROOT / "README.md",
    PROJECT_ROOT / "README_zh-CN.md",
    PROJECT_ROOT / "docs" / "guides" / "PACKAGE_COMPATIBILITY.md",
    PACKAGE_INSTALLATION_DOC,
    RELEASE_PACKAGES_WORKFLOW,
    RELEASE_RPM_WORKFLOW,
]

# NGINX dynamic modules load only through a main-context load_module directive,
# and a RELATIVE path in that directive resolves against the nginx prefix (not
# against --modules-path).  Each package family ships its snippet in the
# directory that family's layout uses, with the directive form that resolves
# there:
#   DEB -> /usr/share/nginx/modules-available (the operator symlinks it into
#          /etc/nginx/modules-enabled/, which Debian's nginx.conf includes at
#          the top level); the snippet uses the absolute modules path because
#          this project installs the .so only in the compiled modules directory.
#   RPM -> /usr/share/nginx/modules, shipped with the directive commented out
#          so no include mechanism can load the module without an operator
#          decision; the relative form resolves through the /etc/nginx/modules
#          symlink nginx.org packages ship.
NFPM_RPM_ONLY_MODULES_PATTERN = (
    r'src: "\./packaging/nfpm/modules/mod-markdown\.conf"\n'
    r'\s+dst: "/usr/share/nginx/modules/mod-markdown\.conf"\n'
    r"\s+type: config\|noreplace\n"
    r"\s+packager: rpm"
)
DEB_MODULE_SNIPPET = (
    PROJECT_ROOT / "packaging" / "nfpm" / "modules-available" / MODULE_SNIPPET_NAME
)
RPM_MODULE_SNIPPET = PROJECT_ROOT / "packaging" / "nfpm" / "modules" / MODULE_SNIPPET_NAME

# Snippet paths shared by the RPM spec checks.
SNIPPET_INSTALL_SOURCE = f"packaging/nfpm/modules/{MODULE_SNIPPET_NAME}"
SNIPPET_INSTALL_DESTINATION = (
    "%{buildroot}/usr/share/nginx/modules/" + MODULE_SNIPPET_NAME
)
# load_module with a RELATIVE path is resolved against the NGINX prefix, not
# against --modules-path.  Debian/Ubuntu distribution packages populate the
# prefix-relative directory as well (which is why their snippets use the
# relative form), but this project ships the module only in the compiled
# modules directory — so the DEB snippet must use the absolute path.  nginx.org
# packages ship /etc/nginx/modules as a symlink to their modules directory, so
# the relative form is correct for the RPM snippet.
MODULE_SNIPPET_DEB_LOAD_LINE = (
    "load_module /usr/lib/nginx/modules/ngx_http_markdown_filter_module.so;"
)
MODULE_SNIPPET_RPM_LOAD_LINE = (
    "load_module modules/ngx_http_markdown_filter_module.so;"
)
MODULE_SNIPPET_INACTIVE_LOAD_LINE = f"#{MODULE_SNIPPET_RPM_LOAD_LINE}"

# A dynamic module only loads into a core binary built with a matching configure
# signature.  Official nginx.org binaries (and every distribution package this
# project targets) build with --with-compat, which relaxes that check to the
# module API version — so a release module MUST be configured with
# --with-compat or the package installs cleanly and then fails to load with
# "module ... is not binary compatible".
WITH_COMPAT_BUILD_SURFACES = [
    RELEASE_PACKAGES_WORKFLOW,
    RELEASE_RPM_WORKFLOW,
    PROJECT_ROOT / "tools" / "build_release" / DOCKERFILE_GLIBC,
    PROJECT_ROOT / "tools" / "build_release" / DOCKERFILE_MUSL,
]
WITH_COMPAT_FLAG = "--with-compat"
RELEASE_VERSION_SURFACES = [
    RELEASE_PACKAGES_WORKFLOW,
    RELEASE_RPM_WORKFLOW,
    *RELEASE_DOCKERFILES,
]
RELEASE_ARTIFACT_SNIPPETS = {
    RELEASE_PACKAGES_WORKFLOW: [
        "name: pkg-deb-${{ matrix.nginx_version }}-${{ matrix.arch }}",
        "name: pkg-rpm-${{ matrix.nginx_version }}-${{ matrix.arch }}",
        "name: pkg-${{ matrix.format }}-${{ matrix.nginx_version }}-${{ matrix.arch }}",
    ],
    RELEASE_RPM_WORKFLOW: [
        "name: pkg-rpm-${{ matrix.os }}-${{ matrix.arch }}-${{ matrix.nginx_channel }}",
    ],

}
ARCH_RUNNER_SNIPPET = (
    "runs-on: ${{ matrix.arch == 'arm64' && 'ubuntu-24.04-arm' || "
    "'ubuntu-24.04' }}"
)
STANDALONE_CONTAINER_BASH_SHELL = "defaults:\n      run:\n        shell: bash"
STANDALONE_RPM_PREREMOVE_RENDER_SNIPPET = '          mkdir -p "${RUNNER_TEMP:-/tmp}/markdown-render"\n          packaging/nfpm/scripts/render-nfpm-config.sh \\\n            packaging/nfpm/scripts/preremove.sh \\\n            "${RUNNER_TEMP:-/tmp}/markdown-render/preremove.sh" \\\n            "${NGINX_VERSION}"\n          cp "${RUNNER_TEMP:-/tmp}/markdown-render/preremove.sh" "/tmp/${TARBALL_DIR}/preremove.sh"'
STANDALONE_RPM_WORKFLOW_SNIPPETS = [
    "INPUT_VERSION: ${{ inputs.version }}",
    "NGINX_VERSION: ${{ steps.nginx_version.outputs.version }}",
    # The legacy workflow cannot map a prerelease onto RPM metadata, so it must
    # ask the shared validator for the stable-only contract.
    './packaging/scripts/validate-version.sh --stable-only "$INPUT_VERSION"',
    f'PKG_NAME="{CANONICAL_PACKAGE_NAME}"',
    "docs/guides/INSTALL.md",
    "docs/guides/PACKAGE_INSTALLATION.md",
    "docs/guides/PACKAGE_COMPATIBILITY.md",
    "packaging/nfpm/scripts/render-nfpm-config.sh",
    '"/tmp/${TARBALL_DIR}/preremove.sh"',
    STANDALONE_RPM_PREREMOVE_RENDER_SNIPPET,
    '--define "nginx_version ${NGINX_VERSION}"',
    "tools/release/gates/check_install_layout.sh dist/*.rpm",
]
STANDALONE_VERSION_FORBIDDEN_SNIPPETS = [
    './packaging/scripts/validate-version.sh "${{ inputs.version }}"',
]
STANDALONE_RPM_WORKFLOW_FORBIDDEN_SNIPPETS = [
    'cp packaging/nfpm/scripts/preremove.sh "/tmp/${TARBALL_DIR}/"',
]
RELEASE_CHECKSUM_SIGNING_SECURITY_SNIPPETS = [
    "integrity-signature:",
    "needs: [integrity-checksums, release-gate, official-docker-release-gate, fuzz-qualification]",
    "environment: release-signing",
    "name: Preflight - validate GPG secrets",
    "GPG_PRIVATE_KEY: ${{ secrets.GPG_PRIVATE_KEY }}",
    "GPG_PASSPHRASE: ${{ secrets.GPG_PASSPHRASE }}",
    "GPG_KEY_ID: ${{ secrets.GPG_KEY_ID }}",
    "name: Checkout",
    "ref: ${{ github.sha }}",
    "persist-credentials: false",
    "name: Download SHA256SUMS",
    "name: checksums",
    'name: GPG sign SHA256SUMS',
    './packaging/scripts/gpg-sign-checksums.sh artifacts/SHA256SUMS "${GPG_KEY_ID}"',
    "name: Upload SHA256SUMS.asc",
    "name: checksums-signature",
    "path: artifacts/SHA256SUMS.asc",
    "if-no-files-found: error",
]
RELEASE_CHECKSUM_SIGNING_FORBIDDEN_SNIPPETS = [
    "ref: ${{ inputs.version }}",
    "ref: ${{ github.ref }}",
]
RELEASE_GATE_ENVIRONMENT_SECURITY_SNIPPETS = [
    (
        "name",
        "    environment:\n"
        "      name: ${{ github.event_name == 'push' && github.ref_type == 'tag' "
        "&& 'release-signing' || 'release-preview' }}",
    ),
    (
        "candidate-sha",
        "      - name: Verify tag SHA is main CI-approved\n"
        "        if: github.event_name == 'push' && github.ref_type == 'tag'",
    ),
    (
        "tag-protection",
        "      - name: Verify release tag protection\n"
        "        if: github.event_name == 'push' && github.ref_type == 'tag'",
    ),
]
STANDALONE_RPM_SPEC_SNIPPETS = [
    f"Name:           {CANONICAL_PACKAGE_NAME}",
    "Requires:       nginx-r%{nginx_version}",
    "Requires:       nginx >= %{nginx_version}",
    "Source0:        %{name}-%{version}.tar.gz",
    f"%setup -q -n {CANONICAL_PACKAGE_NAME}-%{{version}}",
    "# No-op: release-rpm.yml packages a prebuilt dynamic module.",
    "PATH=/usr/sbin:/usr/bin:/sbin:/bin",
    "NGINX_BIN=/usr/sbin/nginx",
    "SED_BIN=/usr/bin/sed",
    'if [ -x "$NGINX_BIN" ]; then',
    '"$NGINX_BIN" -v 2>&1 | "$SED_BIN" -n',
    "install -m 0644 ngx_http_markdown_filter_module.so",
    "/usr/lib64/nginx/modules/ngx_http_markdown_filter_module.so",
]
STANDALONE_RPM_SPEC_FORBIDDEN_SNIPPETS = [
    "command -v nginx",
    "$(nginx -v 2>&1 | sed ",
]
FORBIDDEN_NAKED_EXACT_NGINX_DEPS = [
    "Requires:       nginx = %{nginx_version}",
]
SMOKE_RPM_REPO_SNIPPETS = [
    "detect_rpm_repo_baseurl()",
    "nginx_repo_channel()",
    "amzn)",
    "packages/%samzn/",
    "almalinux|centos|rocky|rhel)",
    "packages/%scentos/",
]
SMOKE_RPM_INSTALL_SNIPPETS = [
    'dnf install -y "${PACKAGE_FILE}"',
    'yum install -y "${PACKAGE_FILE}"',
]
SMOKE_REMOVAL_LIFECYCLE_SNIPPETS = [
    "remove_module_package()",
    "run_package_removal_lifecycle()",
    '"$NGINX_BIN" -t -c "$config_path"',
    "Package removal unexpectedly succeeded while the module was loaded",
    "Package removal lifecycle passed",
]
GATE3_LOCAL_ARCH_SNIPPETS = [
    'pkg_pattern="*_${ARCH}.deb"',
    'pkg_pattern="*-1.${RPM_ARCH}.rpm"',
    'find "$dist_dir" -name "$pkg_pattern"',
]
NFPM_POSTINSTALL_SNIPPETS = [
    "configure|1|2)",
    "abort-upgrade|abort-remove|abort-deconfigure)",
    'info "postinstall called with unknown argument: $ACTION"',
    "/usr/share/doc/nginx-markdown-for-agents/README.md",
    "exit 0",
]
NFPM_POSTINSTALL_FORBIDDEN_SNIPPETS = [
    "/usr/share/doc/nginx-module-markdown-for-agents/README.md",
]
NFPM_PREREMOVE_SNIPPETS = [
    "remove|0)",
    "upgrade|1|deconfigure|failed-upgrade|abort-upgrade|abort-remove|abort-deconfigure)",
    "nginx_candidate=\"$(command -v nginx",
    "-T 2>&1",
    r"ngx_http_markdown_filter_module\.so",
    "Remove that directive, run 'nginx -t', then retry package removal.",
    "No NGINX configuration was modified automatically.",
    'FORCE_REMOVE_SENTINEL="/etc/nginx/markdown-module-force-remove"',
    "no trailing newline",
    "printf '%s' '${FORCE_REMOVE_TOKEN}' | sudo tee '${FORCE_REMOVE_SENTINEL}' >/dev/null",
    "forced removal acknowledged",
]
RPM_FORCE_REMOVE_INSTRUCTION_SNIPPETS = [
    "printf '%s' 'nginx-markdown-module force-remove v1'",
    "sudo tee /etc/nginx/markdown-module-force-remove >/dev/null",
]
RPM_PREUN_SNIPPETS = [
    RPM_SECTION_PREUN,
    "if [ \"$1\" -eq 0 ]; then",
    "/bin/bash /usr/libexec/nginx-markdown-for-agents/preremove.sh remove",
    "install -m 0755 preremove.sh",
    "/usr/libexec/nginx-markdown-for-agents/preremove.sh",
]
RELEASE_BUILD_GLIBC_SNIPPETS = {
    RELEASE_PACKAGES_WORKFLOW: ["container: almalinux@sha256:"],
    PROJECT_ROOT / "tools" / "build_release" / DOCKERFILE_GLIBC: [
        "AlmaLinux 9 manifest",
        "ARG OS_BASE=almalinux@sha256:",
        "dnf install -y",
        "install-verified-rustup.sh",
        "--toolchain none",
        "COPY rust-toolchain.toml /src/rust-toolchain.toml",
        "rustup toolchain install",
    ],
    PROJECT_ROOT / "tools" / "build_release" / DOCKERFILE_MUSL: [
        "install-verified-rustup.sh",
        "--libc musl",
        "--toolchain none",
        "COPY rust-toolchain.toml /src/rust-toolchain.toml",
        "rustup toolchain install",
    ],
}

RELEASE_RUST_BUILD_INVARIANTS = [
    "RUST_TARGET",
    'rustup target add "${RUST_TARGET}"',
    'cargo build --release --locked --target "${RUST_TARGET}"',
    '--features "${RUST_FEATURES}"',
    "--config profile.release.lto=false",
    "target/${RUST_TARGET}/release/libnginx_markdown_converter.a",
    "markdown_streaming_new_with_code",
    "markdown_decompress_bounded",
]

# These wrapper symbols are not part of the current FFI contract. Match them
# as complete identifiers so active replacements cannot satisfy or trip the
# wrong check.
RETIRED_RELEASE_FFI_SYMBOLS = [
    "markdown_streaming_new",
    "markdown_streaming_free",
    "markdown_incremental_new",
    "markdown_incremental_new_with_code",
    "markdown_incremental_feed",
    "markdown_incremental_finalize",
    "markdown_incremental_free",
]

_CHECK_CHECKSUMS_EXISTS = "checksums:exists"

PACKAGE_DOC_REQUIRED_SNIPPETS = {
    INSTALLATION_DOC: [
        "## 4.2 Primary: Linux Package Artifacts",
        "**Tier: Primary** (release gate)",
        "Package Installation Guide](PACKAGE_INSTALLATION.md)",
        CANONICAL_MODULE_SO,
    ],
    PACKAGE_INSTALLATION_DOC: [
        "GitHub Releases are the current distribution channel",
        "The project plans public APT/YUM repositories but has not launched them yet",
        CANONICAL_PACKAGE_NAME,
        CANONICAL_MODULE_SO,
        "SHA256SUMS",
    ],
    PACKAGE_DISTRIBUTION_DOC: [
        "GitHub Releases",
        "Active for published release artifacts",
        "The project intentionally tracks APT/YUM repository publishing as a future",
    ],
    GPG_KEY_MANAGEMENT_DOC: [
        "Public APT/YUM repositories are not available yet",
        "GPG key publication for repository metadata applies to future self-hosted",
        "PACKAGE_INSTALLATION.md",
    ],
}

PACKAGE_DOC_FORBIDDEN_SNIPPETS = [
    "sudo apt-get install nginx-module-markdown",
    "sudo yum install nginx-module-markdown",
    "sudo apt-get install nginx-markdown-module",
    "sudo yum install nginx-markdown-module",
    "APT_REPO_URL",
    "YUM_REPO_URL",
]


class ValidationResult:
    """Accumulates PASS/FAIL results for reporting."""

    def __init__(self) -> None:
        self.results: list[tuple[str, str, str]] = []

    def pass_(self, check_id: str, message: str) -> None:
        self.results.append(("PASS", check_id, message))

    def fail(self, check_id: str, message: str) -> None:
        self.results.append(("FAIL", check_id, message))

    @property
    def has_failures(self) -> bool:
        return any(s == "FAIL" for s, _, _ in self.results)


def _is_within_project(path: Path) -> bool:
    """Return True if resolved path is within PROJECT_ROOT."""
    try:
        path.resolve().relative_to(PROJECT_ROOT.resolve())
        return True
    except ValueError:
        return False


def read_safe(path: Path) -> str:
    """Read file content safely, returning empty string if missing."""
    resolved = path.resolve()
    if not _is_within_project(path):
        return ""
    return resolved.read_text(encoding="utf-8") if resolved.is_file() else ""


def _check_snippets(
    content: str, snippets: list[str], prefix: str, label: str,
    result: ValidationResult,
) -> None:
    """Check that content contains all required snippets."""
    for snippet in snippets:
        sid = f"{prefix}:{snippet[:24]}"
        if snippet in content:
            result.pass_(sid, f"{label} contains {snippet}")
        else:
            result.fail(sid, f"{label} missing {snippet}")


def _check_forbidden_snippets(
    content: str, snippets: list[str], prefix: str, label: str,
    result: ValidationResult,
) -> None:
    """Check that unsafe or retired snippets are absent."""
    for snippet in snippets:
        sid = f"{prefix}:forbid:{snippet[:24]}"
        if snippet in content:
            result.fail(sid, f"{label} must not contain {snippet}")
        else:
            result.pass_(sid, f"{label} omits {snippet}")


def _check_container_bash_shell(
    content: str, prefix: str, result: ValidationResult
) -> None:
    """Check that a container job with bashisms sets defaults.run.shell: bash."""
    has_bashism = "[[" in content or "{BUILD,RPMS,SOURCES,SPECS,SRPMS}" in content
    if "container:" not in content or not has_bashism:
        return
    if STANDALONE_CONTAINER_BASH_SHELL in content:
        result.pass_(
            f"{prefix}:container-shell",
            "container job uses bash for run steps",
        )
    else:
        result.fail(
            f"{prefix}:container-shell",
            "container job with bashisms must set defaults.run.shell: bash",
        )


def _split_deb_epoch(version: str) -> tuple[int, str]:
    """Split an optional numeric Debian epoch from the rest of the version."""
    if ":" in version:
        epoch, _, rest = version.partition(":")
        return int(epoch), rest
    return 0, version


def _split_deb_revision(version: str) -> tuple[str, str]:
    """Split an upstream part into (upstream, debian-revision)."""
    if "-" in version:
        upstream_part, _, debian_part = version.rpartition("-")
        return upstream_part, debian_part
    return version, ""


def _debian_char_order(char: str | None) -> tuple[int, int]:
    """Return the ordering of one non-digit Debian version character.

    Debian puts ``~`` before every other character, then the end of a part,
    then ASCII letters, and finally other characters in ASCII order.  The
    end marker is needed while comparing a non-digit run against a digit run.
    """
    if char == "~":
        return (0, 0)
    if char is None:
        return (1, 0)
    if ("A" <= char <= "Z") or ("a" <= char <= "z"):
        return (2, ord(char))
    return (3, ord(char))


def _compare_debian_non_digit_runs(
    left: str,
    right: str,
    left_index: int,
    right_index: int,
) -> tuple[int, int, int]:
    """Compare non-digit runs and return the updated positions."""
    while True:
        left_char = _debian_non_digit_at(left, left_index)
        right_char = _debian_non_digit_at(right, right_index)
        if left_char is None and right_char is None:
            return 0, left_index, right_index

        comparison = _compare_debian_non_digit_chars(left_char, right_char)
        if comparison:
            return comparison, left_index, right_index
        if left_char is not None:
            left_index += 1
        if right_char is not None:
            right_index += 1


def _debian_non_digit_at(value: str, index: int) -> str | None:
    """Return a non-digit character at an index, or the run boundary."""
    if index >= len(value) or value[index].isdigit():
        return None
    return value[index]


def _compare_debian_non_digit_chars(
    left_char: str | None,
    right_char: str | None,
) -> int:
    """Compare one pair of non-digit characters."""
    left_order = _debian_char_order(left_char)
    right_order = _debian_char_order(right_char)
    return (left_order > right_order) - (left_order < right_order)


def _consume_debian_digits(value: str, index: int) -> int:
    """Return the position immediately after a digit run."""
    while index < len(value) and value[index].isdigit():
        index += 1
    return index


def _compare_debian_digit_runs(
    left: str,
    right: str,
    left_index: int,
    right_index: int,
) -> tuple[int, int, int]:
    """Compare digit runs, ignoring leading zeroes, and return positions."""
    left_start = left_index
    right_start = right_index
    left_index = _consume_debian_digits(left, left_index)
    right_index = _consume_debian_digits(right, right_index)

    left_digits = left[left_start:left_index].lstrip("0")
    right_digits = right[right_start:right_index].lstrip("0")
    if len(left_digits) < len(right_digits):
        return -1, left_index, right_index
    if len(left_digits) > len(right_digits):
        return 1, left_index, right_index
    if left_digits < right_digits:
        return -1, left_index, right_index
    if left_digits > right_digits:
        return 1, left_index, right_index
    return 0, left_index, right_index


def _compare_debian_part(left: str, right: str) -> int:
    """Compare an upstream or Debian revision part per Debian policy."""
    left_index = 0
    right_index = 0

    while True:
        comparison, left_index, right_index = _compare_debian_non_digit_runs(
            left, right, left_index, right_index
        )
        if comparison:
            return comparison

        comparison, left_index, right_index = _compare_debian_digit_runs(
            left, right, left_index, right_index
        )
        if comparison:
            return comparison

        if left_index == len(left) and right_index == len(right):
            return 0


def _compare_debian_versions(left: str, right: str) -> int:
    """Compare complete Debian versions, including epoch and revision."""
    left_epoch, left_rest = _split_deb_epoch(left)
    right_epoch, right_rest = _split_deb_epoch(right)
    if left_epoch < right_epoch:
        return -1
    if left_epoch > right_epoch:
        return 1

    left_upstream, left_revision = _split_deb_revision(left_rest)
    right_upstream, right_revision = _split_deb_revision(right_rest)
    upstream_order = _compare_debian_part(left_upstream, right_upstream)
    if upstream_order:
        return upstream_order
    return _compare_debian_part(left_revision, right_revision)


def _dpkg_version_satisfies(candidate: str, relation: str, target: str) -> bool:
    """Evaluate a Debian dependency relation with dpkg-compatible ordering."""
    cmp = _compare_debian_versions(candidate, target)
    return {
        "<=": cmp <= 0,
        ">=": cmp >= 0,
        "<<": cmp < 0,
        ">>": cmp > 0,
        "=": cmp == 0,
        "<": cmp < 0,
        ">": cmp > 0,
    }[relation]


def _validate_nfpm_deb_interval_version(
    version: str,
    floor_value: str,
    ceil_value: str,
) -> list[str]:
    """Validate the dependency interval and probes for one matrix version."""
    if not _NGINX_UPSTREAM_VERSION_RE.match(version):
        return [f"release-matrix version {version!r} is not an upstream X.Y.Z version"]

    pinned = floor_value.replace("${NGINX_VERSION}", version)
    ceil = ceil_value.replace("${NGINX_VERSION_CEIL}", _next_patch_version(version))
    if not _NGINX_UPSTREAM_VERSION_RE.match(pinned):
        return [
            f"floor version {floor_value!r} for {version} is not an upstream X.Y.Z version"
        ]

    expected_ceil = _next_patch_version(pinned)
    if ceil != expected_ceil:
        return [
            f"ceiling {ceil_value!r} for {version} does not equal the pinned "
            f"version's next patch ({expected_ceil})"
        ]

    major, minor, patch = (int(part) for part in version.split("."))
    if patch:
        previous = f"{major}.{minor}.{patch - 1}"
    elif minor:
        previous = f"{major}.{minor - 1}.999"
    else:
        previous = f"{max(major - 1, 0)}.999.999"
    next_minor = f"{major}.{minor + 1}.0"
    probes = [
        (version, True, "pinned upstream version satisfies"),
        (f"{version}-1~bookworm", True, "distro revision satisfies"),
        (ceil, False, "next patch must not satisfy"),
        (
            f"{ceil}-1~bookworm",
            False,
            "next patch with distro revision must not satisfy",
        ),
        (next_minor, False, "newer minor must not satisfy"),
        (previous, False, "previous release must not satisfy"),
    ]

    errors: list[str] = []
    for candidate, expected, label in probes:
        in_interval = _dpkg_version_satisfies_interval(candidate, pinned, ceil)
        if in_interval != expected:
            errors.append(
                f"version {candidate} unexpectedly "
                f"{'satisfies' if in_interval else 'does not satisfy'} the "
                f"interval [{pinned}, {ceil}) for {version} "
                f"(expected {expected}: {label})"
            )
    return errors


def _deb_depends_entry(line: str) -> str | None:
    """Return the dependency when a line is a depends list entry."""
    if not line.strip().startswith("- "):
        return None
    match = _DEB_DEP_LINE_RE.match(line)
    if not match:
        return None
    return match.group(1).strip()


def _advance_deb_depends_state(
    line: str,
    in_deb: bool,
    deb_indent: int,
    in_depends: bool,
) -> tuple[bool, int, bool, str | None]:
    """Advance the nfpm deb: depends state machine for one line.

    Returns (in_deb, deb_indent, in_depends, dep) where dep is the
    extracted dependency when the line is a depends list entry.
    """
    indent_len = len(line) - len(line.lstrip(" \t"))
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return in_deb, deb_indent, in_depends, None
    if stripped == "deb:" or stripped.startswith("deb: "):
        return True, indent_len, False, None
    if in_deb:
        # A key at the same indent as deb: (or shallower) starts the
        # next overrides sibling (rpm:) or leaves overrides entirely;
        # both end the deb block and must not leak its depends.
        if indent_len <= deb_indent:
            return False, deb_indent, False, None
        # A depends key opens the DEB collection (nfpm nests it under
        # deb:, so it is always deeper-indented than the deb: key).
        if stripped.startswith("depends:"):
            return in_deb, deb_indent, True, None
    if in_depends:
        dep = _deb_depends_entry(line)
        if dep is not None:
            return in_deb, deb_indent, in_depends, dep
        if stripped and not stripped.startswith("-"):
            return in_deb, deb_indent, False, None
    return in_deb, deb_indent, in_depends, None


def _parse_nfpm_deb_depends(content: str) -> list[str]:
    """Extract the DEB `depends` entries of the deb: overrides block."""
    depends: list[str] = []
    in_deb = False
    deb_indent = 0
    in_depends = False
    for line in content.splitlines():
        in_deb, deb_indent, in_depends, dep = _advance_deb_depends_state(
            line, in_deb, deb_indent, in_depends,
        )
        if dep is not None:
            depends.append(dep)
    return depends


def _parse_nginx_dep_constraints(depends: list[str]) -> dict[str, str]:
    """Return the nginx relation constraints found in a depends list."""
    constraints: dict[str, str] = {}
    for dep in depends:
        match = _NGINX_DEP_RELATION_RE.match(dep.strip())
        if match:
            constraints[match.group(1)] = match.group(2)
    return constraints


def validate_nfpm_deb_dependency_contract(
    content: str,
    nginx_versions: Iterable[str] | None = None,
) -> tuple[bool, list[str]]:
    """Prove the DEB nginx dependency interval preserves the exact-ABI
    invariant.

    The nFPM DEB overrides must express each release-matrix version as
    `nginx (>= X.Y.Z)` plus `nginx (<< X.Y.Z+1)`.  The check resolves the
    `${NGINX_VERSION}`/`${NGINX_VERSION_CEIL}` placeholders for every
    release-blocking version, then probes each interval the way a package
    solver would:

    * `X.Y.Z` satisfies the interval (the pinned install works);
    * `X.Y.Z-1~distro` satisfies the interval (distro revisions work);
    * `X.Y.Z+1` does NOT satisfy the interval (a plain NGINX patch upgrade
      must force a matching module upgrade);
    * the preceding release does not satisfy the interval (downgrades refuse).
    """
    errors: list[str] = []
    depends = _parse_nfpm_deb_depends(content)
    if not depends:
        return False, ["no DEB depends entries found in the deb overrides block"]

    constraints = _parse_nfpm_deb_depends_constraints(depends)
    if constraints is None:
        return False, ["could not parse the nginx dependency constraints"]

    floor_value = constraints.get(">=")
    ceil_value = constraints.get("<<")
    if floor_value is None or ceil_value is None:
        return (
            False,
            [
                "DEB nginx dependency must use an interval floor (>=) and an "
                f"exclusive ceiling (<<); found relations {sorted(constraints)}"
            ],
        )

    try:
        versions = sorted(
            set(_extract_matrix_versions() if nginx_versions is None else nginx_versions)
        )
    except (RuntimeError, OSError) as exc:
        # A malformed or unreadable release matrix must not crash the
        # whole gate run: record the standard validation failure and let
        # main continue with the remaining validators, exiting through
        # the usual FAIL path.
        return False, [f"release matrix unreadable: {exc}"]
    if not versions:
        return False, ["no release-blocking NGINX versions found in release matrix"]

    for version in versions:
        errors.extend(
            _validate_nfpm_deb_interval_version(version, floor_value, ceil_value)
        )
    return (not errors), errors


def _parse_nfpm_deb_depends_constraints(depends: list[str]) -> dict[str, str] | None:
    """Wrapper kept for symmetry with the other parser helpers."""
    return _parse_nginx_dep_constraints(depends)


def _dpkg_version_satisfies_interval(
    candidate: str, floor: str, ceil: str
) -> bool:
    return _dpkg_version_satisfies(candidate, ">=", floor) and _dpkg_version_satisfies(
        candidate, "<<", ceil
    )


def _next_patch_version(version: str) -> str:
    major, minor, patch = version.split(".")
    return f"{major}.{minor}.{int(patch) + 1}"


def validate_nfpm_config(result: ValidationResult) -> None:
    """Validate the nFPM config used by release-packages.yml."""
    check_id = "nfpm:exists"
    content = read_safe(NFPM_CONFIG)
    if not content:
        result.fail(check_id, "packaging/nfpm/nfpm.yaml not found")
        return
    result.pass_(check_id, "packaging/nfpm/nfpm.yaml exists")

    for snippet in NFPM_REQUIRED_SNIPPETS:
        sid = f"nfpm:contains:{snippet[:24]}"
        if snippet in content:
            result.pass_(sid, f"nFPM config contains {snippet}")
        else:
            result.fail(sid, f"nFPM config missing {snippet}")
    deb_ok, deb_errors = validate_nfpm_deb_dependency_contract(content)
    if deb_ok:
        result.pass_(
            "nfpm:deb-dependency-interval",
            "DEB nginx dependency interval preserves the exact NGINX ABI "
            "(pinned version and distro revisions satisfy; next patch and "
            "older versions do not)",
        )
    else:
        for error in deb_errors:
            result.fail("nfpm:deb-dependency-interval", error)
    if re.search(NFPM_DEB_ONLY_MODULES_AVAILABLE_PATTERN, content):
        result.pass_(
            "nfpm:modules-available:deb-only",
            "modules-available snippet is packaged only for DEB",
        )
    else:
        result.fail(
            "nfpm:modules-available:deb-only",
            "modules-available snippet must be limited to packager: deb",
        )
    if re.search(NFPM_RPM_ONLY_MODULES_PATTERN, content):
        result.pass_(
            "nfpm:modules:rpm-only",
            "module snippet is packaged at the RPM-family path for RPM only",
        )
    else:
        result.fail(
            "nfpm:modules:rpm-only",
            "RPM packages must ship the module snippet at "
            f"/usr/share/nginx/modules/{MODULE_SNIPPET_NAME} with packager: rpm",
        )


def _spec_installs_snippet(install_body: str) -> bool:
    """True when one install command ships the snippet to its packaged path.

    The command is parsed (options and inline comments removed) and the
    destination must be the operand that receives the file, so a comment or a
    trailing argument cannot stand in for the real destination.
    """
    for tokens, guarded in _shell_commands(install_body):
        if guarded or Path(tokens[0]).name != "install":
            continue
        sources, destination = _parse_install_operands(tokens[1:])
        if (
            SNIPPET_INSTALL_SOURCE in sources
            and destination == SNIPPET_INSTALL_DESTINATION
        ):
            return True
    return False


def validate_rpm_spec_snippet(result: ValidationResult) -> None:
    """The RPM spec must install and ship the module loader snippet.

    The nFPM entry alone is not enough: the spec-driven RPM build ships its own
    file list, so an omission there drops the snippet from that artifact.
    """
    spec = read_safe(RPM_SPEC)
    if not spec:
        result.fail("rpm:modules:snippet", f"{RPM_SPEC} not found")
    else:
        install_body = _spec_section(spec, RPM_SECTION_INSTALL)
        files_body = _spec_section(spec, "%files")
        install_ok = _spec_installs_snippet(install_body)
        destination_ok = True
        files_ok = re.search(
            r"^%config\(noreplace\) /usr/share/nginx/modules/mod-markdown\.conf$",
            files_body,
            re.MULTILINE,
        )
        if install_ok and destination_ok:
            result.pass_(
                "rpm:modules:install",
                "the RPM spec %install installs the module snippet from "
                f"packaging/nfpm/modules/{MODULE_SNIPPET_NAME} into "
                "%{buildroot}/usr/share/nginx/modules/",
            )
        else:
            result.fail(
                "rpm:modules:install",
                "the RPM spec %install section must install packaging/nfpm/"
                f"modules/{MODULE_SNIPPET_NAME} into "
                "%{buildroot}/usr/share/nginx/modules/",
            )
        if files_ok:
            result.pass_(
                "rpm:modules:files",
                "the RPM spec %files section ships the snippet as "
                "%config(noreplace)",
            )
        else:
            result.fail(
                "rpm:modules:files",
                "the RPM spec %files section must list "
                f"%config(noreplace) /usr/share/nginx/modules/{MODULE_SNIPPET_NAME}",
            )


def validate_rpm_spec(result: ValidationResult) -> None:
    """Validate the RPM spec file exists and has required sections."""
    check_id = "rpm:exists"
    content = read_safe(RPM_SPEC)
    if not content:
        result.fail(check_id, "packaging/rpm/SPECS/nginx-module-markdown.spec not found")
        return
    result.pass_(check_id, "RPM spec file exists")

    for field in RPM_REQUIRED_FIELDS:
        fid = f"rpm:field:{field}"
        pattern = rf"^{re.escape(field)}:"
        if re.search(pattern, content, re.MULTILINE):
            result.pass_(fid, f"{field} field present")
        else:
            result.fail(fid, f"{field} field missing from RPM spec")

    for section in RPM_REQUIRED_SECTIONS:
        sid = f"rpm:section:{section}"
        if section in content:
            result.pass_(sid, f"{section} section present")
        else:
            result.fail(sid, f"{section} section missing from RPM spec")


def validate_nginx_dependency_constraints(result: ValidationResult) -> None:
    """Reject naked exact RPM dependencies without the nginx.org epoch prefix.

    RPM requires the epoch prefix (1:) to disambiguate nginx.org package
    epochs across minor branches; a naked `nginx = %{nginx_version}`
    resolves against whatever epoch the local distro's nginx carries and
    is therefore not a reliable exact pin.  Debian package revisions vary by
    distribution, so nFPM uses a target-version lower bound there while the
    version-bound preinstall script enforces the exact NGINX version.
    """
    for path in (NFPM_CONFIG, RPM_SPEC):
        rel = path.relative_to(PROJECT_ROOT)
        content = read_safe(path)
        if not content:
            result.fail(f"nginx-dep:exists:{rel}", f"{rel} not found")
            continue
        for snippet in FORBIDDEN_NAKED_EXACT_NGINX_DEPS:
            sid = f"nginx-dep:not-exact:{rel}:{snippet[:12]}"
            if snippet in content:
                result.fail(
                    sid,
                    f"{rel} uses naked exact dependency {snippet}",
                )
            else:
                result.pass_(
                    sid,
                    f"{rel} does not use naked exact dependency {snippet}",
                )


def validate_module_filename_consistency(result: ValidationResult) -> None:
    """Ensure active package surfaces use the canonical NGINX module filename."""
    for path in MODULE_NAME_SURFACES:
        rel = path.relative_to(PROJECT_ROOT)
        content = read_safe(path)
        if not content:
            result.fail(f"module-name:exists:{rel}", f"{rel} not found")
            continue
        if LEGACY_MODULE_SO in content:
            result.fail(
                f"module-name:legacy:{rel}",
                f"{rel} still references {LEGACY_MODULE_SO}",
            )
        elif CANONICAL_MODULE_SO in content:
            result.pass_(
                f"module-name:canonical:{rel}",
                f"{rel} uses {CANONICAL_MODULE_SO}",
            )
        else:
            result.fail(
                f"module-name:missing:{rel}",
                f"{rel} does not reference {CANONICAL_MODULE_SO}",
            )


def _logical_lines(content: str) -> list[str]:
    """Return complete logical lines (comments kept, continuations joined)."""
    lines: list[str] = []
    buffer = ""
    for raw in content.splitlines():
        line = raw.rstrip("\r")
        # A trailing backslash continues a command, never a comment: joining a
        # comment with the following line would hide that line from the checks.
        if line.endswith("\\") and not line.lstrip().startswith("#"):
            buffer += line[:-1] + " "
            continue
        lines.append((buffer + line).rstrip())
        buffer = ""
    if buffer:
        lines.append(buffer.rstrip())
    return lines


# RPM section headers, so a %files entry such as `%config(noreplace) ...` is
# not mistaken for the start of a new section.
RPM_SECTIONS = frozenset(
    {
        "%prep",
        "%build",
        RPM_SECTION_INSTALL,
        "%check",
        "%files",
        "%changelog",
        "%pre",
        "%post",
        RPM_SECTION_PREUN,
        "%postun",
        "%pretrans",
        "%posttrans",
        "%clean",
        "%description",
        "%generate_buildrequires",
        "%sourcelist",
        "%patchlist",
    }
)


def _spec_section(content: str, section: str) -> str:
    """Return the body of one RPM ``%section`` (empty when absent)."""
    body: list[str] = []
    inside = False
    for line in content.splitlines():
        first = line.strip().split()[0] if line.strip() else ""
        if first in RPM_SECTIONS or first.startswith("%package"):
            inside = first == section
            continue
        if inside:
            body.append(line)
    return "\n".join(body)


def _check_snippet_load_form(
    result: ValidationResult,
    family: str,
    rel: str,
    content: str,
    expected_line: str,
    ships_active: bool,
) -> None:
    """The snippet must load the module with the form its family resolves."""
    check_id = f"snippet:{family}:load-module-form"
    # Match a COMPLETE logical line: a substring hit inside a comment (for
    # example prose quoting the directive) must not satisfy the contract.
    live = [
        line.strip()
        for line in _logical_lines(content)
        if line.strip() and not line.lstrip().startswith("#")
    ]
    commented = [
        line.strip()
        for line in _logical_lines(content)
        if line.lstrip().startswith("#") and line.lstrip()[1:].strip() != ""
    ]
    if expected_line in live and expected_line not in commented:
        result.pass_(
            check_id,
            f"{rel} uses the load_module form that resolves on {family}",
        )
    elif f"#{expected_line}" in commented and expected_line not in live and not ships_active:
        result.pass_(
            check_id,
            f"{rel} ships the loader directive as a complete commented line",
        )
    else:
        result.fail(
            check_id,
            f"{rel} must load the module with '{expected_line}' as a complete "
            "line (live for DEB, commented for RPM)",
        )


def _check_snippet_guidance(
    result: ValidationResult, family: str, rel: str, content: str
) -> None:
    """The snippet must tell the operator where load_module belongs."""
    check_id = f"snippet:{family}:main-context-guidance"
    lowered = content.lower()
    if "main context" in lowered and "top level" in lowered:
        result.pass_(
            check_id,
            f"{rel} tells the operator load_module belongs at the top level "
            "(main context) of nginx.conf",
        )
    else:
        result.fail(
            check_id,
            f"{rel} must document that load_module belongs in the main "
            "context (top level of nginx.conf, before events/http)",
        )


def _check_snippet_directives(
    result: ValidationResult, family: str, rel: str, content: str, expected_line: str
) -> None:
    """A loader snippet carries no active directive besides load_module."""
    check_id = f"snippet:{family}:only-load-module-directive"
    # Reject every live (non-comment, non-blank) line except the loader
    # directive itself — block-form directives such as `http {` do not end in a
    # semicolon and would slip past a semicolon-only scan.
    live_lines = [
        line.strip()
        for line in content.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    unexpected = [item for item in live_lines if item != expected_line]
    if unexpected:
        result.fail(
            check_id,
            f"{rel} must only carry the load_module directive; found "
            f"{unexpected} (conversion directives belong to the operator's "
            "location blocks)",
        )
    else:
        result.pass_(
            check_id,
            f"{rel} carries no active directives besides load_module",
        )


def _check_snippet_opt_in(
    result: ValidationResult,
    family: str,
    rel: str,
    content: str,
    expected_line: str,
    ships_active: bool,
) -> None:
    """No include mechanism may load the module without an operator decision."""
    check_id = f"snippet:{family}:opt-in-loading"
    # Any uncommented loader directive counts as active, at any indentation:
    # a snippet carrying both the commented form and an indented live directive
    # would otherwise pass as opt-in.
    logical = [line.strip() for line in _logical_lines(content)]
    active_line = any(
        line == expected_line for line in logical if not line.startswith("#")
    )
    inactive_line = f"#{expected_line}"
    if ships_active and active_line:
        result.pass_(
            check_id,
            f"{rel} ships the active directive activated by an explicit "
            "operator symlink",
        )
    elif not ships_active and inactive_line in logical and not active_line:
        result.pass_(
            check_id,
            f"{rel} ships the directive commented out so no include mechanism "
            "can load it without an operator decision",
        )
    elif ships_active:
        result.fail(
            check_id,
            f"{rel} must ship the active load_module directive for the "
            "symlink-based activation flow",
        )
    else:
        result.fail(
            check_id,
            f"{rel} must keep load_module commented out: an active directive "
            "could be loaded by an include mechanism without an operator "
            "decision",
        )


# A shell variable reference to the staging tree, but not a longer name such as
# $NOT_TARBALL_DIR: the reference must end at a non-identifier character.
TARBALL_MARKER_PATTERN = re.compile(
    r"(?:^|/)(\$\{TARBALL_DIR\}|\$TARBALL_DIR)(?=/|$)"
)


_SIMPLE_VARIABLE_PATTERN = re.compile(r"\$([^\W\d]\w*)", re.ASCII)


def _normalize_shell_path(text: str) -> str:
    """Collapse ``$NAME`` and ``${NAME}`` so equivalent references compare equal."""
    return _SIMPLE_VARIABLE_PATTERN.sub(r"${\1}", text)


# install(1) options that consume the following token as their argument.
_INSTALL_VALUE_OPTIONS = frozenset(
    {
        "-m",
        "--mode",
        "-o",
        "--owner",
        "-g",
        "--group",
        "-t",
        "--target-directory",
        "-S",
        "--suffix",
    }
)


def _strip_inline_comment(tokens: list[str]) -> list[str]:
    """Drop the tokens that follow an inline shell comment marker."""
    for index, token in enumerate(tokens):
        if token.startswith("#"):
            return tokens[:index]
    return tokens


def _parse_install_operands(tokens: list[str]) -> tuple[list[str], str | None]:
    """Return (sources, destination) for an install(1) argument list.

    install(1) reads ``install [OPTION]... SOURCE... DEST``; with ``-t DIR`` the
    destination is the option argument and every operand is a source.  The
    destination is reported separately so a caller can require it to be the
    operand that actually receives the file.
    """
    index = 0
    target_directory = False
    while index < len(tokens) and tokens[index].startswith("-"):
        option = tokens[index]
        index += 1
        # ``--option=value`` carries its value inside the same token.
        name, separator, _ = option.partition("=")
        if separator:
            if name == "--target-directory":
                target_directory = True
            continue
        if option in _INSTALL_VALUE_OPTIONS:
            if option in ("-t", "--target-directory"):
                target_directory = True
            index += 1
    operands = [token.strip('"').strip("'") for token in tokens[index:]]
    if target_directory:
        return operands, None
    if len(operands) < 2:
        return [], None
    return operands[:-1], operands[-1]


# A workflow step starts a fresh shell in the checkout directory.
_STEP_BOUNDARY_PATTERN = re.compile(r"^\s*-\s|^\s*run:")

# A function definition opens a group whose body does not run until the
# function is called, so its commands are never a live install.
_FUNCTION_DEFINITION = re.compile(r"^([^\W\d]\w*)\s*\(\s*\)$", re.ASCII)
_SEPARATOR_TOKENS = (";", "&&", "||")
_SEPARATOR_SPLIT = re.compile(r"(&&|\|\||;)")

# Tokens that prefix a command without being the command itself.
_COMMAND_PREFIXES = frozenset({"(", "{", "!"})
_GUARD_OPENERS = frozenset({"if", "while", "until", "for", "case"})
_GUARD_CLOSERS = frozenset({"fi", "done", "esac"})
_SHELL_KEYWORDS = frozenset(
    {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for"}
)


def _strip_guard_keywords(
    tokens: list[str], pending_guard: bool
) -> tuple[list[str], bool, int]:
    """Strip leading shell keywords and report guard state and depth change.

    Keywords are read positionally, so a word such as ``fi`` used as an
    argument is not mistaken for a guard boundary, while a definition written as
    ``f() { if false; then ...; fi; }`` still opens a group whose body does not
    run.
    """
    depth_delta = 0
    while tokens:
        head = tokens[0]
        if head in _GUARD_OPENERS or head == "function":
            depth_delta += 1
            pending_guard = True
        elif head in _GUARD_CLOSERS or head == "}":
            depth_delta -= 1
        elif _FUNCTION_DEFINITION.match(head) or head in _SHELL_KEYWORDS or head in _COMMAND_PREFIXES:
            # A definition skeleton, a connective such as `then`, or a prefix
            # such as `(` and `{`: step over it and keep reading, because a
            # guard may follow on the same command.
            pass
        else:
            break
        tokens = tokens[1:]
    return tokens, pending_guard, depth_delta


def _line_commands(line: str) -> list[tuple[list[str], bool]]:
    """Return (tokens, follows_conditional_operator) for each command on a line.

    The line comment is removed FIRST, because everything after an unquoted ``#``
    belongs to the comment, separators and installs included.  Separators are
    then honored even when they are glued to the previous word.
    """
    commands: list[tuple[list[str], bool]] = []
    current: list[str] = []
    separator_guard = False
    for token in _strip_inline_comment(line.split()):
        for piece in _SEPARATOR_SPLIT.split(token):
            if piece in _SEPARATOR_TOKENS:
                if current:
                    commands.append((current, separator_guard))
                    current = []
                separator_guard = piece in ("&&", "||")
                continue
            if piece:
                current.append(piece)
    if current:
        commands.append((current, separator_guard))
    return commands


def _function_definition(tokens: list[str]) -> str | None:
    """Return the function name when these tokens open a definition.

    The parentheses may be written apart from the name (``stage ()``) and the
    opening brace may follow on the same line.
    """
    if not tokens:
        return None
    single = _FUNCTION_DEFINITION.match(tokens[0])
    if single:
        return single.group(1)
    joined = " ".join(tokens[:3])
    spaced = re.match(r"^([^\W\d]\w*)\s*\(\s*\)", joined, re.ASCII)
    return spaced.group(1) if spaced else None


def _is_definition_line(name: str | None, tokens: list[str]) -> bool:
    """True when these tokens are only a function definition, which runs nothing."""
    if name is None:
        return False
    return all(set(token) <= set("(){") for token in tokens[1:])


def _scan_shell_commands(body: str) -> list[tuple[list[str], bool]]:
    """Return (tokens, guarded) for every command in a shell body.

    A command counts as guarded when a shell guard wraps it or when it appears
    after a function definition, because that body is never proven to run:
    modelling call liveness, scopes, and brace nesting in a static check produced
    more wrong verdicts than it prevented (each model accepted a shape it should
    have rejected, or rejected one it should have accepted).  The repository's
    packaging surfaces install their files from the top level, so the rule costs
    them nothing, and a spec that hides its install inside a function body is
    rejected loudly instead of being trusted.
    """
    commands: list[tuple[list[str], bool]] = []
    guard_depth = 0
    inside_function = False
    for line in _logical_lines(body):
        pending_guard = guard_depth > 0
        for tokens, separator_guard in _line_commands(line):
            definition = _function_definition(tokens)
            pending_guard = pending_guard or separator_guard
            tokens, pending_guard, depth_delta = _strip_guard_keywords(
                tokens, pending_guard
            )
            if definition:
                inside_function = True
            if tokens and not _is_definition_line(definition, tokens):
                commands.append(
                    (tokens, pending_guard or guard_depth > 0 or inside_function)
                )
            guard_depth = max(0, guard_depth + depth_delta)
            pending_guard = False
    return commands


def _shell_commands(body: str) -> list[tuple[list[str], bool]]:
    """Return (tokens, guarded) for every command in a shell body."""
    return _scan_shell_commands(body)


def _spec_install_sources(spec: str) -> list[str]:
    """Return the source paths of every install command in %install.

    Parsed deterministically (no pattern matching) so that a hostile spec cannot
    trigger backtracking and so that quoted paths, continuation lines, and
    option arguments stay unambiguous.
    """
    body = _spec_section(spec, RPM_SECTION_INSTALL)
    sources: list[str] = []
    for tokens, _guarded in _shell_commands(body):
        if Path(tokens[0]).name != "install":
            continue
        for source in _parse_install_operands(tokens[1:])[0]:
            if source.startswith(("/", "%{buildroot}")):
                continue
            sources.append(source)
    return sources


# Commands that copy a file into the rpmbuild tree.  A staging proof must come
# from one of these, so a mention of the tarball directory inside another
# command (rm, echo, chmod, a shell test) cannot satisfy the contract.
_STAGING_COMMANDS = frozenset({"cp", "install", "mv", "rsync"})


def _is_literal_operand(raw_token: str) -> bool:
    """True when the shell would pass this operand through without expanding it.

    A single-quoted operand and a backslash-escaped ``$`` both suppress the
    variable expansion that would make the operand point at the staging tree.
    """
    return raw_token.startswith("'") or "\\$" in raw_token


def _unquote_operand(raw_token: str) -> str:
    """Drop the double quotes the shell would remove from an operand."""
    return raw_token.strip('"')


def _normalize_operand(raw_token: str) -> str | None:
    """Return a repository-relative operand, or None when it cannot be one.

    Absolute and parent-relative operands never name a path inside the
    repository, and only one explicit ``./`` prefix is removed so that a name
    such as ``.foo`` keeps its leading dot.
    """
    operand = _unquote_operand(raw_token)
    if operand.startswith(("/", "..")):
        return None
    if "/../" in operand or operand.endswith("/.."):
        return None
    if operand.startswith("./"):
        operand = operand[2:]
    return operand.rstrip("/")


def _destination_matches_source(
    destination: str, source_path: str, staging_roots: set[str] | None = None
) -> bool:
    """True when the staged destination is where the spec expects to find it.

    The destination must keep the file's name and sit either in the tarball root
    (for a spec that names a bare file) or in the directory that mirrors the
    source's repository directory, so a temporary staging directory does not
    stand in for the final path.
    """
    marker = TARBALL_MARKER_PATTERN.search(destination)
    if not marker:
        return False
    prefix = _normalize_shell_path(destination[: marker.start()].strip('"').strip())
    if ".." in prefix.split("/"):
        return False
    # The tarball tree lives directly under the root the workflow creates for it,
    # so a destination naming another directory copies the file where the archive
    # step never looks. A caller that knows the step passes its roots; a direct
    # caller only states that the tree sits under an absolute path.
    if staging_roots is None:
        # A direct caller states the weaker shape: an absolute path or the tree
        # itself.
        if prefix and not prefix.startswith("/"):
            return False
    elif prefix not in staging_roots:
        # The workflow path requires the tree's own root, so an empty prefix
        # only counts when a live command created the tree at the destination.
        return False
    suffix = destination[marker.end() :].strip('"').lstrip("/")
    if ".." in suffix.split("/"):
        return False
    source_name = Path(source_path).name
    source_dir = str(Path(source_path).parent)
    if source_dir == ".":
        return suffix in ("", source_name)
    return suffix in (source_dir, source_dir + "/", f"{source_dir}/{source_name}")


def _names_expected_source(operands: list[str], source_path: str) -> bool:
    """True when one operand names the spec source or its built artifact.

    A spec that names a bare file installs an artifact the workflow builds
    elsewhere, for example build/<module>.so, so the matching basename counts;
    a directory-qualified source must match its repository path.
    """
    for raw in operands:
        if _is_literal_operand(raw):
            continue
        normalized = _normalize_operand(raw)
        if normalized is None:
            continue
        if normalized == source_path:
            return True
        if "/" not in source_path and Path(normalized).name == source_path:
            return True
    return False


def _staged_destination(
    tokens: list[str], source_path: str, staging_roots: set[str] | None = None
) -> str | None:
    """The staged path one command writes, or None when it stages nothing.

    The file must appear as an operand before the operand that references the
    staging tree, that reference must be a real expansion, and the staged path
    must be the one the spec installs.
    """
    if not tokens or Path(tokens[0]).name not in _STAGING_COMMANDS:
        return None
    operands = _command_operands(tokens)
    staged_indexes = [
        index
        for index, raw in enumerate(operands)
        if not _is_literal_operand(raw)
        and _destination_matches_source(_unquote_operand(raw), source_path, staging_roots)
    ]
    if not staged_indexes:
        return None
    if not _names_expected_source(operands[: staged_indexes[0]], source_path):
        return None

    staged = _unquote_operand(operands[staged_indexes[0]]).rstrip("/")

    if Path(staged).name != Path(source_path).name:
        # The command copies into a directory, so the staged file is the source
        # under that directory.
        staged = f"{staged}/{Path(source_path).name}"

    return _normalize_shell_path(staged)


def _is_staging_command(
    tokens: list[str], source_path: str, staging_roots: set[str] | None = None
) -> bool:
    """True when one command copies ``source_path`` into the tarball tree."""
    return _staged_destination(tokens, source_path, staging_roots) is not None


def _removal_takes_staged(operand: str, staged_path: str) -> bool:
    """Whether a removal operand takes the staged file away."""
    target = _normalize_shell_path(staged_path).rstrip("/")
    # The shell drops `"` anywhere in a word, so a quoted prefix glued to a glob
    # (`"/tmp/${TARBALL_DIR}/"*`) is one path ending in `*`.
    removed = _normalize_shell_path(operand).replace('"', "").rstrip("/")

    if removed.endswith("/*"):
        # A glob removal that clears a directory takes everything inside it.
        removed = removed[:-2].rstrip("/")

    if target == removed or target.startswith(removed + "/"):
        return True

    marker = TARBALL_MARKER_PATTERN.search(removed)

    if marker is None or removed[marker.end():].strip("/") != "":
        # A removal inside the tree, or of something unrelated, takes only what
        # the operand names.
        return False

    # The whole tree goes, so anything staged inside it goes too.
    tree_prefix = removed[: marker.start()].rstrip("/")
    return not tree_prefix or target.startswith(tree_prefix + "/")


def _apply_removal(
    tokens: list[str], roots: set[str], staged: str | None, first_only: bool = False
) -> tuple[set[str], str | None]:
    """Retire the roots and the staged path one removal command takes away."""
    operands = _expanding_operands(tokens)

    if first_only:
        operands = operands[:1]

    for operand in operands:
        roots = _roots_removed_by_operand(operand, roots)
        if staged is not None and _removal_takes_staged(operand, staged):
            staged = None

    return roots, staged


_FOLDED_RUN = re.compile(r"^(\s*)run:\s*>\s*$")


def _split_workflow_steps(workflow: str) -> list[str]:
    """Return the shell body of each workflow step.

    Every step runs in its own shell, so directory and function state do not
    carry across the boundary.
    """
    if any(_FOLDED_RUN.match(line) for line in _logical_lines(workflow)):
        # A folded scalar (`run: >`) is not modelled: YAML rejoins its lines, and
        # a check that reads them separately accepts commands the shell never
        # runs.  The repository's workflows use `run: |`, so an unverifiable
        # folded step fails the gate instead of passing on a guess.
        return []
    steps: list[str] = []
    current: list[str] = []
    for line in _logical_lines(workflow):
        if _STEP_BOUNDARY_PATTERN.match(line) and current:
            steps.append("\n".join(current))
            current = []
        current.append(line)
    if current:
        steps.append("\n".join(current))
    return steps


def _staging_roots_in_command(tokens: list[str]) -> set[str]:
    """Roots one ``mkdir`` command creates for the tarball tree.

    The root is the text before the marker, or the empty string when the
    command creates the tree itself.  A guarded command never runs, so it
    records nothing.
    """
    if not tokens:
        return set()

    recursive = _creates_the_whole_chain(tokens)

    if recursive is None:
        return set()

    roots: set[str] = set()

    for operand in _expanding_operands(tokens):
        root = _tree_root_in(operand, recursive)
        if root is not None:
            roots.add(root)

    return roots


def _creates_the_whole_chain(tokens: list[str]) -> bool | None:
    """Whether the command creates every directory leading to its operand.

    `mkdir -p` (including bundled forms such as `-pv`) and `install -d` build the
    whole chain; a plain `mkdir` creates only its last component.  Returns None
    for a command that creates nothing.
    """
    name = Path(tokens[0]).name

    if name == "mkdir":
        return _has_parents_flag(tokens)

    if name == "install":
        return any(
            token in ("-d", "--directory")
            for token in tokens[1:]
            if token.startswith("-")
        )

    return None


def _command_operands(tokens: list[str]) -> list[str]:
    """The operands of a command, with their quoting preserved.

    Quoting is preserved so a caller can tell a real expansion from a literal
    reference the shell would pass through unchanged.
    """
    return [token for token in tokens[1:] if not token.startswith("-")]


def _expanding_operands(tokens: list[str]) -> list[str]:
    """The operands whose shell references really expand."""
    return [
        _unquote_operand(raw)
        for raw in _command_operands(tokens)
        if not _is_literal_operand(raw)
    ]


def _tree_root_in(operand: str, recursive: bool) -> str | None:
    """The tree root one operand places, or None when it places none.

    A plain `mkdir` creates its last component, so the tree itself must be the
    operand's last component for the command to vouch for it.
    """
    marker = TARBALL_MARKER_PATTERN.search(operand)

    if marker is None:
        return None

    if not recursive and operand[marker.end():].strip("/") != "":
        return None

    return _normalize_shell_path(operand[: marker.start()].rstrip("/"))


def _has_parents_flag(tokens: list[str]) -> bool:
    """Whether a command carries ``mkdir``'s parent-creating flag.

    The flag may be standalone, spelled out, or bundled with other short
    options such as ``-pv``.
    """
    for token in tokens[1:]:
        if token == "--parents":
            return True
        if token.startswith("-") and not token.startswith("--") and "p" in token[1:]:
            return True
    return False


def _removes_directories(tokens: list[str]) -> bool:
    """Whether an ``rm`` command carries a recursive flag."""
    return any(
        (token.startswith("-") and "r" in token[1:].lower())
        or token == "--recursive"
        for token in tokens[1:]
    )


def _roots_after_removal(tokens: list[str], roots: set[str]) -> set[str]:
    """The roots a live removal command leaves behind.

    A removal of the tarball tree, of a parent directory, or of the tree itself
    retires the roots it covers, so a later copy cannot be proven against a root
    that no longer exists.  Unrelated roots are kept.
    """
    name = Path(tokens[0]).name

    if name == "rm" and not _removes_directories(tokens):
        # A plain rm cannot take a directory away.
        return roots

    if name not in ("rm", "rmdir", "mv"):
        return roots

    operands = _expanding_operands(tokens)
    if name == "mv":
        # Moving a directory away leaves the source path without it; the
        # destination is not assumed to create anything.
        operands = operands[:1]

    for operand in operands:
        roots = _roots_removed_by_operand(operand, roots)

    return roots


def _roots_removed_by_operand(operand: str, roots: set[str]) -> set[str]:
    """The roots one removal operand takes away."""
    marker = TARBALL_MARKER_PATTERN.search(operand)

    if marker is not None:
        if operand[marker.end():].strip("/") != "":
            # The command removes a child of the tree, so the tree itself
            # survives and the roots that place it stay valid.
            return roots

        # Removing the tree itself retires the root that places it there.
        parent = _normalize_shell_path(operand[: marker.start()].rstrip("/"))
        return {root for root in roots if root not in ("", parent)}

    path = _normalize_shell_path(operand.rstrip("/"))
    return {
        root
        for root in roots
        if root != path and not root.startswith(path + "/")
    }


def _step_stages_into_tarball(step: str, source_path: str) -> bool:
    """Whether one step stages the source against a root it created first.

    Roots exist from the command that creates them until the end of the step, so
    a copy only proves staging against a root an earlier live command created.
    """
    staging_roots: set[str] = set()
    staged: str | None = None
    directory_changed = False

    for tokens, guarded in _shell_commands(step):
        name = Path(tokens[0]).name

        if name in ("cd", "pushd"):
            # A guarded change may or may not run: assume it does, because a
            # missed change would let a relative path pass as staged.
            directory_changed = True
            continue

        if guarded or directory_changed:
            continue

        if name in ("mkdir", "install"):
            staging_roots |= _staging_roots_in_command(tokens)
            continue

        destination = _staged_destination(tokens, source_path, staging_roots)

        if destination is not None:
            staged = destination

        if name in ("rm", "rmdir", "mv"):
            staging_roots, staged = _apply_removal(
                tokens, staging_roots, staged, first_only=(name == "mv")
            )

    # The staged file counts only if it is still there when the step ends.
    return staged is not None


def _workflow_stages_into_tarball(workflow: str, source: str) -> bool:
    """Return True when a live workflow command copies ``source`` into the tarball.

    Only an unguarded command proves staging, and within one step a ``cd``
    invalidates the relative repository paths that follow it.
    """
    source_path = source[2:] if source.startswith("./") else source
    return any(
        _step_stages_into_tarball(step, source_path)
        for step in _split_workflow_steps(workflow)
    )


def validate_rpm_spec_sources_are_staged(result: ValidationResult) -> None:
    """Every file the RPM spec installs must reach the rpmbuild tarball.

    rpmbuild builds from the source tarball that release-rpm.yml assembles, not
    from the repository checkout: a spec line that installs a path the workflow
    never copies fails the release build, and only at release time.  Cross-check
    the spec's %install sources against the workflow's tarball staging commands.
    """
    spec = read_safe(RPM_SPEC)
    workflow = read_safe(RELEASE_RPM_WORKFLOW)
    if not spec:
        result.fail("rpm-spec-sources:spec-missing", f"{RPM_SPEC} not found")
        return
    if not workflow:
        result.fail(
            "rpm-spec-sources:workflow-missing", f"{RELEASE_RPM_WORKFLOW} not found"
        )
        return

    sources = _spec_install_sources(spec)
    if not sources:
        result.fail(
            "rpm-spec-sources:none-parsed",
            "no install sources parsed from the RPM spec %install section "
            "(parser or spec shape changed)",
        )
        return

    for source in sources:
        check_id = f"rpm-spec-sources:{Path(source).name}"
        if _workflow_stages_into_tarball(workflow, source):
            result.pass_(
                check_id,
                f"release-rpm.yml copies {source} into the rpmbuild tarball",
            )
        else:
            result.fail(
                check_id,
                f"the RPM spec installs {source}, but release-rpm.yml never "
                "copies it into the rpmbuild source tarball",
            )


def _dynamic_module_configure_invocations(content: str) -> list[str]:
    """Return joined shell commands that configure a dynamic module build.

    Shell line continuations are joined first so a configure invocation split
    across several lines is examined as one command; comment lines are dropped
    so a commented flag cannot satisfy the check.
    """
    joined: list[str] = []
    buffer = ""
    for raw in content.splitlines():
        line = raw.rstrip()
        stripped = line.lstrip()
        if not buffer and stripped.startswith("#"):
            continue
        if line.endswith("\\"):
            buffer += line[:-1] + " "
            continue
        candidate = buffer + line
        buffer = ""
        if "--add-dynamic-module" in candidate:
            joined.append(candidate)
    if buffer and "--add-dynamic-module" in buffer:
        joined.append(buffer)
    return joined


def validate_module_build_compat(result: ValidationResult) -> None:
    """Every module build surface must configure with ``--with-compat``.

    nginx refuses to load a dynamic module whose configure signature differs
    from the core binary (``module ... is not binary compatible``).
    ``--with-compat`` reduces that signature to the dynamic-module API version,
    which is what lets the release artifacts load into nginx.org and
    distribution binaries.  Dropping the flag still builds and packages
    successfully, so the failure only appears on a target host — hence this
    static guard on every build surface.
    """
    for path in WITH_COMPAT_BUILD_SURFACES:
        rel = path.relative_to(PROJECT_ROOT)
        content = read_safe(path)
        check_id = f"build-compat:{rel}"
        if not content:
            result.fail(check_id, f"{rel} not found")
            continue
        invocations = _dynamic_module_configure_invocations(content)
        if not invocations:
            result.fail(
                check_id,
                f"{rel} has no --add-dynamic-module configure invocation to "
                "check (parser or build shape changed)",
            )
            continue
        missing = [line for line in invocations if WITH_COMPAT_FLAG not in line]
        if missing:
            result.fail(
                check_id,
                f"{rel} builds the dynamic module without {WITH_COMPAT_FLAG}: "
                f"{missing[0].strip()} — the artifact will not load into an "
                "nginx.org/distribution binary",
            )
        else:
            result.pass_(
                check_id,
                f"{rel} configures every module build with {WITH_COMPAT_FLAG}",
            )


def validate_module_snippet_best_practices(result: ValidationResult) -> None:
    """Check the shipped module snippets follow NGINX dynamic-module practice.

    NGINX documents that a dynamic module is loaded with a ``load_module``
    directive in the MAIN context (top level of nginx.conf, before the events
    and http blocks).  A relative path there is resolved against the NGINX
    prefix — not against --modules-path — so the snippet must use the form
    that resolves on its own family: DEB ships the module only in
    /usr/lib/nginx/modules (absolute path), while nginx.org RPM packages ship
    /etc/nginx/modules as a symlink to their modules directory (relative
    form).  The snippets must also document that main-context placement, carry
    no configuration directives, and never load the module silently.
    """
    expectations = (
        ("deb", DEB_MODULE_SNIPPET, True, MODULE_SNIPPET_DEB_LOAD_LINE),
        ("rpm", RPM_MODULE_SNIPPET, False, MODULE_SNIPPET_RPM_LOAD_LINE),
    )
    for family, path, ships_active, expected_line in expectations:
        rel = path.relative_to(PROJECT_ROOT)
        content = read_safe(path)
        if not content:
            result.fail(f"snippet:{family}:exists", f"{rel} not found")
            continue
        result.pass_(f"snippet:{family}:exists", f"{rel} present")
        _check_snippet_load_form(
            result, family, str(rel), content, expected_line, ships_active
        )
        _check_snippet_guidance(result, family, str(rel), content)
        _check_snippet_directives(result, family, str(rel), content, expected_line)
        _check_snippet_opt_in(
            result, family, str(rel), content, expected_line, ships_active
        )


def checksum_identifiers() -> set[str]:
    """Return checked-in checksum identifiers from packaging/checksums.sha256."""
    if not CHECKSUMS_FILE.exists():
        return set()
    content = read_safe(CHECKSUMS_FILE)
    identifiers: set[str] = set()
    for line in content.splitlines():
        if match := re.match(r"^[0-9a-f]{64}\s+(\S+)$", line.strip()):
            identifiers.add(match[1])
    return identifiers


def _iter_quote_aware(text: str):
    """Yield (index, char) for non-quote characters, tracking escape state.

    Quote characters themselves are consumed but never yielded, so callers
    see only the literal content between matching quotes.
    """
    quote: str | None = None
    escaped = False

    for index, char in enumerate(text):
        if escaped:
            yield index, char
            escaped = False
            continue

        if quote:
            if quote == '"' and char == "\\":
                escaped = True
                continue
            if char == quote:
                quote = None
                continue
            yield index, char
            continue

        if char in {"'", '"'}:
            quote = char
            continue

        yield index, char


def _advance_comment_quote_state(
    char: str, quote: str | None, escaped: bool
) -> tuple[str | None, bool, bool]:
    """Return the quote state and whether a character is quoted syntax."""
    if escaped:
        return quote, False, True
    if quote:
        if quote == '"' and char == "\\":
            return quote, True, True
        if char == quote:
            return None, False, True
        return quote, False, True
    if char in {"'", '"'}:
        return char, False, True
    return None, False, False


def _strip_unquoted_comment(line: str) -> str:
    """Strip inline comments while preserving # inside quoted strings."""
    quote: str | None = None
    escaped = False

    for index, char in enumerate(line):
        quote, escaped, quoted = _advance_comment_quote_state(
            char, quote, escaped)
        if quoted:
            continue
        if char == "#":
            return line[:index]

    return line


def _contains_make_build_command(content: str) -> bool:
    """Return True when content contains an active ``make build`` command line.

    Detects common variants:
      - ``make build``
      - ``make -j4 build``
      - ``cd src && make build``
      - ``gmake build``
      - ``%make_build build`` (RPM macro style)

    Does not match when make appears as an argument to another command
    (e.g. ``echo make build``).
    """
    for raw_line in content.splitlines():
        line = _strip_unquoted_comment(raw_line).strip()
        if not line:
            continue
        if _line_has_make_build(line):
            return True

    return False


def _line_has_make_build(line: str) -> bool:
    """Check if a single line contains a make build command."""
    shell_operators = {"&&", "||", ";", "|"}

    segments: list[list[str]] = [[]]
    for token in line.split():
        if token in shell_operators:
            segments.append([])
        else:
            segments[-1].append(token)

    return any(
        _segment_is_make_build(segment)
        for segment in segments
        if segment
    )


def _segment_is_make_build(segment: list[str]) -> bool:
    """Return True if a command segment is a make invocation with 'build' target."""
    cmd_token = segment[0]
    return "build" in segment[1:] if _is_make_token(cmd_token) else False


def _is_make_token(token: str) -> bool:
    """Return True if token looks like a make invocation.

    Accepts exact commands (make, gmake) and RPM-style macros (%make, %make_build, etc.).
    Does not match unrelated commands that happen to contain 'make' (cmake, automake).
    """
    return bool(
        re.match(r"^(?:make|gmake|%make\S*)$", token, re.IGNORECASE)
    )


def _unquote(value: str) -> str:
    """Trim whitespace, an optional trailing comma, and matching quotes."""
    value = value.strip().rstrip(",").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _is_nginx_version(value: str) -> bool:
    """Return True for strict number.number.number versions."""
    parts = value.split(".")
    return len(parts) == 3 and all(part.isdigit() for part in parts)


def _split_inline_list(value: str) -> list[str]:
    """Split a one-line YAML-style list without regex."""
    items: list[str] = []
    current: list[str] = []

    for _index, char in _iter_quote_aware(value):
        if char == ",":
            items.append("".join(current).strip())
            current = []
        else:
            current.append(char)

    if current:
        items.append("".join(current).strip())

    return items


def _extract_nginx_assignment_value(line: str) -> str | None:
    """Extract shell/Dockerfile-style NGINX_VERSION assignment value."""
    prefix = _NGINX_VERSION_ASSIGNMENT

    if line.startswith(prefix):
        return line[len(prefix):].strip()

    if line.startswith("ARG "):
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[1].startswith(prefix):
            return parts[1][len(prefix):].strip()

    return None


def _extract_yaml_array_versions(value: str) -> set[str]:
    """Extract versions from a YAML-style inline array value."""
    versions: set[str] = set()
    closing_bracket = value.find("]")
    if closing_bracket == -1:
        return versions
    for item in _split_inline_list(value[1:closing_bracket]):
        version = _unquote(item)
        if _is_nginx_version(version):
            versions.add(version)
    return versions


def _current_matrix_entry_version(entry: dict[str, object]) -> str | None:
    """Return the NGINX version for a current-schema release package entry."""
    if entry.get("support_tier") != "supported":
        return None
    if entry.get("libc") != "glibc":
        return None
    if entry.get("release_blocking") is not True:
        return None

    version = entry.get("nginx_version")
    return version if isinstance(version, str) and _is_nginx_version(version) else None


def _legacy_matrix_entry_version(entry: dict[str, object]) -> str | None:
    """Return the NGINX version for a legacy-schema release package entry."""
    if entry.get("support_tier") != "full":
        return None
    if entry.get("os_type") != "glibc":
        return None

    version = entry.get("nginx")
    return version if isinstance(version, str) and _is_nginx_version(version) else None


def _extract_matrix_entry_versions(
    entries: Iterable[dict[str, object]],
    version_from_entry: Callable[[dict[str, object]], str | None],
) -> set[str]:
    """Extract valid NGINX versions from release matrix entries."""
    versions: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise RuntimeError(
                "Malformed release matrix: entries must be objects, "
                f"got {type(entry).__name__}"
            )
        version = version_from_entry(entry)
        if version is not None:
            versions.add(version)
    return versions


def _extract_matrix_versions() -> set[str]:
    """Extract NGINX versions from the release matrix JSON file."""
    versions: set[str] = set()
    if not RELEASE_MATRIX.exists():
        return versions
    try:
        data = json.loads(read_safe(RELEASE_MATRIX))
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Malformed release matrix at {RELEASE_MATRIX}: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError(
            f"Malformed release matrix at {RELEASE_MATRIX}: "
            f"top-level JSON value is {type(data).__name__}, expected object"
        )
    for key in ("entries", "matrix"):
        value = data.get(key, [])
        if not isinstance(value, list):
            raise RuntimeError(
                f"Malformed release matrix at {RELEASE_MATRIX}: "
                f"{key} must be a list, got {type(value).__name__}"
            )
    versions.update(
        _extract_matrix_entry_versions(
            data.get("entries", []),
            _current_matrix_entry_version,
        )
    )
    versions.update(
        _extract_matrix_entry_versions(
            data.get("matrix", []),
            _legacy_matrix_entry_version,
        )
    )
    return versions


def _extract_line_versions(line: str) -> set[str]:
    """Extract NGINX versions from a single configuration line."""
    versions: set[str] = set()
    if line.startswith("nginx_version:"):
        value = line[len("nginx_version:"):].strip()
        if value.startswith("["):
            versions.update(_extract_yaml_array_versions(value))
        return versions

    assignment_value = _extract_nginx_assignment_value(line)
    if assignment_value is not None:
        version = _unquote(assignment_value)
        if _is_nginx_version(version):
            versions.add(version)
    return versions


def extract_nginx_versions(content: str) -> set[str]:
    """Extract NGINX source versions from active release configuration."""
    versions: set[str] = set()

    if "tools/release-matrix.json" in content:
        # A malformed matrix must not abort version extraction: fall back to the
        # in-file version surfaces so the checksum check still runs, and let the
        # matrix validator report the malformed data as its own failure.
        try:
            versions.update(_extract_matrix_versions())
        except (RuntimeError, OSError, ValueError, KeyError, TypeError):
            # Keep the line-based fallback available for versions declared
            # directly in the file when the matrix cannot be read.
            pass

    for raw_line in content.splitlines():
        line = _strip_unquoted_comment(raw_line).strip()
        if not line:
            continue
        versions.update(_extract_line_versions(line))

    return versions


def validate_release_versions_have_checksums(result: ValidationResult) -> None:
    """Verify active release source versions are present in checksum metadata."""
    if not CHECKSUMS_FILE.exists():
        result.fail(
            _CHECK_CHECKSUMS_EXISTS,
            "packaging/checksums.sha256 not found",
        )
        return
    identifiers = checksum_identifiers()
    if not identifiers:
        result.fail(_CHECK_CHECKSUMS_EXISTS, "packaging/checksums.sha256 has no entries")
        return
    result.pass_(_CHECK_CHECKSUMS_EXISTS, "packaging/checksums.sha256 has checksum entries")

    for path in RELEASE_VERSION_SURFACES:
        rel = path.relative_to(PROJECT_ROOT)
        content = read_safe(path)
        if not content:
            result.fail(f"nginx-version:exists:{rel}", f"{rel} not found")
            continue
        versions = extract_nginx_versions(content)
        if not versions:
            result.fail(f"nginx-version:present:{rel}", f"{rel} has no NGINX version")
            continue
        for version in sorted(versions):
            identifier = f"nginx-{version}"
            sid = f"nginx-version:checksum:{rel}:{version}"
            if identifier in identifiers:
                result.pass_(sid, f"{identifier} has a checked-in checksum")
            else:
                result.fail(sid, f"{identifier} missing from packaging/checksums.sha256")


def validate_release_artifact_flow(result: ValidationResult) -> None:
    """Ensure package artifact producers and consumers share one name contract."""
    for path, snippets in RELEASE_ARTIFACT_SNIPPETS.items():
        rel = path.relative_to(PROJECT_ROOT)
        content = read_safe(path)
        if not content:
            result.fail(f"artifact-flow:exists:{rel}", f"{rel} not found")
            continue
        for snippet in snippets:
            sid = f"artifact-flow:{rel}:{snippet[:18]}"
            if snippet in content:
                result.pass_(sid, f"{rel} contains {snippet}")
            else:
                result.fail(sid, f"{rel} missing {snippet}")

    release_packages = read_safe(RELEASE_PACKAGES_WORKFLOW)
    if ARCH_RUNNER_SNIPPET in release_packages:
        result.pass_(
            "smoke-runner:arch",
            "release-packages smoke tests select runner from matrix.arch",
        )
    else:
        result.fail(
            "smoke-runner:arch",
            "release-packages smoke tests must use arch-matched runners",
        )
    _validate_release_gate_environment_security(result)
    _validate_release_checksum_signing_security(result)


def _validate_release_gate_environment_security(result: ValidationResult) -> None:
    """Keep unsigned dispatch rehearsals outside the protected signing env."""
    workflow = read_safe(RELEASE_PACKAGES_WORKFLOW)
    if not workflow:
        result.fail(
            "release-gate-environment:exists",
            "release-packages.yml is required for release-gate environment validation",
        )
        return

    start = workflow.find("\n  release-gate:")
    if start < 0:
        result.fail(
            "release-gate-environment:job",
            "release-packages.yml must define a bounded release-gate job",
        )
        return

    next_job = re.search(r"\n {2}[a-zA-Z0-9_-]+:", workflow[start + 1 :])
    job_end = start + 1 + next_job.start() if next_job is not None else len(workflow)
    job = workflow[start:job_end]
    for check_id, snippet in RELEASE_GATE_ENVIRONMENT_SECURITY_SNIPPETS:
        if snippet in job:
            result.pass_(
                f"release-gate-environment:{check_id}",
                "release-gate uses preview for dispatch and tag-only release checks",
            )
        else:
            result.fail(
                f"release-gate-environment:{check_id}",
                "release-gate environment and tag-check scope must match the release event",
            )


def _validate_release_checksum_signing_security(result: ValidationResult) -> None:
    """Ensure canonical checksum signing binds inputs before using secrets."""
    workflow = read_safe(RELEASE_PACKAGES_WORKFLOW)
    if not workflow:
        result.fail(
            "release-signing-security:exists",
            "release-packages.yml is required for checksum signing validation",
        )
        return

    start = workflow.find("\n  integrity-signature:")
    # Locate the next top-level job key after start (two-space indentation
    # followed by a name and colon) rather than searching specifically for
    # package-artifacts, so the boundary stays correct when the job list
    # changes.  When integrity-signing is the final job, the boundary is
    # the end of the file.
    end = len(workflow)
    for job_match in re.finditer(r"\n {2}[a-zA-Z0-9_-]+:", workflow[start + 1:]):
        candidate = start + 1 + job_match.start()
        if candidate > start:
            end = candidate
            break
    if start == -1:
        result.fail(
            "release-signing-security:job",
            "release-packages.yml must define a bounded integrity-signature job",
        )
        return

    job = workflow[start:end]
    _check_snippets(
        job,
        RELEASE_CHECKSUM_SIGNING_SECURITY_SNIPPETS,
        "release-signing-security",
        "release-packages.yml integrity-signature job",
        result,
    )
    _check_forbidden_snippets(
        job,
        RELEASE_CHECKSUM_SIGNING_FORBIDDEN_SNIPPETS,
        "release-signing-security",
        "release-packages.yml integrity-signature job",
        result,
    )

    preflight_pos = job.find("name: Preflight - validate GPG secrets")
    checkout_pos = job.find("name: Checkout repository")
    if checkout_pos < 0:
        checkout_pos = job.find("name: Checkout")
    sign_pos = job.find("name: GPG sign SHA256SUMS")
    if (
        preflight_pos >= 0
        and checkout_pos >= 0
        and sign_pos >= 0
        and preflight_pos < checkout_pos < sign_pos
    ):
        result.pass_(
            "release-signing-security:secret-order",
            "GPG preflight and trusted checkout precede checksum signing",
        )
    else:
        result.fail(
            "release-signing-security:secret-order",
            "GPG preflight and trusted checkout must precede checksum signing",
        )


def _check_minimum_count(
    content: str, snippet: str, minimum: int, check_id: str, message: str,
    result: ValidationResult,
) -> None:
    """Check that content contains a snippet at least the expected number of times."""
    count = content.count(snippet)
    if count >= minimum:
        result.pass_(check_id, f"{message} ({count}/{minimum})")
    else:
        result.fail(check_id, f"{message} ({count}/{minimum})")


def _validate_standalone_rpm_workflow(result: ValidationResult) -> None:
    """Validate standalone RPM workflow matches canonical package layout."""
    rpm_workflow = read_safe(RELEASE_RPM_WORKFLOW)
    if not rpm_workflow:
        result.fail("standalone-rpm:exists",
                    f"{RELEASE_RPM_WORKFLOW.name} not found")
        return
    _check_container_bash_shell(rpm_workflow, "standalone-rpm", result)
    _check_snippets(
        rpm_workflow, STANDALONE_RPM_WORKFLOW_SNIPPETS, "standalone-rpm-workflow",
        RELEASE_RPM_WORKFLOW.name, result,
    )
    _check_forbidden_snippets(
        rpm_workflow, STANDALONE_VERSION_FORBIDDEN_SNIPPETS,
        "standalone-rpm-workflow", RELEASE_RPM_WORKFLOW.name, result,
    )
    _check_forbidden_snippets(
        rpm_workflow,
        STANDALONE_RPM_WORKFLOW_FORBIDDEN_SNIPPETS,
        "standalone-rpm-workflow",
        RELEASE_RPM_WORKFLOW.name,
        result,
    )


def _validate_standalone_rpm_spec(result: ValidationResult) -> None:
    """Validate standalone RPM spec matches canonical package layout."""
    rpm_spec = read_safe(RPM_SPEC)
    if not rpm_spec:
        result.fail("standalone-rpm-spec:exists", "RPM spec not found")
        return
    _check_snippets(
        rpm_spec, STANDALONE_RPM_SPEC_SNIPPETS, "standalone-rpm-spec",
        "RPM spec", result,
    )
    _check_forbidden_snippets(
        rpm_spec,
        STANDALONE_RPM_SPEC_FORBIDDEN_SNIPPETS,
        "standalone-rpm-spec",
        "RPM spec",
        result,
    )
    if _contains_make_build_command(rpm_spec):
        result.fail(
            "standalone-rpm-spec:no-make-build",
            "prebuilt standalone RPM spec must not run make build",
        )
    else:
        result.pass_(
            "standalone-rpm-spec:no-make-build",
            "prebuilt standalone RPM spec does not run make build",
        )


def validate_standalone_workflow_packaging(result: ValidationResult) -> None:
    """Validate the retained standalone RPM workflow and spec."""
    _validate_standalone_rpm_workflow(result)
    _validate_standalone_rpm_spec(result)


def validate_smoke_test_repo_selection(result: ValidationResult) -> None:
    """Validate RPM smoke tests select nginx.org repos by distro family."""
    content = read_safe(SMOKE_TEST_BASIC)
    if not content:
        result.fail("smoke-repo:exists", f"{SMOKE_TEST_BASIC_NAME} not found")
        return
    _check_snippets(
        content, SMOKE_RPM_REPO_SNIPPETS, "smoke-repo",
        SMOKE_TEST_BASIC_NAME, result,
    )


def validate_smoke_test_rpm_install(result: ValidationResult) -> None:
    """Require RPM smoke tests to resolve local-package dependencies."""
    content = read_safe(SMOKE_TEST_BASIC)
    if not content:
        result.fail(
            "smoke-rpm-install:exists",
            f"{SMOKE_TEST_BASIC_NAME} not found",
        )
        return
    _check_snippets(
        content, SMOKE_RPM_INSTALL_SNIPPETS, "smoke-rpm-install",
        SMOKE_TEST_BASIC_NAME, result,
    )


def validate_smoke_test_removal_lifecycle(result: ValidationResult) -> None:
    """Require package smoke tests to exercise real removal lifecycle guards."""
    content = read_safe(SMOKE_TEST_BASIC)
    if not content:
        result.fail(
            "smoke-removal:exists",
            f"{SMOKE_TEST_BASIC_NAME} not found",
        )
        return
    _check_snippets(
        content,
        SMOKE_REMOVAL_LIFECYCLE_SNIPPETS,
        "smoke-removal",
        SMOKE_TEST_BASIC_NAME,
        result,
    )


def validate_gate3_local_arch_selection(result: ValidationResult) -> None:
    """Validate local Gate 3 smoke selects architecture-matched packages."""
    content = read_safe(GATE3_LOCAL_PACKAGE_SMOKE)
    if not content:
        result.fail("gate3-arch:exists", "gate3_local_package_smoke.sh not found")
        return
    _check_snippets(
        content, GATE3_LOCAL_ARCH_SNIPPETS, "gate3-arch",
        "gate3_local_package_smoke.sh", result,
    )


def validate_nfpm_postinstall_lifecycle(result: ValidationResult) -> None:
    """Validate nFPM postinstall accepts DEB and RPM lifecycle arguments."""
    content = read_safe(NFPM_POSTINSTALL)
    if not content:
        result.fail("nfpm-postinstall:exists", f"{NFPM_POSTINSTALL_NAME} not found")
        return
    _check_snippets(
        content, NFPM_POSTINSTALL_SNIPPETS, "nfpm-postinstall",
        NFPM_POSTINSTALL_NAME, result,
    )
    for snippet in NFPM_POSTINSTALL_FORBIDDEN_SNIPPETS:
        sid = f"nfpm-postinstall-forbidden:{snippet[:24]}"
        if snippet in content:
            result.fail(sid, f"{NFPM_POSTINSTALL_NAME} must not contain {snippet}")
        else:
            result.pass_(sid, f"{NFPM_POSTINSTALL_NAME} omits {snippet}")


def validate_nfpm_preremove_lifecycle(result: ValidationResult) -> None:
    """Require fail-closed removal guards for nFPM and the regression test."""
    content = read_safe(NFPM_PREREMOVE)
    if not content:
        result.fail("nfpm-preremove:exists", "preremove.sh not found")
    else:
        _check_snippets(
            content, NFPM_PREREMOVE_SNIPPETS, "nfpm-preremove",
            "preremove.sh", result,
        )

    guard_test = read_safe(PACKAGE_REMOVAL_GUARD_TEST)
    if not guard_test:
        result.fail(
            "nfpm-preremove:test-exists",
            "test-package-removal-guard.sh not found",
        )
        return
    _check_snippets(
        guard_test,
        [
            "run_case reference remove 1",
            "run_case reference upgrade 0",
            "run_case clear remove 0",
            "run_case unreadable remove 1",
            "content-bound one-shot force-removal sentinel",
            "No NGINX configuration was modified automatically",
            "printf '%s' 'nginx-markdown-module force-remove v1' | sudo tee",
        ],
        "nfpm-preremove:test",
        "test-package-removal-guard.sh",
        result,
    )

    spec = read_safe(RPM_SPEC)
    if not spec:
        result.fail("rpm-preun:exists", "RPM spec not found")
        return
    _check_snippets(spec, RPM_PREUN_SNIPPETS, "rpm-preun", str(RPM_SPEC), result)
    _check_snippets(
        spec,
        RPM_FORCE_REMOVE_INSTRUCTION_SNIPPETS,
        "rpm-preun:force-remove-instruction",
        str(RPM_SPEC),
        result,
    )

    workflow = read_safe(RELEASE_PACKAGES_WORKFLOW)
    if not workflow:
        result.fail(
            "nfpm-preremove:workflow-exists",
            "release-packages.yml not found",
        )
        return
    # The release workflow must render the preremove template exactly like
    # the preinstall template; an unrendered %%TRUSTED_EXEC_PRELUDE%% would
    # ship a preremove script that cannot resolve the trusted nginx
    # executable and therefore fails every removal.
    _check_snippets(
        workflow,
        [
            "render-nfpm-config.sh",
            "packaging/nfpm/scripts/preinstall.sh",
            "packaging/nfpm/scripts/preremove.sh",
            "${NFPM_TMP}/preremove.sh",
        ],
        "nfpm-preremove:workflow-render",
        "release-packages.yml",
        result,
    )


def validate_release_build_glibc_baseline(result: ValidationResult) -> None:
    """Validate release builds use the supported RPM glibc baseline."""
    for path, snippets in RELEASE_BUILD_GLIBC_SNIPPETS.items():
        content = read_safe(path)
        rel = path.relative_to(PROJECT_ROOT)
        if not content:
            result.fail(f"glibc-baseline:exists:{rel}", f"{rel} not found")
            continue
        _check_snippets(
            content, snippets, "glibc-baseline",
            str(rel), result,
        )


def validate_release_rust_build_invariants(result: ValidationResult) -> None:
    """Validate release workflow contains Rust target/feature/symbol invariants.

    Prevents regressions if the release workflow is refactored: the workflow
    must set RUST_TARGET, cross-compile with the correct triple, and verify
    that current streaming/decompression FFI symbols are exported.
    """
    content = read_safe(RELEASE_PACKAGES_WORKFLOW)
    if not content:
        result.fail(
            "rust-build-invariant:exists",
            "release-packages.yml not found",
        )
        return
    for snippet in RELEASE_RUST_BUILD_INVARIANTS:
        sid = f"rust-build-invariant:{snippet[:28]}"
        if snippet in content:
            result.pass_(sid, f"release-packages.yml contains {snippet}")
        else:
            result.fail(sid, f"release-packages.yml missing {snippet}")

    for symbol in RETIRED_RELEASE_FFI_SYMBOLS:
        sid = f"rust-build-invariant:retired:{symbol}"
        pattern = rf"(?<!\w){re.escape(symbol)}(?!\w)"
        if re.search(pattern, content):
            result.fail(
                sid,
                f"release-packages.yml still requires retired FFI symbol {symbol}",
            )
        else:
            result.pass_(
                sid,
                f"release-packages.yml omits retired FFI symbol {symbol}",
            )


def validate_package_installation_docs(result: ValidationResult) -> None:
    """Validate public install docs match the current package channel state."""
    for path, snippets in PACKAGE_DOC_REQUIRED_SNIPPETS.items():
        rel = path.relative_to(PROJECT_ROOT)
        content = read_safe(path)
        if not content:
            result.fail(f"package-docs:exists:{rel}", f"{rel} not found")
            continue

        _check_snippets(content, snippets, f"package-docs:{rel}", str(rel),
                        result)

        for idx, snippet in enumerate(PACKAGE_DOC_FORBIDDEN_SNIPPETS):
            sid = f"package-docs:no-repo-install:{rel}:{idx}"
            if snippet in content:
                result.fail(
                    sid,
                    f"{rel} advertises unpublished repository install: {snippet}",
                )
            else:
                result.pass_(
                    sid,
                    f"{rel} omits unpublished repository install {snippet}",
                )


def print_report(result: ValidationResult) -> None:
    """Print a formatted validation report."""
    print("Package Metadata Validation Report")
    print("=" * 60)
    for status, check_id, message in result.results:
        print(f"  {status:4s}  {check_id:35s}  {message}")
    print()
    p = sum(s == "PASS" for s, _, _ in result.results)
    f = sum(s == "FAIL" for s, _, _ in result.results)
    print(f"Summary: {p} passed, {f} failed")


def main() -> int:
    """CLI entry point for package metadata validation."""
    result = ValidationResult()
    validate_nfpm_config(result)
    validate_rpm_spec(result)
    validate_nginx_dependency_constraints(result)
    validate_module_filename_consistency(result)
    validate_module_snippet_best_practices(result)
    validate_module_build_compat(result)
    validate_rpm_spec_sources_are_staged(result)
    validate_rpm_spec_snippet(result)
    validate_release_versions_have_checksums(result)
    validate_release_artifact_flow(result)
    validate_standalone_workflow_packaging(result)
    validate_smoke_test_repo_selection(result)
    validate_smoke_test_rpm_install(result)
    validate_smoke_test_removal_lifecycle(result)
    validate_gate3_local_arch_selection(result)
    validate_nfpm_postinstall_lifecycle(result)
    validate_nfpm_preremove_lifecycle(result)
    validate_release_build_glibc_baseline(result)
    validate_release_rust_build_invariants(result)
    validate_package_installation_docs(result)
    print_report(result)
    return 1 if result.has_failures else 0


if __name__ == "__main__":
    sys.exit(main())

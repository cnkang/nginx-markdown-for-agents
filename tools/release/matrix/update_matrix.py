#!/usr/bin/env python3
"""Automated nginx release matrix updater.

Scrapes the nginx.org download page, computes the desired matrix state
(respecting ``managed_by: manual`` Pin_Entries), and updates both
``tools/release-matrix.json`` and the Platform Compatibility Matrix table
in ``docs/guides/INSTALLATION.md``.  A machine-readable diff summary is
written to ``matrix-diff.json`` when changes are detected, for consumption
by the GitHub Actions workflow.  The workflow then regenerates the
ABI-bound release-contract projection at
``docs/releases/release-matrix.json`` from the policy matrix.

Exit codes:
    0 — Success (no changes needed, or changes written successfully)
    1 — Error (network failure, parse failure, invalid JSON, missing markers)
    2 — Stale matrix detected (only in ``--check-only`` mode)

Usage:
    python3 tools/release/matrix/update_matrix.py [--dry-run] [--check-only]
"""

from __future__ import annotations


import argparse
import contextlib
import copy
import hashlib
import itertools
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import NoReturn
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.error import URLError

try:
    from .normalize_matrix import (
        MatrixNormalizationError,
        normalize_compatibility_document,
        normalize_compatibility_entries,
        normalize_compatibility_entry,
        normalize_entry_aliases,
        RELEASE_VERSION,
    )
except ImportError:
    from normalize_matrix import (
        MatrixNormalizationError,
        normalize_compatibility_document,
        normalize_compatibility_entries,
        normalize_compatibility_entry,
        normalize_entry_aliases,
        RELEASE_VERSION,
    )

# ---------------------------------------------------------------------------
# Path constants (same pattern as validate_doc_matrix_sync.py)
# ---------------------------------------------------------------------------
SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent.parent.parent
MATRIX_PATH = REPO_ROOT / "tools" / "release-matrix.json"
FEATURE_MANIFEST_PATH = (
    REPO_ROOT / "artifacts" / "release" / RELEASE_VERSION
    / "official-build-feature-manifest.json"
)
ABI_HEADER_PATH = (
    REPO_ROOT / "components" / "rust-converter" / "include"
    / "markdown_converter.h"
)
INSTALL_SCRIPT_PATH = REPO_ROOT / "tools" / "install.sh"
DOC_PATH = REPO_ROOT / "docs" / "guides" / "INSTALLATION.md"
DIFF_PATH = MATRIX_PATH.parent / "matrix-diff.json"

MATRIX_UP_TO_DATE_MESSAGE = "Matrix is up to date — no changes needed."

# ---------------------------------------------------------------------------
# Scraping / version constants
# ---------------------------------------------------------------------------
NGINX_ORG = "nginx.org"
NGINX_DOWNLOAD_URL = "https://nginx.org/en/download.html"
REPO_SLUG = os.environ.get("GITHUB_REPOSITORY", "cnkang/nginx-markdown-for-agents")
GITHUB_API_ACCEPT = "application/vnd.github+json"
NGINX_DOWNLOAD_ALLOWED_HOSTS = {NGINX_ORG}
GITHUB_RELEASE_ALLOWED_HOSTS = {"api.github.com"}

# Supported platform combinations
OS_TYPES = ["glibc", "musl"]
ARCHS = ["x86_64", "aarch64"]
SUPPORT_TIER = "full"

# ---------------------------------------------------------------------------
# Documentation markers
# ---------------------------------------------------------------------------
DOC_MARKER_BEGIN = "<!-- BEGIN AUTO-GENERATED MATRIX -->"
DOC_MARKER_END = "<!-- END AUTO-GENERATED MATRIX -->"
REQUIRED_MATRIX_ENTRY_KEYS = ("nginx", "os_type", "arch")
REQUIRED_KEY_ALIASES = {
    "nginx": ("nginx", "nginx_version"),
    "os_type": ("os_type", "libc", "os"),
    "arch": ("arch",),
}
_CONTROL_CHARS_RE = re.compile(
    r"[\x00-\x1f\x7f]|%(?:0[0-9a-fA-F]|1[0-9a-fA-F]|7[fF])"
)


@dataclass
class MatrixDiff:
    """Result of comparing current vs desired auto-managed matrix entries."""

    added_versions: list[str]
    removed_versions: list[str]
    has_changes: bool
    retained_versions: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Version helpers
# ---------------------------------------------------------------------------


def version_tuple(v: str) -> tuple[int, ...]:
    """Convert a dot-separated version string into a tuple of integer components.

    Parameters:
        v (str): Version string like "X.Y.Z" (e.g., "1.22.0").

    Returns:
        tuple[int, ...]: Integer components of the version suitable for numeric sorting/comparison.
    """
    return tuple(int(p) for p in v.split("."))


def classify_version(version: str) -> str:
    """Classify an NGINX dotted version string as a release track.

    Parameters:
        version (str): NGINX version in dotted form (e.g. "1.22.1").

    Returns:
        str: `"stable"` if the minor version is even, `"mainline"` if the minor version is odd.

    Raises:
        ValueError: If `version` is not dotted as expected or its minor
            component is not an integer.
    """
    parts = version.split(".")
    if len(parts) < 2:
        raise ValueError(f"Invalid nginx version format: {version}")

    try:
        minor = int(parts[1])
    except ValueError as exc:
        raise ValueError(f"Invalid nginx version format: {version}") from exc

    return "stable" if minor % 2 == 0 else "mainline"


def _matrix_error(message: str) -> NoReturn:
    """Print a matrix validation error and exit with code 1."""
    print(message, file=sys.stderr)
    sys.exit(1)


def _entry_has_required_key(entry: dict, required_key: str) -> bool:
    """Return whether an entry contains a required key or accepted alias."""
    aliases = REQUIRED_KEY_ALIASES.get(required_key, (required_key,))
    return any(alias in entry for alias in aliases)


def _missing_required_keys(entry: dict, required_keys: tuple[str, ...]) -> list[str]:
    """List required keys that are missing from the given mapping, preserving the order
    of `required_keys`.

    Handles canonical schema (nginx_version, libc) vs legacy (nginx, os_type).
    """
    return [key for key in required_keys if not _entry_has_required_key(entry, key)]


def _is_canonical_document(data: dict) -> bool:
    """Return whether one matrix document uses the canonical ``entries`` shape."""
    return isinstance(data.get("entries"), list) and "matrix" not in data


def _resolve_repo_write_path(path: Path) -> Path:
    """Resolve a filesystem path to its canonical absolute Path and ensure it is inside
    the repository root.

    Returns:
        Path: The resolved absolute path guaranteed to reside within the repository root.

    Raises:
        ValueError: If the resolved path would be outside the repository root.
    """
    resolved_path = os.path.realpath(path)
    repo_root = os.path.realpath(REPO_ROOT)
    if not resolved_path.startswith(repo_root + os.sep) and resolved_path != repo_root:
        raise ValueError(f"Refusing to write outside repository root: {path}")
    return Path(resolved_path)


def _write_repo_text(path: Path, content: str) -> None:
    """Write `content` to `path` within the repository using UTF-8 encoding.

    The path is validated to stay under the repository root, missing parent
    directories are created, and file mode 0o644 is used for repository
    metadata files that are not secrets.

    Parameters:
        path (Path): Destination path inside the repository.
        content (str): UTF-8 text to write to the file.

    Raises:
        ValueError: If `path` resolves outside the repository root.
    """
    safe_path = _resolve_repo_write_path(path)
    safe_path.parent.mkdir(parents=True, exist_ok=True)

    # Anchor the final open to a trusted parent directory instead of passing
    # an arbitrary path string into a convenience helper.
    parent_fd = os.open(safe_path.parent, os.O_RDONLY)
    try:
        file_fd = os.open(
            safe_path.name,
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
            0o644,
            dir_fd=parent_fd,
        )
        os.fchmod(file_fd, 0o644)  # NOSONAR(S2612) repository metadata, not secrets
        with os.fdopen(file_fd, "w", encoding="utf-8") as handle:
            handle.write(content)
    finally:
        os.close(parent_fd)


def read_min_version(install_script_path: Path) -> str:
    """Return the MIN_SUPPORTED_NGINX_VERSION value defined in the given install script.

    Parameters:
        install_script_path (Path): Path to the install.sh file to read.

    Returns:
        str: The version string found (e.g. "1.22.1").

    Raises:
        RuntimeError: If `MIN_SUPPORTED_NGINX_VERSION` cannot be found in the file.
    """
    text = install_script_path.read_text(encoding="utf-8")
    if match := re.search(r'MIN_SUPPORTED_NGINX_VERSION="([^"]+)"', text):
        return match[1]
    raise RuntimeError(
        f"Could not find MIN_SUPPORTED_NGINX_VERSION in {install_script_path}"
    )


def filter_versions(versions: list[str], min_version: str) -> list[str]:
    """Filter a list of nginx version strings to those greater than or equal to the
    provided minimum version.

    Parameters:
        versions (list[str]): Version strings (e.g., "1.22.1").
        min_version (str): Minimum allowed version string (inclusive).

    Returns:
        list[str]: Versions >= min_version, sorted in ascending order.
    """
    min_t = version_tuple(min_version)
    return sorted(
        {v for v in versions if version_tuple(v) >= min_t},
        key=version_tuple,
    )


# ---------------------------------------------------------------------------
# HTML fetching and parsing
# ---------------------------------------------------------------------------


def fetch_download_page(url: str) -> str:
    """Fetch the nginx download page HTML.

    @returns
        The page HTML as a string.

    @raises urllib.error.URLError
        On network errors or non-200 HTTP responses.
    """
    safe_url = _validate_https_url(url, allowed_hosts=NGINX_DOWNLOAD_ALLOWED_HOSTS)
    with urlopen(safe_url, timeout=30) as resp:  # nosec B310
        return resp.read().decode("utf-8")


def fetch_release_json(url: str | None = None) -> str:
    """Fetch the latest GitHub release JSON for this repository.

    Legacy helper retained for tests and historical tooling.
    """
    release_url = url or f"https://api.github.com/repos/{REPO_SLUG}/releases/latest"
    safe_release_url = _validate_https_url(
        release_url,
        allowed_hosts=GITHUB_RELEASE_ALLOWED_HOSTS,
    )
    request = Request(
        safe_release_url,
        headers={
            "Accept": GITHUB_API_ACCEPT,
            "User-Agent": "nginx-markdown-for-agents-matrix-updater",
        },
    )
    with urlopen(request, timeout=30) as resp:  # nosec B310
        return resp.read().decode("utf-8")


def _validate_https_url(url: str, *, allowed_hosts: set[str]) -> str:
    """Allow only https URLs targeting explicit hosts."""
    if _CONTROL_CHARS_RE.search(url):
        raise ValueError(f"URL contains control characters: {url!r}")

    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()

    if scheme != "https":
        raise ValueError(f"unsupported URL scheme: {scheme or '<missing>'}")
    if host not in allowed_hosts:
        allowed = ", ".join(sorted(allowed_hosts))
        raise ValueError(
            f"untrusted URL host: {host or '<missing>'}; allowed hosts: {allowed}"
        )

    return url


def parse_nginx_versions(html: str) -> list[str]:
    """Extract nginx version numbers from the provided download-page HTML.

    Parameters:
        html (str): HTML content of the nginx download page to scan.

    Returns:
        list[str]: Deduplicated list of version strings (format "X.Y.Z") found in download links,
        preserving the order of first appearance.
    """
    pattern = re.compile(r"/download/nginx-(\d+\.\d+\.\d+)\.tar\.gz")
    versions = pattern.findall(html)
    return list(dict.fromkeys(versions))


def _release_asset_version(name: object) -> str | None:
    """Extract the nginx version from a release asset name."""
    if not isinstance(name, str):
        return None

    prefix = "ngx_http_markdown_filter_module-"
    suffix = ".tar.gz"
    if not name.startswith(prefix) or not name.endswith(suffix):
        return None

    core = name[len(prefix) : -len(suffix)]
    parts = core.split("-")
    if len(parts) != 3:
        return None

    version, os_type, arch = parts
    if not _is_dotted_version(version):
        return None
    return None if not os_type or not arch else version


def _is_dotted_version(version: str) -> bool:
    """Return True when version is strictly X.Y.Z dotted numeric form."""
    parts = version.split(".")
    return len(parts) == 3 and all(part.isdigit() for part in parts)


def parse_release_module_versions(release_json: str) -> set[str]:
    """Extract module versions from a GitHub release asset payload.

    Legacy helper retained for tests and historical tooling.
    """
    try:
        release_data = json.loads(release_json)
    except json.JSONDecodeError:
        return set()

    assets = release_data.get("assets", [])
    if not isinstance(assets, list):
        return set()

    versions: set[str] = set()
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        version = _release_asset_version(asset.get("name"))
        if version is not None:
            versions.add(version)
    return versions


# ---------------------------------------------------------------------------
# Matrix loading
# ---------------------------------------------------------------------------


def _validate_manual_entries(manual_entries: list[dict], path: Path) -> None:
    """Ensure no duplicate manual matrix entries with the same (nginx, os_type, arch)
    key. Also validates that each manual entry has a ``support_tier`` key.

    If duplicates exist, print an error mentioning ``path`` and exit with code 1.

    Parameters:
        manual_entries (list[dict]): Manual entries that must include "nginx",
            "os_type", and "arch".
        path (Path): Source matrix file path shown in validation errors.
    """
    for i, entry in enumerate(manual_entries):
        if "support_tier" not in entry:
            print(
                f"Manual matrix entry at index {i} in {path} missing required key: support_tier",
                file=sys.stderr,
            )
            sys.exit(1)

    seen_keys: dict[tuple[str, str, str], int] = {}
    duplicates: list[tuple[str, str, str]] = []
    for entry in manual_entries:
        key = _matrix_entry_identity(entry)
        if key in seen_keys:
            duplicates.append(key)
        else:
            seen_keys[key] = 1

    if duplicates:
        dup_strs = [f"({n}, {o}, {a})" for n, o, a in duplicates]
        print(
            f"Duplicate manual entry keys in {path}: {', '.join(dup_strs)}",
            file=sys.stderr,
        )
        sys.exit(1)


def _read_matrix_json(path: Path) -> dict:
    """Read and parse a release matrix JSON object."""
    try:
        text = path.read_text()
    except OSError as exc:
        _matrix_error(f"Error reading {path}: {exc}")

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        _matrix_error(f"Invalid JSON in {path}: {exc}")

    if not isinstance(data, dict) or ("matrix" not in data and "entries" not in data):
        _matrix_error(
            f"Invalid matrix structure in {path}: missing 'matrix' or 'entries' key"
        )
    try:
        if _is_canonical_document(data):
            # Canonical documents are validated with the field-optional
            # path so generated rows (which intentionally carry no
            # support_tier until projection) can be read back and
            # retained by _supported_dynamic_entry.  Legacy 'matrix'
            # documents — and documents containing BOTH 'entries' and
            # 'matrix' — keep the strict legacy validation path, matching
            # the shape _matrix_entry_list uses for projection.
            raw_entries = data["entries"]
            if not isinstance(raw_entries, list):
                _matrix_error(
                    f"Invalid compatibility matrix in {path}: entries must be a list"
                )
            normalize_compatibility_entries(
                raw_entries, require_fields=False
            )
        else:
            normalize_compatibility_document(data)
    except MatrixNormalizationError as exc:
        _matrix_error(
            f"Invalid compatibility matrix in {path}: missing required keys "
            f"or invalid aliases ({exc})"
        )
    return data


def _source_only_entry(normalized: dict) -> dict | None:
    """Project a source row for the legacy/doc-sync matrix vocabulary.

    Keep source rows separate from dynamic-module handling so a future artifact
    type cannot accidentally inherit the projection.  The merge step omits a
    source-only row when the same NGINX version already has generated binary
    coverage, because that row would contradict the platform table.
    """
    if (
        normalized.get("artifact_type") == "source"
        and normalized.get("support_tier") == "best-effort"
        and normalized.get("libc") == "n/a"
        and normalized.get("target") == "any"
    ):
        return {
            "nginx": normalized["nginx_version"],
            "os_type": normalized["libc"],
            "arch": normalized["target"],
            "support_tier": "source_only",
            "artifact_type": "source",
            "managed_by": "manual",
        }
    return None


def _supported_dynamic_entry(entry: dict) -> dict | None:
    """Project a canonical row into the updater's legacy shape.

    Only ``dynamic-module`` rows are eligible for generated support entries;
    source rows use the explicit doc-sync projection above and all other
    artifact types are ignored.  Canonical generated rows carry no
    ``support_tier`` (projection happens here), so the optional path keeps
    them eligible instead of dropping them for a missing tier field.
    Best-effort/pending rows (newly discovered versions awaiting manual
    verification, see ``_mark_new_versions_pending``) are projected with
    their tier preserved so the auto-diff sees them; only unknown tiers are
    dropped.
    """
    normalized = normalize_compatibility_entry(entry, require_fields=False)
    if normalized.get("artifact_type") != "dynamic-module":
        return _source_only_entry(normalized)
    # The updater manages only the generic linux dynamic-module rows.
    # Distribution-specific rows (for example ubuntu-24.04) share the same
    # (version, libc, arch) identity and must stay out of the generated set
    # or they collide with the linux rows during merge.
    if normalized.get("os") != "linux":
        return None
    tier = normalized.get("support_tier")
    if tier is not None and tier not in ("supported", "best-effort"):
        return None
    try:
        version, os_type, arch = _matrix_entry_identity(normalized)
    except ValueError:
        return None
    if os_type not in OS_TYPES or arch not in {"x86_64", "aarch64"}:
        return None
    projected = {
        "nginx": version,
        "os_type": os_type,
        "arch": arch,
        "support_tier": "full" if tier != "best-effort" else "best-effort",
        "nginx_channel": normalized.get("nginx_channel", classify_version(version)),
        "feature_manifest_digest": normalized.get("feature_manifest_digest"),
        "abi_version": normalized.get("abi_version"),
    }
    if "managed_by" in normalized:
        projected["managed_by"] = normalized["managed_by"]
    return projected


def _matrix_entry_list(data: dict, path: Path) -> list:
    """Return the matrix entry list from supported schema variants."""
    raw_entries = data.get("entries")
    canonical_entries_shape = _is_canonical_document(data)
    if not canonical_entries_shape:
        raw_entries = data.get("matrix")
    if not isinstance(raw_entries, list):
        _matrix_error(
            f"Invalid matrix structure in {path}: matrix/entries must be a list"
        )

    try:
        normalized_entries = [
            normalize_compatibility_entry(
                entry, require_fields=not canonical_entries_shape
            )
            for entry in raw_entries
        ]
    except MatrixNormalizationError as exc:
        _matrix_error(
            f"Invalid compatibility matrix in {path}: missing required keys "
            f"or invalid aliases ({exc})"
        )

    if canonical_entries_shape:
        return [
            canonical
            for entry in normalized_entries
            if (canonical := _supported_dynamic_entry(entry))
        ]

    # Legacy updater inputs use the historical presentation vocabulary.  The
    # shared normalizer owns alias resolution; this projection is only for the
    # updater's existing merge/write contract.
    entries: list[dict] = []
    for entry in normalized_entries:
        projected = dict(entry)
        projected["nginx"] = projected.pop("nginx_version")
        projected["os_type"] = projected.pop("libc")
        target = projected.pop("target")
        projected["arch"] = {
            "amd64": "x86_64",
            "arm64": "aarch64",
        }.get(target, target)
        projected["support_tier"] = {
            "supported": "full",
            "best-effort": "source_only",
        }.get(projected.get("support_tier"), projected.get("support_tier"))
        entries.append(projected)
    return entries


def _validate_matrix_entry(entry: object, index: int, path: Path) -> dict:
    """Validate and return a single matrix entry mapping."""
    if not isinstance(entry, dict):
        _matrix_error(
            f"Invalid matrix entry at index {index} in {path}: "
            f"expected dict, got {type(entry).__name__}"
        )

    if missing := _missing_required_keys(entry, REQUIRED_MATRIX_ENTRY_KEYS):
        _matrix_error(
            f"Matrix entry at index {index} in {path} missing required keys: "
            f"{', '.join(missing)}"
        )
    return entry


def _split_matrix_entries(
    matrix_entries: list,
    path: Path,
) -> tuple[list[dict], list[dict]]:
    """Split matrix entries into auto-managed and manual lists."""
    auto_entries: list[dict] = []
    manual_entries: list[dict] = []

    for i, raw_entry in enumerate(matrix_entries):
        entry = _validate_matrix_entry(raw_entry, i, path)
        managed_by = entry.get("managed_by")
        if managed_by == "manual":
            manual_entries.append(entry)
        elif managed_by is None or managed_by == "auto":
            auto_entries.append(entry)
        else:
            _matrix_error(
                f"Matrix entry at index {i} in {path} has unknown "
                f"managed_by value: {managed_by!r}"
            )

    return auto_entries, manual_entries


def load_matrix(path: Path) -> tuple[dict, list[dict], list[dict]]:
    """Load and validate release-matrix.json and split its entries into auto-managed and
    manual lists.

    Read JSON from ``path``, require a top-level ``matrix`` list, and validate
    required entry keys. On I/O or validation errors, print to stderr and exit 1.

    Returns:
        tuple[data, auto_entries, manual_entries]:
            - data: The full parsed JSON dictionary (preserving keys such as "schema_version").
            - auto_entries: List of entry dicts where `managed_by` is absent or "auto".
            - manual_entries: List of entry dicts where `managed_by` == "manual".
    """
    data = _read_matrix_json(path)
    matrix_entries = _matrix_entry_list(data, path)
    auto_entries, manual_entries = _split_matrix_entries(matrix_entries, path)

    _validate_manual_entries(manual_entries, path)

    return data, auto_entries, manual_entries


# ---------------------------------------------------------------------------
# Matrix computation and merging
# ---------------------------------------------------------------------------


def _matrix_entry_identity(entry: dict) -> tuple[str, str, str]:
    """Resolve one matrix row to the updater's canonical identity."""
    normalized = normalize_entry_aliases(entry)
    version = normalized.get("nginx_version")
    os_type = normalized.get("libc")
    if os_type is None and normalized.get("os") in OS_TYPES:
        os_type = normalized["os"]
    arch = normalized.get("target")
    arch = {
        "amd64": "x86_64",
        "arm64": "aarch64",
    }.get(arch, arch)
    if isinstance(arch, str):
        if arch.startswith("x86_64-"):
            arch = "x86_64"
        elif arch.startswith("aarch64-"):
            arch = "aarch64"
    if not all(
        isinstance(value, str) and value
        for value in (version, os_type, arch)
    ):
        raise ValueError("matrix entry has no complete nginx/os/arch identity")
    return version, os_type, arch


def _assert_unique_identities(entries: list[dict], label: str) -> None:
    """Reject duplicate release identities before metadata can be discarded."""
    seen: dict[tuple[str, str, str], int] = {}
    for index, entry in enumerate(entries):
        identity = _matrix_entry_identity(entry)
        previous = seen.get(identity)
        if previous is not None:
            raise ValueError(
                f"duplicate {label} matrix identity {identity} "
                f"at indexes {previous} and {index}"
            )
        seen[identity] = index


def _retained_auto_entries(
    current_auto: list[dict], desired_auto: list[dict]
) -> list[dict]:
    """Return supported rows whose identity disappeared from upstream.

    A supported row is a release promise.  Automatic discovery must not retire
    it; a maintainer retires it through the documented promotion procedure.
    Pending/best-effort rows are not retained automatically.
    """
    desired_keys = {
        _matrix_entry_identity(entry) for entry in desired_auto
    }
    retained: list[dict] = []
    for entry in current_auto:
        if entry.get("support_tier") != SUPPORT_TIER:
            continue
        identity = _matrix_entry_identity(entry)
        if identity not in desired_keys:
            retained.append(entry)
    return retained


def _entry_sort_key(entry: dict) -> tuple[tuple[int, ...], str, str]:
    """Produce a sort key for a release matrix entry.

    Parameters:
        entry (dict): Matrix entry with keys "nginx" (version string), "os_type", and "arch".

    Returns:
        tuple: ``(version_tuple, os_type, arch)`` where ``version_tuple``
            comes from ``entry["nginx"]``.
    """
    version, os_type, arch = _matrix_entry_identity(entry)
    return (version_tuple(version), os_type, arch)


def compute_matrix(
    versions: list[str], os_types: list[str], archs: list[str]
) -> list[dict]:
    """Generate the full cross-product of auto-managed matrix entries with support_tier
    set to "full".

    Each entry has ``nginx``, ``os_type``, ``arch``, and ``support_tier``.
    Output is sorted by version, then os_type, then arch.

    Returns:
        list[dict]: Matrix entries for every combination of ``versions``,
            ``os_types``, and ``archs``.
    """
    entries: list[dict] = []
    for v, os_type in itertools.product(versions, os_types):
        entries.extend(
            {
                "nginx": v,
                "os_type": os_type,
                "arch": arch,
                "support_tier": SUPPORT_TIER,
            }
            for arch in archs
        )
    entries.sort(key=_entry_sort_key)
    return entries


def merge_matrix(auto_entries: list[dict], manual_entries: list[dict]) -> list[dict]:
    """Merge auto-generated matrix entries with manual Pin_Entries, giving manual
    entries precedence on key collisions.

    On key collisions ``(nginx, os_type, arch)``, keep manual entries and drop
    conflicting auto entries. Output is sorted by nginx/os/arch.

    Returns:
        list[dict]: Merged matrix entries sorted as described.
    """
    _assert_unique_identities(auto_entries, "auto")
    _assert_unique_identities(manual_entries, "manual")
    covered_versions = {
        _matrix_entry_identity(entry)[0]
        for entry in auto_entries
        if entry.get("support_tier") == SUPPORT_TIER
    }
    manual_entries = [
        entry
        for entry in manual_entries
        if not (
            entry.get("support_tier") == "source_only"
            and (
                entry.get("artifact_type") == "source"
                or (
                    entry.get("os_type") == "n/a"
                    and entry.get("arch") == "any"
                )
            )
            and _matrix_entry_identity(entry)[0] in covered_versions
        )
    ]
    manual_keys = {_matrix_entry_identity(e) for e in manual_entries}

    # Keep only auto entries whose key does not collide with a manual entry
    merged: list[dict] = [
        e
        for e in auto_entries
        if _matrix_entry_identity(e) not in manual_keys
    ]
    merged.extend(manual_entries)
    merged.sort(key=_entry_sort_key)
    return merged


def diff_matrix(current_auto: list[dict], desired_auto: list[dict]) -> MatrixDiff:
    """Compute which NGINX versions were added or removed and whether any auto-managed
    entries changed.

    Produce sorted version-level additions/removals and detect entry-level
    differences across nginx/os/arch/support_tier.

    Returns:
        MatrixDiff: Added versions, removed versions, and a boolean flag for
            any entry-level change.
    """

    def _entry_key(e: dict) -> tuple[str, str, str, str]:
        """Internal helper for set-based diffing.

        Returns:
            tuple: ``(nginx, os_type, arch, support_tier)`` where missing
                support_tier is represented as ``""``.
        """
        version, os_type, arch = _matrix_entry_identity(e)
        return (version, os_type, arch, e.get("support_tier", ""))

    current_set = { _entry_key(e) for e in current_auto }
    desired_set = { _entry_key(e) for e in desired_auto }

    # Version-level summary for PR titles
    current_versions = {_matrix_entry_identity(e)[0] for e in current_auto}
    desired_versions = {_matrix_entry_identity(e)[0] for e in desired_auto}

    added = sorted(desired_versions - current_versions, key=version_tuple)
    removed = sorted(current_versions - desired_versions, key=version_tuple)

    # Entry-level change detection: any entry added or removed
    has_changes = current_set != desired_set

    return MatrixDiff(
        added_versions=added,
        removed_versions=removed,
        has_changes=has_changes,
    )


def write_diff_file(diff: MatrixDiff, path: Path) -> None:
    """Write ``matrix-diff.json`` with added/removed version arrays.

    The caller is responsible for only invoking this when
    ``diff.has_changes`` is true.  File absence signals no changes to the
    workflow, so this function is intentionally *not* called in the
    no-change case.

    The output is formatted JSON with 2-space indentation and a trailing
    newline, matching the project convention for machine-readable artifacts.
    """
    payload = {
        "added_versions": diff.added_versions,
        "removed_versions": diff.removed_versions,
        "retained_versions": diff.retained_versions,
    }
    _write_repo_text(path, json.dumps(payload, indent=2) + "\n")


def write_matrix(path: Path, data: dict) -> None:
    """Atomically write the given matrix mapping as formatted JSON to a repository file.

    Serialize ``data`` with 2-space indentation plus trailing newline while
    preserving all top-level keys. Write via temp+rename and remove temp files
    on failure. The path is validated to stay in-repo.

    Parameters:
        path (Path): Destination path inside the repository where the matrix JSON will be written.
        data (dict): Full matrix data to write.
    """
    tmp_path = path.with_suffix(f"{path.suffix}.tmp")
    try:
        safe_path = _resolve_repo_write_path(path)
        safe_tmp_path = _resolve_repo_write_path(tmp_path)
        _write_repo_text(safe_tmp_path, json.dumps(data, indent=2) + "\n")
        os.replace(safe_tmp_path, safe_path)
    except Exception:
        # Clean up the temp file on any failure
        with contextlib.suppress(OSError, ValueError):
            _resolve_repo_write_path(tmp_path).unlink(missing_ok=True)
        raise


def update_doc_table(doc_path: Path, matrix_entries: list[dict]) -> str:
    """Replace the auto-generated matrix section in a documentation file with a Markdown
    table built from `matrix_entries`.

    Read ``doc_path``, find ``DOC_MARKER_BEGIN`` and ``DOC_MARKER_END``, and
    replace the inclusive block with a generated Markdown table. Rows are
    sorted by version, then ``os_type``, then ``arch``.

    Parameters:
        doc_path (Path): Path to the documentation file that contains the BEGIN/END markers.
        matrix_entries (list[dict]): Matrix entry mappings that include
            ``nginx``, ``os_type``, ``arch``, and ``support_tier``.

    Returns:
        str: The full document content with the auto-generated matrix block replaced.

    Raises:
        SystemExit: Exit 1 if either marker is missing.
    """
    content = doc_path.read_text(encoding="utf-8")

    begin_idx = content.find(DOC_MARKER_BEGIN)
    end_idx = content.find(DOC_MARKER_END)

    if begin_idx == -1 or end_idx == -1:
        missing = []
        if begin_idx == -1:
            missing.append(DOC_MARKER_BEGIN)
        if end_idx == -1:
            missing.append(DOC_MARKER_END)
        print(
            f"Missing marker(s) in {doc_path}: {', '.join(missing)}",
            file=sys.stderr,
        )
        sys.exit(1)

    # Build the replacement table
    sorted_entries = sorted(matrix_entries, key=_entry_sort_key)

    lines: list[str] = [
        DOC_MARKER_BEGIN,
        "| NGINX Version | OS Type | Architecture | Support Tier |",
        "|---------------|---------|--------------|--------------|",
    ]
    for entry in sorted_entries:
        version, os_type, arch = _matrix_entry_identity(entry)
        raw_tier = entry["support_tier"]
        if raw_tier in ("full", "supported"):
            tier = "Supported"
        else:
            tier = raw_tier.replace("_", " ").title()
        if raw_tier == "source_only":
            # The source fallback is for combinations absent from the
            # generated binary cross-product, not a second platform row.
            os_type = "unlisted"
            arch = "unlisted"
        lines.append(
            f"| {version} | {os_type} | {arch} | {tier} |"
        )
    lines.append(DOC_MARKER_END)

    # Replace from BEGIN marker through END marker (inclusive)
    end_marker_end = end_idx + len(DOC_MARKER_END)
    return content[:begin_idx] + "\n".join(lines) + content[end_marker_end:]


# ---------------------------------------------------------------------------
# CLI argument parsing
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments for the matrix updater.

    Supports three mutually exclusive modes:

    - *Normal* (no flags): scrape, compute, write files via crash-safe
      temp+rename.
    - ``--dry-run``: scrape, compute, print changes to stdout — no file
      writes.
    - ``--check-only``: scrape, compare, exit 0 (fresh) / 2 (stale) /
      1 (error) — no file writes.

    Parameters
    ----------
    argv:
        Optional argument list for testability.  When ``None``,
        ``argparse`` reads from ``sys.argv[1:]`` as usual.

    Returns
    -------
    argparse.Namespace
        Parsed arguments with boolean attributes ``dry_run`` and
        ``check_only``.
    """
    parser = argparse.ArgumentParser(
        description="Automated nginx release matrix updater.",
    )

    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Scrape and compute changes, print to stdout without writing files.",
    )
    group.add_argument(
        "--check-only",
        action="store_true",
        default=False,
        help=(
            "Scrape and compare against current matrix. "
            "Exit 0 if fresh, 2 if stale, 1 on error."
        ),
    )

    return parser.parse_args(argv)


# ---------------------------------------------------------------------------
# Main orchestration
# ---------------------------------------------------------------------------


def _log_diff_summary(diff: MatrixDiff) -> None:
    """Print a concise summary of matrix version additions, removals, and entry-level
    changes to stdout.

    The output lists added versions prefixed with "  +", removed versions prefixed with
    "  -", and, if there are changes to entries without any version-level additions or
    removals, a single line indicating entry-level changes.
    """
    for v in diff.added_versions:
        print(f"  + adding version {v}")
    for v in diff.removed_versions:
        print(f"  - removing version {v}")
    for v in diff.retained_versions:
        print(f"  = retaining version {v} (outside the discovered eligible set; manual retirement required)")
    if diff.has_changes and not diff.added_versions and not diff.removed_versions:
        print("  ~ entry-level changes detected (no version additions/removals)")


def _check_only_diff(
    working: dict, before_bindings: dict, current_auto: list[dict], diff: MatrixDiff
) -> MatrixDiff | None:
    """Return the effective diff write mode would persist, or ``None`` for a no-op.

    The caller prepares ``working`` first. A preparation failure is therefore an
    error, not a stale matrix, and cannot reach this function as ``None`` data.
    """
    effective_diff = _finalize_effective_diff(working, current_auto, diff)
    if _effective_write_needed(effective_diff, working, before_bindings):
        return effective_diff
    return None


def _handle_check_only(diff: MatrixDiff) -> int:
    """Report matrix discrepancies to stderr for the `--check-only` mode.

    Parameters:
        diff (MatrixDiff): Effective diff for the matrix state write mode would
            persist.

    Returns:
        int: Exit code `2` indicating the matrix is stale (differences were found).
    """
    if diff.added_versions:
        print(
            f"Stale matrix: versions to add: {', '.join(diff.added_versions)}",
            file=sys.stderr,
        )
    if diff.removed_versions:
        print(
            f"Stale matrix: versions to remove: {', '.join(diff.removed_versions)}",
            file=sys.stderr,
        )
    if diff.has_changes and not diff.added_versions and not diff.removed_versions:
        print(
            "Stale matrix: dynamic-row bindings require refresh",
            file=sys.stderr,
        )
    return 2


def _run_check_only(
    data: dict, merged: list[dict], current_auto: list[dict], diff: MatrixDiff
) -> int:
    """Compare the effective matrix state without writing; 1 on preparation error."""
    working = copy.deepcopy(data)
    before_bindings = _dynamic_binding_map(working.get("entries", []))
    if _prepare_matrix_data(working, merged, diff) is None:
        return 1
    effective_diff = _check_only_diff(working, before_bindings, current_auto, diff)
    if effective_diff is None:
        print(MATRIX_UP_TO_DATE_MESSAGE)
        return 0
    return _handle_check_only(effective_diff)


def _run_dry_run(
    data: dict, merged: list[dict], current_auto: list[dict], diff: MatrixDiff
) -> int:
    """Report the effective dry-run changes without writing the matrix."""
    working = copy.deepcopy(data)
    before_bindings = _dynamic_binding_map(working.get("entries", []))
    if _prepare_matrix_data(working, merged, diff) is None:
        return 1
    effective_diff = _check_only_diff(working, before_bindings, current_auto, diff)
    if effective_diff is None:
        print(MATRIX_UP_TO_DATE_MESSAGE)
        return 0
    return _handle_dry_run(effective_diff)


def _handle_dry_run(diff: MatrixDiff) -> int:
    """Print a summary of matrix changes that would be applied in dry-run mode.

    Print additions/removals. If only entry-level changes exist, print a
    separate notice.

    Returns:
        int: 0 on success.
    """
    print("Dry-run mode — the following changes would be applied:")
    for v in diff.added_versions:
        print(f"  ADD {v} ({len(OS_TYPES) * len(ARCHS)} entries)")
    for v in diff.removed_versions:
        print(f"  REMOVE {v}")
    if not diff.added_versions and not diff.removed_versions:
        print("  Entry-level changes detected (no version additions/removals)")
    return 0


def _restore_matrix_backup(matrix_backup: str | None) -> None:
    """Restore the repository matrix file from the provided backup content.

    If ``matrix_backup`` is set, restore MATRIX_PATH with it. Ignore I/O
    errors during restore.

    Parameters:
        matrix_backup (str | None): Matrix text to restore, or ``None`` to
            skip.
    """
    if matrix_backup is not None:
        with contextlib.suppress(OSError):
            _write_repo_text(MATRIX_PATH, matrix_backup)


def _write_doc_with_rollback(
    merged: list[dict],
    matrix_backup: str | None,
) -> str:
    """Build the updated INSTALLATION.md content from merged matrix entries and restore
    the previous matrix on failure.

    Parameters:
        merged (list[dict]): Matrix entries to insert into the auto-generated documentation block.
        matrix_backup (str | None): Previous matrix contents used for rollback,
            or ``None`` when unavailable.

    Returns:
        new_doc_content (str): Complete document text with the auto-generated matrix block replaced.

    Raises:
        SystemExit: Re-raised after matrix restoration.
        Exception: Re-raised after matrix restoration.
    """
    try:
        return update_doc_table(DOC_PATH, merged)
    except BaseException:
        _restore_matrix_backup(matrix_backup)
        raise


def _atomic_doc_write(new_doc_content: str, matrix_backup: str | None) -> int:
    """Atomically replace the installation guide content and restore the previous matrix
    on failure.

    Parameters:
        new_doc_content (str): Full text to write into the installation guide document.
        matrix_backup (str | None): Matrix backup to restore on failure, or
            ``None`` to skip restoration.

    Returns:
        int: ``0`` on success, ``1`` on write failure after attempting rollback.
    """
    doc_tmp = DOC_PATH.with_suffix(f"{DOC_PATH.suffix}.tmp")
    try:
        safe_doc_path = _resolve_repo_write_path(DOC_PATH)
        safe_doc_tmp = _resolve_repo_write_path(doc_tmp)
        _write_repo_text(safe_doc_tmp, new_doc_content)
        os.replace(safe_doc_tmp, safe_doc_path)
    except (OSError, ValueError) as exc:
        print(f"Error writing {DOC_PATH}: {exc}", file=sys.stderr)
        with contextlib.suppress(OSError, ValueError):
            _resolve_repo_write_path(doc_tmp).unlink(missing_ok=True)
        _restore_matrix_backup(matrix_backup)
        return 1
    return 0


def _version_track(version: str) -> str:
    """Return the major.minor track for a dotted NGINX version string."""
    return ".".join(version.split(".")[:2])


def _added_version_track_map(diff: MatrixDiff) -> dict[str, str]:
    """Map each added major.minor track to its new full version."""
    return {_version_track(version): version for version in diff.added_versions}


def _mark_new_versions_pending(
    entries: list[dict], diff: MatrixDiff
) -> list[dict]:
    """Keep newly discovered NGINX versions out of automatic support.

    The updater may discover a release before this repository has run the
    required platform and artifact checks.  Preserve the generated row, but
    bind it to an explicit pending/best-effort state until a maintainer
    records verification evidence.  Existing rows keep their reviewed tier.
    """
    pending_versions = set(diff.added_versions)
    if not pending_versions:
        return entries

    marked: list[dict] = []
    recorded_date = datetime.now(timezone.utc).date().isoformat()
    for entry in entries:
        candidate = dict(entry)
        try:
            version = _matrix_entry_identity(entry)[0]
        except (TypeError, ValueError):
            marked.append(candidate)
            continue
        if version in pending_versions:
            candidate["support_tier"] = "best-effort"
            candidate["verification_state"] = "pending"
            candidate["support_stage"] = "best-effort"
            candidate["date"] = recorded_date
            candidate["source"] = NGINX_ORG
            candidate["provenance"] = {
                "kind": NGINX_ORG,
                "reference": NGINX_DOWNLOAD_URL,
            }
        marked.append(candidate)
    return marked


def _update_entry_version_for_track(entry: dict, track_map: dict[str, str]) -> None:
    """Update legacy and canonical nginx version keys when their track advances."""
    for key in ("nginx_version", "nginx"):
        if key in entry and (new_version := track_map.get(_version_track(entry[key]))):
            entry[key] = new_version


def _update_entries_for_added_versions(data: dict, diff: MatrixDiff) -> None:
    """Update existing entry versions to the newly added version for each track."""
    entries = data.get("entries")
    track_map = _added_version_track_map(diff)
    if not track_map or not isinstance(entries, list):
        return

    for entry in entries:
        if isinstance(entry, dict):
            _update_entry_version_for_track(entry, track_map)


_CANONICAL_DYNAMIC_FIELD_ORDER = (
    "nginx_version",
    "nginx_channel",
    "os",
    "libc",
    "arch",
    "artifact_type",
    "test_level",
    "release_blocking",
    "owner_workflow",
    "support_tier",
    "feature_manifest_digest",
    "abi_version",
    "verification_state",
    "support_stage",
    "date",
    "source",
    "provenance",
)


def _ordered_dynamic_entry(entry: dict) -> dict:
    """Serialize one generated row in a stable field order.

    Existing rows may have been written by an older updater with a different
    insertion order.  Rebuilding every row through one field order keeps
    repeated runs byte-identical after the first normalization.
    """
    ordered = {
        key: entry[key]
        for key in _CANONICAL_DYNAMIC_FIELD_ORDER
        if key in entry
    }
    for key in sorted(entry):
        if key not in ordered:
            ordered[key] = entry[key]
    return ordered


def _canonical_dynamic_entry(
    legacy_entry: dict, existing: dict | None = None
) -> dict:
    """Project one generated install row into the canonical entry schema."""
    version, libc, normalized_arch = _matrix_entry_identity(legacy_entry)
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(normalized_arch)
    if arch is None:
        raise ValueError(f"unsupported matrix architecture: {normalized_arch}")
    if existing is not None:
        entry = dict(existing)
        # The compatibility matrix writes canonical presentation keys.
        # Strip legacy updater aliases and dropped legacy keys; keep the
        # canonical arch and the frozen binding keys intact.  `arch` is the
        # compatibility document's presentation key (normalize folds it to
        # the internal `target` identity), so it must be preserved.
        # `support_tier` is REQUIRED by the compatibility-document schema
        # (tools/release-matrix.schema.json entry.required), so it must be
        # retained on existing rows rather than dropped.
        entry.pop("nginx", None)
        entry.pop("os_type", None)
        entry.pop("nginx_channel", None)
        entry.pop("test_level", None)
        entry.pop("release_blocking", None)
        entry.pop("owner_workflow", None)
        entry.pop("managed_by", None)
        entry.pop("target", None)
        entry["nginx_version"] = version
        entry["nginx_channel"] = classify_version(version)
        entry["libc"] = libc
        entry["arch"] = arch
        entry["test_level"] = "smoke-test"
        entry["owner_workflow"] = ".github/workflows/release-packages.yml"
        # Normalize the retained tier through the shared alias vocabulary:
        # a legacy "full" value must not be written back (the release
        # matrix schema rejects it), and a row without a tier defaults to
        # full support.  "Supported" is a release promise: derive the
        # blocking flag from the normalized tier so a regenerated row
        # never contradicts its own support tier.  The policy matrix
        # validator rejects a supported row that is not release-blocking.
        entry["support_tier"] = (
            normalize_entry_aliases(entry).get("support_tier") or "supported"
        )
        entry["release_blocking"] = entry["support_tier"] == "supported"
        # Refresh the binding keys with the same computed values as the
        # new-row branch so an existing row never carries stale digests.
        entry["feature_manifest_digest"] = _feature_manifest_digest()
        entry["abi_version"] = _frozen_abi_version()
        return _ordered_dynamic_entry(entry)

    normalized = normalize_entry_aliases(legacy_entry)
    target_env = {"glibc": "gnu", "musl": "musl"}.get(libc)
    if target_env is None:
        raise ValueError(f"unsupported libc for target construction: {libc}")
    if not normalized.get("target") or "-unknown-" not in normalized["target"]:
        # A bare arch value (for example "aarch64" via the arch alias)
        # is not a canonical target triple; construct the full triple.
        normalized["target"] = f"{normalized_arch}-unknown-linux-{target_env}"
    resolved_tier = normalized.get("support_tier") or "supported"
    generated = {
        "nginx_version": version,
        "nginx_channel": classify_version(version),
        "os": "linux",
        "libc": libc,
        "arch": arch,
        "artifact_type": "dynamic-module",
        "test_level": "smoke-test",
        "release_blocking": resolved_tier == "supported",
        "owner_workflow": ".github/workflows/release-packages.yml",
        "support_tier": resolved_tier,
        "feature_manifest_digest": _feature_manifest_digest(),
        "abi_version": _frozen_abi_version(),
    }
    for key in ("verification_state", "support_stage", "date", "source", "provenance"):
        if key in normalized:
            generated[key] = normalized[key]
    return _ordered_dynamic_entry(generated)


def _feature_manifest_digest() -> str:
    """Official feature-manifest digest for the canonical release matrix.

    The digest convention for official artifacts is the SHA-256 of the
    canonical UTF-8 JSON serialization of the manifest content (sorted
    keys, compact separators).  The release-matrix validator binds the
    same canonical-content digest.
    """
    if not FEATURE_MANIFEST_PATH.is_file():
        raise FileNotFoundError(
            f"official feature manifest missing: {FEATURE_MANIFEST_PATH}"
        )
    doc = json.loads(
        FEATURE_MANIFEST_PATH.read_text(encoding="utf-8")
    )
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def _frozen_abi_version() -> int:
    """Read the frozen ABI version from the generated header."""
    if not ABI_HEADER_PATH.is_file():
        raise FileNotFoundError(f"ABI header missing: {ABI_HEADER_PATH}")
    match = re.search(
        r"#define\s+MARKDOWN_ABI_VERSION\s+(\d+)",
        ABI_HEADER_PATH.read_text(encoding="utf-8"),
    )
    if not match:
        raise ValueError("MARKDOWN_ABI_VERSION not found in ABI header")
    return int(match.group(1))


def _rebind_stale_dynamic_rows(other_entries: list) -> None:
    """Rebind surviving auto-managed dynamic rows to the current digest/ABI.

    Kept separate from ``_replace_canonical_dynamic_entries`` to hold the
    function's cyclomatic complexity below the lint threshold.
    """
    for entry in other_entries:
        if (
            isinstance(entry, dict)
            and entry.get("artifact_type") == "dynamic-module"
            and entry.get("managed_by") != "manual"
        ):
            entry["feature_manifest_digest"] = _feature_manifest_digest()
            entry["abi_version"] = _frozen_abi_version()


def _is_generated_dynamic_row(entry: object) -> bool:
    """Return whether one row is a generated linux dynamic-module row.

    Distribution-specific dynamic-module rows (for example ubuntu-24.04)
    share the same (version, libc, arch) identity as the generated linux
    rows and must never be treated as generated or dropped by the updater.
    """
    return (
        isinstance(entry, dict)
        and entry.get("artifact_type") == "dynamic-module"
        and entry.get("os") == "linux"
        and entry.get("managed_by") != "manual"
    )



def _is_dynamic_module_entry(entry: object) -> bool:
    """Return True when ``entry`` describes an OS dynamic-module row.

    The identity's libc field selects the dynamic-module OS set, and an
    explicit ``artifact_type`` must agree with that selection: a row that
    declares a different artifact type is never a dynamic-module row, while a
    row without the field (older matrix inputs) stays eligible.
    """
    if not isinstance(entry, dict):
        return False

    artifact_type = entry.get("artifact_type")
    if artifact_type is not None and artifact_type != "dynamic-module":
        return False

    return _matrix_entry_identity(entry)[1] in OS_TYPES


def _dynamic_entry_sort_key(entry: dict) -> tuple:
    """Return the stable ordering key for a dynamic-module row."""
    identity = _matrix_entry_identity(entry)
    return (version_tuple(identity[0]), identity[1], identity[2])


def _stamp_dynamic_channel(entries: list) -> None:
    """Set ``nginx_channel`` on every generated dynamic row (best effort)."""
    for entry in entries:
        if not _is_generated_dynamic_row(entry):
            continue
        try:
            version = _matrix_entry_identity(entry)[0]
        except (TypeError, ValueError):
            continue
        entry["nginx_channel"] = classify_version(version)


def _is_pending_generated_dynamic_row(entry: object) -> bool:
    """Return whether a generated row is a stale pending/best-effort row."""
    return (
        _is_generated_dynamic_row(entry)
        and entry.get("support_tier") == "best-effort"
    )


def _mark_new_generated_identity_pending(entry: dict) -> dict:
    """Keep an identity that has no reviewed predecessor out of support."""
    entry["support_tier"] = "best-effort"
    entry["verification_state"] = "pending"
    entry["support_stage"] = "best-effort"
    entry["release_blocking"] = False
    entry.setdefault("date", datetime.now(timezone.utc).date().isoformat())
    entry.setdefault("source", NGINX_ORG)
    entry.setdefault(
        "provenance",
        {"kind": NGINX_ORG, "reference": NGINX_DOWNLOAD_URL},
    )
    return entry


def _is_projectable_dynamic_entry(entry: dict) -> bool:
    """Return whether a merged dynamic row may be regenerated."""
    return (
        _is_dynamic_module_entry(entry)
        and entry.get("managed_by") != "manual"
    )


def _replace_canonical_dynamic_entries(data: dict, merged: list[dict]) -> None:
    """Replace generated dynamic-module rows while preserving other artifacts.

    Generated rows are projected through ``_canonical_dynamic_entry`` (which
    refreshes binding keys on existing rows), and stale supported/candidate
    dynamic rows that are no longer generated survive. Surviving auto-managed
    dynamic rows are rebound to the current digest/ABI.
    """
    entries = data.get("entries")
    if not isinstance(entries, list):
        _matrix_error("Canonical release matrix is missing an entries list")

    merged_dynamic = [
        entry for entry in merged if _is_projectable_dynamic_entry(entry)
    ]
    existing_dynamic = [
        entry for entry in entries if _is_generated_dynamic_row(entry)
    ]
    _assert_unique_identities(existing_dynamic, "existing dynamic")
    _assert_unique_identities(merged_dynamic, "generated dynamic")
    existing_by_key = {
        _matrix_entry_identity(entry): entry for entry in existing_dynamic
    }
    dynamic_entries: list[dict] = []
    for legacy_entry in merged_dynamic:
        identity = _matrix_entry_identity(legacy_entry)
        existing = existing_by_key.get(identity)
        canonical = _canonical_dynamic_entry(legacy_entry, existing)
        if existing is None:
            # A version can remain supported while one of its identities was
            # removed as pending and later rediscovered.  Treat the new
            # identity as pending rather than promoting it with its version.
            canonical = _mark_new_generated_identity_pending(canonical)
        dynamic_entries.append(canonical)
    generated_keys = {
        _matrix_entry_identity(entry)
        for entry in dynamic_entries
    }
    other_entries = [
        entry
        for entry in entries
        if not _is_generated_dynamic_row(entry)
        or (
            _matrix_entry_identity(entry) not in generated_keys
            and not _is_pending_generated_dynamic_row(entry)
        )
    ]
    # Rebind surviving auto-managed dynamic rows. Manual rows keep their
    # bindings. Non-module rows must be rebuilt before they are rebound.
    _assert_package_bindings_current(other_entries)
    _rebind_stale_dynamic_rows(other_entries)
    dynamic_entries.sort(key=_dynamic_entry_sort_key)
    data["entries"] = dynamic_entries + other_entries
    _stamp_dynamic_channel(entries)
    data.pop("updated_at", None)
    data.pop("matrix", None)


def _effective_auto_entries(data: dict) -> list[dict]:
    """Read the effective auto-managed rows back from prepared matrix data."""
    entries = _matrix_entry_list(data, MATRIX_PATH)
    auto_entries, _ = _split_matrix_entries(entries, MATRIX_PATH)
    return auto_entries


def _dynamic_binding_map(entries: list[dict]) -> dict[tuple, tuple]:
    """Map every dynamic row identity to its digest and ABI binding.

    The operating system is part of the key because a linux row and a
    distribution row can share version, libc, and architecture.
    """
    return {
        (*_matrix_entry_identity(entry), entry.get("os", "")): (
            entry.get("feature_manifest_digest"),
            entry.get("abi_version"),
        )
        for entry in entries
        if entry.get("artifact_type") == "dynamic-module"
    }


def _binding_is_stale(entry: dict, digest: str, abi_version: int) -> bool:
    """Return whether an auto-managed row declares an out-of-date binding.

    Manual rows are hand-maintained declarations. The updater never rewrites
    them, and the matrix validator owns their reconciliation. An unbound row
    declares no binding to compare, so it is not stale here.
    """
    if entry.get("managed_by") == "manual":
        return False
    declared = (
        entry.get("feature_manifest_digest") is not None
        or entry.get("abi_version") is not None
    )
    return declared and (
        entry.get("feature_manifest_digest") != digest
        or entry.get("abi_version") != abi_version
    )


def _dynamic_bindings_stale(data: dict, digest: str, abi_version: int) -> bool:
    """Return whether any auto-managed row carries a stale binding."""
    if not _is_canonical_document(data):
        return False
    return any(
        _binding_is_stale(entry, digest, abi_version)
        for entry in data.get("entries", [])
    )


def _assert_package_bindings_current(entries: list[dict]) -> None:
    """Refuse to regenerate a matrix whose non-module rows need new evidence.

    Package, image and source rows record the feature manifest of the artifact
    they ship. A manifest or ABI change invalidates them. Rebinding such a row
    without rebuilding the artifact would claim evidence the project does not
    have, so the updater stops and asks for re-verification.
    """
    digest, abi = _feature_manifest_digest(), _frozen_abi_version()
    stale = [
        entry
        for entry in entries
        if entry.get("artifact_type") != "dynamic-module"
        and _binding_is_stale(entry, digest, abi)
    ]
    if stale:
        _matrix_error(
            "ERROR: non-module matrix rows carry stale feature-manifest or ABI "
            "bindings. Rebuild and re-verify those artifacts before regenerating "
            "the matrix."
        )


def _matrix_bindings_stale(data: dict) -> bool:
    """Return whether a canonical matrix carries stale dynamic bindings."""
    if not _is_canonical_document(data):
        return False
    return _dynamic_bindings_stale(
        data, _feature_manifest_digest(), _frozen_abi_version()
    )


def _prepare_matrix_data(
    data: dict, merged: list[dict], diff: MatrixDiff
) -> list[dict] | None:
    """Apply the generated rows to ``data``; return the effective rows or ``None``.

    ``None`` means preparation failed. Callers must report it as an error, never
    as a successful no-op.
    """
    effective_merged = _mark_new_versions_pending(merged, diff)
    try:
        if _is_canonical_document(data):
            _replace_canonical_dynamic_entries(data, effective_merged)
        else:
            data["updated_at"] = datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            data["matrix"] = effective_merged
            _update_entries_for_added_versions(data, diff)
    except (TypeError, ValueError, OSError) as exc:
        print(f"Error preparing matrix update: {exc}", file=sys.stderr)
        return None
    return effective_merged


def _finalize_effective_diff(
    data: dict, current_auto: list[dict], diff: MatrixDiff
) -> MatrixDiff:
    """Recompute the effective diff and include binding changes."""
    effective_auto = _effective_auto_entries(data)
    effective_diff = diff_matrix(current_auto, effective_auto)
    effective_diff.retained_versions = list(diff.retained_versions)
    retained = set(effective_diff.retained_versions)
    effective_diff.removed_versions = [
        version
        for version in effective_diff.removed_versions
        if version not in retained
    ]
    return effective_diff


def _effective_write_needed(
    diff: MatrixDiff, data: dict, before_bindings: dict
) -> bool:
    """Include binding refreshes in the write decision."""
    if _dynamic_binding_map(data.get("entries", [])) != before_bindings:
        diff.has_changes = True
    return diff.has_changes


def _run_write_mode(
    data: dict,
    merged: list[dict],
    diff: MatrixDiff,
    current_auto: list[dict],
) -> int:
    """Execute the write-mode workflow to persist the updated release matrix, replace
    the generated documentation table, and emit a machine-readable matrix-diff.

    ``matrix-diff.json`` describes the *effective* change, not raw upstream
    discovery.  Supported rows retained by policy never appear as removals.

    If a doc-generation or doc-write step fails, attempt matrix rollback.

    Returns:
        int: 0 on success, 1 on error.
    """
    # Back up original matrix contents in memory for rollback
    try:
        matrix_backup = MATRIX_PATH.read_text()
    except OSError:
        matrix_backup = None

    before_bindings = _dynamic_binding_map(data.get("entries", []))
    effective_merged = _prepare_matrix_data(data, merged, diff)
    if effective_merged is None:
        return 1

    # The raw discovery diff can report a supported version as "removed" even
    # though the effective matrix retains that row by policy.  Recompute the
    # diff from the effective entries so PR metadata describes applied changes.
    effective_diff = _finalize_effective_diff(data, current_auto, diff)
    _log_diff_summary(effective_diff)

    if not _effective_write_needed(effective_diff, data, before_bindings):
        print(
            "Matrix is up to date after policy retention — "
            "no effective changes."
        )
        with contextlib.suppress(OSError):
            DIFF_PATH.unlink(missing_ok=True)
        return 0

    # Write matrix via crash-safe temp+rename
    try:
        write_matrix(MATRIX_PATH, data)
    except (OSError, ValueError, TypeError) as exc:
        print(f"Error writing {MATRIX_PATH}: {exc}", file=sys.stderr)
        return 1

    # Generate new doc content (restores matrix on SystemExit)
    if _is_canonical_document(data):
        try:
            doc_entries = _matrix_entry_list(data, MATRIX_PATH)
        except SystemExit:
            _restore_matrix_backup(matrix_backup)
            raise
        except (TypeError, ValueError, OSError) as exc:
            _restore_matrix_backup(matrix_backup)
            print(f"Error reading canonical matrix: {exc}", file=sys.stderr)
            return 1
    else:
        doc_entries = effective_merged
    new_doc_content = _write_doc_with_rollback(doc_entries, matrix_backup)

    # Write doc atomically (restores matrix on failure)
    result = _atomic_doc_write(new_doc_content, matrix_backup)
    if result != 0:
        return result

    # Write matrix-diff.json (non-fatal).  Omit the file when the effective
    # matrix has no entry changes so a no-op run cannot create a PR.
    if effective_diff.has_changes:
        try:
            write_diff_file(effective_diff, DIFF_PATH)
        except (OSError, ValueError, TypeError) as exc:
            print(f"Warning: failed to write {DIFF_PATH}: {exc}", file=sys.stderr)
    else:
        with contextlib.suppress(OSError):
            DIFF_PATH.unlink(missing_ok=True)

    return 0


def _collect_supported_versions() -> list[str]:
    """Fetch and validate supported nginx versions from nginx.org."""
    try:
        download_html = fetch_download_page(NGINX_DOWNLOAD_URL)
    except URLError as exc:
        raise RuntimeError(
            f"Error fetching nginx download page from {NGINX_DOWNLOAD_URL}: {exc}"
        ) from exc

    download_versions = parse_nginx_versions(download_html)
    if not download_versions:
        raise RuntimeError(
            "Error: zero nginx versions parsed from the nginx.org download page"
        )

    min_version = read_min_version(INSTALL_SCRIPT_PATH)
    if versions := filter_versions(sorted(download_versions), min_version):
        return versions
    else:
        raise RuntimeError(
            "Error: no nginx.org versions satisfy the minimum supported NGINX version"
        )


def main(
    argv: list[str] | None = None,
) -> int:
    """Run the matrix updater end-to-end.

    Orchestrates the full fetch → parse → filter → load → compute → merge →
    diff → write pipeline, respecting ``--dry-run`` and ``--check-only``
    modes.

    Parameters
    ----------
    argv:
        Optional argument list for testability.  When ``None``,
        ``argparse`` reads from ``sys.argv[1:]``.

    Returns
    -------
    int
        Exit code: 0 on success, 1 on error, 2 on stale matrix
        (``--check-only`` only).
    """
    args = parse_args(argv)

    # In normal write mode, remove any pre-existing matrix-diff.json so that
    # a stale file from a previous run cannot falsely signal changes.
    if not args.dry_run and not args.check_only:
        with contextlib.suppress(OSError):
            DIFF_PATH.unlink(missing_ok=True)
    try:
        versions = _collect_supported_versions()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1

    # --- Load existing matrix ------------------------------------------------
    data, current_auto, manual_entries = load_matrix(MATRIX_PATH)
    bindings_stale = _matrix_bindings_stale(data)

    # --- Compute desired auto entries and merge ------------------------------
    desired_auto = compute_matrix(versions, OS_TYPES, ARCHS)
    retained_entries = _retained_auto_entries(current_auto, desired_auto)
    if retained_entries:
        # Supported rows are release promises.  Keep them in the desired set so
        # the diff and PR text do not claim a removal that policy rejects.
        desired_auto = desired_auto + retained_entries
    merged = merge_matrix(desired_auto, manual_entries)

    # --- Diff current auto vs desired auto -----------------------------------
    diff = diff_matrix(current_auto, desired_auto)
    diff.retained_versions = sorted(
        {
            _matrix_entry_identity(entry)[0]
            for entry in retained_entries
        },
        key=version_tuple,
    )

    # --- Log additions / removals to stdout ----------------------------------
    # Write mode logs the effective diff after policy retention; read-only
    # modes log the raw discovery diff.
    if args.check_only or args.dry_run:
        _log_diff_summary(diff)

    # --- Handle based on mode ------------------------------------------------
    if not diff.has_changes and not bindings_stale:
        print(MATRIX_UP_TO_DATE_MESSAGE)
        return 0
    if args.check_only:
        return _run_check_only(data, merged, current_auto, diff)
    if args.dry_run:
        return _run_dry_run(data, merged, current_auto, diff)
    # --- Normal write mode ---------------------------------------------------
    return _run_write_mode(data, merged, diff, current_auto)


if __name__ == "__main__":
    sys.exit(main())

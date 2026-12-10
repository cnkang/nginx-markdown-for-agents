"""Validate and build the release SBOM index.

release/provenance-policy.json requires every published artifact to carry an
SPDX JSON SBOM whose digest is bound to the artifact digest in
``sbom-index.json``.  Before this module the policy named a binding file that
no tool produced, so a release could publish with no SBOM evidence at all.

The module is deliberately dependency-free.  It validates the index against the
release manifest, the candidate SHA, the feature-manifest digest, the ABI
version, and the SPDX files on disk.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import sys
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.lib.path_validation import (  # noqa: E402
    validate_filename_strict,
    validate_read_path,
)

SCHEMA_VERSION = 2
SBOM_FORMAT = "spdx-json"
INVENTORY_SCHEMA_VERSION = 2

SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
CANDIDATE_RE = re.compile(r"[0-9a-f]{40}\Z")
FEATURE_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
RUN_ID_RE = re.compile(r"\d+\Z", re.ASCII)

# The production closure is not identical for every official target: the
# x86_64 closure carries x86-gated CPU detection crates that aarch64 does not
# resolve.  An inventory is therefore bound per architecture family, and each
# family covers both libc variants because their closures are byte-identical.
INVENTORY_FAMILIES = ("aarch64", "x86_64")
INVENTORY_TARGETS: dict[str, frozenset[str]] = {
    "aarch64": frozenset(
        {"aarch64-unknown-linux-gnu", "aarch64-unknown-linux-musl"}
    ),
    "x86_64": frozenset(
        {"x86_64-unknown-linux-gnu", "x86_64-unknown-linux-musl"}
    ),
}
ARCH_ALIASES = {
    "aarch64": "aarch64",
    "amd64": "x86_64",
    "arm64": "aarch64",
    "x86_64": "x86_64",
}

TOP_LEVEL_FIELDS = {
    "schema_version",
    "candidate_sha",
    "feature_manifest_digest",
    "abi_version",
    "producer",
    "entries",
}
# Optional until a binary artifact is present; then required and checked.
OPTIONAL_TOP_LEVEL_FIELDS = {
    "production_rust_inventory",
}
REQUIRED_PRODUCTION_CRATES = ("blake3", "brotli", "brotli-decompressor")
# Production manifests emit "dynamic-module"; the RC.2 rehearsal used
# "module-tarball". Accept both so format aliases cannot skip the inventory.
BINARY_FORMATS = {
    "deb",
    "rpm",
    "tarball",
    "tar.gz",
    "dynamic-module",
    "module-tarball",
}
SOURCE_OR_SCRIPT_SUFFIXES = (
    "-source-",
    "-installer-",
    ".asc",
    "SHA256SUMS",
)
ENTRY_FIELDS = {
    "artifact",
    "artifact_sha256",
    "artifact_identity",
    "sbom_file",
    "sbom_sha256",
    "sbom_format",
    "candidate_sha",
    "feature_manifest_digest",
    "abi_version",
}
PRODUCER_FIELDS = {"workflow", "run_id", "attempt"}


def require_within(
    resolved: pathlib.Path, root: str | pathlib.Path, *, purpose: str
) -> pathlib.Path:
    """Refuse a resolved path when it escapes the resolved ``root``.

    The release tools take operator and agent supplied paths.  Resolving a
    path is not enough: an absolute path or a symlink can point outside the
    directory the caller meant to read.
    """
    root_real = os.path.realpath(str(root))
    candidate_real = os.path.realpath(str(resolved))
    if os.path.commonpath([root_real, candidate_real]) != root_real:
        raise ValueError(
            f"{purpose} must stay within {root_real}: {candidate_real}"
        )
    return pathlib.Path(candidate_real)


def resolve_within(
    path: str | pathlib.Path,
    root: str | pathlib.Path,
    *,
    purpose: str,
    must_exist: bool = True,
) -> pathlib.Path:
    """Validate a path and require that it stays inside ``root``."""
    resolved = validate_read_path(path, purpose=purpose, must_exist=must_exist)
    return require_within(resolved, root, purpose=purpose)


def sha256_file(path: str | pathlib.Path, *, root: str | pathlib.Path) -> str:
    """Return the hex SHA-256 digest of a file inside ``root``."""
    resolved = validate_read_path(path, purpose="artifact or SBOM")
    resolved = require_within(resolved, root, purpose="artifact or SBOM")
    digest = hashlib.sha256()
    # The path is confined to the caller's root by require_within above.
    with resolved.open("rb") as handle:  # NOSONAR
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: str | pathlib.Path, *, root: str | pathlib.Path) -> Any:
    """Load a JSON document inside ``root``, raising ValueError on failure."""
    resolved = validate_read_path(path, purpose="JSON document")
    resolved = require_within(resolved, root, purpose="JSON document")
    # The path is confined to the caller's root by require_within above.
    try:
        return json.loads(resolved.read_text(encoding="utf-8"))  # NOSONAR
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: invalid JSON: {error}") from error


def _release_tag(manifest: dict[str, Any]) -> str | None:
    """Return the git tag when this manifest describes a tag publication."""
    git = manifest.get("git")
    if isinstance(git, dict):
        tag = git.get("tag")
        if isinstance(tag, str) and tag:
            return tag
    workflow = manifest.get("workflow")
    if isinstance(workflow, dict) and workflow.get("ref_type") == "tag":
        raise ValueError("tag release manifest has no git.tag")
    return None


def _published_filename(tag: str, kind: str) -> str:
    """Return the canonical basename a tag release publishes.

    The tag is one path segment. SemVer build metadata may contain ``+``, so
    the basename allowlist used for inventory files is too narrow here.
    """
    if (
        not isinstance(tag, str)
        or not tag
        or tag in {".", ".."}
        or "/" in tag
        or "\\" in tag
        or tag.startswith(".")
    ):
        raise ValueError(f"release tag is not a single path segment: {tag!r}")
    if kind == "source":
        name = f"nginx-markdown-for-agents-source-{tag}.tar.gz"
    elif kind == "installer":
        name = f"nginx-markdown-for-agents-installer-{tag}.sh"
    else:
        raise ValueError(f"unknown published artifact kind {kind!r}")
    if pathlib.Path(name).name != name:
        raise ValueError(f"{kind} artifact name is not a basename: {name!r}")
    return name


def _index_artifact(
    indexed: dict[str, dict[str, Any]], name: str, row: dict[str, Any]
) -> None:
    if name in indexed:
        raise ValueError(f"release manifest repeats the artifact {name!r}")
    indexed[name] = row


def _tag_publication_rows(
    manifest: dict[str, Any], tag: str
) -> dict[str, dict[str, Any]]:
    """Return the source archive and installer a tag release publishes.

    Dispatch manifests have no git.tag, so they never reach this function and
    the SBOM gate does not require those files.
    """
    source_name = _published_filename(tag, "source")
    installer_name = _published_filename(tag, "installer")
    source = manifest.get("source")
    if not isinstance(source, dict) or source.get("available") is not True:
        raise ValueError("tag release manifest has no published source archive")
    archive_url = source.get("archive_url")
    if not isinstance(archive_url, str) or not archive_url.endswith("/" + source_name):
        raise ValueError(
            "tag release source.archive_url does not name the published bundle "
            f"{source_name}"
        )
    source_sha = source.get("sha256")
    if not isinstance(source_sha, str) or SHA256_RE.fullmatch(source_sha) is None:
        raise ValueError("tag release source archive has no sha256")
    installer = manifest.get("installer")
    if not isinstance(installer, dict):
        raise ValueError("tag release manifest has no installer identity")
    if installer.get("filename") != installer_name:
        raise ValueError(
            "installer.filename must be the published installer script "
            f"{installer_name}"
        )
    installer_sha = installer.get("sha256")
    if (
        not isinstance(installer_sha, str)
        or SHA256_RE.fullmatch(installer_sha) is None
    ):
        raise ValueError("tag release installer has no sha256")
    return {
        source_name: {
            "filename": source_name,
            "sha256": source_sha,
            "format": "source",
        },
        installer_name: {
            "filename": installer_name,
            "sha256": installer_sha,
            "format": "installer",
        },
    }


def manifest_artifacts(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return every published artifact the SBOM index must bind, by filename.

    Package rows are always required. A tag release also publishes the source
    archive (``source.sha256`` and the canonical bundle name) and the installer
    (``installer.filename`` and ``installer.sha256``). A dispatch manifest has
    no git.tag, so those two assets are not required.
    """
    rows = manifest.get("packages")
    if not isinstance(rows, list):
        raise ValueError("release manifest has no packages list")
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("release manifest package row is not an object")
        name = row.get("filename")
        if not isinstance(name, str) or not name:
            raise ValueError("release manifest package row has no filename")
        _index_artifact(indexed, name, row)
    if not indexed:
        raise ValueError("release manifest lists no artifacts")
    tag = _release_tag(manifest)
    if tag is not None:
        for name, row in _tag_publication_rows(manifest, tag).items():
            _index_artifact(indexed, name, row)
    return indexed


def _require(condition: bool, message: str, errors: list[str]) -> None:
    if not condition:
        errors.append(message)


def _validate_producer(producer: Any, errors: list[str]) -> None:
    if not isinstance(producer, dict):
        errors.append("producer must be an object")
        return
    extra = set(producer) - PRODUCER_FIELDS
    missing = PRODUCER_FIELDS - set(producer)
    _require(not extra, f"producer has unknown fields: {sorted(extra)}", errors)
    _require(not missing, f"producer is missing fields: {sorted(missing)}", errors)
    if missing:
        return
    _require(
        isinstance(producer["workflow"], str) and bool(producer["workflow"]),
        "producer.workflow must be a non-empty string",
        errors,
    )
    _require(
        isinstance(producer["run_id"], str)
        and RUN_ID_RE.fullmatch(producer["run_id"]) is not None,
        "producer.run_id must be a numeric string",
        errors,
    )
    _require(
        isinstance(producer["attempt"], int) and producer["attempt"] >= 1,
        "producer.attempt must be a positive integer",
        errors,
    )


def _validate_entry_shape(entry: Any, position: int, errors: list[str]) -> None:
    if not isinstance(entry, dict):
        errors.append(f"entry {position} is not an object")
        return
    extra = set(entry) - ENTRY_FIELDS
    missing = ENTRY_FIELDS - set(entry)
    _require(not extra, f"entry {position} has unknown fields: {sorted(extra)}", errors)
    _require(not missing, f"entry {position} is missing fields: {sorted(missing)}", errors)
    if missing:
        return
    name = entry["artifact"]
    _require(
        isinstance(name, str) and bool(name),
        f"entry {position} artifact must be a non-empty string",
        errors,
    )
    _require(
        isinstance(entry["artifact_sha256"], str)
        and SHA256_RE.fullmatch(entry["artifact_sha256"]) is not None,
        f"entry {position} artifact_sha256 must be 64 lowercase hex characters",
        errors,
    )
    _require(
        isinstance(entry["artifact_identity"], str) and bool(entry["artifact_identity"]),
        f"entry {position} artifact_identity must be a non-empty string",
        errors,
    )
    sbom_file = entry["sbom_file"]
    _require(
        isinstance(sbom_file, str)
        and bool(sbom_file)
        and not sbom_file.startswith("/")
        and ".." not in pathlib.PurePosixPath(sbom_file).parts,
        f"entry {position} sbom_file must be a relative path without '..'",
        errors,
    )
    _require(
        isinstance(entry["sbom_sha256"], str)
        and SHA256_RE.fullmatch(entry["sbom_sha256"]) is not None,
        f"entry {position} sbom_sha256 must be 64 lowercase hex characters",
        errors,
    )
    _require(
        entry["sbom_format"] == SBOM_FORMAT,
        f"entry {position} sbom_format must be {SBOM_FORMAT!r}",
        errors,
    )
    _require(
        isinstance(entry["candidate_sha"], str)
        and CANDIDATE_RE.fullmatch(entry["candidate_sha"]) is not None,
        f"entry {position} candidate_sha must be 40 lowercase hex characters",
        errors,
    )
    _require(
        isinstance(entry["feature_manifest_digest"], str)
        and FEATURE_DIGEST_RE.fullmatch(entry["feature_manifest_digest"]) is not None,
        f"entry {position} feature_manifest_digest must be 'sha256:<64 hex>'",
        errors,
    )
    _require(
        isinstance(entry["abi_version"], int) and entry["abi_version"] >= 1,
        f"entry {position} abi_version must be a positive integer",
        errors,
    )


SUPPORTED_SPDX_VERSIONS = {"SPDX-2.2", "SPDX-2.3"}


def _load_spdx_identifier(
    path: pathlib.Path, root: pathlib.Path, errors: list[str]
) -> None:
    """Require a supported SPDX JSON document with a package inventory."""
    try:
        document = load_json(path, root=root)
    except ValueError as error:
        errors.append(str(error))
        return
    if not isinstance(document, dict):
        errors.append(f"{path}: SBOM document is not a JSON object")
        return
    version = document.get("spdxVersion")
    if not isinstance(version, str) or version not in SUPPORTED_SPDX_VERSIONS:
        errors.append(
            f"{path}: unsupported SPDX version {version!r}; expected one of "
            f"{sorted(SUPPORTED_SPDX_VERSIONS)}"
        )
        return
    if not isinstance(document.get("SPDXID"), str):
        errors.append(f"{path}: SPDX document has no SPDXID")
    packages = document.get("packages")
    if not isinstance(packages, list):
        errors.append(f"{path}: SPDX document has no packages array")
    elif not packages:
        errors.append(f"{path}: SPDX document lists no packages")


def artifact_needs_production_inventory(name: str, row: dict[str, Any] | None = None) -> bool:
    """Return True when the artifact statically links the converter closure.

    An explicit format wins. Filename tokens such as ``-source-`` apply only
    when the row has no recognized format, so a binary whose version contains
    that token still requires an inventory.
    """
    if row is not None:
        fmt = str(row.get("format", "")).lower()
        if fmt in BINARY_FORMATS:
            return True
        if fmt in {"source", "installer", "checksums", "signature"}:
            return False
    lower = name.lower()
    if any(token in lower for token in SOURCE_OR_SCRIPT_SUFFIXES):
        return False
    if lower.endswith((".sh", ".asc")):
        return False
    return lower.endswith((".deb", ".rpm", ".tar.gz"))


def _validate_inventory_ref_shape(
    inventory_ref: dict[str, Any], errors: list[str]
) -> bool:
    """Validate the index-side inventory pointer. Return False when incomplete."""
    required = {"file", "sha256", "package_count"}
    extra = set(inventory_ref) - required
    missing = required - set(inventory_ref)
    _require(
        not extra,
        f"production_rust_inventory has unknown fields: {sorted(extra)}",
        errors,
    )
    _require(
        not missing,
        f"production_rust_inventory is missing fields: {sorted(missing)}",
        errors,
    )
    if missing:
        return False
    inventory_file = inventory_ref["file"]
    _require(
        isinstance(inventory_file, str)
        and bool(inventory_file)
        and not inventory_file.startswith("/")
        and ".." not in pathlib.PurePosixPath(inventory_file).parts,
        "production_rust_inventory.file must be a relative path without '..'",
        errors,
    )
    _require(
        isinstance(inventory_ref["sha256"], str)
        and SHA256_RE.fullmatch(inventory_ref["sha256"]) is not None,
        "production_rust_inventory.sha256 must be 64 lowercase hex characters",
        errors,
    )
    _require(
        isinstance(inventory_ref["package_count"], int)
        and inventory_ref["package_count"] >= 1,
        "production_rust_inventory.package_count must be a positive integer",
        errors,
    )
    return True


def _load_inventory_document(
    inventory_ref: dict[str, Any],
    sbom_dir: pathlib.Path,
    errors: list[str],
) -> dict[str, Any] | None:
    """Load and digest-check the inventory file under ``sbom_dir``."""
    try:
        inventory_file = validate_filename_strict(
            str(inventory_ref["file"]), purpose="production inventory file"
        )
    except ValueError as error:
        errors.append(str(error))
        return None
    try:
        path = require_within(
            sbom_dir / inventory_file,
            sbom_dir,
            purpose="production inventory file",
        )
    except ValueError:
        errors.append("production_rust_inventory.file escapes the SBOM directory")
        return None
    if not path.is_file():
        errors.append(f"production Rust inventory file is missing: {inventory_file}")
        return None
    digest = sha256_file(path, root=sbom_dir)
    _require(
        digest == inventory_ref["sha256"],
        "production_rust_inventory.sha256 does not match the file on disk",
        errors,
    )
    try:
        document = load_json(path, root=sbom_dir)
    except ValueError as error:
        errors.append(str(error))
        return None
    if not isinstance(document, dict):
        errors.append("production Rust inventory must be a JSON object")
        return None
    return document


INVENTORY_DOCUMENT_FIELDS = {
    "schema_version",
    "inventory_kind",
    "candidate_sha",
    "package",
    "features",
    "targets",
    "package_count",
    "closure_sha256",
    "packages",
}
INVENTORY_PACKAGE_FIELDS = {"name", "version", "kind"}
DEV_ONLY_CRATES = frozenset({"proptest", "serde_json", "toml"})


def closure_digest(packages: list[dict[str, Any]]) -> str:
    """Return a stable digest of the sorted package identities.

    The inventory is only trustworthy if its package list is exactly the list
    the digest covers.  A stale or hand-edited package list then fails on the
    digest instead of quietly claiming a closure the build never resolved.
    """
    lines = sorted(f"{row['name']} {row['version']}" for row in packages)
    return hashlib.sha256(("\n".join(lines) + "\n").encode("utf-8")).hexdigest()


def artifact_family(row: dict[str, Any]) -> str | None:
    """Return the architecture family a release-manifest row belongs to."""
    return ARCH_ALIASES.get(str(row.get("arch", "")).strip().lower())


def _validate_inventory_header(
    document: dict[str, Any],
    inventory_ref: dict[str, Any],
    *,
    family: str,
    expectation: dict[str, Any],
    errors: list[str],
) -> None:
    """Validate the identity fields of one production inventory document."""
    extra = set(document) - INVENTORY_DOCUMENT_FIELDS
    missing = INVENTORY_DOCUMENT_FIELDS - set(document)
    _require(
        not extra,
        f"production Rust inventory has unknown fields: {sorted(extra)}",
        errors,
    )
    _require(
        not missing,
        f"production Rust inventory is missing fields: {sorted(missing)}",
        errors,
    )
    if missing:
        return
    _require(
        document["schema_version"] == INVENTORY_SCHEMA_VERSION,
        f"production Rust inventory schema_version must be {INVENTORY_SCHEMA_VERSION}",
        errors,
    )
    _require(
        document["inventory_kind"] == "rust-production-closure",
        "production Rust inventory_kind must be rust-production-closure",
        errors,
    )
    _require(
        document["candidate_sha"] == expectation["candidate_sha"],
        "production Rust inventory candidate_sha does not match the index",
        errors,
    )
    _require(
        document["package"] == "nginx-markdown-converter",
        "production Rust inventory package must be nginx-markdown-converter",
        errors,
    )
    expected_features = expectation.get("features")
    _require(
        isinstance(document["features"], str) and bool(document["features"]),
        "production Rust inventory features must be a non-empty string",
        errors,
    )
    if expected_features is not None:
        _require(
            document["features"] == expected_features,
            f"production Rust inventory features {document['features']!r} do not "
            f"match the official build feature set {expected_features!r}",
            errors,
        )
    targets = document["targets"]
    if not isinstance(targets, list) or not all(
        isinstance(item, str) for item in targets
    ):
        errors.append("production Rust inventory targets must be a list of strings")
        return
    expected_targets = INVENTORY_TARGETS[family]
    _require(
        len(targets) == len(set(targets)),
        "production Rust inventory targets must be unique",
        errors,
    )
    _require(
        set(targets) == expected_targets,
        f"production Rust inventory targets {sorted(set(targets))} do not match "
        f"the verified {family} closure targets {sorted(expected_targets)}",
        errors,
    )
    _require(
        isinstance(document["closure_sha256"], str)
        and SHA256_RE.fullmatch(document["closure_sha256"]) is not None,
        "production Rust inventory closure_sha256 must be 64 lowercase hex characters",
        errors,
    )
    packages = document["packages"]
    _require(
        isinstance(packages, list) and bool(packages),
        "production Rust inventory lists no packages",
        errors,
    )
    if isinstance(packages, list) and packages:
        _require(
            document["package_count"] == len(packages) == inventory_ref["package_count"],
            "production Rust inventory package_count does not match packages",
            errors,
        )


def _validate_inventory_packages(
    packages: list[Any],
    *,
    document: dict[str, Any],
    expectation: dict[str, Any],
    errors: list[str],
) -> None:
    """Validate package identities, versions, and the closure digest."""
    identities: set[tuple[str, str]] = set()
    names: set[str] = set()
    shaped = True
    for position, row in enumerate(packages):
        if not isinstance(row, dict) or set(row) != INVENTORY_PACKAGE_FIELDS:
            errors.append(
                f"production Rust inventory package {position} must have exactly "
                "name, version, and kind"
            )
            shaped = False
            continue
        name, version = row["name"], row["version"]
        if not (
            isinstance(name, str)
            and bool(name)
            and isinstance(version, str)
            and bool(version)
            and row["kind"] == "production"
        ):
            errors.append(
                f"production Rust inventory package {position} is not a production "
                "package with a name and version"
            )
            shaped = False
            continue
        identity = (name, version)
        if identity in identities:
            errors.append(
                f"production Rust inventory repeats the package identity {identity}"
            )
        identities.add(identity)
        names.add(name)
    if not shaped:
        return
    for required_name in REQUIRED_PRODUCTION_CRATES:
        _require(
            required_name in names,
            f"production Rust inventory missing required crate {required_name!r}",
            errors,
        )
    leaked = sorted(names & DEV_ONLY_CRATES)
    _require(
        not leaked,
        f"production Rust inventory includes non-production crates: {leaked}",
        errors,
    )
    lock_packages = expectation.get("lock_packages")
    if lock_packages is not None:
        unknown = sorted(identities - lock_packages)
        _require(
            not unknown,
            "production Rust inventory claims crate versions the converter "
            f"Cargo.lock does not resolve: {unknown}",
            errors,
        )
    expected_digest = document.get("closure_sha256")
    _require(
        closure_digest(packages) == expected_digest,
        "production Rust inventory closure_sha256 does not match its packages",
        errors,
    )


def _validate_inventory_document(
    document: dict[str, Any],
    inventory_ref: dict[str, Any],
    *,
    family: str,
    expectation: dict[str, Any],
    errors: list[str],
) -> None:
    """Validate one inventory document: identity, coverage, and package list."""
    before = len(errors)
    _validate_inventory_header(
        document,
        inventory_ref,
        family=family,
        expectation=expectation,
        errors=errors,
    )
    packages = document.get("packages")
    if not isinstance(packages, list) or not packages:
        return
    if len(errors) != before:
        # A wrong identity or target already invalidates the document; package
        # checks would only add noise to the same rejection.
        return
    _validate_inventory_packages(
        packages,
        document=document,
        expectation=expectation,
        errors=errors,
    )


def _validate_production_inventory(
    inventory_map: Any,
    *,
    sbom_dir: pathlib.Path | None,
    expectation: dict[str, Any],
    errors: list[str],
) -> set[str]:
    """Validate the per-family inventory map and return the covered families."""
    if not isinstance(inventory_map, dict):
        errors.append("production_rust_inventory must be an object keyed by architecture")
        return set()
    unknown = sorted(set(inventory_map) - set(INVENTORY_FAMILIES))
    _require(
        not unknown,
        f"production_rust_inventory has unknown architecture keys: {unknown}",
        errors,
    )
    covered: set[str] = set()
    for family in sorted(set(inventory_map) & set(INVENTORY_FAMILIES)):
        inventory_ref = inventory_map[family]
        if not isinstance(inventory_ref, dict):
            errors.append(
                f"production_rust_inventory.{family} must be an object"
            )
            continue
        if not _validate_inventory_ref_shape(inventory_ref, errors):
            continue
        covered.add(family)
        if sbom_dir is None:
            continue
        document = _load_inventory_document(inventory_ref, sbom_dir, errors)
        if document is None:
            continue
        _validate_inventory_document(
            document,
            inventory_ref,
            family=family,
            expectation=expectation,
            errors=errors,
        )
    return covered


def _validate_top_level(
    index: dict[str, Any], expected_candidate_sha: str, errors: list[str]
) -> tuple[str, str, Any] | None:
    """Check the top-level fields and return (candidate, feature, abi)."""
    extra = set(index) - TOP_LEVEL_FIELDS - OPTIONAL_TOP_LEVEL_FIELDS
    missing = TOP_LEVEL_FIELDS - set(index)
    _require(not extra, f"index has unknown fields: {sorted(extra)}", errors)
    _require(not missing, f"index is missing fields: {sorted(missing)}", errors)
    if missing:
        return None
    _require(
        index["schema_version"] == SCHEMA_VERSION,
        f"schema_version must be {SCHEMA_VERSION}",
        errors,
    )
    candidate = index["candidate_sha"]
    _require(
        isinstance(candidate, str) and CANDIDATE_RE.fullmatch(candidate) is not None,
        "candidate_sha must be 40 lowercase hex characters",
        errors,
    )
    _require(
        candidate == expected_candidate_sha,
        f"candidate_sha {candidate!r} is not the expected {expected_candidate_sha!r}",
        errors,
    )
    feature_digest = index["feature_manifest_digest"]
    _require(
        isinstance(feature_digest, str)
        and FEATURE_DIGEST_RE.fullmatch(feature_digest) is not None,
        "feature_manifest_digest must be 'sha256:<64 hex>'",
        errors,
    )
    _require(
        isinstance(index["abi_version"], int) and index["abi_version"] >= 1,
        "abi_version must be a positive integer",
        errors,
    )
    _validate_producer(index.get("producer"), errors)
    return candidate, feature_digest, index["abi_version"]


def _check_entry_binding(
    entry: dict[str, Any],
    artifacts: dict[str, dict[str, Any]],
    candidate: str,
    feature_digest: str,
    abi_version: Any,
    errors: list[str],
) -> None:
    """Check one entry against the manifest and the index-level values."""
    name = entry["artifact"]
    row = artifacts.get(name)
    if row is None:
        errors.append(f"SBOM entry names an artifact the manifest does not list: {name!r}")
        return
    _require(
        entry.get("artifact_sha256") == str(row.get("sha256", "")),
        f"{name}: artifact_sha256 does not match the release manifest",
        errors,
    )
    _require(
        entry.get("artifact_identity") == artifact_identity(row),
        f"{name}: artifact_identity does not match the release manifest",
        errors,
    )
    _require(
        entry.get("candidate_sha") == candidate,
        f"{name}: entry candidate_sha differs from the index candidate_sha",
        errors,
    )
    _require(
        entry.get("feature_manifest_digest") == feature_digest,
        f"{name}: entry feature_manifest_digest differs from the index value",
        errors,
    )
    _require(
        entry.get("abi_version") == abi_version,
        f"{name}: entry abi_version differs from the index value",
        errors,
    )


def _check_entry_file(
    entry: dict[str, Any], sbom_dir: pathlib.Path, errors: list[str]
) -> None:
    """Check the SBOM file that one entry names."""
    name = entry["artifact"]
    sbom_path = (sbom_dir / str(entry.get("sbom_file", ""))).resolve()
    try:
        sbom_path.relative_to(sbom_dir.resolve())
    except ValueError:
        errors.append(f"{name}: sbom_file escapes the SBOM directory")
        return
    if not sbom_path.is_file():
        errors.append(f"{name}: SBOM file is missing: {entry.get('sbom_file')}")
        return
    _require(
        sha256_file(sbom_path, root=sbom_dir) == entry.get("sbom_sha256"),
        f"{name}: sbom_sha256 does not match the file on disk",
        errors,
    )
    _load_spdx_identifier(sbom_path, sbom_dir, errors)


def _validate_expected_binding(
    feature_digest: str,
    abi_version: Any,
    expected_feature_digest: str | None,
    expected_abi_version: int | None,
    errors: list[str],
) -> None:
    """Compare the index's self-asserted build identity with the expected one."""
    if expected_feature_digest is not None:
        _require(
            feature_digest == expected_feature_digest,
            f"feature_manifest_digest {feature_digest!r} is not the expected "
            f"{expected_feature_digest!r}",
            errors,
        )
    if expected_abi_version is not None:
        _require(
            abi_version == expected_abi_version,
            f"abi_version {abi_version!r} is not the expected "
            f"{expected_abi_version!r}",
            errors,
        )


def _validate_entries(
    entries: list[Any],
    artifacts: dict[str, dict[str, Any]],
    *,
    candidate: str,
    feature_digest: str,
    abi_version: Any,
    sbom_dir: pathlib.Path | None,
    require_all: bool,
    errors: list[str],
) -> set[str]:
    """Validate every entry and return the artifact names they cover."""
    seen: set[str] = set()
    for position, entry in enumerate(entries):
        _validate_entry_shape(entry, position, errors)
        if not isinstance(entry, dict) or not isinstance(entry.get("artifact"), str):
            continue
        name = entry["artifact"]
        if name in seen:
            errors.append(f"duplicate SBOM entry for {name!r}")
        seen.add(name)
        _check_entry_binding(
            entry, artifacts, candidate, feature_digest, abi_version, errors
        )
        if sbom_dir is not None:
            _check_entry_file(entry, sbom_dir, errors)
    if require_all:
        missing_entries = sorted(set(artifacts) - seen)
        _require(
            not missing_entries,
            f"artifacts without an SBOM entry: {missing_entries}",
            errors,
        )
    return seen


def validate_index(
    index: dict[str, Any],
    manifest: dict[str, Any],
    *,
    expected_candidate_sha: str,
    sbom_dir: pathlib.Path | None = None,
    require_all: bool = True,
    expected_build: dict[str, Any] | None = None,
) -> list[str]:
    """Return every defect in the SBOM index. An empty list means valid.

    ``expected_candidate_sha`` binds the index to the commit under test.  The
    feature-manifest digest, the ABI version, the production feature set, and
    the lockfile identities are self-asserted inside the index and its
    inventories unless the caller passes ``expected_build`` from the checked-out
    tree.  An index that claims a different build than the one under test must
    be rejected, not accepted because its parts agree with each other.
    """
    if not isinstance(index, dict):
        return ["SBOM index must be a JSON object"]
    expected = expected_build or {}
    errors: list[str] = []
    top = _validate_top_level(index, expected_candidate_sha, errors)
    if top is None:
        return errors
    candidate, feature_digest, abi_version = top
    _validate_expected_binding(
        feature_digest,
        abi_version,
        expected.get("feature_digest"),
        expected.get("abi_version"),
        errors,
    )

    commit_error = _manifest_commit_error(manifest, expected_candidate_sha)
    if commit_error is not None:
        errors.append(commit_error)
    try:
        artifacts = manifest_artifacts(manifest)
    except ValueError as error:
        errors.append(str(error))
        return errors

    entries = index["entries"]
    if not isinstance(entries, list) or not entries:
        errors.append("entries must be a non-empty list")
        return errors

    seen = _validate_entries(
        entries,
        artifacts,
        candidate=candidate,
        feature_digest=feature_digest,
        abi_version=abi_version,
        sbom_dir=sbom_dir,
        require_all=require_all,
        errors=errors,
    )
    _validate_index_inventory(
        index,
        seen_artifacts=seen,
        artifacts=artifacts,
        sbom_dir=sbom_dir,
        expectation={
            "candidate_sha": expected_candidate_sha,
            "features": expected.get("features"),
            "lock_packages": expected.get("lock_packages"),
        },
        errors=errors,
    )
    return errors


def _required_inventory_families(
    artifacts: dict[str, dict[str, Any]], errors: list[str]
) -> set[str]:
    """Return the architecture families the binary artifacts require."""
    needed: set[str] = set()
    for name, row in artifacts.items():
        if not artifact_needs_production_inventory(name, row):
            continue
        family = artifact_family(row)
        if family is None:
            errors.append(
                f"{name}: cannot bind the production Rust inventory because the "
                f"release manifest gives no known architecture ({row.get('arch')!r})"
            )
            continue
        needed.add(family)
    return needed


def _validate_index_inventory(
    index: dict[str, Any],
    *,
    seen_artifacts: set[str],
    artifacts: dict[str, dict[str, Any]],
    sbom_dir: pathlib.Path | None,
    expectation: dict[str, Any],
    errors: list[str],
) -> None:
    """Require one production inventory per binary artifact architecture."""
    needed = _required_inventory_families(
        {name: artifacts[name] for name in seen_artifacts if name in artifacts}, errors
    )
    if "production_rust_inventory" not in index:
        if needed:
            errors.append(
                "production_rust_inventory is required when binary module artifacts "
                "are present (SBOM-INV-01)"
            )
        return
    inventory_map = index.get("production_rust_inventory")
    if not isinstance(inventory_map, dict) or not inventory_map:
        errors.append(
            "production_rust_inventory, when supplied, must name at least one "
            "architecture family"
        )
        return
    covered = _validate_production_inventory(
        inventory_map,
        sbom_dir=sbom_dir,
        expectation=expectation,
        errors=errors,
    )
    missing = sorted(needed - covered)
    _require(
        not missing,
        "production_rust_inventory is missing the architecture families the "
        f"binary artifacts require: {missing}",
        errors,
    )


def artifact_identity(row: dict[str, Any]) -> str:
    """Return a stable identity string for a release-manifest package row."""
    parts = [
        str(row.get("format", "")),
        str(row.get("libc", "")),
        str(row.get("distro", "")),
        str(row.get("nginx_version", "")),
        str(row.get("arch", "")),
    ]
    return "/".join(part for part in parts if part)


def _build_entry(
    name: str,
    row: dict[str, Any],
    artifacts_dir: pathlib.Path,
    sboms_dir: pathlib.Path,
    binding: dict[str, Any],
) -> dict[str, Any]:
    """Build one index entry, or raise when the inputs are incomplete."""
    artifact_path = artifacts_dir / name
    sbom_path = sboms_dir / f"{name}.spdx.json"
    if not artifact_path.is_file():
        raise ValueError(f"cannot build a complete index: artifact {name} is missing")
    if not sbom_path.is_file():
        raise ValueError(f"cannot build a complete index: SBOM for {name} is missing")
    artifact_digest = sha256_file(artifact_path, root=artifacts_dir)
    manifest_digest = str(row.get("sha256", ""))
    if artifact_digest != manifest_digest:
        raise ValueError(
            f"{name}: artifact digest {artifact_digest} does not match the "
            f"release manifest {manifest_digest}"
        )
    document_errors: list[str] = []
    _load_spdx_identifier(sbom_path, sboms_dir, document_errors)
    if document_errors:
        raise ValueError("; ".join(document_errors))
    return {
        "artifact": name,
        "artifact_sha256": artifact_digest,
        "artifact_identity": artifact_identity(row),
        "sbom_file": sbom_path.name,
        "sbom_sha256": sha256_file(sbom_path, root=sboms_dir),
        "sbom_format": SBOM_FORMAT,
        "candidate_sha": binding["candidate_sha"],
        "feature_manifest_digest": binding["feature_manifest_digest"],
        "abi_version": binding["abi_version"],
    }


def _stage_inventory_copy(
    path: pathlib.Path,
    name: str,
    inventory_dir: pathlib.Path,
    stage_dir: pathlib.Path,
) -> pathlib.Path:
    """Return the inventory path validation will read.

    The index stores a basename. Validation opens that name under the SBOM
    directory, so a pre-generated inventory that lives elsewhere is copied
    there before its digest is recorded. The same directory needs no copy.
    """
    safe_name = validate_filename_strict(
        name, purpose="staged production inventory"
    )
    source = require_within(path, inventory_dir, purpose="production inventory")
    if os.path.realpath(inventory_dir) == os.path.realpath(stage_dir):
        return source
    staged = require_within(
        stage_dir / safe_name, stage_dir, purpose="staged production inventory"
    )
    # Both paths are confined by require_within (realpath plus commonpath).
    # The analyzer cannot model that helper (pythonsecurity:S8707).
    staged.write_bytes(source.read_bytes())  # NOSONAR
    return staged


def _inventory_ref(
    family: str,
    inventory_dir: pathlib.Path,
    *,
    stage_dir: pathlib.Path,
) -> dict[str, Any]:
    """Build one index-side inventory pointer for an architecture family."""
    name = f"rust-production-inventory-{family}.json"
    path = require_within(
        inventory_dir / name, inventory_dir, purpose="production inventory"
    )
    if not path.is_file():
        raise ValueError(
            f"production Rust inventory is required for {family} artifacts: "
            f"{name} is missing"
        )
    staged = _stage_inventory_copy(path, name, inventory_dir, stage_dir)
    document = load_json(staged, root=stage_dir)
    if not isinstance(document, dict):
        raise ValueError(f"{name}: production Rust inventory must be a JSON object")
    packages = document.get("packages")
    if not isinstance(packages, list) or not packages:
        raise ValueError(f"{name}: production Rust inventory lists no packages")
    return {
        "file": name,
        "sha256": sha256_file(staged, root=stage_dir),
        "package_count": len(packages),
    }


def _manifest_commit_error(
    manifest: dict[str, Any], candidate_sha: str
) -> str | None:
    """Return an error when a full git.commit disagrees with the candidate.

    Manifests without a 40-hex commit stay usable. A present full commit must
    name the same commit the index claims, including a stand-alone run.
    """
    git = manifest.get("git")
    if not isinstance(git, dict):
        return None
    commit = git.get("commit")
    if not isinstance(commit, str) or CANDIDATE_RE.fullmatch(commit) is None:
        return None
    if commit == candidate_sha:
        return None
    return (
        "release manifest git.commit does not match the candidate SHA "
        f"({commit} != {candidate_sha})"
    )


def build_index(
    *,
    manifest: dict[str, Any],
    artifacts_dir: pathlib.Path,
    sboms_dir: pathlib.Path,
    binding: dict[str, Any],
    production_inventory_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Build an SBOM index from the artifacts, their SPDX files, and a binding."""
    commit_error = _manifest_commit_error(manifest, binding["candidate_sha"])
    if commit_error is not None:
        raise ValueError(commit_error)
    artifacts = manifest_artifacts(manifest)
    entries = [
        _build_entry(name, row, artifacts_dir, sboms_dir, binding)
        for name, row in sorted(artifacts.items())
    ]
    index: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "candidate_sha": binding["candidate_sha"],
        "feature_manifest_digest": binding["feature_manifest_digest"],
        "abi_version": binding["abi_version"],
        "producer": {
            "workflow": binding["workflow"],
            "run_id": binding["run_id"],
            "attempt": binding["attempt"],
        },
        "entries": entries,
    }
    families: set[str] = set()
    for name, row in artifacts.items():
        if not artifact_needs_production_inventory(name, row):
            continue
        family = artifact_family(row)
        if family is None:
            raise ValueError(
                f"{name}: cannot bind the production Rust inventory because the "
                f"release manifest gives no known architecture ({row.get('arch')!r})"
            )
        families.add(family)
    if not families:
        return index
    if production_inventory_dir is None:
        raise ValueError(
            "production Rust inventory is required for binary module artifacts"
        )
    index["production_rust_inventory"] = {
        family: _inventory_ref(
            family, production_inventory_dir, stage_dir=sboms_dir
        )
        for family in sorted(families)
    }
    return index

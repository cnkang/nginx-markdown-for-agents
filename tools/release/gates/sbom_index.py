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

SCHEMA_VERSION = 1
SBOM_FORMAT = "spdx-json"

SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
CANDIDATE_RE = re.compile(r"[0-9a-f]{40}\Z")
FEATURE_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
RUN_ID_RE = re.compile(r"\d+\Z", re.ASCII)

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


def manifest_artifacts(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the manifest's published artifacts keyed by filename.

    The release manifest lists published packages under ``packages``.  Each row
    carries the filename and its SHA-256, which is the identity the SBOM index
    must bind to.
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
        if name in indexed:
            raise ValueError(f"release manifest repeats the artifact {name!r}")
        indexed[name] = row
    if not indexed:
        raise ValueError("release manifest lists no artifacts")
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
    """Return True when the artifact statically links the converter closure."""
    lower = name.lower()
    if any(token in lower for token in SOURCE_OR_SCRIPT_SUFFIXES):
        return False
    if lower.endswith((".sh", ".asc")):
        return False
    if row is not None:
        fmt = str(row.get("format", "")).lower()
        if fmt in BINARY_FORMATS:
            return True
        if fmt in {"source", "installer", "checksums", "signature"}:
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


def _validate_inventory_document(
    document: dict[str, Any],
    inventory_ref: dict[str, Any],
    *,
    expected_candidate_sha: str,
    errors: list[str],
) -> None:
    """Validate inventory document identity and required production crates."""
    _require(
        document.get("candidate_sha") == expected_candidate_sha,
        "production Rust inventory candidate_sha does not match the index",
        errors,
    )
    _require(
        document.get("inventory_kind") == "rust-production-closure",
        "production Rust inventory_kind must be rust-production-closure",
        errors,
    )
    packages = document.get("packages")
    if not isinstance(packages, list) or not packages:
        errors.append("production Rust inventory lists no packages")
        return
    _require(
        document.get("package_count") == len(packages) == inventory_ref["package_count"],
        "production Rust inventory package_count does not match packages",
        errors,
    )
    names = {
        row.get("name")
        for row in packages
        if isinstance(row, dict) and isinstance(row.get("name"), str)
    }
    for required_name in REQUIRED_PRODUCTION_CRATES:
        _require(
            required_name in names,
            f"production Rust inventory missing required crate {required_name!r}",
            errors,
        )
    leaked = sorted(names & {"proptest", "serde_json", "toml"})
    _require(
        not leaked,
        f"production Rust inventory includes non-production crates: {leaked}",
        errors,
    )


def _validate_production_inventory(
    inventory_ref: Any,
    *,
    sbom_dir: pathlib.Path | None,
    expected_candidate_sha: str,
    errors: list[str],
) -> None:
    """Fail closed when the production Rust inventory is missing or incomplete."""
    if not isinstance(inventory_ref, dict):
        errors.append("production_rust_inventory must be an object")
        return
    if not _validate_inventory_ref_shape(inventory_ref, errors):
        return
    if sbom_dir is None:
        return
    document = _load_inventory_document(inventory_ref, sbom_dir, errors)
    if document is None:
        return
    _validate_inventory_document(
        document,
        inventory_ref,
        expected_candidate_sha=expected_candidate_sha,
        errors=errors,
    )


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


def validate_index(
    index: dict[str, Any],
    manifest: dict[str, Any],
    *,
    expected_candidate_sha: str,
    sbom_dir: pathlib.Path | None = None,
    require_all: bool = True,
    expected_feature_digest: str | None = None,
    expected_abi_version: int | None = None,
) -> list[str]:
    """Return every defect in the SBOM index. An empty list means valid.

    ``expected_candidate_sha`` binds the index to the commit under test.  The
    feature-manifest digest and the ABI version are self-asserted inside the
    index unless the caller passes the expected values, so the publication gate
    passes them from the checked-out tree: an index that claims a different
    feature set or ABI than the build produced must be rejected, not accepted
    because its entries agree with each other.
    """
    if not isinstance(index, dict):
        return ["SBOM index must be a JSON object"]
    errors: list[str] = []
    top = _validate_top_level(index, expected_candidate_sha, errors)
    if top is None:
        return errors
    candidate, feature_digest, abi_version = top
    _validate_expected_binding(
        feature_digest,
        abi_version,
        expected_feature_digest,
        expected_abi_version,
        errors,
    )

    try:
        artifacts = manifest_artifacts(manifest)
    except ValueError as error:
        errors.append(str(error))
        return errors

    entries = index["entries"]
    if not isinstance(entries, list) or not entries:
        errors.append("entries must be a non-empty list")
        return errors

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

    _validate_index_inventory(
        index,
        seen_artifacts=seen,
        artifacts=artifacts,
        sbom_dir=sbom_dir,
        expected_candidate_sha=expected_candidate_sha,
        errors=errors,
    )
    return errors


def _validate_index_inventory(
    index: dict[str, Any],
    *,
    seen_artifacts: set[str],
    artifacts: dict[str, dict[str, Any]],
    sbom_dir: pathlib.Path | None,
    expected_candidate_sha: str,
    errors: list[str],
) -> None:
    """Require and validate production_rust_inventory when binaries are present."""
    needs_inventory = any(
        artifact_needs_production_inventory(name, artifacts.get(name))
        for name in seen_artifacts
    )
    inventory_ref = index.get("production_rust_inventory")
    if needs_inventory and inventory_ref is None:
        errors.append(
            "production_rust_inventory is required when binary module artifacts "
            "are present (SBOM-INV-01)"
        )
        return
    if inventory_ref is None:
        return
    _validate_production_inventory(
        inventory_ref,
        sbom_dir=sbom_dir,
        expected_candidate_sha=expected_candidate_sha,
        errors=errors,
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


def build_index(
    *,
    manifest: dict[str, Any],
    artifacts_dir: pathlib.Path,
    sboms_dir: pathlib.Path,
    binding: dict[str, Any],
    production_inventory_path: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Build an SBOM index from the artifacts, their SPDX files, and a binding."""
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
    needs_inventory = any(
        artifact_needs_production_inventory(name, row)
        for name, row in artifacts.items()
    )
    if needs_inventory:
        if production_inventory_path is None:
            raise ValueError(
                "production Rust inventory is required for binary module artifacts"
            )
        inventory_path = require_within(
            production_inventory_path, sboms_dir, purpose="production inventory"
        )
        document = load_json(inventory_path, root=sboms_dir)
        if not isinstance(document, dict):
            raise ValueError("production Rust inventory must be a JSON object")
        packages = document.get("packages")
        if not isinstance(packages, list) or not packages:
            raise ValueError("production Rust inventory lists no packages")
        index["production_rust_inventory"] = {
            "file": inventory_path.name,
            "sha256": sha256_file(inventory_path, root=sboms_dir),
            "package_count": len(packages),
        }
    return index

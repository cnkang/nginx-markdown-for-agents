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
import pathlib
import re
from typing import Any

SCHEMA_VERSION = 1
SBOM_FORMAT = "spdx-json"

SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
CANDIDATE_RE = re.compile(r"[0-9a-f]{40}\Z")
FEATURE_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
RUN_ID_RE = re.compile(r"[0-9]+\Z")

TOP_LEVEL_FIELDS = {
    "schema_version",
    "candidate_sha",
    "feature_manifest_digest",
    "abi_version",
    "producer",
    "entries",
}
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


def sha256_file(path: pathlib.Path) -> str:
    """Return the hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: pathlib.Path) -> Any:
    """Load a JSON document, raising ValueError with the path on failure."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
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


def _load_spdx_identifier(path: pathlib.Path, errors: list[str]) -> None:
    """Require the SBOM file to be SPDX JSON, not any other JSON document."""
    try:
        document = load_json(path)
    except ValueError as error:
        errors.append(str(error))
        return
    if not isinstance(document, dict) or not isinstance(
        document.get("spdxVersion"), str
    ):
        errors.append(f"{path}: not an SPDX JSON document (no spdxVersion)")


def validate_index(
    index: dict[str, Any],
    manifest: dict[str, Any],
    *,
    expected_candidate_sha: str,
    sbom_dir: pathlib.Path | None = None,
    require_all: bool = True,
) -> list[str]:
    """Return every defect in the SBOM index. An empty list means valid."""
    errors: list[str] = []
    if not isinstance(index, dict):
        return ["SBOM index must be a JSON object"]

    extra = set(index) - TOP_LEVEL_FIELDS
    missing = TOP_LEVEL_FIELDS - set(index)
    _require(not extra, f"index has unknown fields: {sorted(extra)}", errors)
    _require(not missing, f"index is missing fields: {sorted(missing)}", errors)
    if missing:
        return errors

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
        if not isinstance(entry, dict) or "artifact" not in entry:
            continue
        name = entry["artifact"]
        if not isinstance(name, str):
            continue
        if name in seen:
            errors.append(f"duplicate SBOM entry for {name!r}")
        seen.add(name)
        row = artifacts.get(name)
        if row is None:
            errors.append(f"SBOM entry names an artifact the manifest does not list: {name!r}")
            continue
        expected_digest = str(row.get("sha256", ""))
        _require(
            entry.get("artifact_sha256") == expected_digest,
            f"{name}: artifact_sha256 does not match the release manifest",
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
            entry.get("abi_version") == index["abi_version"],
            f"{name}: entry abi_version differs from the index value",
            errors,
        )
        if sbom_dir is not None:
            sbom_path = (sbom_dir / str(entry.get("sbom_file", ""))).resolve()
            try:
                sbom_path.relative_to(sbom_dir.resolve())
            except ValueError:
                errors.append(f"{name}: sbom_file escapes the SBOM directory")
                continue
            if not sbom_path.is_file():
                errors.append(f"{name}: SBOM file is missing: {entry.get('sbom_file')}")
                continue
            _require(
                sha256_file(sbom_path) == entry.get("sbom_sha256"),
                f"{name}: sbom_sha256 does not match the file on disk",
                errors,
            )
            _load_spdx_identifier(sbom_path, errors)

    if require_all:
        missing_entries = sorted(set(artifacts) - seen)
        _require(
            not missing_entries,
            f"artifacts without an SBOM entry: {missing_entries}",
            errors,
        )

    return errors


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


def build_index(
    *,
    manifest: dict[str, Any],
    artifacts_dir: pathlib.Path,
    sboms_dir: pathlib.Path,
    candidate_sha: str,
    feature_manifest_digest: str,
    abi_version: int,
    workflow: str,
    run_id: str,
    attempt: int,
) -> dict[str, Any]:
    """Build an SBOM index from the artifacts and their SPDX files."""
    entries: list[dict[str, Any]] = []
    missing: list[str] = []
    for name, row in sorted(manifest_artifacts(manifest).items()):
        artifact_path = artifacts_dir / name
        sbom_path = sboms_dir / f"{name}.spdx.json"
        if not artifact_path.is_file():
            missing.append(f"artifact {name}")
            continue
        if not sbom_path.is_file():
            missing.append(f"SBOM for {name}")
            continue
        artifact_digest = sha256_file(artifact_path)
        manifest_digest = str(row.get("sha256", ""))
        if artifact_digest != manifest_digest:
            raise ValueError(
                f"{name}: artifact digest {artifact_digest} does not match the "
                f"release manifest {manifest_digest}"
            )
        _load_spdx_identifier(sbom_path, [])
        document = load_json(sbom_path)
        if not isinstance(document, dict) or not isinstance(
            document.get("spdxVersion"), str
        ):
            raise ValueError(f"{sbom_path}: not an SPDX JSON document")
        entries.append(
            {
                "artifact": name,
                "artifact_sha256": artifact_digest,
                "artifact_identity": artifact_identity(row),
                "sbom_file": sbom_path.name,
                "sbom_sha256": sha256_file(sbom_path),
                "sbom_format": SBOM_FORMAT,
                "candidate_sha": candidate_sha,
                "feature_manifest_digest": feature_manifest_digest,
                "abi_version": abi_version,
            }
        )
    if missing:
        raise ValueError("cannot build a complete index: " + ", ".join(missing))
    return {
        "schema_version": SCHEMA_VERSION,
        "candidate_sha": candidate_sha,
        "feature_manifest_digest": feature_manifest_digest,
        "abi_version": abi_version,
        "producer": {"workflow": workflow, "run_id": run_id, "attempt": attempt},
        "entries": entries,
    }

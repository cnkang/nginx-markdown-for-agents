"""Regression tests for the release SBOM index gate.

The gate exists because release/provenance-policy.json requires an SPDX SBOM
per artifact, bound to the artifact digest, and nothing enforced it: RC.1
published with no SBOM evidence.  These tests cover the positive case and the
failure modes a release must not survive: a missing entry, a wrong artifact
digest, a wrong candidate SHA, and a broken provenance binding.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.release.gates import sbom_index
from tools.release.gates import validate_sbom_index as validator_cli

CANDIDATE = "3c1238516cb18f5f94544e9b56c6c85f3f6f5d5f"
OTHER_CANDIDATE = "0" * 40
FEATURE_DIGEST = "sha256:" + "a" * 64
ABI = 3
SPDX = {
    "spdxVersion": "SPDX-2.3",
    "SPDXID": "SPDXRef-DOCUMENT",
    "name": "fixture",
    "packages": [{"SPDXID": "SPDXRef-Package-fixture", "name": "fixture"}],
}



def _binding() -> dict:
    return {
        "candidate_sha": CANDIDATE,
        "feature_manifest_digest": FEATURE_DIGEST,
        "abi_version": ABI,
        "workflow": "release-packages.yml",
        "run_id": "47297663773",
        "attempt": 1,
    }


def _manifest() -> dict:
    return {
        "packages": [
            {
                "filename": "module-1.0.0-rc.1.deb",
                "sha256": "1" * 64,
                "format": "deb",
                "nginx_version": "1.30.7",
                "arch": "arm64",
            },
            {
                "filename": "module-1.0.0-rc.1.rpm",
                "sha256": "2" * 64,
                "format": "rpm",
                "nginx_version": "1.30.7",
                "arch": "amd64",
            },
        ]
    }


def _identity(name: str) -> str:
    arch = "amd64" if name.endswith(".rpm") else "arm64"
    return f"{name.rsplit('.', 1)[-1]}/1.30.7/{arch}"


def _entry(name: str, digest: str, **overrides) -> dict:
    entry = {
        "artifact": name,
        "artifact_sha256": digest,
        "artifact_identity": _identity(name),
        "sbom_file": f"{name}.spdx.json",
        "sbom_sha256": "3" * 64,
        "sbom_format": "spdx-json",
        "candidate_sha": CANDIDATE,
        "feature_manifest_digest": FEATURE_DIGEST,
        "abi_version": ABI,
    }
    entry.update(overrides)
    return entry


def _production_inventory_document() -> dict:
    return {
        "schema_version": 1,
        "inventory_kind": "rust-production-closure",
        "candidate_sha": CANDIDATE,
        "package": "nginx-markdown-converter",
        "features": "prune_noise_regions,streaming",
        "target": "x86_64-unknown-linux-gnu",
        "package_count": 3,
        "packages": [
            {"kind": "production", "name": "blake3", "version": "1.8.9"},
            {"kind": "production", "name": "brotli", "version": "9.1.3"},
            {
                "kind": "production",
                "name": "brotli-decompressor",
                "version": "6.4.1",
            },
        ],
    }


def _write_production_inventory(sboms: Path) -> dict:
    path = sboms / "rust-production-inventory.json"
    path.write_text(
        json.dumps(_production_inventory_document(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {
        "file": path.name,
        "sha256": sbom_index.sha256_file(path, root=sboms),
        "package_count": 3,
    }


def _production_inventory_ref() -> dict:
    return {
        "file": "rust-production-inventory.json",
        "sha256": "4" * 64,
        "package_count": 3,
    }


def _index(entries: list[dict] | None = None) -> dict:
    return {
        "schema_version": 1,
        "candidate_sha": CANDIDATE,
        "feature_manifest_digest": FEATURE_DIGEST,
        "abi_version": ABI,
        "producer": {
            "workflow": "release-packages.yml",
            "run_id": "47297663773",
            "attempt": 1,
        },
        "production_rust_inventory": _production_inventory_ref(),
        "entries": entries
        if entries is not None
        else [
            _entry("module-1.0.0-rc.1.deb", "1" * 64),
            _entry("module-1.0.0-rc.1.rpm", "2" * 64),
        ],
    }


def _errors(index: dict, **kwargs) -> list[str]:
    kwargs.setdefault("expected_candidate_sha", CANDIDATE)
    return sbom_index.validate_index(index, _manifest(), **kwargs)


def test_complete_index_is_valid() -> None:
    assert _errors(_index()) == []


def test_binary_artifacts_require_production_rust_inventory() -> None:
    index = _index()
    del index["production_rust_inventory"]
    errors = _errors(index)
    assert any("production_rust_inventory is required" in error for error in errors)


def test_dynamic_module_and_module_tarball_formats_need_inventory() -> None:
    assert sbom_index.artifact_needs_production_inventory(
        "ngx_http_markdown_filter_module-1.30.7-glibc-amd64.tar.gz",
        {"format": "dynamic-module"},
    )
    assert sbom_index.artifact_needs_production_inventory(
        "ngx_http_markdown_filter_module-1.30.7-musl-aarch64.tar.gz",
        {"format": "module-tarball"},
    )
    assert not sbom_index.artifact_needs_production_inventory(
        "nginx-markdown-for-agents-source-v1.0.0-rc.1.tar.gz",
        {"format": "source"},
    )
    assert not sbom_index.artifact_needs_production_inventory(
        "nginx-markdown-for-agents-installer-v1.0.0-rc.1.sh",
        {"format": "installer"},
    )


def test_production_inventory_requires_brotli_canary(tmp_path: Path) -> None:
    sboms = tmp_path / "sboms"
    sboms.mkdir()
    document = _production_inventory_document()
    document["packages"] = [
        row for row in document["packages"] if row["name"] != "brotli"
    ]
    document["package_count"] = len(document["packages"])
    path = sboms / "rust-production-inventory.json"
    path.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    index = _index()
    index["production_rust_inventory"] = {
        "file": path.name,
        "sha256": sbom_index.sha256_file(path, root=sboms),
        "package_count": document["package_count"],
    }
    errors = _errors(index, sbom_dir=sboms)
    assert any(
        "missing required crate 'brotli'" in error for error in errors
    )


def test_missing_entry_for_a_published_artifact_is_rejected() -> None:
    index = _index([_entry("module-1.0.0-rc.1.deb", "1" * 64)])
    errors = _errors(index)
    assert any("without an SBOM entry" in error for error in errors)
    assert any("module-1.0.0-rc.1.rpm" in error for error in errors)


def test_wrong_artifact_digest_is_rejected() -> None:
    index = _index()
    index["entries"][0]["artifact_sha256"] = "f" * 64
    errors = _errors(index)
    assert any("artifact_sha256 does not match" in error for error in errors)


def test_wrong_candidate_sha_is_rejected() -> None:
    index = _index()
    index["candidate_sha"] = OTHER_CANDIDATE
    errors = _errors(index)
    assert any("is not the expected" in error for error in errors)


def test_entry_candidate_sha_must_match_the_index() -> None:
    index = _index()
    index["entries"][1]["candidate_sha"] = OTHER_CANDIDATE
    errors = _errors(index)
    assert any("entry candidate_sha differs" in error for error in errors)


def test_feature_manifest_binding_must_match() -> None:
    index = _index()
    index["entries"][0]["feature_manifest_digest"] = "sha256:" + "b" * 64
    errors = _errors(index)
    assert any("feature_manifest_digest differs" in error for error in errors)


def test_abi_binding_must_match() -> None:
    index = _index()
    index["entries"][0]["abi_version"] = 2
    errors = _errors(index)
    assert any("abi_version differs" in error for error in errors)


def test_feature_digest_must_match_the_expected_manifest() -> None:
    errors = _errors(_index(), expected_feature_digest="sha256:" + "b" * 64)
    assert any(
        "feature_manifest_digest" in error and "is not the expected" in error
        for error in errors
    )


def test_abi_version_must_match_the_expected_value() -> None:
    errors = _errors(_index(), expected_abi_version=ABI + 1)
    assert any(
        "abi_version" in error and "is not the expected" in error
        for error in errors
    )


def test_expected_binding_values_accept_a_matching_index() -> None:
    assert (
        _errors(
            _index(),
            expected_feature_digest=FEATURE_DIGEST,
            expected_abi_version=ABI,
        )
        == []
    )


def test_cli_rejects_an_index_whose_abi_differs_from_the_header(
    tmp_path: Path,
) -> None:
    manifest_path, good, _ = _cli_fixture(tmp_path)
    code = validator_cli.main(
        [
            "--root",
            str(tmp_path),
            "--index",
            str(good),
            "--manifest",
            str(manifest_path),
            "--candidate-sha",
            CANDIDATE,
            "--expected-abi-version",
            str(ABI + 1),
        ]
    )
    assert code == 1


def test_cli_rejects_an_index_whose_feature_digest_differs(
    tmp_path: Path,
) -> None:
    manifest_path, good, _ = _cli_fixture(tmp_path)
    feature_manifest = tmp_path / "feature.json"
    feature_manifest.write_text(
        json.dumps({"prune_noise_regions": True, "streaming": True}),
        encoding="utf-8",
    )
    code = validator_cli.main(
        [
            "--root",
            str(tmp_path),
            "--index",
            str(good),
            "--manifest",
            str(manifest_path),
            "--candidate-sha",
            CANDIDATE,
            "--feature-manifest",
            str(feature_manifest),
        ]
    )
    assert code == 1


def test_duplicate_entry_is_rejected() -> None:
    index = _index()
    index["entries"].append(_entry("module-1.0.0-rc.1.deb", "1" * 64))
    errors = _errors(index)
    assert any("duplicate SBOM entry" in error for error in errors)


def test_artifact_not_in_the_manifest_is_rejected() -> None:
    index = _index()
    index["entries"].append(_entry("unlisted.deb", "9" * 64))
    errors = _errors(index)
    assert any("manifest does not list" in error for error in errors)


def test_sbom_digest_must_match_the_file(tmp_path: Path) -> None:
    sboms = tmp_path / "sboms"
    sboms.mkdir()
    for name in ("module-1.0.0-rc.1.deb", "module-1.0.0-rc.1.rpm"):
        (sboms / f"{name}.spdx.json").write_text(json.dumps(SPDX), encoding="utf-8")
    index = _index()
    index["production_rust_inventory"] = _write_production_inventory(sboms)
    index["entries"][0]["sbom_sha256"] = "4" * 64
    errors = _errors(index, sbom_dir=sboms)
    assert any("sbom_sha256 does not match the file" in error for error in errors)


def test_non_spdx_document_is_rejected(tmp_path: Path) -> None:
    sboms = tmp_path / "sboms"
    sboms.mkdir()
    for name in ("module-1.0.0-rc.1.deb", "module-1.0.0-rc.1.rpm"):
        path = sboms / f"{name}.spdx.json"
        path.write_text('{"not": "spdx"}', encoding="utf-8")
    index = _index()
    index["production_rust_inventory"] = _write_production_inventory(sboms)
    for entry in index["entries"]:
        entry["sbom_sha256"] = sbom_index.sha256_file(
            sboms / entry["sbom_file"], root=sboms
        )
    errors = _errors(index, sbom_dir=sboms)
    assert any("unsupported SPDX version" in error for error in errors)


def test_sbom_path_traversal_is_rejected(tmp_path: Path) -> None:
    index = _index()
    index["entries"][0]["sbom_file"] = "../escape.spdx.json"
    errors = _errors(index, sbom_dir=tmp_path)
    assert any("relative path without '..'" in error for error in errors)


def test_generator_binds_every_artifact(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    sboms = tmp_path / "sboms"
    artifacts.mkdir()
    sboms.mkdir()
    manifest = _manifest()
    for row in manifest["packages"]:
        path = artifacts / row["filename"]
        path.write_bytes(b"artifact-" + row["filename"].encode())
        row["sha256"] = sbom_index.sha256_file(path, root=artifacts)
        (sboms / f"{row['filename']}.spdx.json").write_text(
            json.dumps(SPDX), encoding="utf-8"
        )
    inventory_path = sboms / "rust-production-inventory.json"
    inventory_path.write_text(
        json.dumps(_production_inventory_document(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    feature_manifest = tmp_path / "feature.json"
    feature_manifest.write_text(
        json.dumps({"prune_noise_regions": True, "streaming": True}), encoding="utf-8"
    )

    index = sbom_index.build_index(
        manifest=manifest,
        artifacts_dir=artifacts,
        sboms_dir=sboms,
        binding=_binding(),
        production_inventory_path=inventory_path,
    )
    assert len(index["entries"]) == 2
    assert "production_rust_inventory" in index
    assert sbom_index.validate_index(
        index,
        manifest,
        expected_candidate_sha=CANDIDATE,
        sbom_dir=sboms,
    ) == []


def test_generator_requires_production_inventory_for_binaries(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    sboms = tmp_path / "sboms"
    artifacts.mkdir()
    sboms.mkdir()
    manifest = _manifest()
    for row in manifest["packages"]:
        path = artifacts / row["filename"]
        path.write_bytes(b"artifact-" + row["filename"].encode())
        row["sha256"] = sbom_index.sha256_file(path, root=artifacts)
        (sboms / f"{row['filename']}.spdx.json").write_text(
            json.dumps(SPDX), encoding="utf-8"
        )
    binding = _binding()
    with pytest.raises(ValueError) as raised:
        sbom_index.build_index(
            manifest=manifest,
            artifacts_dir=artifacts,
            sboms_dir=sboms,
            binding=binding,
        )
    assert "production Rust inventory is required" in str(raised.value)


def test_generator_refuses_a_missing_sbom(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    sboms = tmp_path / "sboms"
    artifacts.mkdir()
    sboms.mkdir()
    manifest = _manifest()
    for row in manifest["packages"]:
        path = artifacts / row["filename"]
        path.write_bytes(b"artifact-" + row["filename"].encode())
        row["sha256"] = sbom_index.sha256_file(path, root=artifacts)
    binding = _binding()
    with pytest.raises(ValueError, match="cannot build a complete index"):
        sbom_index.build_index(
            manifest=manifest,
            artifacts_dir=artifacts,
            sboms_dir=sboms,
            binding=binding,
        )


def _cli_fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_index()), encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad_index = _index()
    bad_index["candidate_sha"] = OTHER_CANDIDATE
    bad.write_text(json.dumps(bad_index), encoding="utf-8")
    return manifest_path, good, bad


def test_cli_accepts_a_valid_index(tmp_path: Path) -> None:
    manifest_path, good, _ = _cli_fixture(tmp_path)
    assert (
        validator_cli.main(
            [
                "--root",
                str(tmp_path),
                "--index",
                str(good),
                "--manifest",
                str(manifest_path),
                "--candidate-sha",
                CANDIDATE,
            ]
        )
        == 0
    )


def test_cli_rejects_a_wrong_candidate(tmp_path: Path) -> None:
    manifest_path, _, bad = _cli_fixture(tmp_path)
    assert (
        validator_cli.main(
            [
                "--root",
                str(tmp_path),
                "--index",
                str(bad),
                "--manifest",
                str(manifest_path),
                "--candidate-sha",
                CANDIDATE,
            ]
        )
        == 1
    )


def test_cli_rejects_a_missing_index(tmp_path: Path) -> None:
    manifest_path, _, _ = _cli_fixture(tmp_path)
    assert (
        validator_cli.main(
            [
                "--root",
                str(tmp_path),
                "--index",
                str(tmp_path / "absent.json"),
                "--manifest",
                str(manifest_path),
                "--candidate-sha",
                CANDIDATE,
            ]
        )
        == 1
    )


def test_input_path_outside_the_root_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outsider.json"
    outside.write_text(json.dumps(_index()), encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    manifest_path = root / "manifest.json"
    manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")

    code = validator_cli.main(
        [
            "--root",
            str(root),
            "--index",
            str(outside),
            "--manifest",
            str(manifest_path),
            "--candidate-sha",
            CANDIDATE,
        ]
    )
    assert code == 1

def test_unsupported_spdx_version_is_rejected(tmp_path: Path) -> None:
    sboms = tmp_path / "sboms"
    sboms.mkdir()
    for name in ("module-1.0.0-rc.1.deb", "module-1.0.0-rc.1.rpm"):
        (sboms / f"{name}.spdx.json").write_text(
            json.dumps({"spdxVersion": "SPDX-9.9", "SPDXID": "SPDXRef-DOCUMENT",
                        "packages": []}),
            encoding="utf-8",
        )
    index = _index()
    index["production_rust_inventory"] = _write_production_inventory(sboms)
    for entry in index["entries"]:
        entry["sbom_sha256"] = sbom_index.sha256_file(
            sboms / entry["sbom_file"], root=sboms
        )
    errors = _errors(index, sbom_dir=sboms)
    assert any("unsupported SPDX version" in error for error in errors)


def test_spdx_document_without_packages_is_rejected(tmp_path: Path) -> None:
    sboms = tmp_path / "sboms"
    sboms.mkdir()
    for name in ("module-1.0.0-rc.1.deb", "module-1.0.0-rc.1.rpm"):
        (sboms / f"{name}.spdx.json").write_text(
            json.dumps({"spdxVersion": "SPDX-2.3", "SPDXID": "SPDXRef-DOCUMENT"}),
            encoding="utf-8",
        )
    index = _index()
    index["production_rust_inventory"] = _write_production_inventory(sboms)
    for entry in index["entries"]:
        entry["sbom_sha256"] = sbom_index.sha256_file(
            sboms / entry["sbom_file"], root=sboms
        )
    errors = _errors(index, sbom_dir=sboms)
    assert any("no packages array" in error for error in errors)


def test_spdx_document_with_empty_packages_is_rejected(tmp_path: Path) -> None:
    sboms = tmp_path / "sboms"
    sboms.mkdir()
    for name in ("module-1.0.0-rc.1.deb", "module-1.0.0-rc.1.rpm"):
        (sboms / f"{name}.spdx.json").write_text(
            json.dumps({"spdxVersion": "SPDX-2.3", "SPDXID": "SPDXRef-DOCUMENT",
                        "packages": []}),
            encoding="utf-8",
        )
    index = _index()
    index["production_rust_inventory"] = _write_production_inventory(sboms)
    for entry in index["entries"]:
        entry["sbom_sha256"] = sbom_index.sha256_file(
            sboms / entry["sbom_file"], root=sboms
        )
    errors = _errors(index, sbom_dir=sboms)
    assert any("lists no packages" in error for error in errors)


def test_artifact_identity_mismatch_is_rejected() -> None:
    index = _index()
    index["entries"][0]["artifact_identity"] = "deb/1.30.7/amd64"
    errors = _errors(index)
    assert any("artifact_identity does not match" in error for error in errors)

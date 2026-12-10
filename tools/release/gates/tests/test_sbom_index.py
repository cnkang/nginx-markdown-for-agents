"""Regression tests for the release SBOM index gate.

The gate exists because release/provenance-policy.json requires an SPDX SBOM
per artifact, bound to the artifact digest, and nothing enforced it: RC.1
published with no SBOM evidence.  These tests cover the positive case and the
failure modes a release must not survive: a missing entry, a wrong artifact
digest, a wrong candidate SHA, and a broken provenance binding.
"""

from __future__ import annotations

import json
import re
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


def _production_inventory_document(family: str = "x86_64") -> dict:
    packages = [
        {"kind": "production", "name": "blake3", "version": "1.8.9"},
        {"kind": "production", "name": "brotli", "version": "9.1.3"},
        {
            "kind": "production",
            "name": "brotli-decompressor",
            "version": "6.4.1",
        },
    ]
    return {
        "schema_version": 2,
        "inventory_kind": "rust-production-closure",
        "candidate_sha": CANDIDATE,
        "package": "nginx-markdown-converter",
        "features": "prune_noise_regions,streaming",
        "targets": sorted(sbom_index.INVENTORY_TARGETS[family]),
        "package_count": len(packages),
        "closure_sha256": sbom_index.closure_digest(packages),
        "packages": packages,
    }


INVENTORY_FAMILIES = ("aarch64", "x86_64")


def _write_inventory_document(
    sboms: Path, family: str, document: dict | None = None
) -> dict:
    path = sboms / f"rust-production-inventory-{family}.json"
    path.write_text(
        json.dumps(document or _production_inventory_document(family), indent=2),
        encoding="utf-8",
    )
    return {
        "file": path.name,
        "sha256": sbom_index.sha256_file(path, root=sboms),
        "package_count": json.loads(path.read_text(encoding="utf-8"))["package_count"],
    }


def _write_production_inventory(sboms: Path) -> dict:
    return {
        family: _write_inventory_document(sboms, family)
        for family in INVENTORY_FAMILIES
    }


def _production_inventory_refs() -> dict:
    return {
        family: {
            "file": f"rust-production-inventory-{family}.json",
            "sha256": "4" * 64,
            "package_count": 3,
        }
        for family in INVENTORY_FAMILIES
    }


def _index(entries: list[dict] | None = None) -> dict:
    return {
        "schema_version": 2,
        "candidate_sha": CANDIDATE,
        "feature_manifest_digest": FEATURE_DIGEST,
        "abi_version": ABI,
        "producer": {
            "workflow": "release-packages.yml",
            "run_id": "47297663773",
            "attempt": 1,
        },
        "production_rust_inventory": _production_inventory_refs(),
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


def _write_mutated_inventory(sboms: Path, mutate) -> dict:
    """Write both family documents through one mutation and return the refs."""
    refs = {}
    for family in INVENTORY_FAMILIES:
        document = _production_inventory_document(family)
        mutate(document, family)
        refs[family] = _write_inventory_document(sboms, family, document)
    return refs


def test_production_inventory_requires_brotli_canary(tmp_path: Path) -> None:
    sboms = tmp_path / "sboms"
    sboms.mkdir()

    def drop_brotli(document: dict, family: str) -> None:
        document["packages"] = [
            row for row in document["packages"] if row["name"] != "brotli"
        ]
        document["package_count"] = len(document["packages"])
        document["closure_sha256"] = sbom_index.closure_digest(document["packages"])

    index = _index()
    index["production_rust_inventory"] = _write_mutated_inventory(sboms, drop_brotli)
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
    errors = _errors(
        _index(), expected_build={"feature_digest": "sha256:" + "b" * 64}
    )
    assert any(
        "feature_manifest_digest" in error and "is not the expected" in error
        for error in errors
    )


def test_abi_version_must_match_the_expected_value() -> None:
    errors = _errors(_index(), expected_build={"abi_version": ABI + 1})
    assert any(
        "abi_version" in error and "is not the expected" in error
        for error in errors
    )


def test_expected_binding_values_accept_a_matching_index() -> None:
    assert (
        _errors(
            _index(),
            expected_build={"feature_digest": FEATURE_DIGEST, "abi_version": ABI},
        )
        == []
    )


def test_cli_rejects_an_index_whose_abi_differs_from_the_header(
    tmp_path: Path,
) -> None:
    manifest_path, good, _, sboms = _cli_fixture(tmp_path)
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
            "--sbom-dir",
            str(sboms),
            "--expected-abi-version",
            str(ABI + 1),
        ]
    )
    assert code == 1


def test_cli_rejects_an_index_whose_feature_digest_differs(
    tmp_path: Path,
) -> None:
    manifest_path, good, _, sboms = _cli_fixture(tmp_path)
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
            "--sbom-dir",
            str(sboms),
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
    _write_production_inventory(sboms)
    feature_manifest = tmp_path / "feature.json"
    feature_manifest.write_text(
        json.dumps({"prune_noise_regions": True, "streaming": True}), encoding="utf-8"
    )

    index = sbom_index.build_index(
        manifest=manifest,
        artifacts_dir=artifacts,
        sboms_dir=sboms,
        binding=_binding(),
        production_inventory_dir=sboms,
    )
    assert len(index["entries"]) == 2
    assert set(index["production_rust_inventory"]) == {"aarch64", "x86_64"}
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


def _cli_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """Build a real index, its artifacts, and its SBOM inputs inside tmp_path."""
    artifacts = tmp_path / "artifacts"
    sboms = tmp_path / "sboms"
    artifacts.mkdir()
    sboms.mkdir()
    manifest = _manifest()
    for row in manifest["packages"]:
        artifact = artifacts / row["filename"]
        artifact.write_bytes(b"artifact-" + row["filename"].encode())
        row["sha256"] = sbom_index.sha256_file(artifact, root=artifacts)
        (sboms / f"{row['filename']}.spdx.json").write_text(
            json.dumps(SPDX), encoding="utf-8"
        )
    _write_production_inventory(sboms)
    index = sbom_index.build_index(
        manifest=manifest,
        artifacts_dir=artifacts,
        sboms_dir=sboms,
        binding=_binding(),
        production_inventory_dir=sboms,
    )
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    good = tmp_path / "good.json"
    good.write_text(json.dumps(index), encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad_index = dict(index)
    bad_index["candidate_sha"] = OTHER_CANDIDATE
    bad.write_text(json.dumps(bad_index), encoding="utf-8")
    return manifest_path, good, bad, sboms


def test_cli_accepts_a_valid_index(tmp_path: Path) -> None:
    manifest_path, good, _, sboms = _cli_fixture(tmp_path)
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
                "--sbom-dir",
                str(sboms),
            ]
        )
        == 0
    )


def test_cli_rejects_a_wrong_candidate(tmp_path: Path) -> None:
    manifest_path, _, bad, sboms = _cli_fixture(tmp_path)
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
                "--sbom-dir",
                str(sboms),
            ]
        )
        == 1
    )


def test_cli_rejects_a_missing_index(tmp_path: Path) -> None:
    manifest_path, _, _, sboms = _cli_fixture(tmp_path)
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
                "--sbom-dir",
                str(sboms),
            ]
        )
        == 1
    )


def test_cli_requires_an_sbom_directory(tmp_path: Path) -> None:
    """The gate must not fall back to a metadata-only check."""
    manifest_path, good, _, _ = _cli_fixture(tmp_path)
    with pytest.raises(SystemExit) as raised:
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
    assert raised.value.code == 2


def test_cli_rejects_a_lockfile_outside_the_root(tmp_path: Path) -> None:
    manifest_path, good, _, sboms = _cli_fixture(tmp_path)
    outside = tmp_path.parent / "outside.lock"
    outside.write_text(
        '[package]\nname = "x"\nversion = "1.0.0"\n', encoding="utf-8"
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
            "--sbom-dir",
            str(sboms),
            "--cargo-lock",
            str(outside),
        ]
    )
    assert code == 1


def test_cli_reports_a_missing_lockfile_without_a_traceback(
    tmp_path: Path, capsys
) -> None:
    manifest_path, good, _, sboms = _cli_fixture(tmp_path)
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
            "--sbom-dir",
            str(sboms),
            "--cargo-lock",
            str(tmp_path / "absent.lock"),
        ]
    )
    assert code == 1
    assert "Traceback" not in capsys.readouterr().err


def _fixture_closures(sboms: Path) -> dict[str, str]:
    return {
        family: json.loads(
            (sboms / f"rust-production-inventory-{family}.json").read_text(
                encoding="utf-8"
            )
        )["closure_sha256"]
        for family in INVENTORY_FAMILIES
    }


def test_cli_rejects_an_inventory_that_does_not_match_the_build(
    tmp_path: Path, monkeypatch
) -> None:
    """A recomputed self-digest must not survive a source regeneration."""
    manifest_path, good, _, sboms = _cli_fixture(tmp_path)
    closures = _fixture_closures(sboms)

    def stale_closure(**kwargs: str) -> dict:
        return {"closure_sha256": closures[kwargs["family"]] + "-stale"}

    monkeypatch.setattr(
        validator_cli.inventory_source,
        "build_inventory_from_source",
        stale_closure,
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
            "--sbom-dir",
            str(sboms),
            "--verify-inventory-source",
        ]
    )
    assert code == 1


def test_cli_accepts_a_matching_regenerated_inventory(
    tmp_path: Path, monkeypatch
) -> None:
    manifest_path, good, _, sboms = _cli_fixture(tmp_path)
    closures = _fixture_closures(sboms)
    calls: list[str] = []

    def current_closure(**kwargs: str) -> dict:
        calls.append(kwargs["family"])
        return {"closure_sha256": closures[kwargs["family"]]}

    monkeypatch.setattr(
        validator_cli.inventory_source,
        "build_inventory_from_source",
        current_closure,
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
            "--sbom-dir",
            str(sboms),
            "--verify-inventory-source",
        ]
    )
    assert code == 0
    assert sorted(calls) == sorted(INVENTORY_FAMILIES)


def test_input_path_outside_the_root_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outsider.json"
    outside.write_text(json.dumps(_index()), encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    sboms = root / "sboms"
    sboms.mkdir()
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
            "--sbom-dir",
            str(sboms),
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


LOCK_PACKAGES = frozenset(
    {
        ("blake3", "1.8.9"),
        ("brotli", "9.1.3"),
        ("brotli-decompressor", "6.4.1"),
    }
)


def _inventory_errors(tmp_path: Path, mutate, **kwargs) -> list[str]:
    sboms = tmp_path / "sboms"
    sboms.mkdir()
    index = _index()
    index["production_rust_inventory"] = _write_mutated_inventory(sboms, mutate)
    kwargs.setdefault("expected_candidate_sha", CANDIDATE)
    return sbom_index.validate_index(
        index, _manifest(), sbom_dir=sboms, **kwargs
    )


def test_inventory_versions_must_exist_in_the_converter_lockfile(
    tmp_path: Path,
) -> None:
    """Correct names with invented versions must not pass (SBOM-INV-01)."""

    def wrong_version(document: dict, family: str) -> None:
        for row in document["packages"]:
            if row["name"] == "blake3":
                row["version"] = "1.8.99"
        document["closure_sha256"] = sbom_index.closure_digest(document["packages"])

    errors = _inventory_errors(
        tmp_path, wrong_version, expected_build={"lock_packages": LOCK_PACKAGES}
    )
    assert any("Cargo.lock does not resolve" in error for error in errors)
    assert any("('blake3', '1.8.99')" in error for error in errors)


def test_inventory_rejects_duplicate_package_identity(tmp_path: Path) -> None:
    def duplicate(document: dict, family: str) -> None:
        document["packages"].append(dict(document["packages"][0]))
        document["package_count"] = len(document["packages"])
        document["closure_sha256"] = sbom_index.closure_digest(document["packages"])

    errors = _inventory_errors(tmp_path, duplicate)
    assert any("repeats the package identity" in error for error in errors)


def test_inventory_targets_must_match_the_architecture(tmp_path: Path) -> None:
    def retarget(document: dict, family: str) -> None:
        document["targets"] = ["x86_64-unknown-linux-gnu"]

    errors = _inventory_errors(tmp_path, retarget)
    assert any("closure targets" in error for error in errors)


def test_inventory_features_must_match_the_official_build(tmp_path: Path) -> None:
    def fewer_features(document: dict, family: str) -> None:
        document["features"] = "streaming"

    errors = _inventory_errors(
        tmp_path,
        fewer_features,
        expected_build={"features": "prune_noise_regions,streaming"},
    )
    assert any("official build feature set" in error for error in errors)


def test_inventory_closure_digest_must_match_its_packages(tmp_path: Path) -> None:
    def stale_digest(document: dict, family: str) -> None:
        document["packages"][0]["version"] = "9.9.9"

    errors = _inventory_errors(tmp_path, stale_digest)
    assert any("closure_sha256 does not match" in error for error in errors)


def test_inventory_rejects_dev_only_crates(tmp_path: Path) -> None:
    def leak_proptest(document: dict, family: str) -> None:
        document["packages"].append(
            {"kind": "production", "name": "proptest", "version": "1.12.0"}
        )
        document["package_count"] = len(document["packages"])
        document["closure_sha256"] = sbom_index.closure_digest(document["packages"])

    errors = _inventory_errors(tmp_path, leak_proptest)
    assert any("non-production crates" in error for error in errors)


def test_inventory_schema_version_is_enforced(tmp_path: Path) -> None:
    def old_version(document: dict, family: str) -> None:
        document["schema_version"] = 1

    errors = _inventory_errors(tmp_path, old_version)
    assert any("schema_version must be 2" in error for error in errors)


def test_inventory_for_every_binary_architecture_is_required() -> None:
    """An aarch64 artifact without an aarch64 closure must fail closed."""
    index = _index()
    del index["production_rust_inventory"]["aarch64"]
    errors = _errors(index)
    assert any(
        "missing the architecture families" in error for error in errors
    )


def test_legacy_single_inventory_reference_is_rejected() -> None:
    index = _index()
    index["production_rust_inventory"] = {
        "file": "rust-production-inventory.json",
        "sha256": "4" * 64,
        "package_count": 3,
    }
    errors = _errors(index)
    assert any("unknown architecture keys" in error for error in errors)


def test_filename_token_does_not_override_an_explicit_binary_format() -> None:
    name = (
        "nginx-module-markdown-for-agents_1.0.0-source-preview_"
        "nginx-1.26.0_amd64.deb"
    )
    assert sbom_index.artifact_needs_production_inventory(
        name, {"format": "deb"}
    )
    assert not sbom_index.artifact_needs_production_inventory(
        name, {"format": "source"}
    )


def test_duplicate_inventory_targets_are_rejected(tmp_path: Path) -> None:
    def duplicate(document: dict, family: str) -> None:
        document["targets"] = list(document["targets"]) + [document["targets"][0]]

    errors = _inventory_errors(tmp_path, duplicate)
    assert any("targets must be unique" in error for error in errors)


def test_supplied_empty_or_null_inventory_map_is_rejected() -> None:
    empty = _index()
    empty["production_rust_inventory"] = {}
    null_map = _index()
    null_map["production_rust_inventory"] = None
    assert any("when supplied" in error for error in _errors(empty))
    assert any("when supplied" in error for error in _errors(null_map))


def test_omitted_inventory_is_valid_without_binary_artifacts() -> None:
    artifacts = {
        "src.tar.gz": {
            "filename": "src.tar.gz",
            "format": "source",
            "arch": "amd64",
        }
    }
    errors: list[str] = []
    sbom_index._validate_index_inventory(
        {"entries": [{"artifact": "src.tar.gz"}]},
        seen_artifacts={"src.tar.gz"},
        artifacts=artifacts,
        sbom_dir=None,
        expectation={"candidate_sha": CANDIDATE},
        errors=errors,
    )
    assert errors == []


def test_manifest_commit_must_match_the_candidate() -> None:
    manifest = _manifest()
    manifest["git"] = {"commit": OTHER_CANDIDATE}
    errors = sbom_index.validate_index(
        _index(), manifest, expected_candidate_sha=CANDIDATE
    )
    assert any("git.commit" in error for error in errors)
    manifest["git"]["commit"] = CANDIDATE
    assert sbom_index.validate_index(
        _index(), manifest, expected_candidate_sha=CANDIDATE
    ) == []


def test_pre_generated_inventory_is_staged_beside_the_sboms(tmp_path: Path) -> None:
    inventory_dir = tmp_path / "inventories"
    sboms = tmp_path / "sboms"
    inventory_dir.mkdir()
    sboms.mkdir()
    family = "x86_64"
    source = inventory_dir / f"rust-production-inventory-{family}.json"
    source.write_text(
        json.dumps(_production_inventory_document(family)), encoding="utf-8"
    )
    ref = sbom_index._inventory_ref(
        family, inventory_dir, stage_dir=sboms
    )
    staged = sboms / ref["file"]
    assert staged.is_file()
    assert ref["sha256"] == sbom_index.sha256_file(staged, root=sboms)
    same = sbom_index._inventory_ref(family, sboms, stage_dir=sboms)
    assert same["file"] == ref["file"]
    assert same["sha256"] == ref["sha256"]


def test_stage_inventory_copy_rejects_a_non_basename(tmp_path: Path) -> None:
    inventory_dir = tmp_path / "inventories"
    stage = tmp_path / "sboms"
    inventory_dir.mkdir()
    stage.mkdir()
    with pytest.raises(ValueError, match="Invalid staged production inventory"):
        sbom_index._stage_inventory_copy(
            inventory_dir / "x.json", "../x.json", inventory_dir, stage
        )


def test_source_pass_rejects_a_non_basename_inventory_file(tmp_path: Path) -> None:
    sboms = tmp_path / "sboms"
    sboms.mkdir()
    errors = validator_cli.verify_inventory_against_source(
        {
            "production_rust_inventory": {
                "x86_64": {"file": "../inventory.json", "sha256": "a" * 64}
            }
        },
        sbom_dir=sboms,
        candidate_sha=CANDIDATE,
    )
    assert any("Invalid production inventory file" in error for error in errors)


def test_source_pass_rejects_bytes_outside_the_index_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sboms = tmp_path / "sboms"
    sboms.mkdir()
    ref = _write_inventory_document(sboms, "x86_64")
    path = sboms / ref["file"]
    document = json.loads(path.read_text(encoding="utf-8"))
    document["closure_sha256"] = "c" * 64
    path.write_text(json.dumps(document), encoding="utf-8")

    def echo_closure(**kwargs: str) -> dict:
        return {"closure_sha256": "c" * 64}

    monkeypatch.setattr(
        validator_cli.inventory_source,
        "build_inventory_from_source",
        echo_closure,
    )
    errors = validator_cli.verify_inventory_against_source(
        {"production_rust_inventory": {"x86_64": ref}},
        sbom_dir=sboms,
        candidate_sha=CANDIDATE,
    )
    assert any("sha256" in error for error in errors)
    assert not any("checked-out build" in error for error in errors)


def test_cargo_lock_rejects_a_non_table_package_row(tmp_path: Path) -> None:
    lock = tmp_path / "Cargo.lock"
    lock.write_text(
        'version = 3\npackage = ["not-a-row"]\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="not a table"):
        validator_cli.load_lock_packages(lock, root=tmp_path)


def test_inventory_file_schema_is_a_basename() -> None:
    schema_path = (
        Path(__file__).resolve().parents[4] / "schemas" / "sbom-index.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    pattern = schema["properties"]["production_rust_inventory"][
        "additionalProperties"
    ]["properties"]["file"]["pattern"]
    assert re.fullmatch(pattern, "rust-production-inventory-x86_64.json")
    assert (
        re.fullmatch(pattern, "inventories/rust-production-inventory-x86_64.json")
        is None
    )


def _tag_release_manifest() -> dict:
    manifest = _manifest()
    tag = "v1.0.0-rc.1"
    source_name = f"nginx-markdown-for-agents-source-{tag}.tar.gz"
    installer_name = f"nginx-markdown-for-agents-installer-{tag}.sh"
    manifest["git"] = {"tag": tag, "commit": CANDIDATE}
    manifest["source"] = {
        "available": True,
        "archive_url": (
            "https://github.com/cnkang/nginx-markdown-for-agents/releases/"
            f"download/{tag}/{source_name}"
        ),
        "sha256": "5" * 64,
    }
    manifest["installer"] = {
        "filename": installer_name,
        "sha256": "6" * 64,
    }
    manifest["workflow"] = {"ref_type": "tag"}
    return manifest


def _tag_entry(name: str, digest: str, identity: str) -> dict:
    entry = _entry(name, digest)
    entry["artifact_identity"] = identity
    return entry


def test_dispatch_manifest_does_not_require_source_or_installer() -> None:
    names = set(sbom_index.manifest_artifacts(_manifest()))
    assert names == {
        "module-1.0.0-rc.1.deb",
        "module-1.0.0-rc.1.rpm",
    }


def test_tag_release_requires_source_and_installer_bindings() -> None:
    manifest = _tag_release_manifest()
    errors = sbom_index.validate_index(
        _index(), manifest, expected_candidate_sha=CANDIDATE
    )
    assert any("source archive" in error or "installer" in error for error in errors)
    bare = _tag_release_manifest()
    del bare["installer"]
    del bare["source"]
    with pytest.raises(ValueError, match="source archive"):
        sbom_index.manifest_artifacts(bare)


def test_tag_release_accepts_bound_source_and_installer() -> None:
    manifest = _tag_release_manifest()
    source_name = manifest["source"]["archive_url"].rsplit("/", 1)[-1]
    installer_name = manifest["installer"]["filename"]
    index = _index(
        [
            _entry("module-1.0.0-rc.1.deb", "1" * 64),
            _entry("module-1.0.0-rc.1.rpm", "2" * 64),
            _tag_entry(source_name, "5" * 64, "source"),
            _tag_entry(installer_name, "6" * 64, "installer"),
        ]
    )
    assert (
        sbom_index.validate_index(
            index, manifest, expected_candidate_sha=CANDIDATE
        )
        == []
    )
    names = set(sbom_index.manifest_artifacts(manifest))
    assert source_name in names
    assert installer_name in names
    assert (
        sbom_index.artifact_needs_production_inventory(
            source_name, {"format": "source"}
        )
        is False
    )
    assert (
        sbom_index.artifact_needs_production_inventory(
            installer_name, {"format": "installer"}
        )
        is False
    )


def test_binary_artifact_without_a_known_architecture_is_rejected() -> None:
    manifest = _manifest()
    index = _index()
    for row in manifest["packages"]:
        row.pop("arch", None)
    errors = sbom_index.validate_index(
        index, manifest, expected_candidate_sha=CANDIDATE
    )
    assert any("no known architecture" in error for error in errors)

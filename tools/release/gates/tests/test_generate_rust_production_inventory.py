"""Unit tests for the official Rust production inventory generator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.release.gates import generate_rust_production_inventory as gen

REPO_ROOT = Path(__file__).resolve().parents[4]


def _metadata(root_deps: list[dict], packages: list[dict]) -> dict:
    return {
        "packages": [
            {
                "id": "root",
                "name": "nginx-markdown-converter",
                "version": "1.0.0",
                "source": None,
            },
            *packages,
        ],
        "resolve": {
            "root": "root",
            "nodes": [
                {"id": "root", "deps": root_deps},
                *({"id": pkg["id"], "deps": []} for pkg in packages),
            ],
        },
    }


def _registry(id_: str, name: str, version: str) -> dict:
    return {"id": id_, "name": name, "version": version, "source": "registry"}


def _normal(name: str) -> dict:
    return {"name": name, "pkg": name, "dep_kinds": [{"kind": None}]}


def test_production_packages_follow_only_normal_edges() -> None:
    metadata = _metadata(
        [
            _normal("blake3"),
            {"name": "proptest", "pkg": "proptest", "dep_kinds": [{"kind": "dev"}]},
            {
                "name": "windows-link",
                "pkg": "windows-link",
                "dep_kinds": [{"kind": None, "target": "cfg(windows)"}],
            },
        ],
        [
            _registry("blake3", "blake3", "1.8.9"),
            _registry("proptest", "proptest", "1.0.0"),
            _registry("windows-link", "windows-link", "0.1.0"),
        ],
    )
    packages = gen.production_packages(metadata)
    assert packages == [
        {"kind": "production", "name": "blake3", "version": "1.8.9"}
    ]


def _canary_metadata(extra: list[dict]) -> dict:
    return _metadata(
        [
            _normal("blake3"),
            _normal("brotli"),
            _normal("brotli-decompressor"),
            *(_normal(pkg["id"]) for pkg in extra),
        ],
        [
            _registry("blake3", "blake3", "1.8.9"),
            _registry("brotli", "brotli", "9.1.3"),
            _registry("brotli-decompressor", "brotli-decompressor", "6.4.1"),
            *extra,
        ],
    )


def _family_metadata(**families: list[dict]) -> dict[str, dict]:
    return {
        family: _canary_metadata(packages)
        for family, packages in families.items()
    }


def test_build_inventory_rejects_host_gated_crates() -> None:
    metadata = _canary_metadata([_registry("windows-link", "windows-link", "0.1.0")])
    with pytest.raises(ValueError, match="non-Linux host crates"):
        gen.build_inventory(
            candidate_sha="a" * 40,
            features=gen.DEFAULT_FEATURES,
            family="x86_64",
            metadata_by_target={
                "x86_64-unknown-linux-gnu": metadata,
                "x86_64-unknown-linux-musl": metadata,
            },
        )


def test_build_inventory_rejects_divergent_libc_closures() -> None:
    """A family covers both libc variants only when they resolve identically."""
    gnu = _canary_metadata([])
    musl = _canary_metadata([_registry("extra-crate", "extra-crate", "1.0.0")])
    with pytest.raises(ValueError, match="differs from"):
        gen.build_inventory(
            candidate_sha="a" * 40,
            features=gen.DEFAULT_FEATURES,
            family="x86_64",
            metadata_by_target={
                "x86_64-unknown-linux-gnu": gnu,
                "x86_64-unknown-linux-musl": musl,
            },
        )


def test_build_inventory_records_targets_and_closure_digest() -> None:
    metadata = _canary_metadata([])
    inventory = gen.build_inventory(
        candidate_sha="a" * 40,
        features=gen.DEFAULT_FEATURES,
        family="aarch64",
        metadata_by_target={
            "aarch64-unknown-linux-gnu": metadata,
            "aarch64-unknown-linux-musl": metadata,
        },
    )
    assert inventory["targets"] == [
        "aarch64-unknown-linux-gnu",
        "aarch64-unknown-linux-musl",
    ]
    assert len(inventory["closure_sha256"]) == 64
    assert inventory["schema_version"] == 2


def test_live_inventories_cover_each_architecture_family(tmp_path: Path) -> None:
    documents = {}
    for family in gen.INVENTORY_FAMILIES:
        output = tmp_path / f"rust-production-inventory-{family}.json"
        code = gen.main(
            [
                "--candidate-sha",
                "b" * 40,
                "--arch",
                family,
                "--manifest",
                str(REPO_ROOT / "components" / "rust-converter" / "Cargo.toml"),
                "--output",
                str(output),
            ]
        )
        assert code == 0
        documents[family] = json.loads(output.read_text(encoding="utf-8"))
    for family, document in documents.items():
        names = {row["name"] for row in document["packages"]}
        assert {"blake3", "brotli", "brotli-decompressor"} <= names
        assert "windows-link" not in names
        assert "redox_syscall" not in names
        assert "proptest" not in names
        assert document["targets"] == gen.family_targets(family)
        assert document["features"] == gen.DEFAULT_FEATURES


def test_invalid_features_and_arch_are_rejected(tmp_path: Path) -> None:
    output = tmp_path / "out.json"
    assert (
        gen.main(
            [
                "--candidate-sha",
                "b" * 40,
                "--features",
                "not-an-official-feature-set",
                "--output",
                str(output),
            ]
        )
        == 1
    )
    assert (
        gen.main(
            [
                "--candidate-sha",
                "b" * 40,
                "--arch",
                "riscv64",
                "--output",
                str(output),
            ]
        )
        == 1
    )


def test_feature_manifest_must_match_the_release_contract(tmp_path: Path) -> None:
    foreign = tmp_path / "official-build-feature-manifest.json"
    foreign.write_text(json.dumps({"streaming": True}), encoding="utf-8")
    output = tmp_path / "out.json"
    assert (
        gen.main(
            [
                "--candidate-sha",
                "b" * 40,
                "--feature-manifest",
                str(foreign),
                "--output",
                str(output),
            ]
        )
        == 1
    )
    assert not output.exists()


def test_filesystem_errors_use_the_cli_handler(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing = tmp_path / "missing-feature-manifest.json"
    output = tmp_path / "out.json"
    assert (
        gen.main(
            [
                "--candidate-sha",
                "b" * 40,
                "--feature-manifest",
                str(missing),
                "--output",
                str(output),
            ]
        )
        == 1
    )
    error = capsys.readouterr().err
    assert error.startswith("ERROR:")
    assert "Traceback" not in error
    assert not output.exists()

    monkeypatch.setattr(
        gen,
        "build_inventory_from_source",
        lambda **kwargs: {"package_count": 1, "targets": []},
    )
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    blocked = blocker / "inventory.json"
    assert (
        gen.main(
            [
                "--candidate-sha",
                "b" * 40,
                "--output",
                str(blocked),
            ]
        )
        == 1
    )
    error = capsys.readouterr().err
    assert error.startswith("ERROR:")
    assert "Traceback" not in error


def test_non_converter_manifest_is_rejected(tmp_path: Path) -> None:
    """CLI --manifest must resolve to the repository converter Cargo.toml."""
    foreign = tmp_path / "Cargo.toml"
    foreign.write_text("[package]\nname = \"x\"\nversion = \"0.0.0\"\n", encoding="utf-8")
    output = tmp_path / "out.json"
    assert (
        gen.main(
            [
                "--candidate-sha",
                "b" * 40,
                "--manifest",
                str(foreign),
                "--output",
                str(output),
            ]
        )
        == 1
    )
    assert not output.exists()

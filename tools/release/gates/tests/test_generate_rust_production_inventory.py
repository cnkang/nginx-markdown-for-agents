"""Unit tests for the official Rust production inventory generator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.release.gates import generate_rust_production_inventory as gen

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_production_packages_follow_only_normal_edges() -> None:
    metadata = {
        "packages": [
            {"id": "root", "name": "nginx-markdown-converter", "version": "1.0.0", "source": None},
            {"id": "blake3", "name": "blake3", "version": "1.8.9", "source": "registry"},
            {"id": "proptest", "name": "proptest", "version": "1.0.0", "source": "registry"},
            {
                "id": "windows-link",
                "name": "windows-link",
                "version": "0.1.0",
                "source": "registry",
            },
        ],
        "resolve": {
            "root": "root",
            "nodes": [
                {
                    "id": "root",
                    "deps": [
                        {
                            "name": "blake3",
                            "pkg": "blake3",
                            "dep_kinds": [{"kind": None}],
                        },
                        {
                            "name": "proptest",
                            "pkg": "proptest",
                            "dep_kinds": [{"kind": "dev"}],
                        },
                        {
                            "name": "windows-link",
                            "pkg": "windows-link",
                            "dep_kinds": [
                                {"kind": None, "target": "cfg(windows)"}
                            ],
                        },
                    ],
                },
                {"id": "blake3", "deps": []},
                {"id": "proptest", "deps": []},
                {"id": "windows-link", "deps": []},
            ],
        },
    }
    packages = gen.production_packages(metadata)
    assert packages == [
        {"kind": "production", "name": "blake3", "version": "1.8.9"}
    ]


def test_build_inventory_rejects_host_gated_crates() -> None:
    metadata = {
        "packages": [
            {"id": "root", "name": "nginx-markdown-converter", "version": "1.0.0", "source": None},
            {"id": "blake3", "name": "blake3", "version": "1.8.9", "source": "registry"},
            {"id": "brotli", "name": "brotli", "version": "9.1.3", "source": "registry"},
            {
                "id": "brotli-decompressor",
                "name": "brotli-decompressor",
                "version": "6.4.1",
                "source": "registry",
            },
            {
                "id": "windows-link",
                "name": "windows-link",
                "version": "0.1.0",
                "source": "registry",
            },
        ],
        "resolve": {
            "root": "root",
            "nodes": [
                {
                    "id": "root",
                    "deps": [
                        {"name": "blake3", "pkg": "blake3", "dep_kinds": [{"kind": None}]},
                        {"name": "brotli", "pkg": "brotli", "dep_kinds": [{"kind": None}]},
                        {
                            "name": "brotli-decompressor",
                            "pkg": "brotli-decompressor",
                            "dep_kinds": [{"kind": None}],
                        },
                        {
                            "name": "windows-link",
                            "pkg": "windows-link",
                            "dep_kinds": [{"kind": None}],
                        },
                    ],
                },
                {"id": "blake3", "deps": []},
                {"id": "brotli", "deps": []},
                {"id": "brotli-decompressor", "deps": []},
                {"id": "windows-link", "deps": []},
            ],
        },
    }
    with pytest.raises(ValueError, match="non-Linux host crates"):
        gen.build_inventory(
            candidate_sha="a" * 40,
            features=gen.DEFAULT_FEATURES,
            target=gen.DEFAULT_TARGET,
            metadata=metadata,
        )


def test_live_inventory_excludes_windows_and_keeps_canaries(tmp_path: Path) -> None:
    output = tmp_path / "rust-production-inventory.json"
    code = gen.main(
        [
            "--candidate-sha",
            "b" * 40,
            "--target",
            gen.DEFAULT_TARGET,
            "--manifest",
            str(REPO_ROOT / "components" / "rust-converter" / "Cargo.toml"),
            "--output",
            str(output),
        ]
    )
    assert code == 0
    document = json.loads(output.read_text(encoding="utf-8"))
    names = {row["name"] for row in document["packages"]}
    assert {"blake3", "brotli", "brotli-decompressor"} <= names
    assert "windows-link" not in names
    assert "redox_syscall" not in names
    assert "proptest" not in names
    assert document["target"] == gen.DEFAULT_TARGET


def test_invalid_features_and_target_are_rejected(tmp_path: Path) -> None:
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
                "--target",
                "x86_64-pc-windows-gnu",
                "--output",
                str(output),
            ]
        )
        == 1
    )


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

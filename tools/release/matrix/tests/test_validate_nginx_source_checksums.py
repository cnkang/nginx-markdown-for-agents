"""Regression checks for the nginx.org matrix source-checksum validator."""

import json

import pytest

from tools.release.matrix import validate_nginx_source_checksums as validator


def write_matrix(path, entries):
    path.write_text(json.dumps({"schema_version": "1.1", "entries": entries}))
    return path


def entry(version, source="nginx.org"):
    return {
        "nginx_version": version,
        "source": source,
        "os": "linux",
        "libc": "glibc",
        "arch": "amd64",
        "artifact_type": "dynamic-module",
    }


def test_every_nginx_org_version_must_be_pinned(tmp_path):
    matrix = write_matrix(tmp_path / "matrix.json", [entry("1.30.9")])
    checksums = tmp_path / "checksums.sha256"
    checksums.write_text("a" * 64 + "  nginx-1.30.9\n")

    assert validator.main(["--matrix", str(matrix), "--checksums", str(checksums)]) == 0


def test_missing_version_is_named(tmp_path, capsys):
    matrix = write_matrix(
        tmp_path / "matrix.json", [entry("1.30.9"), entry("1.31.11")]
    )
    checksums = tmp_path / "checksums.sha256"
    checksums.write_text("a" * 64 + "  nginx-1.30.9\n")

    assert validator.main(["--matrix", str(matrix), "--checksums", str(checksums)]) == 1
    assert "1.31.11" in capsys.readouterr().err


def test_distro_and_container_rows_are_exempt(tmp_path):
    matrix = write_matrix(
        tmp_path / "matrix.json",
        [
            entry("1.24.0", source="ubuntu-default-repo"),
            entry("1.26.3", source="container-registry"),
        ],
    )
    checksums = tmp_path / "checksums.sha256"
    checksums.write_text("# empty table\n")

    assert validator.main(["--matrix", str(matrix), "--checksums", str(checksums)]) == 0


def test_malformed_checksum_line_fails(tmp_path, capsys):
    matrix = write_matrix(tmp_path / "matrix.json", [entry("1.30.9")])
    checksums = tmp_path / "checksums.sha256"
    checksums.write_text("PLACEHOLDER  nginx-1.30.9\n")

    assert validator.main(["--matrix", str(matrix), "--checksums", str(checksums)]) == 1
    assert "expected '<sha256>" in capsys.readouterr().err


def test_conflicting_duplicate_digests_fail(tmp_path, capsys):
    matrix = write_matrix(tmp_path / "matrix.json", [entry("1.30.9")])
    checksums = tmp_path / "checksums.sha256"
    checksums.write_text(
        "a" * 64 + "  nginx-1.30.9\n" + "b" * 64 + "  nginx-1.30.9\n"
    )

    assert validator.main(["--matrix", str(matrix), "--checksums", str(checksums)]) == 1
    assert "conflicting digests" in capsys.readouterr().err


def test_comments_and_blank_lines_are_ignored(tmp_path):
    matrix = write_matrix(tmp_path / "matrix.json", [entry("1.30.9")])
    checksums = tmp_path / "checksums.sha256"
    checksums.write_text(
        "# header\n\n" + "c" * 64 + "  nginx-1.30.9\n# trailer\n"
    )

    assert validator.main(["--matrix", str(matrix), "--checksums", str(checksums)]) == 0


def test_matrix_without_entries_key_is_rejected(tmp_path, capsys):
    matrix = tmp_path / "matrix.json"
    matrix.write_text(json.dumps({"schema_version": "1.1"}))
    checksums = tmp_path / "checksums.sha256"
    checksums.write_text("")

    assert validator.main(["--matrix", str(matrix), "--checksums", str(checksums)]) == 1
    assert "entries list" in capsys.readouterr().err


def test_repository_matrix_is_currently_pinned():
    """The checked-in matrix and checksum table must agree right now."""
    assert validator.main([]) == 0


@pytest.mark.parametrize("version", ["1.30.9", "1.31.11"])
def test_new_security_release_rows_are_pinned(version):
    versions = validator.load_matrix_versions(validator.DEFAULT_MATRIX)
    checksums = validator.load_checksums(validator.DEFAULT_CHECKSUMS)

    assert version in versions
    assert f"nginx-{version}" in checksums

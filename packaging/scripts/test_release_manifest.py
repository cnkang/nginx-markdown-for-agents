#!/usr/bin/env python3
"""Tests for generate-release-manifest.py and validate-release-manifest.py.

Run with:
    python3 packaging/scripts/test_release_manifest.py

Uses only local fixtures — no network access required.
"""

from __future__ import annotations

import hashlib
import json

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).parent
GENERATE_SCRIPT = SCRIPTS_DIR / "generate-release-manifest.py"
VALIDATE_SCRIPT = SCRIPTS_DIR / "validate-release-manifest.py"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_deb(_name: str, content: bytes = b"fake-deb-content") -> bytes:
    return content


def make_rpm(_name: str, content: bytes = b"fake-rpm-content") -> bytes:
    return content


class TestGenerateManifest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.artifact_dir = Path(self.tmpdir) / "artifacts"
        self.artifact_dir.mkdir()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write_package(self, filename: str, content: bytes = b"fake-pkg") -> str:
        path = self.artifact_dir / filename
        path.write_bytes(content)
        return sha256_bytes(content)

    def _run_generate(self, extra_args: list[str]) -> subprocess.CompletedProcess:
        if "--tag" in extra_args:
            tag = extra_args[extra_args.index("--tag") + 1]
            if tag:
                installer = self.artifact_dir / (
                    f"nginx-markdown-for-agents-installer-{tag}.sh"
                )
                if not installer.exists():
                    installer.write_bytes(b"installer-bytes")
        args = [
            sys.executable, str(GENERATE_SCRIPT),
            "-d", str(self.artifact_dir),
        ] + extra_args
        return subprocess.run(
            args, capture_output=True, text=True, timeout=30, check=False
        )

    def test_single_deb(self):
        expected_sha = self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--version", "0.8.3",
            "--tag", "v0.8.3",
            "--commit", "abc1234def5678",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertEqual(result.returncode, 0, result.stderr)

        manifest = json.loads(result.stdout)
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["project"], "nginx-markdown-for-agents")
        self.assertEqual(manifest["version"], "0.8.3")
        self.assertEqual(manifest["git"]["tag"], "v0.8.3")
        self.assertEqual(manifest["git"]["commit"], "abc1234def5678")
        self.assertEqual(len(manifest["packages"]), 1)
        self.assertEqual(manifest["packages"][0]["sha256"], expected_sha)
        self.assertEqual(manifest["integrity"]["checksums"], "SHA256SUMS")
        self.assertEqual(manifest["integrity"]["signature"], "SHA256SUMS.asc")
        self.assertTrue(manifest["integrity"]["signature_available"])
        self.assertEqual(
            manifest["installer"]["filename"],
            "nginx-markdown-for-agents-installer-v0.8.3.sh",
        )
        self.assertEqual(
            manifest["installer"]["sha256"], sha256_bytes(b"installer-bytes")
        )

    def test_tag_release_requires_the_installer_file(self):
        self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        )
        result = subprocess.run(
            [
                sys.executable,
                str(GENERATE_SCRIPT),
                "-d",
                str(self.artifact_dir),
                "--version",
                "0.8.3",
                "--tag",
                "v0.8.3",
                "--repo",
                "cnkang/nginx-markdown-for-agents",
                "--source-sha",
                "a" * 64,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing the installer", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_deb_and_rpm(self):
        self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        )
        self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_arm64.deb"
        )
        self._write_package(
            "nginx-module-markdown-for-agents-0.8.3-nginx1.28.0-1.x86_64.rpm"
        )
        self._write_package(
            "nginx-module-markdown-for-agents-0.8.3-nginx1.28.0-1.aarch64.rpm"
        )

        result = self._run_generate([
            "--version", "0.8.3",
            "--tag", "v0.8.3",
            "--commit", "abc1234",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertEqual(result.returncode, 0, result.stderr)

        manifest = json.loads(result.stdout)
        self.assertEqual(len(manifest["packages"]), 4)

        # Packages must be globally sorted by filename (validator requirement)
        filenames = [p["filename"] for p in manifest["packages"]]
        self.assertEqual(filenames, sorted(filenames),
                         "Packages not globally sorted by filename")

        # Check RPM arch normalization
        rpm_pkgs = [p for p in manifest["packages"] if p["format"] == "rpm"]
        for pkg in rpm_pkgs:
            self.assertIn(pkg["arch"], ("amd64", "arm64"))
            self.assertIn(pkg["rpm_arch"], ("x86_64", "aarch64"))

    def test_deb_and_rpm_prerelease(self):
        """A prerelease identity parses from both package filename shapes."""
        self._write_package(
            "nginx-module-markdown-for-agents_1.0.0-rc.1_nginx-1.28.0_amd64.deb"
        )
        self._write_package(
            "nginx-module-markdown-for-agents-1.0.0-rc.1-nginx1.28.0-1.x86_64.rpm"
        )

        result = self._run_generate([
            "--version", "1.0.0-rc.1",
            "--tag", "v1.0.0-rc.1",
            "--commit", "abc1234",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertEqual(result.returncode, 0, result.stderr)

        manifest = json.loads(result.stdout)
        versions = {pkg["version"] for pkg in manifest["packages"]}
        self.assertEqual(versions, {"1.0.0-rc.1"})
        self.assertEqual(
            {pkg["format"] for pkg in manifest["packages"]}, {"deb", "rpm"}
        )

    def test_tag_without_source_digest_fails(self):
        """A tag manifest has to carry the published bundle's digest."""
        self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--version", "0.8.3",
            "--tag", "v0.8.3",
            "--commit", "abc1234",
            "--repo", "cnkang/nginx-markdown-for-agents",
        ])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--source-sha", result.stderr)

    def test_tag_with_source_url_and_no_digest_fails(self):
        """The explicit URL path must enforce the digest for a tag too."""
        self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--version", "0.8.3",
            "--tag", "v0.8.3",
            "--commit", "abc1234",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-url", "https://example.com/bundle.tar.gz",
        ])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--source-sha", result.stderr)

    def test_no_packages_fails(self):
        result = self._run_generate([
            "--version", "0.8.3",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertNotEqual(result.returncode, 0)

    def test_invalid_filename_fails(self):
        (self.artifact_dir / "bad-file.deb").write_bytes(b"x")
        result = self._run_generate([
            "--version", "0.8.3",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertNotEqual(result.returncode, 0)

    def test_invalid_deb_version_fails(self):
        self._write_package(
            "nginx-module-markdown-for-agents_..%2F..%2Fetc_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid semantic version", result.stderr)

    def test_wrong_version_package_fails(self):
        """A .deb whose embedded version differs from --version must fail
        instead of shipping a mismatched package in the manifest."""
        self._write_package(
            "nginx-module-markdown-for-agents_0.7.0_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--version", "0.8.3",
            "--tag", "v0.8.3",
            "--commit", "abc1234def5678",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("carries version 0.7.0, expected 0.8.3", result.stderr)

    def test_semver_prerelease_and_build_metadata(self):
        self._write_package(
            "nginx-module-markdown-for-agents_1.2.3-alpha+001_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--version", "1.2.3-alpha+001",
            "--tag", "v1.2.3-alpha+001",
            "--commit", "abc1234",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertEqual(result.returncode, 0, result.stderr)

        manifest = json.loads(result.stdout)
        self.assertEqual(manifest["version"], "1.2.3-alpha+001")
        self.assertEqual(manifest["git"]["tag"], "v1.2.3-alpha+001")
        self.assertEqual(manifest["packages"][0]["version"], "1.2.3-alpha+001")

    def test_semver_core_version_leading_zero_fails(self):
        self._write_package(
            "nginx-module-markdown-for-agents_01.2.3_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid semantic version", result.stderr)

    def test_version_tag_mismatch_fails(self):
        self._write_package(
            "nginx-module-markdown-for-agents_1.2.3-alpha+001_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--version", "1.2.3-alpha+001",
            "--tag", "v1.2.3",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not match", result.stderr)

    def test_artifact_dir_validation_error_is_controlled(self):
        args = [
            sys.executable, str(GENERATE_SCRIPT),
            "-d", "../artifacts",
            "--version", "0.8.3",
        ]
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=30, check=False
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_no_source(self):
        self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--version", "0.8.3",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
            "--no-source",
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        self.assertFalse(manifest["source"]["available"])
        self.assertNotIn("installer", manifest)
        self.assertIsNone(manifest["git"]["tag"])

    def test_deterministic_output(self):
        self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        )
        args = [
            "--version", "0.8.3",
            "--commit", "deadbeef",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ]
        r1 = self._run_generate(args)
        r2 = self._run_generate(args)
        self.assertEqual(r1.stdout, r2.stdout)

    def test_empty_string_args_normalized(self):
        """Empty --version and --tag should be normalized to None."""
        self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--version", "",
            "--tag", "",
            "--no-source",
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        self.assertEqual(manifest["version"], "0.8.3")
        self.assertIsNone(manifest["git"]["tag"])

    def test_nontag_dispatch_no_invented_tag(self):
        """Non-tag dispatch must not synthesize git.tag = v{version}."""
        self._write_package(
            "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        )
        result = self._run_generate([
            "--version", "0.8.3",
            "--no-source",
            "--ref-type", "branch",
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        self.assertIsNone(manifest["git"]["tag"],
                          "Non-tag dispatch invented git.tag")
        self.assertEqual(manifest["workflow"]["ref_type"], "branch")
        self.assertIsNone(manifest["integrity"]["signature"])
        self.assertFalse(manifest["integrity"]["signature_available"])
        self.assertIsNone(manifest["integrity"]["signed_file"])

    def test_dynamic_module_tarball_generate(self):
        """generate-release-manifest must include dynamic-module tarballs."""
        expected_sha = self._write_package(
            "ngx_http_markdown_filter_module-1.28.3-musl-x86_64.tar.gz",
            b"fake-tarball",
        )
        result = self._run_generate([
            "--version", "0.8.3",
            "--tag", "v0.8.3",
            "--commit", "abc1234def5678",
            "--repo", "cnkang/nginx-markdown-for-agents",
            "--source-sha", "a" * 64,
        ])
        self.assertEqual(result.returncode, 0, result.stderr)

        manifest = json.loads(result.stdout)
        self.assertEqual(len(manifest["packages"]), 1)
        pkg = manifest["packages"][0]
        self.assertEqual(pkg["format"], "dynamic-module")
        self.assertEqual(pkg["nginx_version"], "1.28.3")
        self.assertEqual(pkg["libc"], "musl")
        self.assertEqual(pkg["arch"], "amd64")
        self.assertEqual(pkg["sha256"], expected_sha)
        # dynamic-module entries do not carry a project version key
        self.assertNotIn("version", pkg)

    def test_tarball_only_no_version_does_not_keyerror(self):
        """generate without --version and only tarballs must not raise
        KeyError on the missing entry version (dynamic-module entries
        carry nginx_version instead of a project version)."""
        self._write_package(
            "ngx_http_markdown_filter_module-1.28.3-musl-x86_64.tar.gz",
            b"fake-tarball",
        )
        result = self._run_generate([
            "--no-source",
            "--ref-type", "branch",
        ])
        self.assertEqual(result.returncode, 1, "expected failure without any version")
        # The failure must be the controlled 'no version' error, not a KeyError.
        self.assertIn("version", result.stderr.lower())
        # A regression must fail with the controlled error message, not an
        # unhandled Python traceback dumped on stderr.
        self.assertNotIn("Traceback (most recent call last)", result.stderr)


class TestValidateManifest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.artifact_dir = Path(self.tmpdir) / "artifacts"
        self.artifact_dir.mkdir()
        self.manifest_path = Path(self.tmpdir) / "release-manifest.json"
        self.sha256sums_path = Path(self.tmpdir) / "SHA256SUMS"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_valid_manifest(self, packages: list[dict] | None = None) -> dict:
        if packages is None:
            fname = "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
            path = self.artifact_dir / fname
            path.write_bytes(b"fake-content")
            packages = [
                {
                    "filename": fname,
                    "format": "deb",
                    "version": "0.8.3",
                    "nginx_version": "1.28.0",
                    "arch": "amd64",
                    "sha256": sha256_bytes(b"fake-content"),
                }
            ]
        # The tag pipeline publishes a source bundle built from the released
        # commit, so a valid tag fixture carries that artifact and its digest.
        bundle_name = "nginx-markdown-for-agents-source-v0.8.3.tar.gz"
        (self.artifact_dir / bundle_name).write_bytes(b"fake-bundle")
        installer_name = "nginx-markdown-for-agents-installer-v0.8.3.sh"
        (self.artifact_dir / installer_name).write_bytes(b"installer-bytes")
        manifest = {
            "schema_version": 1,
            "project": "nginx-markdown-for-agents",
            "version": "0.8.3",
            "git": {
                "repository": "cnkang/nginx-markdown-for-agents",
                "tag": "v0.8.3",
                "commit": "abc1234def567890",
            },
            "source": {
                "archive_url": (
                    "https://github.com/cnkang/nginx-markdown-for-agents/releases/"
                    "download/v0.8.3/nginx-markdown-for-agents-source-v0.8.3.tar.gz"
                ),
                "sha256": sha256_bytes(b"fake-bundle"),
                "available": True,
            },
            "installer": {
                "filename": installer_name,
                "sha256": sha256_bytes(b"installer-bytes"),
            },
            "packages": packages,
            "integrity": {
                "checksums": "SHA256SUMS",
                "signature": "SHA256SUMS.asc",
                "signature_available": True,
                "signature_type": "gpg-detached-ascii-armored",
                "signed_file": "SHA256SUMS",
            },
            "workflow": {
                "provider": "github-actions",
                "workflow": "release-packages.yml",
            },
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        return manifest

    def _make_sha256sums(self, entries: list[str] | None = None):
        if entries is None:
            entries = []
            for f in sorted(self.artifact_dir.iterdir()):
                sha = sha256_bytes(f.read_bytes())
                entries.append(f"{sha}  {f.name}")
        self.sha256sums_path.write_text("\n".join(entries) + "\n")

    def _validate(self, **kwargs) -> list[str]:
        args = [
            sys.executable, str(VALIDATE_SCRIPT),
            "-m", str(self.manifest_path),
            "-d", str(self.artifact_dir),
        ]
        if self.sha256sums_path.exists():
            args.extend(["--sha256sums", str(self.sha256sums_path)])
        for k, v in kwargs.items():
            flag = f"--{k.replace('_', '-')}"
            if isinstance(v, bool):
                if v:
                    args.append(flag)
            else:
                args.extend([flag, str(v)])
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=30, check=False
        )
        if result.returncode != 0:
            # Extract errors from stderr
            errors = [
                line.strip().lstrip("✗ ")
                for line in result.stderr.strip().splitlines()
                if line.strip().startswith("✗")
            ]
            if not errors:
                errors.append(
                    f"validator exited {result.returncode} without a structured error: "
                    f"{result.stderr.strip() or result.stdout.strip()}"
                )
            return errors
        return []

    def test_valid_manifest_passes(self):
        self._make_valid_manifest()
        # SHA256SUMS must include both packages and release-manifest.json
        entries = []
        for f in sorted(self.artifact_dir.iterdir()):
            entries.append(f"{sha256_bytes(f.read_bytes())}  {f.name}")
        # Write manifest to artifact dir so it gets included
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        entries.append(
            f"{sha256_bytes((self.artifact_dir / 'release-manifest.json').read_bytes())}  release-manifest.json"
        )
        self.sha256sums_path.write_text("\n".join(entries) + "\n")
        errors = self._validate()
        self.assertEqual(errors, [], f"Unexpected errors: {errors}")

    def test_bootstrap_assets_are_optional_by_default(self):
        """A tag manifest may omit optional bootstrap files and sums entries."""
        self._make_valid_manifest()
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        self._make_sha256sums()
        errors = self._validate()
        self.assertEqual(errors, [], f"Unexpected errors: {errors}")

    def test_bootstrap_assets_can_be_required_explicitly(self):
        """The explicit strict mode requires both bootstrap assets."""
        self._make_valid_manifest()
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        self._make_sha256sums()
        errors = self._validate(require_bootstrap_assets=True)
        self.assertTrue(
            any("Bootstrap asset" in error for error in errors),
            f"Expected required bootstrap asset errors, got: {errors}",
        )

    def test_non_semantic_tag_cannot_satisfy_required_bootstrap_assets(self):
        """Strict mode refuses a tag it cannot build the asset names from."""
        manifest = self._make_valid_manifest()
        manifest["git"]["tag"] = "nightly-2026-09-14"
        self.manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")

        errors = self._validate(require_bootstrap_assets=True)

        self.assertTrue(
            any("semantic release tag" in error for error in errors),
            f"Expected the semantic-tag refusal, got: {errors}",
        )

    def test_prerelease_build_tag_bootstrap_assets_validate(self):
        """Bootstrap filenames support full semantic release tags."""
        manifest = self._make_valid_manifest()
        tag = "v0.8.3-rc.1+build.7"
        manifest["git"]["tag"] = tag
        # The published bundle is named for the tag, so a pre-release tag needs
        # its own artifact and digest.
        bundle_name = f"nginx-markdown-for-agents-source-{tag}.tar.gz"
        (self.artifact_dir / bundle_name).write_bytes(b"fake-bundle")
        # The helper's bundle belongs to the other tag, and the checksum sweep
        # covers every tarball, so it would land in SHA256SUMS as an unexpected
        # name for this tag.
        (self.artifact_dir / "nginx-markdown-for-agents-source-v0.8.3.tar.gz").unlink()
        manifest["source"]["sha256"] = sha256_bytes(b"fake-bundle")
        manifest["source"]["archive_url"] = (
            "https://github.com/cnkang/nginx-markdown-for-agents/releases/"
            f"download/{tag}/{bundle_name}"
        )
        installer = f"nginx-markdown-for-agents-installer-{tag}.sh"
        (self.artifact_dir / installer).write_bytes(b"installer")
        (
            self.artifact_dir / "nginx-markdown-for-agents-installer-v0.8.3.sh"
        ).unlink()
        manifest["installer"] = {
            "filename": installer,
            "sha256": sha256_bytes(b"installer"),
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        (self.artifact_dir / "nginx-markdown-for-agents-release.asc").write_bytes(
            b"signature"
        )
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        entries = [
            f"{sha256_bytes(path.read_bytes())}  {path.name}"
            for path in sorted(self.artifact_dir.iterdir())
        ]
        self.sha256sums_path.write_text("\n".join(entries) + "\n")

        errors = self._validate(require_bootstrap_assets=True)
        self.assertEqual(errors, [], f"Unexpected errors: {errors}")

    def test_missing_top_level_key(self):
        self._make_valid_manifest()
        manifest = json.loads(self.manifest_path.read_text())
        del manifest["packages"]
        self.manifest_path.write_text(json.dumps(manifest, indent=2))
        errors = self._validate()
        self.assertGreater(len(errors), 0)

    def test_version_mismatch(self):
        self._make_valid_manifest()
        self._make_sha256sums()
        errors = self._validate(version="9.9.9")
        self.assertTrue(any("mismatch" in e.lower() for e in errors))

    def test_sha256_mismatch(self):
        fname = "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        path = self.artifact_dir / fname
        path.write_bytes(b"real-content")
        self._make_valid_manifest([
            {
                "filename": fname,
                "format": "deb",
                "version": "0.8.3",
                "nginx_version": "1.28.0",
                "arch": "amd64",
                "sha256": "0" * 64,  # wrong hash
            }
        ])
        errors = self._validate()
        self.assertTrue(any("sha256 mismatch" in e.lower() for e in errors))

    def test_placeholder_detection(self):
        self._make_valid_manifest()
        manifest = json.loads(self.manifest_path.read_text())
        manifest["version"] = "PLACEHOLDER_VERSION"
        self.manifest_path.write_text(json.dumps(manifest, indent=2))
        errors = self._validate()
        self.assertTrue(any("placeholder" in e.lower() for e in errors))

    def test_manifest_not_in_sha256sums(self):
        self._make_valid_manifest()
        self.sha256sums_path.write_text("abc123  some-other-file.deb\n")
        errors = self._validate()
        self.assertTrue(any("release-manifest.json" in e and "sha256sums" in e.lower() for e in errors))

    def test_sha256sums_package_digest_mismatch_fails(self):
        """SHA256SUMS package digest must match manifest and actual file."""
        manifest = self._make_valid_manifest()
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        pkg = manifest["packages"][0]
        entries = [
            f"{'0' * 64}  {pkg['filename']}",
            f"{sha256_bytes((self.artifact_dir / 'release-manifest.json').read_bytes())}  release-manifest.json",
        ]
        self.sha256sums_path.write_text("\n".join(entries) + "\n")
        errors = self._validate()
        self.assertTrue(
            any(
                "sha256sums digest mismatch" in e.lower()
                and pkg["filename"] in e
                for e in errors
            ),
            f"Expected SHA256SUMS package digest mismatch, got: {errors}",
        )

    def test_sha256sums_manifest_digest_mismatch_fails(self):
        """SHA256SUMS release-manifest.json digest must match the artifact."""
        self._make_valid_manifest()
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        entries = []
        for f in sorted(self.artifact_dir.iterdir()):
            digest = (
                "0" * 64
                if f.name == "release-manifest.json"
                else sha256_bytes(f.read_bytes())
            )
            entries.append(f"{digest}  {f.name}")
        self.sha256sums_path.write_text("\n".join(entries) + "\n")
        errors = self._validate()
        self.assertTrue(
            any(
                "release-manifest.json" in e
                and "digest mismatch" in e.lower()
                for e in errors
            ),
            f"Expected manifest digest mismatch, got: {errors}",
        )

    def test_cli_manifest_must_match_artifact_manifest(self):
        """The -m manifest and artifact copy must contain identical JSON."""
        self._make_valid_manifest()
        artifact_manifest = json.loads(self.manifest_path.read_text())
        artifact_manifest["git"]["commit"] = "differentcommit"
        (self.artifact_dir / "release-manifest.json").write_text(
            json.dumps(artifact_manifest, indent=2) + "\n"
        )
        entries = []
        for f in sorted(self.artifact_dir.iterdir()):
            entries.append(f"{sha256_bytes(f.read_bytes())}  {f.name}")
        self.sha256sums_path.write_text("\n".join(entries) + "\n")
        errors = self._validate()
        self.assertTrue(
            any("CLI manifest differs" in e for e in errors),
            f"Expected manifest consistency error, got: {errors}",
        )

    def test_cli_manifest_must_match_artifact_manifest_without_sha256sums(self):
        """The -m manifest and artifact copy must match without SHA256SUMS."""
        self._make_valid_manifest()
        artifact_manifest = json.loads(self.manifest_path.read_text())
        artifact_manifest["git"]["commit"] = "differentcommit"
        (self.artifact_dir / "release-manifest.json").write_text(
            json.dumps(artifact_manifest, indent=2) + "\n"
        )
        errors = self._validate()
        self.assertTrue(
            any("CLI manifest differs" in e for e in errors),
            f"Expected manifest consistency error, got: {errors}",
        )

    def test_missing_artifact_directory_is_a_controlled_validation_error(self):
        """An unavailable artifact directory must not produce a traceback."""
        self._make_valid_manifest()
        missing_dir = Path(self.tmpdir) / "missing-artifacts"
        self.sha256sums_path.write_text("", encoding="utf-8")
        args = [
            sys.executable,
            str(VALIDATE_SCRIPT),
            "-m",
            str(self.manifest_path),
            "-d",
            str(missing_dir),
            "--sha256sums",
            str(self.sha256sums_path),
        ]
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=30, check=False
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Cannot scan artifact directory", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_nontag_no_source_validates(self):
        """Non-tag manifest with --no-source should pass validation."""
        fname = "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        path = self.artifact_dir / fname
        path.write_bytes(b"fake-content")
        manifest = {
            "schema_version": 1,
            "project": "nginx-markdown-for-agents",
            "version": "0.8.3",
            "git": {
                "repository": "cnkang/nginx-markdown-for-agents",
                "commit": "deadbeef12345678",
            },
            "source": {"available": False},
            "packages": [
                {
                    "filename": fname,
                    "format": "deb",
                    "version": "0.8.3",
                    "nginx_version": "1.28.0",
                    "arch": "amd64",
                    "sha256": sha256_bytes(b"fake-content"),
                }
            ],
            "integrity": {
                "checksums": "SHA256SUMS",
                "signature": None,
                "signature_available": False,
                "signature_type": None,
                "signed_file": None,
            },
            "workflow": {
                "provider": "github-actions",
                "workflow": "release-packages.yml",
                "ref_type": "branch",
            },
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2))
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        entries = []
        for f in sorted(self.artifact_dir.iterdir()):
            entries.append(f"{sha256_bytes(f.read_bytes())}  {f.name}")
        self.sha256sums_path.write_text("\n".join(entries) + "\n")
        errors = self._validate()
        self.assertEqual(errors, [], f"Unexpected errors: {errors}")

    def test_source_bundle_checked_without_checksum_file(self):
        """A tag release with no SHA256SUMS must still be checked."""
        manifest = self._make_valid_manifest()
        manifest["workflow"]["ref_type"] = "tag"
        # Point the URL at something else, and give the validator no checksum
        # file at all: the mismatch must still be reported.
        manifest["source"]["archive_url"] = (
            "https://github.com/cnkang/nginx-markdown-for-agents/archive/"
            "refs/tags/v0.8.3.tar.gz"
        )
        self.manifest_path.write_text(json.dumps(manifest, indent=2))
        if self.sha256sums_path.exists():
            self.sha256sums_path.unlink()
        errors = self._validate()
        self.assertTrue(
            any("archive_url does not point at the published bundle" in e for e in errors),
            f"Expected a URL-mismatch error without SHA256SUMS, got: {errors}",
        )

    def test_source_bundle_outside_the_artifact_dir_is_rejected(self):
        """Containment is checked on the resolved path, not through the URL.

        The bundle name here stays a valid URL segment and an ordinary file name,
        so only the containment rule can reject it: it is a symlink that leaves
        the artifact directory.
        """
        manifest = self._make_valid_manifest()
        manifest["workflow"]["ref_type"] = "tag"
        outside = self.artifact_dir.parent / "outside-bundle.tar.gz"
        outside.write_bytes(b"elsewhere")
        link = self.artifact_dir / "nginx-markdown-for-agents-source-v0.8.3.tar.gz"
        if link.exists():
            link.unlink()
        link.symlink_to(outside)
        self.manifest_path.write_text(json.dumps(manifest, indent=2))
        self._make_sha256sums()
        errors = self._validate()
        self.assertTrue(
            any("outside the artifact directory" in e for e in errors),
            f"Expected a containment error, got: {errors}",
        )

    def test_source_url_pointing_elsewhere_is_rejected(self):
        """An archive_url that names another artifact must not pass.

        The URL is part of the provenance claim: pointing it at the generated
        tag archive describes different bytes than the bundle whose digest the
        manifest records."""
        manifest = self._make_valid_manifest()
        manifest["workflow"]["ref_type"] = "tag"
        manifest["source"]["archive_url"] = (
            "https://github.com/cnkang/nginx-markdown-for-agents/archive/"
            "refs/tags/v0.8.3.tar.gz"
        )
        self.manifest_path.write_text(json.dumps(manifest, indent=2))
        self._make_sha256sums()
        errors = self._validate()
        self.assertTrue(
            any(
                "archive_url does not point at the published bundle" in e
                for e in errors
            ),
            f"Expected a URL-mismatch error, got: {errors}",
        )

    def test_tag_missing_source_sha_is_rejected(self):
        """Tag release without source.sha256 must fail validation.

        The workflow builds the source bundle from the released commit and
        records its digest, so a tag manifest without one means provenance was
        lost and the release must not be published (see ADR-0028)."""
        fname = "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        path = self.artifact_dir / fname
        path.write_bytes(b"fake-content")
        manifest = {
            "schema_version": 1,
            "project": "nginx-markdown-for-agents",
            "version": "0.8.3",
            "git": {
                "repository": "cnkang/nginx-markdown-for-agents",
                "tag": "v0.8.3",
                "commit": "deadbeef12345678",
            },
            "source": {
                "available": True,
                "archive_url": "https://github.com/cnkang/nginx-markdown-for-agents/archive/refs/tags/v0.8.3.tar.gz",
                # sha256 deliberately missing
            },
            "packages": [
                {
                    "filename": fname,
                    "format": "deb",
                    "version": "0.8.3",
                    "nginx_version": "1.28.0",
                    "arch": "amd64",
                    "sha256": sha256_bytes(b"fake-content"),
                }
            ],
            "integrity": {
                "checksums": "SHA256SUMS",
                "signature": "SHA256SUMS.asc",
                "signature_available": True,
                "signature_type": "gpg-detached-ascii-armored",
                "signed_file": "SHA256SUMS",
            },
            "workflow": {
                "provider": "github-actions",
                "workflow": "release-packages.yml",
                "ref_type": "tag",
            },
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2))
        errors = self._validate()
        self.assertTrue(
            any("source.sha256 is required for tag releases" in e for e in errors),
            f"Expected a required-digest error, got: {errors}",
        )

    def test_tag_malformed_source_sha_fails(self):
        """A present but malformed source.sha256 must still be rejected, so an
        omitted digest and an invalid one are not conflated."""
        fname = "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        path = self.artifact_dir / fname
        path.write_bytes(b"fake-content")
        for bad in ("", "not-a-digest", "A" * 64):
            with self.subTest(bad=bad):
                manifest = {
                    "schema_version": 1,
                    "project": "nginx-markdown-for-agents",
                    "version": "0.8.3",
                    "git": {
                        "repository": "cnkang/nginx-markdown-for-agents",
                        "tag": "v0.8.3",
                        "commit": "deadbeef12345678",
                    },
                    "source": {
                        "available": True,
                        "archive_url": "https://github.com/cnkang/nginx-markdown-for-agents/archive/refs/tags/v0.8.3.tar.gz",
                        "sha256": bad,
                    },
                    "packages": [
                        {
                            "filename": fname,
                            "format": "deb",
                            "version": "0.8.3",
                            "nginx_version": "1.28.0",
                            "arch": "amd64",
                            "sha256": sha256_bytes(b"fake-content"),
                        }
                    ],
                    "integrity": {
                        "checksums": "SHA256SUMS",
                        "signature": "SHA256SUMS.asc",
                        "signature_available": True,
                        "signature_type": "gpg-detached-ascii-armored",
                        "signed_file": "SHA256SUMS",
                    },
                    "workflow": {
                        "provider": "github-actions",
                        "workflow": "release-packages.yml",
                        "ref_type": "tag",
                    },
                }
                self.manifest_path.write_text(json.dumps(manifest, indent=2))
                errors = self._validate()
                self.assertTrue(
                    any("source.sha256" in e for e in errors),
                    f"Expected a source.sha256 error for {bad!r}, got: {errors}",
                )

    def test_tag_valid_source_sha_passes(self):
        """Tag release with valid source.sha256 should pass validation."""
        fname = "nginx-module-markdown-for-agents_0.8.3_nginx-1.28.0_amd64.deb"
        path = self.artifact_dir / fname
        path.write_bytes(b"fake-content")
        # The pipeline publishes a bundle for the tag, so the artifact and the
        # digest it records have to agree.
        (self.artifact_dir / "nginx-markdown-for-agents-source-v0.8.3.tar.gz").write_bytes(
            b"fake-bundle"
        )
        (self.artifact_dir / "nginx-markdown-for-agents-installer-v0.8.3.sh").write_bytes(
            b"installer-bytes"
        )
        manifest = {
            "schema_version": 1,
            "project": "nginx-markdown-for-agents",
            "version": "0.8.3",
            "git": {
                "repository": "cnkang/nginx-markdown-for-agents",
                "tag": "v0.8.3",
                "commit": "deadbeef12345678",
            },
            "source": {
                "available": True,
                "archive_url": (
                    "https://github.com/cnkang/nginx-markdown-for-agents/releases/"
                    "download/v0.8.3/nginx-markdown-for-agents-source-v0.8.3.tar.gz"
                ),
                "sha256": sha256_bytes(b"fake-bundle"),
            },
            "installer": {
                "filename": "nginx-markdown-for-agents-installer-v0.8.3.sh",
                "sha256": sha256_bytes(b"installer-bytes"),
            },
            "packages": [
                {
                    "filename": fname,
                    "format": "deb",
                    "version": "0.8.3",
                    "nginx_version": "1.28.0",
                    "arch": "amd64",
                    "sha256": sha256_bytes(b"fake-content"),
                }
            ],
            "integrity": {
                "checksums": "SHA256SUMS",
                "signature": "SHA256SUMS.asc",
                "signature_available": True,
                "signature_type": "gpg-detached-ascii-armored",
                "signed_file": "SHA256SUMS",
            },
            "workflow": {
                "provider": "github-actions",
                "workflow": "release-packages.yml",
                "ref_type": "tag",
            },
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2))
        # Write manifest to artifact dir so it gets included in checksums
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        # Generate SHA256SUMS including both package and manifest
        entries = []
        for f in sorted(self.artifact_dir.iterdir()):
            entries.append(f"{sha256_bytes(f.read_bytes())}  {f.name}")
        self.sha256sums_path.write_text("\n".join(entries) + "\n")
        errors = self._validate()
        self.assertEqual(errors, [], f"Unexpected errors: {errors}")


    def test_filename_parent_directory_traversal(self):
        """Filename with ../ prefix must be rejected."""
        self._make_valid_manifest([
            {
                "filename": "../evil.deb",
                "format": "deb",
                "version": "0.8.3",
                "nginx_version": "1.28.0",
                "arch": "amd64",
                "sha256": "0" * 64,
            }
        ])
        errors = self._validate()
        self.assertTrue(
            any("filename escapes artifact directory" in e for e in errors),
            f"Expected path traversal error, got: {errors}",
        )

    def test_filename_nested_traversal(self):
        """Nested ../ must be rejected (subdir/../../evil.deb)."""
        self._make_valid_manifest([
            {
                "filename": "subdir/../../evil.deb",
                "format": "deb",
                "version": "0.8.3",
                "nginx_version": "1.28.0",
                "arch": "amd64",
                "sha256": "0" * 64,
            }
        ])
        errors = self._validate()
        self.assertTrue(
            any("filename escapes artifact directory" in e for e in errors),
            f"Expected path traversal error, got: {errors}",
        )

    def test_filename_absolute_path(self):
        """Absolute path filename must be rejected."""
        self._make_valid_manifest([
            {
                "filename": "/etc/evil.deb",
                "format": "deb",
                "version": "0.8.3",
                "nginx_version": "1.28.0",
                "arch": "amd64",
                "sha256": "0" * 64,
            }
        ])
        errors = self._validate()
        self.assertTrue(
            any("filename escapes artifact directory" in e for e in errors),
            f"Expected path traversal error, got: {errors}",
        )

    def test_dynamic_module_tarball_validate_passes(self):
        """Validator must accept dynamic-module entries without version."""
        fname = "ngx_http_markdown_filter_module-1.28.3-glibc-x86_64.tar.gz"
        self.artifact_dir.joinpath(fname).write_bytes(b"fake-glibc-tarball")
        self._make_valid_manifest([
            {
                "filename": fname,
                "format": "dynamic-module",
                "nginx_version": "1.28.3",
                "libc": "glibc",
                "arch": "amd64",
                "sha256": sha256_bytes(b"fake-glibc-tarball"),
            }
        ])
        # SHA256SUMS must include all artifacts + release-manifest.json
        entries = []
        for f in sorted(self.artifact_dir.iterdir()):
            entries.append(f"{sha256_bytes(f.read_bytes())}  {f.name}")
        # Copy the manifest into the artifact dir (validator cross-checks
        # CLI manifest against artifact_dir/release-manifest.json)
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        entries.append(
            f"{sha256_bytes((self.artifact_dir / 'release-manifest.json').read_bytes())}  release-manifest.json"
        )
        self.sha256sums_path.write_text("\n".join(entries) + "\n")
        errors = self._validate()
        self.assertEqual(errors, [], f"Unexpected errors: {errors}")

    def test_dynamic_module_tarball_missing_identity_rejected(self):
        """Validator must reject dynamic-module entries missing the
        nginx_version/libc/arch identity keys (required-key regression:
        the required_keys negative branch was untested)."""
        fname = "ngx_http_markdown_filter_module-1.28.3-glibc-x86_64.tar.gz"
        self.artifact_dir.joinpath(fname).write_bytes(b"fake-glibc-tarball")
        self._make_valid_manifest([
            {
                "filename": fname,
                "format": "dynamic-module",
                # nginx_version deliberately omitted
                "libc": "glibc",
                "arch": "amd64",
                "sha256": sha256_bytes(b"fake-glibc-tarball"),
            }
        ])
        # SHA256SUMS must include all artifacts + release-manifest.json
        entries = []
        for f in sorted(self.artifact_dir.iterdir()):
            entries.append(f"{sha256_bytes(f.read_bytes())}  {f.name}")
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        entries.append(
            f"{sha256_bytes((self.artifact_dir / 'release-manifest.json').read_bytes())}  release-manifest.json"
        )
        self.sha256sums_path.write_text("\n".join(entries) + "\n")
        errors = self._validate()
        self.assertTrue(
            any("packages[0]: missing nginx_version" in e for e in errors),
            f"Expected missing nginx_version error, got: {errors}",
        )


    def test_tag_release_accepts_the_published_source_bundle(self):
        """The real tag pipeline puts the source bundle in SHA256SUMS.

        The workflow builds the bundle from the released commit and publishes
        it, and the checksum sweep covers every tarball, so the signed checksum
        file lists a name that is not a package. The reverse scan must allow it
        for a tag release, or every tag release fails validation.
        """
        fname = "nginx-module-markdown-for-agents_0.9.2_nginx-1.30.4_amd64.deb"
        (self.artifact_dir / fname).write_bytes(b"fake-content")
        bundle = "nginx-markdown-for-agents-source-v0.9.2.tar.gz"
        (self.artifact_dir / bundle).write_bytes(b"fake-bundle")
        installer = "nginx-markdown-for-agents-installer-v0.9.2.sh"
        (self.artifact_dir / installer).write_bytes(b"installer-bytes")
        manifest = {
            "schema_version": 1,
            "project": "nginx-markdown-for-agents",
            "version": "0.9.2",
            "git": {
                "repository": "cnkang/nginx-markdown-for-agents",
                "tag": "v0.9.2",
                "commit": "deadbeef12345678",
            },
            "source": {
                "available": True,
                "archive_url": (
                    "https://github.com/cnkang/nginx-markdown-for-agents/releases/"
                    "download/v0.9.2/nginx-markdown-for-agents-source-v0.9.2.tar.gz"
                ),
                "sha256": sha256_bytes(b"fake-bundle"),
            },
            "installer": {
                "filename": installer,
                "sha256": sha256_bytes(b"installer-bytes"),
            },
            "packages": [
                {
                    "filename": fname,
                    "format": "deb",
                    "version": "0.9.2",
                    "nginx_version": "1.30.4",
                    "arch": "amd64",
                    "sha256": sha256_bytes(b"fake-content"),
                }
            ],
            "integrity": {
                "checksums": "SHA256SUMS",
                "signature": "SHA256SUMS.asc",
                "signature_available": True,
                "signature_type": "gpg-detached-ascii-armored",
                "signed_file": "SHA256SUMS",
            },
            "workflow": {
                "provider": "github-actions",
                "workflow": "release-packages.yml",
                "ref_type": "tag",
            },
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2))
        (self.artifact_dir / "release-manifest.json").write_text(
            self.manifest_path.read_text()
        )
        entries = []
        for f in sorted(self.artifact_dir.iterdir()):
            entries.append(f"{sha256_bytes(f.read_bytes())}  {f.name}")
        self.sha256sums_path.write_text("\n".join(entries) + "\n")

        errors = self._validate()

        self.assertEqual(errors, [], f"Unexpected errors: {errors}")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""generate-release-manifest.py — Generate release-manifest.json for a release.

Scans an artifact directory for .deb and .rpm files, parses metadata from
filenames, computes SHA-256 hashes, and produces a deterministic JSON manifest.

Usage:
    generate-release-manifest.py -d ARTIFACT_DIR [options]

Options:
    -d DIR       Directory containing .deb and .rpm artifacts (required)
    --version V  Package version (overrides auto-detection from filename)
    --tag T      Git tag (e.g. v0.8.3).  Implies --version from tag.
    --commit C   Git commit SHA (overrides git rev-parse)
    --run-id R   GitHub Actions run ID
    --run-number N  GitHub Actions run number
    --ref R      GitHub ref (e.g. refs/tags/v0.8.3)
    --ref-type T GitHub ref type (tag or branch)
    --repo REPO  GitHub repository (owner/repo format)
    --source-url URL   Source archive URL
    --source-sha S     Source archive SHA-256 (required with --tag; omit only
                       for --no-source dispatches)
    --no-source        Mark source as unavailable (dispatch without tag)

Exit codes:
    0  Manifest generated successfully
    1  Error (missing directory, no artifacts, parse failure)
"""

from __future__ import annotations

import argparse
import hashlib
import json

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from lib.executable_validation import resolve_approved_executable  # noqa: E402
from lib.path_validation import validate_read_path  # noqa: E402

# ---------------------------------------------------------------------------
# Filename parsing
# ---------------------------------------------------------------------------

DEB_PATTERN = re.compile(
    r"^nginx-module-markdown-for-agents_(?P<version>[^_]+)_nginx-(?P<nginx_version>[0-9][^-]*)_(?P<arch>[a-z0-9]+)\.deb$"
)
RPM_PATTERN = re.compile(
    r"^nginx-module-markdown-for-agents-(?P<version>[0-9][^-]*(?:-[^-]+)*?)-nginx(?P<nginx_version>[0-9][^-]*)-[0-9]+\.(?P<rpm_arch>x86_64|aarch64)\.rpm$"
)
# Ubuntu-native DEB built from the Canonical source package. The name carries
# the suite and the exact package revision, so an Ubuntu asset can never be
# confused with the nginx.org asset for the same module version.
UBUNTU_DEB_PATTERN = re.compile(
    r"^nginx-module-markdown-for-agents-ubuntu_(?P<version>[^_]+)"
    r"_ubuntu-(?P<distro_version>[0-9]+\.[0-9]+)"
    r"_nginx-(?P<nginx_package_revision>[^_]+)"
    r"_(?P<arch>[a-z0-9]+)\.deb$"
)
TARBALL_PATTERN = re.compile(
    r"^ngx_http_markdown_filter_module-(?P<nginx_version>[0-9]+\.[0-9]+\.[0-9]+)-(?P<os_type>glibc|musl)-(?P<tarball_arch>x86_64|aarch64)\.tar\.gz$"
)

ARCH_NORMALIZE = {"x86_64": "amd64", "aarch64": "arm64"}
SEMVER_PATTERN = re.compile(
    r"^(0|[1-9]\d*)\."
    r"(0|[1-9]\d*)\."
    r"(0|[1-9]\d*)"
    r"(?:-("
    r"(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*"
    r"))?"
    r"(?:\+("
    r"[0-9A-Za-z-]+"
    r"(?:\.[0-9A-Za-z-]+)*"
    r"))?$"
)


def validate_version(version: str, context: str) -> str:
    if not SEMVER_PATTERN.match(version):
        print(f"ERROR: Invalid semantic version in {context}: {version}", file=sys.stderr)
        raise SystemExit(1)
    return version


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_package(path: Path, expected_version: str | None = None) -> dict:
    """Parse package metadata from filename."""
    name = path.name
    m = DEB_PATTERN.match(name)
    if m:
        version = validate_version(m.group("version"), name)
        nginx_version = m.group("nginx_version")
        arch = m.group("arch")
        fmt = "deb"
        entry = {
            "filename": name,
            "format": fmt,
            "version": version,
            "nginx_version": nginx_version,
            "arch": arch,
            "sha256": sha256_file(path),
        }
        if expected_version and version != expected_version:
            print(
                f"WARNING: {name} version {version} != expected {expected_version}",
                file=sys.stderr,
            )
        return entry

    m = UBUNTU_DEB_PATTERN.match(name)
    if m:
        version = validate_version(m.group("version"), name)
        entry = {
            "filename": name,
            "format": "deb",
            "version": version,
            "nginx_version": m.group("nginx_package_revision").split("-")[0],
            "nginx_package_revision": m.group("nginx_package_revision"),
            "distro": f"ubuntu-{m.group('distro_version')}",
            "distro_version": m.group("distro_version"),
            "arch": m.group("arch"),
            "source": "ubuntu-default-repo",
            "sha256": sha256_file(path),
        }
        if expected_version and version != expected_version:
            print(
                f"WARNING: {name} version {version} != expected {expected_version}",
                file=sys.stderr,
            )
        return entry

    m = RPM_PATTERN.match(name)
    if m:
        version = validate_version(m.group("version"), name)
        nginx_version = m.group("nginx_version")
        rpm_arch = m.group("rpm_arch")
        arch = ARCH_NORMALIZE.get(rpm_arch, rpm_arch)
        fmt = "rpm"
        entry = {
            "filename": name,
            "format": fmt,
            "version": version,
            "nginx_version": nginx_version,
            "arch": arch,
            "rpm_arch": rpm_arch,
            "sha256": sha256_file(path),
        }
        if expected_version and version != expected_version:
            print(
                f"WARNING: {name} version {version} != expected {expected_version}",
                file=sys.stderr,
            )
        return entry

    m = TARBALL_PATTERN.match(name)
    if m:
        nginx_version = m.group("nginx_version")
        os_type = m.group("os_type")
        tarball_arch = m.group("tarball_arch")
        entry = {
            "filename": name,
            "format": "dynamic-module",
            "nginx_version": nginx_version,
            "libc": os_type,
            "arch": ARCH_NORMALIZE.get(tarball_arch, tarball_arch),
            "sha256": sha256_file(path),
        }
        return entry

    print(f"ERROR: Cannot parse package filename: {name}", file=sys.stderr)
    raise SystemExit(1)


def git_info(commit_override: str | None = None) -> dict:
    """Get git repository info."""
    git_path = resolve_approved_executable("git")
    if git_path is None:
        return {
            "repository": "unknown/unknown",
            "commit": commit_override or "unknown",
        }
    try:
        repo_raw = (
            subprocess.check_output(
                [git_path, "remote", "get-url", "origin"],
                stderr=subprocess.DEVNULL,
            )
            .decode()
            .strip()
        )
        # Extract owner/repo from URL
        m = re.search(r"[:/]([^/]+/[^/]+?)(?:\.git)?$", repo_raw)
        repository = m.group(1) if m else "unknown/unknown"
    except (OSError, subprocess.SubprocessError, UnicodeError):
        repository = "unknown/unknown"

    if commit_override:
        commit = commit_override
    else:
        try:
            commit = (
                subprocess.check_output(
                    [git_path, "rev-parse", "HEAD"], stderr=subprocess.DEVNULL
                )
                .decode()
                .strip()
            )
        except (OSError, subprocess.SubprocessError, UnicodeError):
            commit = "unknown"

    return {"repository": repository, "commit": commit}


def tag_from_ref(ref: str | None) -> str | None:
    """Extract tag name from git ref."""
    if ref and ref.startswith("refs/tags/"):
        return ref[len("refs/tags/"):]
    return None


def version_from_tag(tag: str | None) -> str | None:
    """Extract version from tag (strip leading 'v')."""
    if tag and tag.startswith("v"):
        return tag[1:]
    return tag


def source_archive_info(
    repo: str, tag: str | None, source_url: str | None, source_sha: str | None
) -> dict:
    """Build source archive section."""
    if source_url and tag:
        # The validator requires the canonical release-download URL for a tag, so
        # a supplied URL is replaced by the one the release publishes.
        canonical = (
            f"https://github.com/{repo}/releases/download/{tag}/"
            f"nginx-markdown-for-agents-source-{tag}.tar.gz"
        )
        if source_url != canonical:
            print(
                f"NOTE: --source-url replaced by the canonical bundle URL for {tag}",
                file=sys.stderr,
            )
        source_url = canonical
    if source_url:
        if tag and not source_sha:
            print(
                f"ERROR: --source-url with --tag needs --source-sha: {tag} "
                "publishes a source bundle and validation rejects a tag manifest "
                "without its digest",
                file=sys.stderr,
            )
            raise SystemExit(1)
        info: dict = {"archive_url": source_url, "available": True}
        if source_sha:
            info["sha256"] = source_sha
        return info

    if tag:
        # A tag release publishes a canonical bundle, so the manifest has to
        # describe that bundle and carry its digest; the validator rejects a tag
        # manifest that names GitHub's auto-generated archive or omits the
        # digest.
        url = (
            f"https://github.com/{repo}/releases/download/{tag}/"
            f"nginx-markdown-for-agents-source-{tag}.tar.gz"
        )
        info = {"archive_url": url, "available": True}
        if not source_sha:
            raise SystemExit(
                "a tag manifest needs --source-sha: the release publishes a "
                "source bundle and validation rejects a tag manifest without "
                "its digest"
            )
        info["sha256"] = source_sha
        return info

    return {"available": False}


def build_manifest(
    artifact_dir: Path,
    version: str | None,
    tag: str | None,
    commit: str | None,
    run_id: str | None,
    run_number: str | None,
    ref: str | None,
    ref_type: str | None,
    repo: str | None,
    source_url: str | None,
    source_sha: str | None,
    no_source: bool,
) -> dict:
    """Build the complete manifest."""
    artifact_dir = Path(validate_read_path(artifact_dir, purpose="release artifact directory"))
    if version:
        version = validate_version(version, "--version")
    if tag is None and ref:
        tag = tag_from_ref(ref)
    tag_version = validate_version(version_from_tag(tag), "--tag") if tag else None
    expected_package_version = version or tag_version

    # Discover packages — sort all files globally for deterministic ordering
    # that matches the validator's global-filename-sort check. Non-matching
    # .tar.gz files (e.g. source archives) are skipped here so parse_package
    # only ever sees module tarballs that match TARBALL_PATTERN.
    all_files = sorted(
        f for f in artifact_dir.iterdir()
        if f.suffix in (".deb", ".rpm") or TARBALL_PATTERN.match(f.name)
        if f.is_file()
    )

    if not all_files:
        print(
            f"ERROR: No .deb, .rpm, or .tar.gz files found in {artifact_dir}", file=sys.stderr
        )
        raise SystemExit(1)

    packages = []
    detected_version = version
    for f in all_files:
        entry = parse_package(f, expected_version=expected_package_version)
        if (
            expected_package_version
            and entry.get("version")
            and entry["version"] != expected_package_version
        ):
            print(
                f"ERROR: {f.name} carries version {entry['version']}, "
                f"expected {expected_package_version}",
                file=sys.stderr,
            )
            raise SystemExit(1)
        packages.append(entry)
        # dynamic-module tarballs carry nginx_version/libc/arch instead of a
        # project version; only deb/rpm entries can supply the version.
        if not detected_version and entry.get("version"):
            detected_version = entry["version"]

    versioned = {
        entry["version"] for entry in packages if entry.get("version")
    }
    if len(versioned) > 1:
        print(
            "ERROR: package artifacts disagree on the project version: "
            + ", ".join(sorted(versioned)),
            file=sys.stderr,
        )
        raise SystemExit(1)

    if not detected_version:
        print("ERROR: Could not determine package version", file=sys.stderr)
        raise SystemExit(1)

    # Git info
    gi = git_info(commit)
    repository = repo or gi["repository"]
    commit_sha = gi["commit"]

    # Tag / version.  `tag_version` was validated above for
    # `expected_package_version`; reuse it rather than computing it twice.
    if version and tag_version and version != tag_version:
        print(
            f"ERROR: --version {version} does not match --tag {tag}",
            file=sys.stderr,
        )
        raise SystemExit(1)
    if version is None and tag:
        version = tag_version
    if version is None:
        version = detected_version
    # Do NOT synthesize tag = "v{version}" here.
    # For non-tag dispatch (workflow_dispatch), git.tag should be None
    # rather than an invented tag that was never actually pushed.

    # The manifest contract stores the source archive digest in
    # source.sha256 as a 64-char hex string; reject anything else up
    # front so generation fails instead of producing a manifest the
    # validator always rejects.  The validator accepts lowercase-only
    # 64-hex, so normalize uppercase input before validation and
    # generation to keep accepted values passing.
    if source_sha:
        source_sha = source_sha.lower()
    if source_sha and not re.fullmatch(r"[0-9a-f]{64}", source_sha):
        print(
            "ERROR: --source-sha must be the 64-char hex SHA-256 of the "
            f"source archive, got: {source_sha}",
            file=sys.stderr,
        )
        raise SystemExit(1)

    # Source archive
    if no_source:
        if tag:
            # A tag release publishes a source bundle, so marking the source
            # unavailable describes a manifest the validator rejects.
            print(
                "ERROR: --no-source is not valid with --tag: a tag release "
                "publishes a source bundle",
                file=sys.stderr,
            )
            raise SystemExit(1)
        source: dict = {"available": False}
    else:
        source = source_archive_info(repository, tag, source_url, source_sha)

    # A tag release publishes the installer next to the packages. Dispatch
    # runs do not copy it, so they must not record an identity for it.
    installer = None
    if tag:
        installer_name = f"nginx-markdown-for-agents-installer-{tag}.sh"
        installer_path = artifact_dir / installer_name
        if not installer_path.is_file():
            print(
                f"ERROR: tag release is missing the installer {installer_name}",
                file=sys.stderr,
            )
            raise SystemExit(1)
        installer = {
            "filename": installer_name,
            "sha256": sha256_file(installer_path),
        }

    # Workflow info
    workflow: dict = {
        "provider": "github-actions",
        "workflow": "release-packages.yml",
    }
    if run_id:
        workflow["run_id"] = run_id
    if run_number:
        workflow["run_number"] = run_number
    if ref:
        workflow["ref"] = ref
    if ref_type:
        workflow["ref_type"] = ref_type

    signature_available = (ref_type == "tag") or bool(tag)
    if signature_available:
        integrity = {
            "checksums": "SHA256SUMS",
            "signature": "SHA256SUMS.asc",
            "signature_available": True,
            "signature_type": "gpg-detached-ascii-armored",
            "signed_file": "SHA256SUMS",
        }
    else:
        integrity = {
            "checksums": "SHA256SUMS",
            "signature": None,
            "signature_available": False,
            "signature_type": None,
            "signed_file": None,
        }

    manifest = {
        "schema_version": 1,
        "project": "nginx-markdown-for-agents",
        "version": version,
        "git": {
            "repository": repository,
            "tag": tag,
            "commit": commit_sha,
        },
        "source": source,
        "packages": packages,
        "integrity": integrity,
        "workflow": workflow,
    }
    if installer is not None:
        manifest["installer"] = installer

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate release-manifest.json"
    )
    parser.add_argument("-d", "--artifact-dir", required=True, help="Artifact directory")
    parser.add_argument("--version", default=None, help="Package version")
    parser.add_argument("--tag", default=None, help="Git tag (e.g. v0.8.3)")
    parser.add_argument("--commit", default=None, help="Git commit SHA")
    parser.add_argument("--run-id", default=None, help="GitHub Actions run ID")
    parser.add_argument("--run-number", default=None, help="GitHub Actions run number")
    parser.add_argument("--ref", default=None, help="GitHub ref")
    parser.add_argument("--ref-type", default=None, help="GitHub ref type")
    parser.add_argument("--repo", default=None, help="GitHub repository (owner/repo)")
    parser.add_argument("--source-url", default=None, help="Source archive URL")
    parser.add_argument("--source-sha", default=None, help="Source archive SHA-256")
    parser.add_argument("--no-source", action="store_true", help="Mark source unavailable")
    args = parser.parse_args()

    # Normalize empty strings to None so downstream logic treats them
    # as "not provided" rather than using them as literal values.
    def _none_if_empty(val: str | None) -> str | None:
        return val if val else None

    try:
        artifact_dir = Path(validate_read_path(
            args.artifact_dir,
            must_exist=False,
            purpose="release artifact directory",
        ))
    except (OSError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit(1)
    if not artifact_dir.is_dir():
        print(f"ERROR: Artifact directory not found: {artifact_dir}", file=sys.stderr)
        raise SystemExit(1)

    manifest = build_manifest(
        artifact_dir=artifact_dir,
        version=_none_if_empty(args.version),
        tag=_none_if_empty(args.tag),
        commit=_none_if_empty(args.commit),
        run_id=_none_if_empty(args.run_id),
        run_number=_none_if_empty(args.run_number),
        ref=_none_if_empty(args.ref),
        ref_type=_none_if_empty(args.ref_type),
        repo=_none_if_empty(args.repo),
        source_url=_none_if_empty(args.source_url),
        source_sha=_none_if_empty(args.source_sha),
        no_source=args.no_source,
    )

    text = json.dumps(manifest, indent=2, sort_keys=False) + "\n"
    print(text, end="")

    print("Release manifest generated successfully", file=sys.stderr)
    print(f"  version: {manifest['version']}", file=sys.stderr)
    print(f"  packages: {len(manifest['packages'])}", file=sys.stderr)
    print(f"  source available: {manifest['source'].get('available', False)}", file=sys.stderr)


if __name__ == "__main__":
    main()

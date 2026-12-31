#!/usr/bin/env python3
"""Operator lifecycle matrix runner.

The runner is a dispatcher, not a driver: every destructive step runs inside a
``docker run --rm`` container.  It reads the ten-target catalogue, resolves the
signed baseline and candidate artifacts, verifies that every required target is
present, classifies native vs emulated execution from the real host
architecture, and refuses to treat a missing or partially validated target as
success.

States are explicit and mutually exclusive:

* ``PASS``    every required assertion passed
* ``FAIL``    any required assertion failed, or the result was inconsistent
* ``BLOCKED`` a prerequisite prevented an honest execution
* ``NOT_RUN`` a required target was deliberately not selected

Exit codes: 0 all selected targets PASS, 1 any FAIL, 2 any BLOCKED (and no
FAIL), 3 any NOT_RUN (and no FAIL/BLOCKED).
"""

from __future__ import annotations

import argparse
import datetime
import glob
import json
import os
import platform
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))
from tools.lib.executable_validation import (  # noqa: E402
    resolve_approved_executable,
)
from tools.lib.path_validation import validate_read_path  # noqa: E402
from tools.lib.semver import is_release_version  # noqa: E402

LIFECYCLE_DIR = Path(__file__).resolve().parent
DEFAULT_CATALOGUE = LIFECYCLE_DIR / "targets" / "catalogue.json"
#: The container runtime is a fixed name, not an operator-supplied path.  The
#: runner resolves it through the approved-executable helper before use.
DOCKER_BIN = "docker"
#: Result directories live under the build tree.  The runner takes no output
#: path from the command line, so no operator input can choose the write target.
RESULTS_ROOT = REPO_ROOT / "build" / "lifecycle"
SCHEMA_VERSION = 1

VALID_STATES = ("PASS", "FAIL", "BLOCKED", "NOT_RUN")
ARCH_MAP = {
    "x86_64": "amd64",
    "amd64": "amd64",
    "aarch64": "arm64",
    "arm64": "arm64",
}
TARBALL_ARCH = {"amd64": "x86_64", "arm64": "aarch64"}
RPM_ARCH = {"amd64": "x86_64", "arm64": "aarch64"}
FAMILY_DRIVER_ARGS = {
    "nginx-org-deb": ("deb", "--baseline-deb", "--candidate-deb"),
    "nginx-org-rpm": ("rpm", "--baseline-rpm", "--candidate-rpm"),
    "ubuntu-native-deb": ("deb", "--baseline-deb", "--candidate-deb"),
    "official-nginx-tarball": ("tarball", "--baseline-tarball", "--candidate-tarball"),
}


class CatalogueError(ValueError):
    """The catalogue is incomplete or contradicts the required target set."""


class ArtifactError(ValueError):
    """A required artifact cannot be resolved unambiguously."""


def _version_key(version: str) -> tuple:
    """Order numeric release components and SemVer prerelease identifiers."""
    if not is_release_version(version) or len(version) > 128:
        raise ValueError("invalid release version")
    core, _, suffix = version.partition("-")
    parts = tuple((0, int(item)) if item.isdigit() else (1, item)
                  for item in suffix.split("."))
    return tuple(map(int, core.split("."))), not suffix, parts


def validate_upgrade(baseline: str, candidate: str) -> None:
    """Reject invalid or reversed versions before downloads or glob expansion."""
    if _version_key(baseline) >= _version_key(candidate):
        raise ValueError("candidate must be newer than baseline")


def utc_now() -> str:
    """Return the current UTC timestamp in ISO 8601 form."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def host_arch() -> str:
    """Return the host architecture in lifecycle terms."""
    machine = platform.machine()
    try:
        return ARCH_MAP[machine]
    except KeyError as exc:
        raise CatalogueError(f"unsupported host architecture: {machine}") from exc


def classify_execution(target_arch: str, reference_arch: str) -> str:
    """Classify execution honestly from the real host architecture."""
    if target_arch not in ("amd64", "arm64"):
        raise CatalogueError(f"unsupported target architecture: {target_arch}")
    return "native" if target_arch == reference_arch else "emulated"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CatalogueError(message)


def _read_catalogue_json(path: Path) -> dict[str, Any]:
    """Read the catalogue file and fail closed on any I/O or JSON error.

    The runner always passes the repository catalogue.  Tests pass a fixture
    path; no command-line argument reaches this read.
    """
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CatalogueError(f"cannot read catalogue {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise CatalogueError(f"catalogue is not valid JSON: {exc}") from exc


def _validate_catalogue_header(data: dict[str, Any]) -> list[str]:
    """Validate the document header and return the required target ids."""
    _require(
        data.get("schema_version") == SCHEMA_VERSION,
        f"unsupported catalogue schema_version: {data.get('schema_version')!r}",
    )
    required_ids = data.get("required_target_ids")
    targets = data.get("targets")
    _require(
        isinstance(required_ids, list) and required_ids,
        "catalogue.required_target_ids must be a non-empty list",
    )
    _require(
        isinstance(targets, list) and targets,
        "catalogue.targets must be a non-empty list",
    )
    _require(
        len(required_ids) == len(set(required_ids)),
        "catalogue.required_target_ids contains duplicates",
    )
    return list(required_ids)


def _index_targets(targets: list[Any]) -> dict[str, dict[str, Any]]:
    """Return the target map keyed by id, rejecting duplicates and gaps."""
    by_id: dict[str, dict[str, Any]] = {}
    for target in targets:
        _require(isinstance(target, dict), "every target must be an object")
        target_id = target.get("id")
        _require(
            isinstance(target_id, str) and target_id,
            "every target needs a non-empty id",
        )
        _require(target_id not in by_id, f"duplicate target id: {target_id}")
        by_id[target_id] = target
    return by_id


def _require_exact_target_set(
    by_id: dict[str, dict[str, Any]], required_ids: list[str]
) -> None:
    """Reject a catalogue whose target list and required list disagree."""
    missing = [target_id for target_id in required_ids if target_id not in by_id]
    _require(
        not missing,
        "catalogue is missing required target(s): " + ", ".join(missing),
    )
    extra = [target_id for target_id in by_id if target_id not in required_ids]
    _require(
        not extra,
        "catalogue contains unrequired target(s): " + ", ".join(extra),
    )


def _require_text_fields(target: dict[str, Any], keys: tuple[str, ...], label: str) -> None:
    """Require each named field to be a non-empty string."""
    for key in keys:
        value = target.get(key)
        _require(
            isinstance(value, str) and bool(value),
            f"{label}.{key} is required",
        )


def _validate_assertion_ids(target_id: str, assertions: Any) -> list[str]:
    """Validate one target's assertion list and return its assertion ids."""
    _require(
        isinstance(assertions, list) and bool(assertions),
        f"{target_id}: required_assertions must be a non-empty list",
    )
    _require(
        len(assertions) == len(set(assertions)),
        f"{target_id}: duplicate required assertion ids",
    )
    for assertion_id in assertions:
        _require(
            isinstance(assertion_id, str)
            and re.fullmatch(r"[a-z0-9_]+", assertion_id) is not None,
            f"{target_id}: invalid assertion id {assertion_id!r}",
        )
    return list(assertions)


def _validate_baseline_package_revisions(nginx: dict[str, Any], target_id: str) -> None:
    revisions = nginx.get("baseline_package_revisions")
    _require(
        isinstance(revisions, dict) and bool(revisions),
        f"{target_id}: missing Ubuntu baseline_package_revisions",
    )
    for release, revision in revisions.items():
        _require(
            re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", release, re.ASCII)
            is not None
            and isinstance(revision, str)
            and re.fullmatch(r"\d[0-9A-Za-z.+~-]*", revision, re.ASCII) is not None,
            f"{target_id}: invalid Ubuntu baseline package revision for {release!r}",
        )


def _validate_target(target: dict[str, Any], target_id: str) -> list[str]:
    """Validate one target and return its assertion ids."""
    _require_text_fields(
        target, ("family", "driver", "image", "arch", "libc"), target_id
    )
    _require(
        target["arch"] in ("amd64", "arm64"),
        f"{target_id}: unsupported arch {target['arch']!r}",
    )
    _require(
        target["family"] in FAMILY_DRIVER_ARGS,
        f"{target_id}: unknown family {target['family']!r}",
    )

    nginx = target.get("nginx")
    _require(isinstance(nginx, dict), f"{target_id}: missing nginx object")
    _require_text_fields(nginx, ("origin", "source_kind", "version"), f"{target_id}: nginx")
    if target["family"] == "ubuntu-native-deb":
        _validate_baseline_package_revisions(nginx, target_id)

    artifact = target.get("module_artifact")
    _require(
        isinstance(artifact, dict), f"{target_id}: missing module_artifact object"
    )
    _require_text_fields(
        artifact,
        ("family", "artifact_glob", "module_path"),
        f"{target_id}: module_artifact",
    )

    execution = target.get("execution")
    _require(isinstance(execution, dict), f"{target_id}: missing execution object")
    _require(
        execution.get("reference") in ("native", "emulated"),
        f"{target_id}: execution.reference must be native or emulated",
    )

    assertion_ids = _validate_assertion_ids(target_id, target.get("required_assertions"))
    driver = LIFECYCLE_DIR / target["driver"]
    _require(driver.is_file(), f"{target_id}: driver is missing: {driver}")
    return assertion_ids


def _validate_release_artifacts(data: dict[str, Any]) -> None:
    """Require the signed-release identity block the drivers depend on."""
    _require(
        data.get("release_artifacts") is not None,
        "catalogue.release_artifacts is required",
    )
    release = data["release_artifacts"]
    _require(
        isinstance(release, dict),
        "catalogue.release_artifacts must be an object",
    )
    _require_text_fields(
        release,
        ("sums_filename", "signature_filename", "release_key", "signer_fingerprint"),
        "release_artifacts",
    )


def load_catalogue(path: Path) -> dict[str, Any]:
    """Load and validate the target catalogue.  Missing targets fail closed."""
    data = _read_catalogue_json(path)
    required_ids = _validate_catalogue_header(data)
    by_id = _index_targets(data["targets"])
    _require_exact_target_set(by_id, required_ids)
    for target_id in required_ids:
        _validate_target(by_id[target_id], target_id)
    _validate_release_artifacts(data)
    return data


def _expand_artifact_glob(
    target: dict[str, Any], release_version: str, *, baseline: bool = False
) -> str:
    artifact = target["module_artifact"]
    nginx = target["nginx"]
    package_revision = nginx["version"]
    if baseline and target["family"] == "ubuntu-native-deb":
        package_revision = nginx["baseline_package_revisions"].get(release_version)
        if package_revision is None:
            raise ArtifactError(
                f"{target['id']} (baseline): no Ubuntu package revision for {release_version}"
            )
    fields = {
        "release_version": release_version,
        "nginx_version": nginx["version"],
        "arch": target["arch"],
        "libc": target["libc"],
        "rpm_arch": RPM_ARCH[target["arch"]],
        "tarball_arch": TARBALL_ARCH[target["arch"]],
        "suite": nginx.get("suite", ""),
        "package_revision": package_revision,
    }
    pattern = artifact["artifact_glob"]
    try:
        return pattern.format(**fields)
    except KeyError as exc:
        raise ArtifactError(
            f"{target['id']}: artifact_glob references unknown field {exc}"
        ) from exc


def resolve_artifact(directory: Path, pattern: str, target_id: str) -> Path:
    """Resolve exactly one artifact; zero or many matches fail closed."""
    if Path(pattern).name != pattern:
        raise ArtifactError(f"{target_id}: expected a flat artifact name")
    matches = sorted(glob.glob(str(directory / pattern)))
    if not matches:
        raise ArtifactError(
            f"{target_id}: missing artifact in {directory}: {pattern}"
        )
    if len(matches) > 1:
        raise ArtifactError(
            f"{target_id}: ambiguous artifact in {directory}: "
            + ", ".join(Path(match).name for match in matches)
        )
    resolved = Path(matches[0])
    if resolved.is_symlink() or not resolved.is_file():
        raise ArtifactError(f"{target_id}: artifact is not a file: {resolved}")
    return resolved


@dataclass
class TargetPlan:
    """One dispatch plan for one catalogue target."""

    target: dict[str, Any]
    baseline_artifact: Path | None = None
    candidate_artifact: Path | None = None
    rehearsal_sums: str = ""
    execution_class: str = ""
    errors: list[str] = field(default_factory=list)

    @property
    def target_id(self) -> str:
        """Catalogue target id."""
        return self.target["id"]


def _plan_execution(
    plan: TargetPlan, target: dict[str, Any], reference_host_arch: str
) -> None:
    """Record the honest native/emulated classification for one target."""
    try:
        plan.execution_class = classify_execution(
            target["arch"], reference_host_arch
        )
    except CatalogueError as exc:
        plan.errors.append(str(exc))


def _plan_artifacts(plan: TargetPlan, directories: tuple[tuple[str, Path, str, str], ...]) -> None:
    """Resolve the baseline and candidate artifact for one target."""
    target = plan.target
    for label, directory, version, attr in directories:
        try:
            setattr(
                plan,
                attr,
                resolve_artifact(
                    directory,
                    _expand_artifact_glob(target, version, baseline=label == "baseline"),
                    f"{target['id']} ({label})",
                ),
            )
        except ArtifactError as exc:
            plan.errors.append(str(exc))


def _plan_release_files(
    plan: TargetPlan,
    release: dict[str, Any],
    roots: tuple[tuple[str, Path], ...],
) -> None:
    """Require signed sums except for the verified dispatch candidate."""
    target_id = plan.target["id"]
    for label, directory in roots:
        signature = directory / release["signature_filename"]
        required = [directory / release["sums_filename"]]
        if label == "candidate" and plan.rehearsal_sums:
            if signature.exists() or signature.is_symlink():
                plan.errors.append(f"{target_id}: unexpected signature in rehearsal")
        else:
            required.append(signature)
        for path in required:
            if path.is_symlink() or not path.is_file():
                plan.errors.append(f"{target_id} ({label}): missing {path}")


def build_plans(
    catalogue: dict[str, Any],
    baseline_dir: Path,
    candidate_dir: Path,
    baseline_version: str,
    candidate_version: str,
    reference_host_arch: str,
    rehearsal_sums: str = "",
) -> list[TargetPlan]:
    """Resolve every target without executing anything."""
    release = catalogue["release_artifacts"]
    required_ids = set(catalogue["required_target_ids"])
    # The baseline and candidate releases share one filename template; the
    # release version is substituted per directory.
    directories = (
        ("baseline", baseline_dir, baseline_version, "baseline_artifact"),
        ("candidate", candidate_dir, candidate_version, "candidate_artifact"),
    )
    roots = (("baseline", baseline_dir), ("candidate", candidate_dir))
    plans: list[TargetPlan] = []
    for target in catalogue["targets"]:
        if rehearsal_sums:
            # Keep the signed catalogue immutable. The dispatch archive has
            # no release signature and cannot supply a signed qualification.
            required = [item for item in target["required_assertions"]
                        if item not in ("candidate_signed_sums_signature_valid",
                                        "candidate_signed_sums_signer_identity")]
            if target["driver"] == "run_nginx_org_deb_lifecycle.sh":
                required.append("candidate_brotli_body")
            target = dict(target, required_assertions=required + ["candidate_dispatch_sums"])
        plan = TargetPlan(target=target, rehearsal_sums=rehearsal_sums)
        _plan_execution(plan, target, reference_host_arch)
        _plan_artifacts(plan, directories)
        _plan_release_files(plan, release, roots)
        if plan.target_id not in required_ids:
            plan.errors.append(f"{target['id']}: not declared as a required target")
        plans.append(plan)
    return plans


def _driver_arguments(
    plan: TargetPlan,
    catalogue: dict[str, Any],
) -> list[str]:
    """Build the driver argument vector inside the container."""
    target = plan.target
    release = catalogue["release_artifacts"]
    artifact_kind, baseline_flag, candidate_flag = FAMILY_DRIVER_ARGS[target["family"]]
    if target["module_artifact"]["family"] != artifact_kind:
        raise CatalogueError(
            f"{target['id']}: family {target['family']} expects "
            f"{artifact_kind} artifacts, catalogue says "
            f"{target['module_artifact']['family']}"
        )
    baseline_name = plan.baseline_artifact.name if plan.baseline_artifact else ""
    candidate_name = (plan.candidate_artifact.name
                      if plan.candidate_artifact else "")
    args = [
        baseline_flag, f"/artifacts/baseline/{baseline_name}",
        candidate_flag, f"/artifacts/candidate/{candidate_name}",
        "--baseline-sums", f"/artifacts/baseline/{release['sums_filename']}",
        "--candidate-sums", f"/artifacts/candidate/{release['sums_filename']}",
        "--baseline-signature",
        f"/artifacts/baseline/{release['signature_filename']}",
        "--candidate-signature",
        f"/artifacts/candidate/{release['signature_filename']}",
        "--release-key", "/opt/release-key.asc",
        "--signer-fingerprint", release["signer_fingerprint"],
        "--result-json", f"/results/{target['id']}.json",
        "--target-id", target["id"],
        "--image", target["image"],
        "--arch", target["arch"],
        "--execution-class", plan.execution_class,
        "--log-path", f"/results/{target['id']}.log",
        "--cleanup",
    ]

    nginx = target["nginx"]
    if target["family"] == "nginx-org-deb":
        args += [
            "--nginx-version", nginx["version"],
            "--nginx-repo-distro", nginx["repo_distro"],
        ]
    elif target["family"] == "nginx-org-rpm":
        args += [
            "--nginx-version", nginx["version"],
            "--nginx-epoch", nginx.get("package_epoch", "2"),
        ]
    elif target["family"] == "ubuntu-native-deb":
        args += [
            "--ubuntu-suite", nginx["suite"],
            "--nginx-revision", nginx["version"],
            "--nginx-abi", nginx["abi"],
            "--nginx-upstream-version", nginx["upstream_version"],
        ]
    elif target["family"] == "official-nginx-tarball":
        args += ["--runtime-profile", nginx["runtime_profile"]]
    else:
        raise CatalogueError(f"{target['id']}: no driver arguments for family")
    return args


def build_docker_command(
    plan: TargetPlan,
    catalogue: dict[str, Any],
    baseline_dir: Path,
    candidate_dir: Path,
    output_dir: Path,
    key_path: Path,
    container_name: str,
) -> list[str]:
    """Build the complete docker invocation for one target."""
    target = plan.target
    driver_args = _driver_arguments(plan, catalogue)
    platform_value = f"linux/{target['arch']}"
    bootstrap = (
        'if ! command -v bash >/dev/null 2>&1; then '
        'if command -v apk >/dev/null 2>&1; then '
        'apk add --no-cache bash >/dev/null 2>&1; '
        'elif command -v apt-get >/dev/null 2>&1; then '
        'apt-get update -qq >/dev/null 2>&1; '
        'apt-get install -y -qq bash >/dev/null 2>&1; '
        'elif command -v dnf >/dev/null 2>&1; then '
        'dnf install -y bash >/dev/null 2>&1; '
        'fi; fi; exec "$@"'
    )
    command = [
        DOCKER_BIN, "run", "--rm",
        "--name", container_name,
        "--platform", platform_value,
        "-e", "LIFECYCLE_CONTAINER=1",
        "-e", f"LIFECYCLE_IMAGE={target['image']}",
        "-e", f"LIFECYCLE_REHEARSAL_SUMS={plan.rehearsal_sums}",
        "-v", f"{baseline_dir}:/artifacts/baseline:ro",
        "-v", f"{candidate_dir}:/artifacts/candidate:ro",
        "-v", f"{LIFECYCLE_DIR}:/opt/lifecycle:ro",
        "-v", f"{key_path}:/opt/release-key.asc:ro",
        "-v", f"{output_dir}:/results",
        "--entrypoint", "/bin/sh",
        target["image"],
        "-c", bootstrap, "sh",
        "bash", f"/opt/lifecycle/{target['driver']}",
    ] + driver_args
    return command


def _container_start_failure(returncode: int, log_text: str) -> bool:
    """Whether a docker-level failure prevented the driver from running."""
    if returncode == 125:
        return True
    markers = (
        "exec format error",
        "no matching manifest",
        "manifest unknown",
        "failed to resolve reference",
        "pull access denied",
        "unable to find image",
    )
    lowered = log_text.lower()
    return any(marker in lowered for marker in markers)


def _identity_errors(plan: TargetPlan, result: dict[str, Any]) -> list[str]:
    """Return errors where the driver result does not match the plan."""
    target = plan.target
    expected = (
        ("target_id", target["id"]),
        ("family", target["family"]),
        ("arch", target["arch"]),
        ("execution_class", plan.execution_class),
    )
    errors = [
        f"{field} mismatch: {result.get(field)!r} (expected {value!r})"
        for field, value in expected
        if result.get(field) != value
    ]
    if result.get("schema_version") != SCHEMA_VERSION:
        errors.append("unsupported result schema_version")
    return errors


def _assertion_index(assertions: Any, errors: list[str]) -> dict[str, dict[str, Any]]:
    """Return assertions keyed by id, recording malformed entries in ``errors``."""
    if not isinstance(assertions, list):
        errors.append("assertions must be a list")
        return {}
    by_id: dict[str, dict[str, Any]] = {}
    for assertion in assertions:
        if not isinstance(assertion, dict):
            errors.append("assertion entry is not an object")
            continue
        assertion_id = assertion.get("id")
        if assertion_id in by_id:
            errors.append(f"duplicate assertion id in result: {assertion_id}")
        if assertion_id is not None:
            by_id[assertion_id] = assertion
    return by_id


def _assertion_errors(
    target: dict[str, Any], by_id: dict[str, dict[str, Any]], state: str
) -> list[str]:
    """Return missing or non-PASS required assertions for a completed state."""
    if state not in ("PASS", "FAIL"):
        return []
    required = target["required_assertions"]
    errors = []
    missing = [item for item in required if item not in by_id]
    if missing:
        errors.append("missing required assertions: " + ", ".join(missing))
    failed = [
        item for item in required if by_id.get(item, {}).get("status") != "PASS"
    ]
    if failed:
        errors.append("required assertions not PASS: " + ", ".join(failed))
    return errors


def _state_errors(
    result: dict[str, Any], state: str, driver_returncode: int
) -> list[str]:
    """Return errors specific to the reported terminal state."""
    if state == "PASS":
        return _pass_errors(result, driver_returncode)
    if state == "BLOCKED" and not result.get("blocked_reason"):
        return ["BLOCKED result has no blocked_reason"]
    return []


def _pass_errors(result: dict[str, Any], driver_returncode: int) -> list[str]:
    """Return errors that make a PASS report untrustworthy."""
    errors = []
    if driver_returncode != 0:
        errors.append(f"driver returned {driver_returncode} while reporting PASS")
    counts = result.get("counts")
    if not isinstance(counts, dict):
        errors.append("counts object is missing")
    elif counts.get("failed") not in (0, None):
        errors.append(f"counts.failed is {counts.get('failed')}")
    return errors


def validate_target_result(
    plan: TargetPlan,
    result: dict[str, Any] | None,
    driver_returncode: int,
) -> tuple[str, list[str]]:
    """Validate a driver result against the catalogue contract."""
    if result is None:
        return "FAIL", ["driver produced no result JSON"]

    errors = _identity_errors(plan, result)
    state = result.get("state")
    if state not in VALID_STATES:
        errors.append(f"invalid state: {state!r}")
        state = "FAIL"
    by_id = _assertion_index(result.get("assertions"), errors)
    errors.extend(_assertion_errors(plan.target, by_id, state))
    errors.extend(_state_errors(result, state, driver_returncode))
    if errors:
        return "FAIL", errors
    return state, []


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _sanitize_container_name(run_id: str, target_id: str) -> str:
    raw = f"lifecycle-{run_id}-{target_id}"
    return re.sub(r"[^a-z0-9_.-]", "-", raw.lower())[:120]


def resolve_docker() -> str:
    """Return the approved docker executable, or fail closed."""
    resolved = resolve_approved_executable("docker")
    if resolved is None:
        raise CatalogueError("docker executable not found in an approved location")
    return resolved


def _docker_available() -> bool:
    """Return whether the approved docker executable answers."""
    try:
        completed = subprocess.run(
            [resolve_docker(), "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
    except (CatalogueError, OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def _run_container(
    command: list[str],
    log_path: Path,
    container_name: str,
    timeout: int,
) -> tuple[int, str]:
    """Run one container, persist its combined log, and clean up on timeout."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        docker = resolve_docker()
        completed = subprocess.run(
            [docker, *command[1:]],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False,
        )
        output = completed.stdout or ""
        returncode = completed.returncode
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", "replace")
        output += f"\nlifecycle runner: target timed out after {timeout}s\n"
        returncode = 124
        subprocess.run(
            [docker, "rm", "-f", container_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )
    except (CatalogueError, OSError) as exc:
        output = f"lifecycle runner: cannot execute docker: {exc}\n"
        returncode = 125
    log_path.write_text(output, encoding="utf-8")
    return returncode, output


def _load_result(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def select_targets(
    args: argparse.Namespace,
    plans_by_id: dict[str, TargetPlan],
    required_ids: list[str],
) -> tuple[list[str], str | None]:
    """Return the selected target ids, or a refusal message."""
    if not args.targets:
        return list(required_ids), None
    selected = [item.strip() for item in args.targets.split(",") if item.strip()]
    unknown = [target_id for target_id in selected if target_id not in plans_by_id]
    if unknown:
        return selected, "unknown required target(s): " + ", ".join(unknown)
    omitted = [target_id for target_id in required_ids if target_id not in selected]
    if omitted and not args.allow_partial:
        return selected, (
            "refusing to skip required target(s): "
            + ", ".join(omitted)
            + "\npass --allow-partial for an explicit partial run."
        )
    return selected, None


def print_plan(plans_by_id: dict[str, TargetPlan], required_ids: list[str]) -> int:
    """Print the resolved plan and return 2 when any target is blocked."""
    blocked = False
    for target_id in required_ids:
        plan = plans_by_id[target_id]
        if plan.errors:
            blocked = True
            print(f"{target_id}: BLOCKED")
            for error in plan.errors:
                print(f"  - {error}")
            continue
        print(
            f"{target_id}: READY arch={plan.target['arch']} "
            f"execution={plan.execution_class} "
            f"image={plan.target['image']}"
        )
    return 2 if blocked else 0


def write_blocked_summary(
    output_dir: Path,
    run_id: str,
    args: argparse.Namespace,
    reference_arch: str,
    required_ids: list[str],
) -> int:
    """Record a run that cannot execute because Docker is unavailable."""
    print(
        "BLOCKED: docker is not available; no target can be executed",
        file=sys.stderr,
    )
    summary = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "state": "BLOCKED",
        "host_arch": reference_arch,
        "baseline_version": args.baseline_version,
        "candidate_version": args.candidate_version,
        "candidate_sha": args.candidate_sha,
        "rehearsal_sums_sha256": args.rehearsal_sums or None,
        "targets": [
            {"target_id": target_id, "state": "BLOCKED"}
            for target_id in required_ids
        ],
    }
    _write_json(output_dir / "summary.json", summary)
    return 2


def base_record(plan: TargetPlan) -> dict[str, Any]:
    """Return the record fields every target carries."""
    return {
        "target_id": plan.target_id,
        "family": plan.target["family"],
        "arch": plan.target["arch"],
        "image": plan.target["image"],
        "execution_class": plan.execution_class,
        "required_assertions": len(plan.target["required_assertions"]),
    }


def not_selected_record(plan: TargetPlan) -> dict[str, Any]:
    """Return the record for a target the operator excluded."""
    record = base_record(plan)
    record.update(
        {
            "state": "NOT_RUN",
            "reason": "not selected by operator (--allow-partial)",
        }
    )
    return record


def blocked_record(plan: TargetPlan) -> dict[str, Any]:
    """Return the record for a target whose artifacts could not be resolved."""
    record = base_record(plan)
    record.update(
        {"state": "BLOCKED", "blocked_reason": "; ".join(plan.errors)}
    )
    return record


def _run_target(
    plan: TargetPlan,
    args: argparse.Namespace,
    context: dict[str, Any],
) -> dict[str, Any]:
    """Run one target's driver and return its validated record."""
    result_path = context["output_dir"] / f"{plan.target_id}.json"
    log_path = context["output_dir"] / f"{plan.target_id}.log"
    if result_path.exists():
        result_path.unlink()
    container_name = _sanitize_container_name(context["run_id"], plan.target_id)
    command = build_docker_command(
        plan,
        context["catalogue"],
        context["baseline_dir"],
        context["candidate_dir"],
        context["output_dir"],
        context["key_path"],
        container_name,
    )
    command = command + ["--reproduction-command", shlex.join(command)]
    print(f"{plan.target_id}: RUN ({plan.execution_class})", file=sys.stderr)
    returncode, log_text = _run_container(
        command, log_path, container_name, args.target_timeout
    )
    result = _load_result(result_path)
    record = base_record(plan)
    if result is None and _container_start_failure(returncode, log_text):
        record.update(
            {
                "state": "BLOCKED",
                "blocked_reason": (
                    f"container could not start (docker exit {returncode}); "
                    "the target was not silently skipped"
                ),
                "container_exit_code": returncode,
                "log": str(log_path),
            }
        )
        return record
    state, errors = validate_target_result(plan, result, returncode)
    record.update(
        {
            "state": state,
            "container_exit_code": returncode,
            "result_json": str(result_path) if result_path.is_file() else None,
            "log": str(log_path),
        }
    )
    if errors:
        record["validation_errors"] = errors
        print(f"{plan.target_id}: {state} ({'; '.join(errors)})", file=sys.stderr)
    else:
        print(f"{plan.target_id}: {state}")
    return record


def summarize_records(
    records: list[dict[str, Any]],
) -> tuple[str, int, dict[str, int]]:
    """Return the overall state, exit code, and per-state counts."""
    counts = dict.fromkeys(VALID_STATES, 0)
    for record in records:
        counts[record["state"]] += 1
    for state, code in (("FAIL", 1), ("BLOCKED", 2), ("NOT_RUN", 3)):
        if counts[state]:
            return state, code, counts
    return "PASS", 0, counts


def _write_matrix_summary(
    output_dir: Path,
    context: dict[str, Any],
    selected_ids: list[str],
    records: list[dict[str, Any]],
    outcome: tuple[str, int, dict[str, int]],
) -> int:
    """Write summary.json and print the one-line verdict."""
    overall, exit_code, counts = outcome
    summary = {
        "schema_version": SCHEMA_VERSION,
        "run_id": context["run_id"],
        "catalogue": str(context["catalogue_path"]),
        "host_arch": context["reference_arch"],
        "baseline_version": context["args"].baseline_version,
        "candidate_version": context["args"].candidate_version,
        "candidate_sha": context["args"].candidate_sha,
        "rehearsal_sums_sha256": context["args"].rehearsal_sums or None,
        "baseline_dir": str(context["baseline_dir"]),
        "candidate_dir": str(context["candidate_dir"]),
        "selected_targets": selected_ids,
        "summary": {
            "required": len(context["required_ids"]),
            "selected": len(set(selected_ids)),
            **{state.lower(): count for state, count in counts.items()},
        },
        "state": overall,
        "exit_code": exit_code,
        "targets": records,
    }
    _write_json(output_dir / "summary.json", summary)
    print(
        f"\nmatrix {overall}: passed={counts['PASS']} "
        f"failed={counts['FAIL']} blocked={counts['BLOCKED']} "
        f"not_run={counts['NOT_RUN']} "
        f"summary={output_dir / 'summary.json'}"
    )
    return exit_code


def run_matrix(args: argparse.Namespace, catalogue: dict[str, Any]) -> int:
    """Execute the matrix and write the summary JSON."""
    # Resolve without the existence check: a missing directory is reported per
    # target by build_plans (BLOCKED with the exact missing path), which is more
    # useful than aborting the whole run.
    baseline_dir = validate_read_path(
        args.baseline_dir, must_exist=False, purpose="baseline artifact directory"
    )
    candidate_dir = validate_read_path(
        args.candidate_dir, must_exist=False, purpose="candidate artifact directory"
    )
    run_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    reference_arch = args.host_arch or host_arch()
    plans = build_plans(
        catalogue,
        baseline_dir,
        candidate_dir,
        args.baseline_version,
        args.candidate_version,
        reference_arch,
        args.rehearsal_sums,
    )
    plans_by_id = {plan.target_id: plan for plan in plans}
    required_ids = list(catalogue["required_target_ids"])

    selected_ids, refusal = select_targets(args, plans_by_id, required_ids)
    if refusal is not None:
        print(f"FAIL: {refusal}", file=sys.stderr)
        return 1
    if args.plan_only:
        return print_plan(plans_by_id, required_ids)
    if args.list_only:
        for target_id in required_ids:
            print(target_id)
        return 0

    output_dir = RESULTS_ROOT / run_id
    validate_read_path(output_dir, must_exist=False, purpose="lifecycle results")
    output_dir.mkdir(parents=True, exist_ok=True)
    if not _docker_available():
        return write_blocked_summary(
            output_dir, run_id, args, reference_arch, required_ids
        )

    key_path = (REPO_ROOT / catalogue["release_artifacts"]["release_key"]).resolve()
    if not key_path.is_file():
        print(f"FAIL: release key is missing: {key_path}", file=sys.stderr)
        return 1

    context = {
        "args": args,
        "catalogue": catalogue,
        "catalogue_path": DEFAULT_CATALOGUE,
        "baseline_dir": baseline_dir,
        "candidate_dir": candidate_dir,
        "output_dir": output_dir,
        "key_path": key_path,
        "run_id": run_id,
        "reference_arch": reference_arch,
        "required_ids": required_ids,
    }
    records = _collect_target_records(
        plans_by_id, required_ids, selected_ids, args, context
    )
    return _write_matrix_summary(
        output_dir, context, selected_ids, records, summarize_records(records)
    )


def _collect_target_records(
    plans_by_id: dict[str, TargetPlan],
    required_ids: list[str],
    selected_ids: list[str],
    args: argparse.Namespace,
    context: dict[str, Any],
) -> list[dict[str, Any]]:
    """Run or skip every required target and return its record."""
    selected_set = set(selected_ids)
    records: list[dict[str, Any]] = []
    for target_id in required_ids:
        plan = plans_by_id[target_id]
        if target_id not in selected_set:
            records.append(not_selected_record(plan))
            print(f"{target_id}: NOT_RUN")
            continue
        if plan.errors:
            records.append(blocked_record(plan))
            print(f"{target_id}: BLOCKED")
            for error in plan.errors:
                print(f"  - {error}", file=sys.stderr)
            continue
        records.append(_run_target(plan, args, context))
    return records


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(
        description=(
            "Dispatch the ten operator lifecycle targets inside disposable "
            "Docker containers. A missing required target fails closed."
        )
    )
    # The runner reads the repository catalogue by its fixed path.  There is no
    # --catalogue option, so no caller can aim the loader at another file.
    parser.add_argument("--baseline-dir", required=False)
    parser.add_argument("--candidate-dir", required=False)
    parser.add_argument("--baseline-version", required=False)
    parser.add_argument("--candidate-version", required=False)
    parser.add_argument("--candidate-sha", help="candidate commit verified by the workflow")
    parser.set_defaults(rehearsal_sums="")
    parser.add_argument(
        "--targets",
        default="",
        help="comma-separated target ids; omitting a required target needs "
             "--allow-partial",
    )
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--plan", dest="plan_only", action="store_true",
                        help="resolve artifacts and print the plan; run nothing")
    parser.add_argument("--list", dest="list_only", action="store_true",
                        help="print the required target ids")
    parser.add_argument("--target-timeout", type=int, default=2400)

    parser.add_argument(
        "--host-arch",
        default="",
        help="override host architecture for offline tests only",
    )
    return parser


# Unpublished package pins belong only on this independent verifier branch.
# An unset pin disables that pair until the package source commit is reviewed.
PREPARATION_PINS = {
    "0.9.6": ("release/prepare-0.9.6", "8e88565fa007848bad4b6876158d3d8d00c6843c"),
    "1.0.0-rc.4": ("dev/wip-1.0.0-final-stabilization", "ffc7f9eeca522cd61cb2d97dbe5c0970359f2eca"),
}


def rehearsal_branch(version: str, sha: str) -> str:
    """Return the only allowed package branch for the verifier and source SHA."""
    if (os.environ.get("GITHUB_REPOSITORY") != "cnkang/nginx-markdown-for-agents"
            or os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or not re.fullmatch("[0-9a-f]{40}", sha or "")):
        raise ValueError("rehearsal requires a trusted workflow dispatch")
    ref = os.environ.get("GITHUB_REF")
    if ref == "refs/heads/main" and sha == os.environ.get("GITHUB_SHA"):
        return "main"
    if ref == "refs/heads/rehearsal/brotli-package-pairs":
        branch, pin = PREPARATION_PINS.get(version, ("", None))
        if sha == pin:
            return branch
    raise ValueError("rehearsal requires the candidate main commit or a pinned preparation commit")


def _validate_rehearsal(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    # Missing signatures never select the rehearsal path.
    args.rehearsal_sums = os.environ.get("VERIFIED_REHEARSAL_SUMS", "")
    if not args.rehearsal_sums:
        return
    if not re.fullmatch("[0-9a-f]{64}", args.rehearsal_sums):
        parser.error("invalid rehearsal checksum digest")
    try:
        rehearsal_branch(args.candidate_version, args.candidate_sha)
    except ValueError as exc:
        parser.error(str(exc))


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        catalogue = load_catalogue(DEFAULT_CATALOGUE)
    except CatalogueError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    if args.list_only:
        for target_id in catalogue["required_target_ids"]:
            print(target_id)
        return 0

    missing = [
        flag for flag, value in (
            ("--baseline-dir", args.baseline_dir),
            ("--candidate-dir", args.candidate_dir),
            ("--baseline-version", args.baseline_version),
            ("--candidate-version", args.candidate_version),
        ) if not value
    ]
    if missing:
        parser.error("required arguments missing: " + ", ".join(missing))
    try:
        validate_upgrade(args.baseline_version, args.candidate_version)
    except ValueError as exc:
        parser.error(str(exc))
    if args.candidate_sha is not None and not re.fullmatch("[0-9a-f]{40}", args.candidate_sha):
        parser.error("expected a full candidate SHA")
    _validate_rehearsal(args, parser)
    return run_matrix(args, catalogue)


if __name__ == "__main__":
    sys.exit(main())

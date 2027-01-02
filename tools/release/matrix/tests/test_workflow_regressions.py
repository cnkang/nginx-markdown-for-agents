"""Regression guards for release-related GitHub workflows."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import yaml


def _workflow_data(name: str) -> dict[str, object]:
    """Load workflows with BaseLoader so workflow keys stay stable strings.

    yaml.BaseLoader intentionally returns only strings, lists, and dicts.
    That avoids YAML 1.1 boolean coercion, where an unquoted `on:` key can
    become `True` and break lookups like `workflow["on"]["workflow_dispatch"]`.
    """
    repo_root = Path(__file__).resolve().parents[4]
    path = repo_root / ".github" / "workflows" / name
    # Path is constructed from trusted repo root and test-controlled name parameter
    with path.open(encoding="utf-8") as f:
        return yaml.load(f, Loader=yaml.BaseLoader)  # noqa: S506


def _workflow_text(name: str) -> str:
    repo_root = Path(__file__).resolve().parents[4]
    path = repo_root / ".github" / "workflows" / name
    return path.read_text(encoding="utf-8")


def _step_by_name(steps: list[dict[str, object]], name: str) -> dict[str, object]:
    for step in steps:
        if step.get("name") == name:
            return step
    raise AssertionError(f"Missing workflow step: {name}")


def test_runtime_regressions_can_overlap_rust_quality() -> None:
    jobs = _workflow_data("ci.yml")["jobs"]
    runtime = jobs["runtime-regressions"]
    assert runtime["needs"] == ["changes"]
    assert runtime["name"] == "Runtime Regressions (IMS + Chunked + Large)"
    assert "rust-quality" in jobs
    assert "needs.rust-quality" not in str(runtime)
    steps = runtime["steps"]
    assert _step_by_name(steps, "Set up Rust toolchain")
    assert _step_by_name(steps, "Run delegated If-Modified-Since runtime validation")


def test_sonar_restores_rust_cache_before_native_builds() -> None:
    jobs = _workflow_data("sonarcloud.yml")["jobs"]
    steps = next(iter(jobs.values()))["steps"]
    names = [step.get("name") for step in steps]
    cache = _step_by_name(steps, "Cache Rust build artifacts")
    assert cache["if"] == "steps.token.outputs.enabled == 'true'"
    assert names.index("Set up Rust toolchain") < names.index(cache["name"])
    for name in (
        "Generate compile_commands.json for CFamily analysis",
        "Generate C module e2e coverage", "Generate Rust test coverage",
    ):
        assert names.index(cache["name"]) < names.index(name)


def test_expensive_pr_checks_cancel_only_superseded_pr_runs() -> None:
    fuzz = _workflow_data("cflite_pr.yml")
    assert set(fuzz["on"]) == {"pull_request"}
    assert fuzz["concurrency"] == {
        "group": "${{ github.workflow }}-${{ github.event.pull_request.number }}",
        "cancel-in-progress": "true",
    }
    brew = _workflow_data("homebrew-formula-gate.yml")
    assert set(brew["on"]) == {"pull_request", "push"}
    assert brew["concurrency"] == {
        "group": (
            "${{ github.workflow }}-${{ github.event_name }}-"
            "${{ github.event.pull_request.number || github.run_id }}"
        ),
        "cancel-in-progress": "true",
    }


def test_release_binaries_resolves_current_schema_without_mutating_matrix() -> None:
    """Release binaries must build from the checked-in current matrix schema."""
    workflow = _workflow_data("release-binaries.yml")
    steps = workflow["jobs"]["prepare"]["steps"]
    step_names = [step["name"] for step in steps if "name" in step]

    validate_step = _step_by_name(steps, "Validate release matrix consumers")
    resolve_step = _step_by_name(steps, "Extract build matrix from release-matrix.json")

    assert "python3 tools/release/matrix/update_matrix.py" not in _workflow_text(
        "release-binaries.yml"
    )
    assert "python3 tools/release/matrix/validate_workflow_matrix_consumers.py" in validate_step["run"]
    assert 'data.get("entries", [])' in resolve_step["run"]
    assert '".github/workflows/release-binaries.yml"' in resolve_step["run"]
    assert '"nginx": e["nginx_version"]' in resolve_step["run"]
    assert '"os_type": e["libc"]' in resolve_step["run"]
    assert 'canonical_arch(e["target"])' in resolve_step["run"]
    assert 'data.get("matrix", [])' not in resolve_step["run"]
    assert 'support_tier") == "full"' not in resolve_step["run"]
    assert step_names.index("Validate release matrix consumers") < step_names.index(
        "Extract build matrix from release-matrix.json"
    )


def test_release_packages_normalizes_matrix_aliases_before_projection() -> None:
    """Package matrices must not read compatibility aliases directly."""
    workflow = _workflow_data("release-packages.yml")
    steps = workflow["jobs"]["prepare"]["steps"]
    resolve_step = _step_by_name(steps, "Resolve matrix from release-matrix.json")
    run = resolve_step["run"]

    assert "normalize_compatibility_document(json.load(f))" in run
    assert "canonical_arch" in run
    assert 'package_arch(e["target"])' in run
    source_load = run.split(
        "with open(\"tools/release-matrix.json\", \"r\") as f:", 1
    )[1].split("owner =", 1)[0]
    assert 'e["arch"]' not in source_load


def test_release_package_checksums_wait_for_successful_release_gate() -> None:
    workflow = _workflow_data("release-packages.yml")
    job = workflow["jobs"]["integrity-checksums"]

    assert set(job["needs"]) == {
        "smoke-test",
        "musl-build",
        "ubuntu-native",
        "integrity-signing",
        "official-docker-release-gate",
        "fuzz-qualification",
        "release-gate",
    }
    assert " ".join(job["if"].split()) == (
        "always() && needs.musl-build.result == 'success' "
        "&& needs.smoke-test.result == 'success' "
        "&& needs.ubuntu-native.result == 'success' "
        "&& needs.official-docker-release-gate.result == 'success' "
        "&& needs.fuzz-qualification.result == 'success' "
        "&& needs.release-gate.result == 'success' "
        "&& (needs.integrity-signing.result == 'success' "
        "|| (needs.integrity-signing.result == 'skipped' "
        "&& github.event_name == 'workflow_dispatch'))"
    )
    assert not _dag_has_cycle(workflow)


def test_release_jobs_download_ubuntu_debs_with_the_general_deb_pattern() -> None:
    workflow = _workflow_data("release-packages.yml")
    for job_name in ("integrity-checksums", "publish"):
        download_patterns = [
            step.get("with", {}).get("pattern")
            for step in workflow["jobs"][job_name]["steps"]
            if step.get("uses", "").startswith("actions/download-artifact@")
        ]
        assert "pkg-deb-*" in download_patterns
        assert "pkg-deb-ubuntu-*" not in download_patterns


def test_release_binaries_workflow_dispatch_can_publish_tag_assets() -> None:
    """Manual recovery publishes only artifacts that passed integrity checks."""
    workflow = _workflow_data("release-binaries.yml")
    assert "workflow_dispatch" in workflow["on"]
    package = workflow["jobs"]["package-artifacts"]
    upload = _step_by_name(package["steps"], "Upload workflow artifacts")

    assert set(package["needs"]) == {
        "prepare",
        "completeness-check",
        "integrity-checksums",
    }
    assert "if" not in package
    assert upload["with"]["if-no-files-found"] == "error"


def test_release_binaries_delegates_signed_checksum_chain_to_release_packages() -> None:
    """Only the canonical package workflow handles release signing."""
    workflow = _workflow_data("release-binaries.yml")
    jobs = workflow["jobs"]
    checksum_job = jobs["integrity-checksums"]
    publish = jobs["package-artifacts"]
    workflow_text = _workflow_text("release-binaries.yml")

    assert set(checksum_job["needs"]) == {"prepare", "completeness-check"}
    checksum_step = _step_by_name(
        checksum_job["steps"], "Generate and verify SHA256SUMS"
    )
    assert "generate-checksums.sh -d artifacts/" in checksum_step["run"]
    assert "sha256sum --check SHA256SUMS" in checksum_step["run"]
    assert "integrity-signing" not in jobs
    assert "gpg-sign-checksums.sh" not in workflow_text
    assert "SHA256SUMS.asc" not in workflow_text
    assert set(publish["needs"]) == {
        "prepare",
        "completeness-check",
        "integrity-checksums",
    }
    release_packages = _workflow_text("release-packages.yml")
    assert "integrity-signing:" in release_packages
    assert "gpg-sign-checksums.sh" in release_packages


def test_update_matrix_pr_creation_is_non_blocking_when_repo_disallows_actions_prs() -> None:
    """Scheduled matrix refreshes should succeed even if PR creation is policy-blocked.

    The workflow must NOT auto-approve or immediately merge its own PR.
    It may enable auto-merge (which requires branch-protection review),
    but must never bypass human review for release-matrix changes.
    """
    text = _workflow_text("update-matrix.yml")
    assert "continue-on-error: true" in text
    assert "Source: nginx.org download page." in text
    assert "Auto-approve release matrix PR" not in text
    assert 'gh pr review "$PR_NUMBER" --approve' not in text
    assert "Auto-merge release matrix PR" not in text
    assert "Enable auto-merge for release matrix PR" not in text
    assert 'gh pr merge "$PR_NUMBER"' not in text
    assert "Remind maintainer review for release matrix PR" in text
    assert "Automatic PR creation for the matrix update did not complete." in text
    assert "auto/update-matrix" in text


def test_update_matrix_installs_dependencies_before_projection() -> None:
    """The matrix job must install its schema-validation dependencies."""
    steps = _workflow_data("update-matrix.yml")["jobs"]["update-matrix"]["steps"]
    install = _step_by_name(steps, "Install matrix validation dependencies")
    projection = _step_by_name(steps, "Generate release-contract matrix projection")
    repo_root = Path(__file__).resolve().parents[4]
    release_requirements = (repo_root / "requirements-release.txt").read_text(
        encoding="utf-8"
    )
    pins = {
        line.strip().split("==", 1)[0].lower(): line.strip().split("==", 1)[1]
        for line in release_requirements.splitlines()
        if "==" in line
    }

    assert install["run"] == (
        "python3 -m pip install "
        f"'jsonschema[format]=={pins['jsonschema[format]']}' "
        f"PyYAML=={pins['pyyaml']}"
    )
    assert steps.index(install) < steps.index(projection)


def test_weekly_observation_provisions_fuzz_and_rust_toolchains() -> None:
    """Weekly jobs must pin compatible cargo-fuzz and install Rust components."""
    jobs = _workflow_data("weekly-observation.yml")["jobs"]
    fuzz_job = jobs["weekly-fuzz"]
    assert fuzz_job["env"]["CARGO_FUZZ_VERSION"] == "0.13.2"
    install = _step_by_name(fuzz_job["steps"], "Install cargo-fuzz")
    assert "--version \"${CARGO_FUZZ_VERSION}\" --locked" in install["run"]

    soak_setup = _step_by_name(jobs["weekly-soak"]["steps"], "Set up Rust toolchain")
    assert soak_setup["with"]["components"] == "rustfmt,clippy"


def test_weekly_soak_manifest_tracks_the_current_cargo_release_version() -> None:
    """Manifest generation and artifact upload must use the active version."""
    job = _workflow_data("weekly-observation.yml")["jobs"]["weekly-soak"]
    manifest = _step_by_name(job["steps"], "Generate candidate-bound soak manifest")
    upload = _step_by_name(job["steps"], "Upload soak artifacts")

    assert manifest["id"] == "soak-manifest"
    assert 'tomllib.load(handle)["package"]["version"]' in manifest["run"]
    assert '--version "${release_version}"' in manifest["run"]
    release_prefix = (
        "artifacts/release/${{ steps.soak-manifest.outputs.version }}/"
    )
    assert release_prefix + "short-soak-scenario-manifest.json" in upload[
        "with"
    ]["path"]
    assert release_prefix + "soak-qualification-record.json" in upload["with"][
        "path"
    ]
    gate = _step_by_name(job["steps"], "Run soak qualification gate")
    assert gate["env"]["SOAK_VERSION"] == (
        "${{ steps.soak-manifest.outputs.version }}"
    )
    assert "SOAK_MANIFEST=" in gate["run"]
    assert "SOAK_RECORD=" in gate["run"]
    assert "artifacts/release/${SOAK_VERSION}/" in gate["run"]


def test_nightly_sanitizer_policy_excluded_rows_report_not_run() -> None:
    """A non-blocking sanitizer row must read as NOT_RUN, never as a pass.

    The job conclusion is ``success`` for a policy-excluded row because every
    execution step is skipped. The job name and the step summary therefore
    carry the row status, and the resolver fails closed when the label and the
    scope matrix disagree.
    """
    job = _workflow_data("nightly-observation.yml")["jobs"]["sanitizer"]
    assert job["name"].endswith("${{ matrix.outcome }}")

    machine = job["strategy"]["matrix"]
    include = {
        entry["row_id"]: entry["outcome"] for entry in machine["include"]
    }
    assert include == {
        "asan-ubsan": "executed",
        "lsan": "executed",
        "msan": "NOT_RUN (policy-excluded)",
    }

    scope = json.loads(
        (
            Path(__file__).resolve().parents[4]
            / "release"
            / "scope"
            / "sanitizer-support-matrix.json"
        ).read_text(encoding="utf-8")
    )
    rows = {row["row_id"]: row for row in scope["rows"]}
    assert set(include) <= set(rows)
    for row_id, outcome in include.items():
        assert rows[row_id]["execution_status"] == (
            "executed" if rows[row_id]["blocking"] else "not_run"
        )
        expected = "executed" if rows[row_id]["blocking"] else "NOT_RUN (policy-excluded)"
        assert outcome == expected
        assert (rows[row_id]["blocking"] is True) == (outcome == "executed")

    steps = job["steps"]
    resolver = _step_by_name(steps, "Resolve sanitizer matrix row")["run"]
    assert "MATRIX_OUTCOME" in resolver
    assert "execution_status" in resolver
    assert "run_status=" in resolver

    summary = _step_by_name(steps, "Publish sanitizer row outcome")
    assert summary["if"] == "always()"
    assert "steps.row.outputs.run_status" in str(summary["env"])
    assert "NOT_RUN (policy-excluded)" in summary["run"]
    assert "${GITHUB_STEP_SUMMARY}" in summary["run"]

    # The execution step stays blocked for a non-blocking row.
    run_step = _step_by_name(steps, "Run blocking sanitizer row")
    assert run_step["if"] == "steps.row.outputs.blocking == 'true'"
    install = _step_by_name(steps, "Install sanitizer build dependencies")
    assert install["if"] == "steps.row.outputs.blocking == 'true'"


def test_cflite_cron_reports_a_disabled_prune_as_not_run() -> None:
    """A skipped prune must not read as a successful prune.

    `run_fuzzers` is gated on the corpus repository variable, so an unset
    variable skips the only prune step and the job concludes `success`. The
    reported status must be derived from that step outcome and say NOT_RUN.
    """
    job = _workflow_data("cflite_cron.yml")["jobs"]["prune"]
    steps = job["steps"]
    prune = next(
        step for step in steps
        if str(step.get("uses", "")).startswith(
            "google/clusterfuzzlite/actions/run_fuzzers@"
        )
    )
    assert prune["id"] == "prune"
    assert prune["if"] == "vars.CFLITE_STORAGE_REPO != ''"
    assert prune["with"]["mode"] == "prune"

    summary = _step_by_name(steps, "Publish corpus prune outcome")
    assert summary["if"] == "always()"
    assert summary["env"]["PRUNE_OUTCOME"] == "${{ steps.prune.outcome }}"
    assert summary["env"]["STORAGE_REPO"] == "${{ vars.CFLITE_STORAGE_REPO }}"
    assert 'skipped)' in summary["run"]
    assert "NOT_RUN (disabled: no corpus repository configured)" in summary["run"]
    assert "${GITHUB_STEP_SUMMARY}" in summary["run"]

    # The disabled path is recorded, never described as a completed prune.
    disabled = _step_by_name(
        steps, "Record corpus prune as NOT_RUN (no corpus repository configured)"
    )
    assert disabled["if"] == "vars.CFLITE_STORAGE_REPO == ''"
    assert "NOT_RUN" in disabled["run"]
    assert "pruned" not in disabled["run"].lower()


def test_nightly_coverage_step_enforces_the_policy_floor() -> None:
    """The observation coverage step must gate, not merely measure.

    AGENTS.md Rule 25 is a blocking floor (80% aggregate, 90% critical).
    Running `coverage-rust`/`coverage-c` alone only prints `lcov --summary`,
    so a green step proved measurement, not compliance.
    """
    job = _workflow_data("nightly-observation.yml")["jobs"]["full-suite"]
    steps = job["steps"]
    gate = _step_by_name(
        steps, "Run coverage gate (Rule 25 — 80% aggregate, 90% critical)"
    )
    assert gate["run"].strip() == "make coverage-gate"

    makefile = (
        Path(__file__).resolve().parents[4] / "Makefile"
    ).read_text(encoding="utf-8")
    target = makefile.split("\ncoverage-gate:", 1)[1].split("\n\n", 1)[0]
    assert "tools/ci/coverage_gate.py" in target
    assert "--c-min-line $(COVERAGE_C_MIN_LINE)" in target
    assert "--critical-path-min $(COVERAGE_CRITICAL_MIN)" in target
    assert "COVERAGE_C_MIN_LINE ?= 80" in makefile
    assert "COVERAGE_CRITICAL_MIN ?= 90" in makefile

    smoke = _step_by_name(
        steps, "Run fuzz smoke (14 targets × 5 s — harness check, not a campaign)"
    )
    assert smoke["run"].strip() == "make test-rust-fuzz-smoke"


def test_release_qualification_is_not_gated_by_pr_path_filtering() -> None:
    """A docs-only green CI is not release qualification.

    `ci.yml` filters work by changed path, so the RC commit's CI could
    conclude `success` with 12 of 17 jobs skipped. Release qualification
    must be a separate workflow that path filters cannot suppress: no
    `pull_request` trigger, no trigger-level `paths`, no job-level `if:`
    tied to changed areas, and every scenario step unconditional.
    """
    ci = _workflow_data("ci.yml")
    assert "paths" in ci["on"]["pull_request"]
    gate_job = ci["jobs"]["coverage-gate"]
    assert gate_job["needs"] == "changes"
    assert "needs.changes.outputs" in gate_job["if"]

    rc = _workflow_data("rc-release-gates.yml")
    assert set(rc["on"]) == {"workflow_call", "workflow_dispatch"}
    assert "paths" not in json.dumps(rc["on"])

    job = rc["jobs"]["real-nginx-e2e"]
    assert "if" not in job
    assert "needs" not in job
    steps = job["steps"]
    checks = _step_by_name(steps, "Run the real-NGINX end-to-end checks")
    assert "if" not in checks
    targets = (
        "verify-realip-access-boundary-e2e",
        "verify-slow-reader-backpressure-e2e",
        "verify-graceful-reload-streaming-e2e",
        "verify-module-version-mismatch-e2e",
        "verify-auth-subrequest-observability-e2e",
        "verify-encoding-chain-e2e",
        "verify-helm-cluster-smoke-e2e",
    )
    for target in targets:
        assert target in checks["run"]
    # The loop asserts one evidence row per scenario before judging results.
    assert "\"${rows}\" -ne 7" in checks["run"]
    assert "if" not in _step_by_name(steps, "Write candidate-bound evidence")
    assert "if" not in _step_by_name(steps, "Fail closed on any non-PASS check")

    release = _workflow_data("release-packages.yml")
    assert set(release["on"]) == {"push", "workflow_dispatch"}
    assert "paths" not in json.dumps(release["on"])
    release_gate = release["jobs"]["release-gate"]
    assert "changes" not in str(release_gate.get("if", ""))
    # The blocking soak consumer lives in the event-gated release job, not in
    # a path-filtered PR job.
    assert any(
        "validate_soak_qualification.py" in str(step.get("run", ""))
        and "--mode verify" in str(step.get("run", ""))
        for step in release_gate["steps"]
    )


def test_non_streaming_verifier_changes_trigger_runtime_regressions() -> None:
    """Verifier changes must classify as E2E so the blocking job runs."""
    workflow = _workflow_data("ci.yml")
    changes_steps = workflow["jobs"]["changes"]["steps"]
    filter_step = _step_by_name(changes_steps, "Filter changed paths")
    filters = yaml.load(filter_step["with"]["filters"], Loader=yaml.BaseLoader)

    assert "tools/ci/verify_non_streaming_nginx_module.sh" in filters["e2e"]


def test_cflite_pr_sarif_job_has_artifact_when_fuzz_finds_no_crashes() -> None:
    """The trusted SARIF job must not fail on a clean fuzz run."""
    workflow_text = _workflow_text("cflite_pr.yml")
    workflow = _workflow_data("cflite_pr.yml")

    fuzz_steps = workflow["jobs"]["pr-fuzz"]["steps"]
    prepare_output = _step_by_name(fuzz_steps, "Prepare non-root fuzz output")
    prepare_sarif = _step_by_name(fuzz_steps, "Prepare non-root SARIF output")
    ensure_sarif = _step_by_name(fuzz_steps, "Ensure SARIF artifact exists")

    assert prepare_output["run"] == "mkdir -p build-out"
    assert "mkdir -p out" in prepare_sarif["run"]
    assert "chmod 0777 out" in prepare_sarif["run"]
    run_fuzzers = next(
        step for step in fuzz_steps
        if step.get("uses", "").endswith(
            "/run_fuzzers@884713a6c30a92e5e8544c39945cd7cb630abcd1"
        )
    )
    assert run_fuzzers["with"]["output-sarif"] == "true"
    assert ensure_sarif["if"] == "always()"
    assert "pr-fuzz-empty.sarif" in ensure_sarif["run"]
    assert "printf '%s\\n'" in ensure_sarif["run"]
    assert "EOF" not in ensure_sarif["run"]
    assert "name: pr-fuzz-out" in workflow_text
    assert "  pr-fuzz-sarif:" in workflow_text


def test_release_packages_tag_gate_requires_exact_approved_candidate() -> None:
    """Release tags must match an independently approved protected candidate."""
    workflow = _workflow_data("release-packages.yml")
    workflow_text = _workflow_text("release-packages.yml")
    release_gate = workflow["jobs"]["release-gate"]
    verify_step = _step_by_name(release_gate["steps"], "Verify tag SHA is main CI-approved")

    assert release_gate["environment"] == {
        "name": "${{ github.event_name == 'push' && github.ref_type == 'tag' "
        "&& 'release-signing' || 'release-preview' }}"
    }
    assert 'compare/${TAG_SHA}...${DEFAULT_BRANCH}' in workflow_text
    assert 'branch_relation="$(gh api ' in workflow_text
    assert 'ahead|identical)' in workflow_text
    assert verify_step["env"]["APPROVED_CANDIDATE_SHA"] == (
        "${{ secrets.RELEASE_APPROVED_CANDIDATE_SHA }}"
    )
    assert verify_step["env"]["REF_TYPE"] == "${{ github.ref_type }}"
    assert verify_step["env"]["REF_NAME"] == "${{ github.ref_name }}"
    assert verify_step["if"] == "github.event_name == 'push' && github.ref_type == 'tag'"
    assert '[[ -z "${APPROVED_CANDIDATE_SHA}"' in verify_step["run"]
    assert '"${TAG_SHA}" != "${APPROVED_CANDIDATE_SHA}"' in verify_step["run"]
    assert "verify_tag_candidate.py" in verify_step["run"]


def test_release_packages_routes_matrix_values_through_step_environment() -> None:
    """Shell run blocks must not interpolate matrix values directly."""
    workflow = _workflow_data("release-packages.yml")

    for job_name, job in workflow["jobs"].items():
        for step in job.get("steps", []):
            run = step.get("run")
            if isinstance(run, str):
                assert "${{ matrix." not in run, (
                    f"{job_name}/{step.get('name', '<unnamed>')} "
                    "interpolates a matrix value inside run"
                )


def test_release_packages_publish_waits_for_official_docker_gate() -> None:
    """Release-blocking Docker validation must be in the canonical DAG."""
    workflow = _workflow_data("release-packages.yml")
    publish_needs = workflow["jobs"]["publish"]["needs"]

    assert "official-docker-release-gate" in publish_needs
    assert "official-docker-release-gate" in workflow["jobs"]
    assert (
        "./.github/workflows/official-nginx-docker.yml"
        in _workflow_text("release-packages.yml")
    )

    official = _workflow_data("official-nginx-docker.yml")
    assert "workflow_call" in official["on"]
    assert "CALLER_MODULE_SHA" in _workflow_text("official-nginx-docker.yml")


def test_official_docker_failure_artifacts_use_safe_matrix_tags() -> None:
    """Failure artifact names must not contain slash-delimited row IDs."""
    workflow_text = _workflow_text("official-nginx-docker.yml")

    assert (
        "name: official-nginx-docker-${{ matrix.docker_tag }}-failure"
        in workflow_text
    )
    assert (
        "name: official-nginx-docker-${{ matrix.matrix_row_id }}-failure"
        not in workflow_text
    )


def test_official_docker_verifier_sanitizes_container_names() -> None:
    """Container names must not inherit the colon from an image reference."""
    repo_root = Path(__file__).resolve().parents[4]
    verifier = (repo_root / "tools" / "ci" / "verify_official_nginx_docker.sh").read_text(
        encoding="utf-8"
    )

    assert "tr -c '[:alnum:]._-' '-'" in verifier
    assert "tr -c '[:alnum:].:_-' '-'" not in verifier


def test_official_docker_runtime_installs_module_runtime_libraries() -> None:
    """The runtime image must carry libraries needed by the built module."""
    repo_root = Path(__file__).resolve().parents[4]
    dockerfile = (
        repo_root / "examples" / "docker" / "Dockerfile.official-nginx-source-build"
    ).read_text(encoding="utf-8")

    assert "libgcc-s1" in dockerfile
    assert "apk add --no-cache libgcc" in dockerfile


def test_macos_smoke_retries_once_and_blocks_a_second_failure() -> None:
    """Ensure macOS native smoke validation retries once and fails after a second unsuccessful attempt."""
    workflow = _workflow_data("macos-smoke.yml")
    job = workflow["jobs"]["darwin-native-smoke"]
    step = _step_by_name(
        job["steps"], "Run chunked streaming native smoke validation"
    )
    run = step["run"]

    assert job.get("continue-on-error") != "true"
    assert step.get("continue-on-error") != "true"
    assert "max_attempts=2" in run
    assert "for attempt in 1 2" in run
    assert "retrying once after 10 seconds" in run
    assert "sleep 10" in run
    assert "Darwin native smoke failed on both attempts" in run
    command = "./tools/e2e/verify_chunked_streaming_native_e2e.sh --profile smoke"
    assert run.count(command) == 1
    assert run.rstrip().endswith("exit 1")


def test_install_verify_workflow_avoids_js_actions_on_alpine_arm64_and_uses_bash() -> None:
    """Install verification must stay runnable on Alpine arm64 GitHub containers."""
    workflow = _workflow_data("install-verify.yml")
    assert workflow["on"]["workflow_dispatch"]["inputs"]["ref"]["default"] == ""
    assert workflow["on"]["workflow_dispatch"]["inputs"]["version"]["default"] == ""

    job = workflow["jobs"]["install-verify"]
    steps = {step["name"]: step for step in job["steps"]}
    step_names = [step["name"] for step in job["steps"]]
    assert "Determine JS actions support" in steps
    support_step = steps["Determine JS actions support"]
    assert support_step["env"]["MATRIX_SUPPORTED"] == (
        "${{ !(matrix.target.pkg_manager == 'apk' && "
        "matrix.target.arch == 'aarch64') }}"
    )
    assert support_step["run"] == (
        'echo "supported=${MATRIX_SUPPORTED}" >> "$GITHUB_OUTPUT"\n'
    )
    assert "matrix." not in support_step["run"]

    resolve_step = _step_by_name(
        workflow["jobs"]["resolve-matrix"]["steps"],
        "Select representative matrix entries",
    )
    assert resolve_step["env"]["REQUESTED_VERSION"] == (
        "${{ github.event.inputs.version || '' }}"
    )
    resolve_run = resolve_step["run"]
    assert 'data.get("entries", [])' in resolve_run
    assert '"nginx": e["nginx_version"]' in resolve_run
    assert '"os_type": e["libc"]' in resolve_run
    assert '"amd64": "x86_64"' in resolve_run
    assert '"arm64": "aarch64"' in resolve_run
    assert 'data.get("matrix", [])' not in resolve_run
    assert "from urllib.request import Request, urlopen" in resolve_run
    assert "releases/latest" in resolve_run
    assert "release_assets" in resolve_run
    assert "has_signed_manifest" in resolve_run
    assert "signed_asset_names" in resolve_run
    assert 'parts[1].lstrip("*")' in resolve_run
    assert '"expected_error_category": expected_error_category' in resolve_run
    assert 'in release_assets' in resolve_run
    assert "nginx.org/en/download.html" in resolve_run
    assert "sorted(set(upstream_versions), key=version_tuple)[-1]" in resolve_run
    assert '"variant": "upstream-upper"' in resolve_run
    assert "upstream_in_matrix" not in resolve_run
    assert '"expected_install_success": upstream_in_matrix,' not in resolve_run
    assert '"latest upstream"' in resolve_run

    assert steps["Checkout repository"]["if"] == (
        "${{ steps.js_actions_support.outputs.supported == 'true' }}"
    )
    assert steps["Checkout repository (Alpine arm64 fallback)"]["if"] == (
        "${{ steps.js_actions_support.outputs.supported != 'true' }}"
    )
    assert "git config --global --add safe.directory" in steps[
        "Checkout repository (Alpine arm64 fallback)"
    ]["run"]
    assert steps["Run install script"]["shell"] == "bash"
    validate_step = _step_by_name(
        workflow["jobs"]["install-verify"]["steps"],
        "Validate install outcome against target expectation",
    )
    assert "EXPECTED_ERROR_CATEGORY" in validate_step["env"]
    assert '"${ERROR_CATEGORY}" != "${EXPECTED_ERROR_CATEGORY}"' in validate_step[
        "run"
    ]
    assert steps["Upload verification artifacts"]["if"] == (
        "${{ always() && steps.js_actions_support.outputs.supported == 'true' }}"
    )
    assert steps["Dump verification artifacts"]["if"] == (
        "${{ always() && steps.js_actions_support.outputs.supported != 'true' }}"
    )
    assert "install-stdout.json" in steps["Dump verification artifacts"]["run"]
    assert "GITHUB_STEP_SUMMARY" in steps["Dump verification artifacts"]["run"]
    assert step_names.index("Upload verification artifacts") < step_names.index(
        "Dump verification artifacts"
    )


def test_install_paths_provide_installer_runtime_dependencies() -> None:
    """Installer execution paths must provide awk and release-signature tools."""
    workflow_text = _workflow_text("install-verify.yml")
    assert "apk add --no-cache bash curl gawk gnupg python3" in workflow_text
    assert "apt-get install -y -qq curl gawk gnupg2 python3" in workflow_text

    repo_root = Path(__file__).resolve().parents[4]
    installer = (repo_root / "tools" / "install.sh").read_text(encoding="utf-8")
    assert "bootstrap_system_tool()" in installer
    assert '"/bin/${name}"' in installer
    assert "printf '%s\\n' \"$candidate\"" in installer
    assert '"$stat_bin" -L -f' in installer
    assert '"$stat_bin" -L -c' in installer
    assert 'write_embedded_release_key "$TMP_DIR/release-key.asc"' in installer
    assert 'releases/download/${RELEASE_TAG}/nginx-markdown-for-agents-release.asc' not in installer
    assert 'validate_privileged_destination "$NGINX_PREFIX" "NGINX prefix"' not in installer
    assert (
        'validate_privileged_destination "$NGINX_MODULES_PATH" "NGINX modules path"'
        in installer
    )
    assert (
        'validate_privileged_destination "$NGINX_CONF_PATH" "NGINX configuration"'
        in installer
    )

    key_start = installer.index("-----BEGIN PGP PUBLIC KEY BLOCK-----")
    key_end = installer.index("-----END PGP PUBLIC KEY BLOCK-----", key_start)
    embedded_key = installer[key_start : key_end + len("-----END PGP PUBLIC KEY BLOCK-----")]
    packaging_key = (
        repo_root / "packaging" / "nginx-markdown-for-agents-release.asc"
    ).read_text(encoding="utf-8").rstrip("\n")
    assert embedded_key == packaging_key

    example = (
        repo_root / "tools" / "build_release" / "Dockerfile.install-example"
    ).read_text(encoding="utf-8")
    assert "    gawk \\\n" in example
    assert "    gnupg \\\n" in example

    workflow_test = (repo_root / "tools" / "test_install_workflow.sh").read_text(
        encoding="utf-8"
    )
    assert "apt-get install -y --no-install-recommends curl gawk python3" in workflow_test


def test_build_git_bootstrap_retries_transient_appstream_errors(
    tmp_path: Path,
) -> None:
    import os

    steps = _workflow_data("release-packages.yml")["jobs"]["build"]["steps"]
    step_names = [step.get("name") for step in steps]
    assert step_names.index("Bootstrap Git for checkout") < step_names.index("Checkout")
    assert step_names.index("Checkout") < step_names.index("Install build dependencies")
    bootstrap = _step_by_name(steps, "Bootstrap Git for checkout")["run"]
    assert 'if [[ "${install_output}" != *"repomd.xml parser error"* ]]; then' in bootstrap
    assert 'if [[ "${attempt}" == 3 ]]; then' in bootstrap

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    dnf = fake_bin / "dnf"
    dnf.write_text(
        """#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "$DNF_CALL_LOG"
if [[ "${1:-}" == "clean" ]]; then
    exit 0
fi
attempts=0
if [[ -f "$INSTALL_COUNT_FILE" ]]; then
    read -r attempts < "$INSTALL_COUNT_FILE"
fi
attempts=$((attempts + 1))
printf '%s\\n' "$attempts" > "$INSTALL_COUNT_FILE"
if (( attempts < 3 )); then
    printf '%s\\n' "$DNF_FAILURE_MESSAGE" >&2
    exit 19
fi
printf '%s\\n' "git installed"
""",
        encoding="utf-8",
    )
    dnf.chmod(0o755)
    sleep = fake_bin / "sleep"
    sleep.write_text(
        "#!/usr/bin/env bash\nprintf '%s\\n' \"$*\" >> \"$SLEEP_CALL_LOG\"\n",
        encoding="utf-8",
    )
    sleep.chmod(0o755)

    count_file = tmp_path / "install-count"
    dnf_log = tmp_path / "dnf-calls"
    sleep_log = tmp_path / "sleep-calls"
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}{os.pathsep}{env.get('PATH', '')}",
            "DNF_CALL_LOG": str(dnf_log),
            "INSTALL_COUNT_FILE": str(count_file),
            "DNF_FAILURE_MESSAGE": (
                "repomd.xml parser error: Parse error at line: 1 "
                "(Document is empty)"
            ),
            "SLEEP_CALL_LOG": str(sleep_log),
        }
    )
    result = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", bootstrap],
        capture_output=True,
        check=False,
        env=env,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert int(count_file.read_text(encoding="utf-8")) == 3
    calls = dnf_log.read_text(encoding="utf-8").splitlines()
    assert calls == [
        "clean all",
        "install -y git",
        "clean all",
        "install -y git",
        "clean all",
        "install -y git",
    ]
    assert sleep_log.read_text(encoding="utf-8").splitlines() == ["10", "20"]
    assert "git installed" in result.stdout


def test_release_build_bundles_pinned_brotli_decoder() -> None:
    """Official Linux builds must bundle the fixed Brotli decoder.

    AlmaLinux 9 and Alpine 3.20 carry no fixed Brotli package for
    CVE-2026-111497, so a dynamic link would ship the vulnerable host copy
    to those targets.
    """
    text = _workflow_text("release-packages.yml")
    repo_root = Path(__file__).resolve().parents[4]
    checksums = (repo_root / "packaging" / "checksums.sha256").read_text(
        encoding="utf-8"
    )
    versions = re.findall(r"^\S+\s+brotli-(\S+)$", checksums, re.MULTILINE)
    assert versions, "packaging/checksums.sha256 must pin the Brotli archive"
    assert len(set(versions)) == 1, f"multiple Brotli pins: {versions}"
    brotli_version = versions[0]

    script = (
        repo_root / "packaging" / "scripts" / "build-brotli-static.sh"
    ).read_text(encoding="utf-8")
    assert f'VERSION="{brotli_version}"' in script

    workflow = _workflow_data("release-packages.yml")
    steps = workflow["jobs"]["build"]["steps"]
    install = _step_by_name(steps, "Install build dependencies")["run"]
    assert "bash tools/ci/retry_transient.sh -- bash -e -c" in install
    assert install.index("dnf clean all") < install.index("dnf install -y")
    assert re.search(r"^\s+cmake \\$", install, re.MULTILINE) is not None
    assert "brotli-devel" not in install
    assert "./packaging/scripts/build-brotli-static.sh" in text
    assert "PKG_CONFIG_PATH: /usr/local/lib/pkgconfig" in text
    assert (
        '--with-ld-opt="-Wl,--exclude-libs,'
        'libbrotlidec.a:libbrotlicommon.a"' in text
    )
    # The ALL form would also hide the Rust FFI exports the gate verifies.
    assert "--exclude-libs,ALL" not in text
    assert "NEEDED.*libbrotli(dec|common)" in text
    assert '$5 == "LOCAL"' in text


def test_release_dockerfiles_bundle_pinned_brotli_decoder() -> None:
    """The local release image paths must bundle the decoder too."""
    repo_root = Path(__file__).resolve().parents[4]
    for name in ("Dockerfile.glibc", "Dockerfile.musl"):
        dockerfile = (
            repo_root / "tools" / "build_release" / name
        ).read_text(encoding="utf-8")
        assert (
            "COPY packaging/scripts/build-brotli-static.sh "
            "/src/packaging/scripts/build-brotli-static.sh" in dockerfile
        ), name
        assert "/src/packaging/scripts/build-brotli-static.sh\n" in dockerfile, name
        assert "PKG_CONFIG_PATH=/usr/local/lib/pkgconfig" in dockerfile, name
        assert (
            "--with-ld-opt=\"-Wl,--exclude-libs,"
            "libbrotlidec.a:libbrotlicommon.a\"" in dockerfile
        ), name
        assert "brotli-devel" not in dockerfile, name
        assert "brotli-dev" not in dockerfile, name


def test_ubuntu_native_build_embeds_the_release_identity() -> None:
    """A published distro artifact must not carry the development identity."""
    workflow = _workflow_data("release-packages.yml")
    steps = workflow["jobs"]["ubuntu-native"]["steps"]
    build = _step_by_name(steps, "Build module against the Ubuntu NGINX package")
    assert "--release" in build["run"]

    repo_root = Path(__file__).resolve().parents[4]
    script = (
        repo_root / "packaging" / "scripts" / "build-ubuntu-native-module.sh"
    ).read_text(encoding="utf-8")
    for variable in (
        "NGX_MARKDOWN_BUILD_KIND=release",
        "NGX_MARKDOWN_SOURCE_SHA",
        "NGX_MARKDOWN_RUST_VERSION",
        "NGX_MARKDOWN_FEATURE_MANIFEST_DIGEST",
    ):
        assert variable in script, variable


def test_ubuntu_native_build_requires_a_dynamic_decoder() -> None:
    """A missing decoder must fail the build, not degrade the artifact."""
    repo_root = Path(__file__).resolve().parents[4]
    script = (
        repo_root / "packaging" / "scripts" / "build-ubuntu-native-module.sh"
    ).read_text(encoding="utf-8")
    assert "export NGX_MARKDOWN_BROTLI_STREAMING=on" in script
    assert "BROTLI_LINKAGE" in script
    assert "refusing a degraded release artifact" in script

    # The decoder entry point lives in libbrotlidec.  A module that links only
    # libbrotlicommon cannot decode.  Read the predicate that actually runs:
    # a commented-out or copied line elsewhere in the script must not satisfy
    # this check.
    active = [
        line.strip()
        for line in script.splitlines()
        if "readelf -d" in line and not line.strip().startswith("#")
    ]
    assert len(active) == 1, f"expected one active readelf check, found {active}"
    predicate = active[0]
    assert "NEEDED.*libbrotlidec\\.so" in predicate
    assert "libbrotlicommon" not in predicate
    assert "libbrotli(dec|common)" not in predicate

    verify = (
        repo_root / "packaging" / "scripts" / "verify-ubuntu-native-module.sh"
    ).read_text(encoding="utf-8")
    assert '"brotli_version"' in verify
    assert '"brotli_linkage"' in verify


def test_ubuntu_package_compares_the_full_libbrotli_version() -> None:
    """Stripping the epoch changes the meaning of the security floor check."""
    text = _workflow_text("release-packages.yml")
    assert "sed 's/^[0-9]*://'" not in text
    assert "BROTLI_MIN_VERSION=\"$(dpkg-query -W -f='${Version}' libbrotli1)\"" in text
    assert 'dpkg --compare-versions "${BROTLI_MIN_VERSION}" ge "${BROTLI_FIXED_FLOOR}"' in text


def test_package_metadata_drops_host_brotli_dependency() -> None:
    """Packages must not require a host Brotli library they no longer link."""
    repo_root = Path(__file__).resolve().parents[4]
    nfpm = (repo_root / "packaging" / "nfpm" / "nfpm.yaml").read_text(
        encoding="utf-8"
    )
    assert "libbrotli1" not in nfpm
    assert '"libbrotli"' not in nfpm

    checksums = (repo_root / "packaging" / "checksums.sha256").read_text(
        encoding="utf-8"
    )
    brotli_sha = re.search(
        r"^([0-9a-f]{64})\s+brotli-1\.2\.1$", checksums, re.MULTILINE
    )
    assert brotli_sha is not None, "checksums must pin brotli-1.2.1"

    formula = (
        repo_root
        / "packaging"
        / "homebrew"
        / "nginx-markdown-module.rb"
    ).read_text(encoding="utf-8")
    # Homebrew rejects arbitrary version floors on depends_on, so the formula
    # vendors the fixed decoder as a resource and links it statically.
    assert 'depends_on "brotli"' not in formula
    assert 'resource "brotli" do' in formula
    assert "brotli/archive/refs/tags/v1.2.1.tar.gz" in formula
    assert f'sha256 "{brotli_sha.group(1)}"' in formula
    # The install flow reads the version from the vendored pkg-config file the
    # link uses, so a downgraded resource cannot install silently.
    assert "lib/pkgconfig/libbrotlidec.pc" in formula
    assert 'Version.new(brotli_version) < Version.new("1.2.1")' in formula
    assert 'refute_match "libbrotlidec"' in formula


_FAKE_NGINX = """#!/usr/bin/env bash
# Stand-in for the nginx.org binary: records every call.
printf '%s\\n' "$*" >>"${FAKE_LOG}"
case "$*" in
    -v) echo 'nginx version: nginx/1.30.6' >&2 ;;
    -V) echo 'configure arguments: --with-compat' >&2 ;;
    *-t) ;;
    *'-s quit') rm -f "${4}/logs/nginx.pid" ;;
    *-s*) ;;
    *) echo 1 >"${4}/logs/nginx.pid" ;;
esac
exit 0
"""

# The readiness probe succeeds; the first request fails like a reset
# connection, which set -e turns into an early exit.
_FAKE_CURL = """#!/usr/bin/env bash
case "$*" in
    -fsS*) exit 0 ;;
    *) exit 7 ;;
esac
"""


def test_nginx_org_verifier_cleans_up_after_an_early_exit(tmp_path) -> None:
    """A failed request must not leave the started NGINX or its prefix."""
    repo_root = Path(__file__).resolve().parents[4]
    script = repo_root / "packaging" / "scripts" / "verify-nginx-org-module.sh"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("nginx", _FAKE_NGINX), ("curl", _FAKE_CURL)):
        tool = bin_dir / name
        tool.write_text(body, encoding="utf-8")
        tool.chmod(0o755)
    work = tmp_path / "work"
    work.mkdir()
    module = tmp_path / "module.so"
    module.write_bytes(b"\0")
    log = tmp_path / "nginx-calls.log"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "TMPDIR": str(work),
        "FAKE_LOG": str(log),
    }

    result = subprocess.run(
        [
            "bash",
            str(script),
            "--module",
            str(module),
            "--nginx-version",
            "1.30.6",
            "--arch",
            "amd64",
            "--out",
            str(tmp_path / "ledger.json"),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert result.returncode != 0
    calls = log.read_text(encoding="utf-8").splitlines()
    assert any(call.endswith("-s quit") for call in calls), calls
    assert list(work.iterdir()) == []
    assert not (tmp_path / "ledger.json").exists()


# ---------------------------------------------------------------------------
# Candidate-bound CI compatibility evidence (PR 309, issue 310).
# ---------------------------------------------------------------------------

def _job_steps(workflow: dict, job: str) -> list[dict]:
    return list(workflow["jobs"][job].get("steps", []))


def _job_text(workflow: dict, job: str) -> str:
    return yaml.safe_dump(workflow["jobs"][job], sort_keys=False)


def _needs(workflow: dict, job: str) -> set[str]:
    needs = workflow["jobs"][job].get("needs", [])
    return {needs} if isinstance(needs, str) else set(needs)


def _evidence_uploads(workflow: dict) -> list[tuple[str, dict]]:
    uploads = []
    for job_name, job in workflow["jobs"].items():
        for step in job.get("steps", []):
            name = str((step.get("with") or {}).get("name", ""))
            if str(step.get("uses", "")).startswith("actions/upload-artifact") and (
                name.startswith("compat-evidence-")
            ):
                uploads.append((job_name, step))
    return uploads


def test_release_gate_validates_only_this_runs_staged_ci_records() -> None:
    workflow = _workflow_data("release-packages.yml")
    needs = _needs(workflow, "release-gate")
    assert {
        "smoke-test",
        "ubuntu-native",
        "nginx-org-evidence",
        "official-docker-release-gate",
    } <= needs
    steps = _job_steps(workflow, "release-gate")
    names = [step.get("name") for step in steps]
    download = _step_by_name(steps, "Download CI compatibility evidence")
    stage = _step_by_name(steps, "Stage CI compatibility evidence")
    gates = _step_by_name(steps, "Run release gates")
    assert download["with"]["pattern"] == "compat-evidence-*"
    assert "merge-multiple" not in download["with"]
    assert "stage_compatibility_evidence.py" in stage["run"]
    assert (
        names.index("Download CI compatibility evidence")
        < names.index("Stage CI compatibility evidence")
        < names.index("Run release gates")
    )
    run = gates["run"]
    start = run.index("EVIDENCE_ARGS=(")
    block = run[start : run.index("validate_compatibility_evidence.py", start)]
    unconditional, _, conditional = block.partition("if [[")
    for flag in (
        '--evidence-dir "${RUNNER_TEMP}/compat-evidence"',
        "--require-ci",
        '--candidate-sha "${GITHUB_SHA}"',
        '--workflow-run-url "${RUN_URL}"',
    ):
        assert flag in unconditional, flag
    assert "--require-blocking" in conditional
    assert "--require-blocking" not in unconditional
    condition_line = next(
        line.strip()
        for line in block.splitlines()
        if line.strip().startswith("if [[") and "REQUIRE_BLOCKING_INPUT" in line
    )
    assert condition_line == (
        'if [[ "${METADATA_PHASE}" == "final" '
        '|| "${REQUIRE_BLOCKING_INPUT:-false}" == "true" ]]; then'
    )
    condition_script = "\n".join(
        (
            condition_line,
            '  printf "required\\n"',
            "else",
            '  printf "optional\\n"',
            "fi",
        )
    )
    cases = (
        ("final", "false", "required"),
        ("final", "true", "required"),
        ("candidate", "false", "optional"),
        ("candidate", "true", "required"),
    )
    for metadata_phase, require_blocking, expected in cases:
        result = subprocess.run(
            ["bash", "-c", condition_script],
            check=True,
            capture_output=True,
            env={
                **os.environ,
                "METADATA_PHASE": metadata_phase,
                "REQUIRE_BLOCKING_INPUT": require_blocking,
            },
            text=True,
        )
        assert result.stdout.strip() == expected
    assert "docs/evidence" not in block
    assert gates["env"]["RUN_URL"].endswith("/actions/runs/${{ github.run_id }}")


def test_short_soak_make_target_uses_selected_interpreter() -> None:
    repo_root = Path(__file__).resolve().parents[4]
    result = subprocess.run(
        ["make", "-n", "test-e2e-rust-soak", "SOAK_PYTHON=python3.11"],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
    )
    validator = '"python3.11" tools/release/gates/validate_soak_qualification.py'
    assert f"{validator} --mode fixture" in result.stdout
    assert f"{validator} --mode real" in result.stdout


def test_release_gate_runs_candidate_bound_short_soak_before_validation() -> None:
    workflow = _workflow_data("release-packages.yml")
    steps = _job_steps(workflow, "release-gate")
    names = [step.get("name") for step in steps]
    manifest = _step_by_name(
        steps, "Generate candidate-bound short-soak manifest"
    )
    soak = _step_by_name(
        steps, "Run candidate-bound short-soak qualification"
    )
    reuse_download = _step_by_name(
        steps, "Download reusable qualification handoff"
    )
    reuse_restore = _step_by_name(
        steps, "Restore reusable short-soak evidence"
    )
    inputs = _step_by_name(steps, "Generate candidate-bound release gate inputs")
    ownership = _step_by_name(
        steps, "Restore short-soak runtime artifact ownership"
    )
    upload = _step_by_name(
        steps, "Upload candidate-bound short-soak evidence"
    )
    gates = _step_by_name(steps, "Run release gates")
    # The release identity is a workflow-level literal validated against
    # Cargo.toml by the version consistency and 0.8.x release gates.  This test
    # only proves the soak manifest consumes that same value.
    release_version = workflow["env"]["RELEASE_VERSION"]
    assert "${{" not in str(release_version)

    assert (
        names.index("Generate candidate-bound release gate inputs")
        < names.index("Download canonical benchmark NGINX runtime")
        < names.index("Download reusable qualification handoff")
        < names.index("Restore reusable short-soak evidence")
        < names.index("Generate candidate-bound short-soak manifest")
        < names.index("Run candidate-bound short-soak qualification")
        < names.index("Restore short-soak runtime artifact ownership")
        < names.index("Upload candidate-bound short-soak evidence")
        < names.index("Run release gates")
    )
    assert "--skip-short-soak-manifest" in inputs["run"]
    assert "generate_soak_scenario_manifest.py" in manifest["run"]
    assert manifest["env"]["REUSE_QUALIFICATION"] == (
        "${{ needs.candidate-qualification.outputs.reuse }}"
    )
    assert "steps.restore_reused_soak.outcome" in manifest["env"][
        "REUSED_SOAK_EVIDENCE"
    ]
    assert '"${REUSED_SOAK_EVIDENCE}" == "true"' in manifest["run"]
    assert reuse_download["with"]["name"] == (
        "reusable-release-qualification-${{ github.sha }}"
    )
    assert reuse_download["continue-on-error"] == "true"
    assert "release_qualification_reuse.py restore-soak" in reuse_restore["run"]
    assert reuse_restore["continue-on-error"] == "true"
    assert "steps.restore_reused_soak.outcome" in soak["env"][
        "REUSED_SOAK_EVIDENCE"
    ]
    assert '"${REUSED_SOAK_EVIDENCE}" == "true"' in soak["run"]
    assert '--candidate-sha "${GITHUB_SHA}"' in manifest["run"]
    assert '--version "${RELEASE_VERSION}"' in manifest["run"]
    assert 'git rev-parse HEAD' in manifest["run"]
    assert "make test-e2e-rust-soak SOAK_PYTHON=python3.11" in soak["run"]
    assert 'test -f "${NGINX_BIN}"' in soak["run"]
    assert 'chmod +x "${NGINX_BIN}"' in soak["run"]
    assert 'test -x "${NGINX_BIN}"' in soak["run"]
    assert 'test -f "${MODULE_SO}"' in soak["run"]
    assert "docker run --rm --platform linux/amd64" in soak["run"]
    assert '--volume "${GITHUB_WORKSPACE}:${GITHUB_WORKSPACE}"' in soak["run"]
    assert '--workdir "${GITHUB_WORKSPACE}"' in soak["run"]
    assert "--env GITHUB_WORKSPACE" in soak["run"]
    assert "--env NGINX_BIN" in soak["run"]
    assert "--env MODULE_SO" in soak["run"]
    assert "dnf install -y git make procps-ng python3.11" in soak["run"]
    assert "rpm -q procps-ng python3.11" in soak["run"]
    assert 'python3.11 -c "import tomllib"' in soak["run"]
    assert "--mount type=bind,src=/usr/bin/hey,dst=/usr/bin/hey,readonly" in soak["run"]
    assert "test -x /usr/bin/hey" in soak["run"]
    assert "command -v ps" in soak["run"]
    assert (
        'git config --global --add safe.directory "${GITHUB_WORKSPACE}"'
        in soak["run"]
    )
    assert workflow["jobs"]["build"]["container"] in soak["run"]
    assert soak["env"]["NGINX_BIN"] == (
        "${{ github.workspace }}/module-runtime/nginx"
    )
    assert soak["env"]["MODULE_SO"] == (
        "${{ github.workspace }}/module-runtime/"
        "ngx_http_markdown_filter_module.so"
    )

    assert ownership["if"] == "always()"
    assert 'runtime_dir="${GITHUB_WORKSPACE}/build/soak-runtime"' in ownership[
        "run"
    ]
    assert 'if [[ -d "${runtime_dir}" ]]; then' in ownership["run"]
    assert (
        'sudo chown -R --no-dereference "$(id -u):$(id -g)" -- "${runtime_dir}"'
        in ownership["run"]
    )

    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["if"] == "always()"
    assert upload["with"]["if-no-files-found"] == "warn"
    for path in (
        "artifacts/release/${{ env.RELEASE_VERSION }}/short-soak-scenario-manifest.json",
        "artifacts/release/${{ env.RELEASE_VERSION }}/soak-qualification-record.json",
        "build/soak-runtime",
    ):
        assert path in upload["with"]["path"]
    container_checks, container_end, host_checks = gates["run"].partition(
        "\nCONTAINER_SCRIPT\n"
    )
    assert container_end
    assert "validate_soak_qualification.py" not in container_checks
    _, validator, soak_command = host_checks.partition(
        "python3 tools/release/gates/validate_soak_qualification.py"
    )
    assert validator
    soak_command = soak_command.split("\npython3 ", 1)[0]
    assert "--mode verify" in soak_command
    assert "--git-head" in soak_command
    assert "--mode real" not in soak_command
    assert (
        '--manifest "artifacts/release/${RELEASE_VERSION}/'
        'short-soak-scenario-manifest.json"'
    ) in gates["run"]
    assert (
        '--record-input "artifacts/release/${RELEASE_VERSION}/'
        'soak-qualification-record.json"'
    ) in gates["run"]
    assert "--env RELEASE_VERSION" in gates["run"]


def test_release_gate_uploads_validated_canonical_performance_evidence() -> None:
    steps = _job_steps(_workflow_data("release-packages.yml"), "release-gate")
    upload = _step_by_name(steps, "Upload canonical performance evidence")
    gates = _step_by_name(steps, "Run release gates")
    assert steps.index(gates) < steps.index(upload)
    container, boundary, host = gates["run"].partition("\nCONTAINER_SCRIPT\n")
    assert boundary
    assert '--env "PERF_EVIDENCE_OWNER=$(id -u):$(id -g)"' in container
    handoff = (
        'chown --no-dereference -- "${PERF_EVIDENCE_OWNER}" \\\n'
        '  perf/reports/module-candidate.json'
    )
    assert container.index("make release-perf-evidence-blocking") < container.index(handoff)
    assert "test -r perf/reports/module-candidate.json" in host
    assert "if" not in upload  # Default to success so stale files are never uploaded.
    assert upload["with"]["name"] == (
        "release-performance-${{ github.sha }}-${{ github.run_attempt }}"
    )
    assert upload["with"]["path"].splitlines() == [
        "perf/reports/module-candidate-raw.json",
        "perf/reports/module-candidate-raw-probes/",
        "perf/reports/module-candidate.json",
        "perf/reports/module-candidate-r*",
        "perf/reports/module-reference*",
        "perf/reports/paired-comparison.json",
        "perf/reports/paired-environment.txt",
        "perf/reports/evidence-hey.json",
    ]
    assert upload["with"]["if-no-files-found"] == "error"


def test_release_qualification_reuse_is_sha_bound_and_fails_back_to_long_checks() -> None:
    workflow = _workflow_data("release-packages.yml")
    jobs = workflow["jobs"]
    candidate = jobs["candidate-qualification"]
    candidate_steps = candidate["steps"]
    find = _step_by_name(candidate_steps, "Find reusable qualification run")
    download = _step_by_name(candidate_steps, "Download reusable qualification bundle")
    verify = _step_by_name(candidate_steps, "Verify reusable qualification evidence")
    upload = _step_by_name(candidate_steps, "Upload verified qualification handoff")
    decision = _step_by_name(candidate_steps, "Decide whether qualification reuse is safe")

    assert candidate["permissions"] == {"actions": "read", "contents": "read"}
    assert candidate["outputs"]["reuse"] == "${{ steps.decision.outputs.reuse }}"
    assert "release_qualification_reuse.py discover" in find["run"]
    assert download["uses"].startswith("actions/download-artifact@")
    assert download["with"]["run-id"] == "${{ steps.find.outputs.run_id }}"
    assert download["with"]["github-token"] == "${{ github.token }}"
    assert download["continue-on-error"] == "true"
    assert "release_qualification_reuse.py verify" in verify["run"]
    assert "validate_fuzz_qualification.py" in verify["run"]
    assert "--mode fixture" in verify["run"]
    assert "validate_soak_qualification.py" in verify["run"]
    assert "--mode verify --git-head" in verify["run"]
    assert '--candidate-sha "${CANDIDATE_SHA}"' in verify["run"]
    assert decision["env"]["UPLOAD_OUTCOME"] == "${{ steps.upload.outcome }}"
    assert "reuse=false" in decision["run"]
    assert upload["with"]["retention-days"] == "1"
    assert "${{ github.sha }}" in upload["with"]["name"]

    source_steps = _job_steps(workflow, "release-gate")
    source_bundle = _step_by_name(
        source_steps, "Create reusable release qualification bundle"
    )
    source_upload = _step_by_name(
        source_steps, "Upload reusable release qualification bundle"
    )
    assert "inputs.require_blocking" in source_bundle["if"]
    assert "inputs.final_metadata" in source_bundle["if"]
    assert "github.ref_type == 'branch'" in source_bundle["if"]
    assert "github.workflow_sha" in str(source_bundle["env"])
    assert "github.ref_type == 'branch'" in source_upload["if"]
    assert source_upload["with"]["retention-days"] == "90"
    assert "${{ github.run_attempt }}" in source_upload["with"]["name"]

    for job_name in ("release-gate", "fuzz-qualification"):
        assert "candidate-qualification" in jobs[job_name]["needs"]
    fuzz_steps = _job_steps(workflow, "fuzz-qualification")
    fuzz_inputs = _step_by_name(
        fuzz_steps, "Generate candidate-bound release gate inputs"
    )
    assert "--skip-short-soak-manifest" not in fuzz_inputs["run"]
    for step_name in (
        "Install pinned Rust toolchain for fuzz qualification",
        "Run fuzz qualification",
    ):
        step = _step_by_name(fuzz_steps, step_name)
        assert step["env"]["REUSE_QUALIFICATION"] == (
            "${{ needs.candidate-qualification.outputs.reuse }}"
        )
        assert "steps.restore_reused_fuzz.outcome" in step["env"][
            "REUSED_FUZZ_EVIDENCE"
        ]
        assert '"${REUSED_FUZZ_EVIDENCE}" == "true"' in step["run"]


def test_require_blocking_dispatch_input_is_routed_through_env() -> None:
    workflow = _workflow_data("release-packages.yml")
    spec = workflow["on"]["workflow_dispatch"]["inputs"]["require_blocking"]
    assert spec["type"] == "boolean"
    assert spec["default"] == "false"
    assert "tag push runs always enable it" in spec["description"].lower()
    gates = _step_by_name(_job_steps(workflow, "release-gate"), "Run release gates")
    assert gates["env"]["REQUIRE_BLOCKING_INPUT"] == "${{ inputs.require_blocking }}"
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            assert "${{ inputs.require_blocking" not in str(step.get("run", ""))


def test_nginx_org_evidence_job_produces_bound_ci_records() -> None:
    workflow = _workflow_data("release-packages.yml")
    job = workflow["jobs"]["nginx-org-evidence"]
    assert {"prepare", "build", "musl-build"} <= _needs(workflow, "nginx-org-evidence")
    assert job["permissions"] == {"contents": "read"}
    text = _job_text(workflow, "nginx-org-evidence")
    assert "secrets." not in text
    assert "nginx_org_evidence_matrix" in job["strategy"]["matrix"]["include"]
    runs = "\n".join(str(step.get("run", "")) for step in job["steps"])
    assert "verify-nginx-org-module.sh" in runs
    assert "record_nginx_org_evidence.py" in runs
    for flag in (
        "ci:release-packages/nginx-org-evidence",
        '--source-sha "${CANDIDATE_SHA}"',
        '--workflow-run-url "${RUN_URL}"',
        "--execution native",
    ):
        assert flag in runs, flag
    upload = [s for j, s in _evidence_uploads(workflow) if j == "nginx-org-evidence"]
    assert len(upload) == 1
    name = upload[0]["with"]["name"]
    assert name.startswith("compat-evidence-nginx-org-")
    assert "matrix.libc" in name
    assert "matrix.arch" in name
    assert "matrix.nginx_version" in name


def test_ubuntu_record_has_a_unique_name_and_its_own_artifact() -> None:
    workflow = _workflow_data("release-packages.yml")
    steps = _job_steps(workflow, "ubuntu-native")
    record = _step_by_name(steps, "Write compatibility evidence record")["run"]
    assert (
        '--out "dist/compat-evidence/ubuntu-${suite_slug}-'
        '${MATRIX_NGINX_VERSION}-${MATRIX_ARCH}.json"'
    ) in record
    package = _step_by_name(steps, "Upload Ubuntu-native package")
    assert ".json" not in package["with"]["path"]
    evidence = _step_by_name(steps, "Upload Ubuntu-native compatibility evidence")
    assert evidence["with"]["name"].startswith("compat-evidence-ubuntu-")


def test_smoke_test_writes_package_row_evidence_when_selected() -> None:
    workflow = _workflow_data("release-packages.yml")
    steps = _job_steps(workflow, "smoke-test")
    step = _step_by_name(steps, "Write nginx.org package-row evidence")
    assert step["if"] == "matrix.evidence_distro != ''"
    assert '--distro "${EVIDENCE_DISTRO}"' in step["run"]
    assert "verify-nginx-org-module.sh" in step["run"]
    assert "dnf install -y python3 python3.11 binutils" in step["run"]
    assert "python3.11 tools/release/matrix/record_nginx_org_evidence.py" in step["run"]
    upload = _step_by_name(steps, "Upload nginx.org package-row evidence")
    assert upload["if"] == "matrix.evidence_distro != ''"
    assert upload["with"]["name"].startswith("compat-evidence-pkg-")


def test_every_evidence_upload_name_carries_its_matrix_identity() -> None:
    expected = {
        ("release-packages.yml", "nginx-org-evidence"): (
            "matrix.nginx_version", "matrix.libc", "matrix.arch"
        ),
        ("release-packages.yml", "ubuntu-native"): (
            "matrix.os", "matrix.nginx_version", "matrix.arch"
        ),
        ("release-packages.yml", "smoke-test"): (
            "matrix.evidence_distro", "matrix.nginx_version", "matrix.arch"
        ),
        ("official-nginx-docker.yml", "build-and-verify"): (
            "matrix.nginx_version", "matrix.os", "matrix.libc", "matrix.arch"
        ),
    }
    seen = set()
    for workflow_name in ("release-packages.yml", "official-nginx-docker.yml"):
        for job, step in _evidence_uploads(_workflow_data(workflow_name)):
            keys = expected[(workflow_name, job)]
            for key in keys:
                assert key in step["with"]["name"], (workflow_name, job, key)
            assert step["with"]["if-no-files-found"] == "error"
            seen.add((workflow_name, job))
    assert seen == set(expected)


def _execute_prepare(tmp_path, matrix_document=None) -> subprocess.CompletedProcess:
    repo_root = Path(__file__).resolve().parents[4]
    workflow = _workflow_data("release-packages.yml")
    resolve = [s for s in _job_steps(workflow, "prepare") if s.get("id") == "resolve"][0]
    script = resolve["run"]
    if matrix_document is not None:
        matrix_path = tmp_path / "release-matrix.json"
        matrix_path.write_text(json.dumps(matrix_document), encoding="utf-8")
        matrix_open = 'with open("tools/release-matrix.json", "r") as f:'
        assert matrix_open in script
        script = script.replace(
            matrix_open,
            f"with open({str(matrix_path)!r}, \"r\") as f:",
            1,
        )
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "GITHUB_OUTPUT": str(output),
        "RELEASE_VERSION": "0.9.4",
        "PYTHONPATH": str(repo_root),
    }
    result = subprocess.run(
        ["bash", "-c", script],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result


def _run_prepare(tmp_path) -> dict[str, str]:
    result = _execute_prepare(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    output = tmp_path / "github_output"
    values = dict(
        line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines()
    )
    return {key: json.loads(value) for key, value in values.items() if key.endswith("matrix")}


def _blocking_release_rows() -> list[dict[str, str]]:
    repo_root = Path(__file__).resolve().parents[4]
    matrix = json.loads((repo_root / "tools" / "release-matrix.json").read_text())
    return [row for row in matrix["entries"] if row.get("release_blocking") is True]


def _filter_blocking_rows(
    rows: list[dict[str, str]],
    *,
    source: str | None = None,
    artifact_types: set[str] | None = None,
) -> list[dict[str, str]]:
    return [
        row
        for row in rows
        if (source is None or row.get("source") == source)
        and (
            artifact_types is None
            or row.get("artifact_type") in artifact_types
        )
    ]


def _target_keys(
    rows: list[dict[str, str]], fields: tuple[str, ...]
) -> set[tuple[str, ...]]:
    return {tuple(row[field] for field in fields) for row in rows}


def _evidence_artifact_names(
    module_legs: list[dict[str, str]],
    package_legs: list[dict[str, str]],
    ubuntu_legs: list[dict[str, str]],
) -> list[str]:
    return (
        [
            f"nginx.org-{entry['nginx_version']}-{entry['libc']}-{entry['arch']}.json"
            for entry in module_legs
        ]
        + [
            f"nginx.org-{entry['nginx_version']}-{entry['evidence_distro']}-{entry['arch']}.json"
            for entry in package_legs
        ]
        + [
            f"ubuntu-{entry['suite'].replace('.', '')}-{entry['nginx_version']}-{entry['arch']}.json"
            for entry in ubuntu_legs
        ]
    )


def test_prepare_emits_one_evidence_leg_per_feasible_blocking_row(tmp_path) -> None:
    matrices = _run_prepare(tmp_path)
    module_legs = matrices["nginx_org_evidence_matrix"]
    package_legs = [e for e in matrices["smoke_matrix"] if e["evidence_distro"]]
    ubuntu_legs = matrices["ubuntu_matrix"]
    blocking = _blocking_release_rows()
    module_rows = _filter_blocking_rows(
        blocking, source="nginx.org", artifact_types={"dynamic-module"}
    )
    package_rows = _filter_blocking_rows(
        blocking,
        source="nginx.org",
        artifact_types={"rpm-package", "deb-package"},
    )
    ubuntu_rows = _filter_blocking_rows(
        blocking, source="ubuntu-default-repo"
    )
    containers = _filter_blocking_rows(
        blocking, artifact_types={"docker-image"}
    )
    assert len(module_legs) == len(module_rows)
    assert len(package_legs) == len(package_rows)
    assert len(ubuntu_legs) == len(ubuntu_rows)
    module_fields = ("nginx_version", "libc", "arch")
    assert _target_keys(module_legs, module_fields) == _target_keys(
        module_rows, module_fields
    )
    candidate_package_targets = {
        (version, arch)
        for version in ("1.30.7", "1.31.9")
        for arch in ("amd64", "arm64")
    }
    assert candidate_package_targets <= _target_keys(
        matrices["package_matrix"], ("nginx_version", "arch")
    )
    assert candidate_package_targets <= _target_keys(
        matrices["musl_matrix"], ("nginx_version", "arch")
    )
    smoke_package_targets = {
        (entry["nginx_version"], entry["arch"], entry["format"])
        for entry in matrices["smoke_matrix"]
    }
    assert {
        (version, arch, package_format)
        for version, arch in candidate_package_targets
        for package_format in ("deb", "rpm")
    } <= smoke_package_targets
    assert {
        (entry["suite"], entry["image"])
        for entry in ubuntu_legs
    } == {
        (
            "24.04",
            "docker.io/library/ubuntu@sha256:"
            "fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852",
        ),
        (
            "26.04",
            "docker.io/library/ubuntu@sha256:"
            "6a06111c3b0a8600feadb270aec771dc239bf407b25625f93f44ab00e11f4d3c",
        ),
    }
    assert (
        _workflow_data("release-packages.yml")["jobs"]["ubuntu-native"]["container"]
        == "${{ matrix.image }}"
    )
    names = _evidence_artifact_names(module_legs, package_legs, ubuntu_legs)
    assert len(names) == len(set(names))

    # Container rows are produced by the official NGINX Docker workflow.
    assert len(blocking) == len(names) + len(containers)
    assert len(containers) == 4


def test_prepare_fails_when_ubuntu_suite_has_no_pinned_builder_image(tmp_path) -> None:
    repo_root = Path(__file__).resolve().parents[4]
    matrix = json.loads((repo_root / "tools" / "release-matrix.json").read_text())
    ubuntu_row = next(
        entry
        for entry in matrix["entries"]
        if entry.get("source") == "ubuntu-default-repo"
        and entry.get("artifact_type") == "deb-package"
    )
    ubuntu_row["os"] = "ubuntu-25.04"

    result = _execute_prepare(tmp_path, matrix)

    assert result.returncode != 0
    assert "no pinned Ubuntu builder image for suite 25.04" in result.stdout


def _dag_has_cycle(workflow: dict) -> bool:
    graph = {name: _needs(workflow, name) for name in workflow["jobs"]}
    state: dict[str, int] = {}

    def visit(node: str) -> bool:
        if state.get(node) == 1:
            return True
        if state.get(node) == 2:
            return False
        state[node] = 1
        if any(visit(dep) for dep in graph.get(node, ())):
            return True
        state[node] = 2
        return False

    return any(visit(node) for node in graph)


def _ancestors(workflow: dict, job: str) -> set[str]:
    seen: set[str] = set()
    pending = list(_needs(workflow, job))
    while pending:
        node = pending.pop()
        if node not in seen:
            seen.add(node)
            pending.extend(_needs(workflow, node))
    return seen


def test_container_evidence_producer_runs_before_the_release_gate() -> None:
    """The container producer feeds release-gate, so it cannot depend on it."""
    workflow = _workflow_data("release-packages.yml")
    assert not _dag_has_cycle(workflow)
    assert "release-gate" not in _ancestors(workflow, "official-docker-release-gate")
    assert "official-docker-release-gate" in _ancestors(workflow, "release-gate")
    # Publication still waits for both gates.
    publish = _ancestors(workflow, "publish")
    assert {"release-gate", "official-docker-release-gate"} <= publish
    official = _workflow_data("official-nginx-docker.yml")
    steps = official["jobs"]["build-and-verify"]["steps"]
    evidence = _step_by_name(steps, "Write container compatibility evidence")["run"]
    assert "record_container_evidence.py" in evidence
    assert '--image-digest "${IMAGE_DIGEST}"' in evidence
    assert '--built-image-id "${built_image_id}"' in evidence
    assert '--source-sha "${MODULE_SHA}"' in evidence
    assert '--workflow-run-url "${RUN_URL}"' in evidence
    assert "verify-nginx-org-module.sh" in evidence


def test_official_docker_workflow_call_binds_module_sha_to_caller() -> None:
    official = _workflow_data("official-nginx-docker.yml")
    steps = official["jobs"]["build-and-verify"]["steps"]
    checkout = _step_by_name(steps, "Checkout repository")["with"]
    source = _step_by_name(steps, "Resolve source clone target")["run"]

    assert checkout["repository"] == (
        "${{ github.event.pull_request.head.repo.full_name || github.repository }}"
    )
    assert checkout["ref"] == (
        "${{ inputs.module_sha || github.event.pull_request.head.sha || github.sha }}"
    )
    assert '"${CALLER_MODULE_SHA}" != "${DEFAULT_SHA}"' in source
    assert "workflow_call module_sha must match the caller workflow SHA" in source
    caller = _workflow_data("release-packages.yml")["jobs"][
        "official-docker-release-gate"
    ]
    assert caller["with"]["module_sha"] == "${{ github.sha }}"


def test_official_docker_build_retries_only_through_the_helper() -> None:
    official = _workflow_data("official-nginx-docker.yml")
    steps = official["jobs"]["build-and-verify"]["steps"]
    build = _step_by_name(steps, "Build from source on official nginx base")
    assert "uses" not in build
    assert "bash tools/ci/retry_transient.sh -- docker buildx build" in build["run"]
    assert '--label "org.opencontainers.image.revision=${MODULE_SHA}"' in build["run"]
    assert '--build-arg "NGINX_IMAGE=${BASE_NAME}@${BASE_DIGEST}"' in build["run"]
    # The functional check and the verifier are never retried.
    verify = _step_by_name(steps, "Verify runtime behavior")
    assert "retry_transient" not in verify["run"]


def test_retry_helper_never_wraps_verifiers_or_tests() -> None:
    forbidden = (
        "verify-nginx-org-module.sh",
        "verify_official_nginx_docker.sh",
        "smoke-test-basic.sh",
        "pytest",
        "make test",
        "cargo test",
        "cargo build",
    )
    for name in ("release-packages.yml", "official-nginx-docker.yml", "ci.yml"):
        for line in _workflow_text(name).splitlines():
            if "retry_transient.sh --" not in line:
                continue
            wrapped = line.split("retry_transient.sh --", 1)[1]
            for word in forbidden:
                assert word not in wrapped, (name, line.strip())


def test_ubuntu_package_lifecycle_invokes_upgrade_script() -> None:
    """Every native package leg must run the Ubuntu upgrade lifecycle script."""
    workflow = _workflow_data("release-packages.yml")
    step = _step_by_name(
        _job_steps(workflow, "ubuntu-native"),
        "Install and remove the Ubuntu-native package",
    )
    assert step["env"]["PACKAGE_TEST_ALLOW_SYSTEM_MUTATION"] == "1"
    assert "bash packaging/tests/test_ubuntu_native_upgrade.sh" in step["run"]
    assert '--deb "dist/${DEB_FILENAME}"' in step["run"]


def test_ubuntu_http_contracts_block_evidence_creation() -> None:
    """Native HTTP responses must pass before a compatibility record is written."""
    steps = _job_steps(_workflow_data("release-packages.yml"), "ubuntu-native")
    http = _step_by_name(steps, "Verify Ubuntu-native HTTP contracts")
    evidence = _step_by_name(steps, "Write compatibility evidence record")
    assert steps.index(http) < steps.index(evidence)
    assert str(http.get("continue-on-error", "false")).lower() == "false"
    assert " ".join(evidence.get("if", "success()").split()) in {
        "success()", "${{ success() }}",
    }
    for scenario in (
        "encoding-chain", "brotli-streaming", "conditional-requests",
        "representation-validator-e2e",
    ):
        assert scenario in http["run"]
    assert "runuser -u nobody" in http["run"]
    assert "ln -s /usr/sbin/nginx" in http["run"]
    assert "--profile full --timeout 60" in http["run"]
    report = _step_by_name(steps, "Upload Ubuntu-native HTTP reports")
    assert report["with"]["if-no-files-found"] == "error"


def test_glibc_verification_host_is_the_build_baseline_image() -> None:
    """The glibc host must stay the pinned build image (oldest supported glibc).

    The official nginx:1.24.0 image is Debian 11 (glibc 2.31), which cannot
    load a module built on AlmaLinux 9, so the host must not drift from the
    build container when that digest is bumped.
    """
    workflow = _workflow_data("release-packages.yml")
    build_image = workflow["jobs"]["build"]["container"]
    assert build_image.startswith("almalinux@sha256:")
    host = _step_by_name(
        _job_steps(workflow, "nginx-org-evidence"),
        "Start the nginx.org verification host",
    )["run"]
    assert f'image="{build_image}"' in host
    assert 'image="nginx:${NGINX_VERSION}-alpine"' in host


def test_weekly_soak_cbindgen_receives_crate_directory() -> None:
    """The soak cbindgen call must name the crate directory as its input.

    The pinned cbindgen 0.29.4 locates Cargo.toml through its positional
    crate-directory input (it has no --manifest-path flag).  Without that
    input it falls back to the repository-root Cargo.toml, which does not
    exist, and the build step fails before the FFI header is generated.
    """
    job = _workflow_data("weekly-observation.yml")["jobs"]["weekly-soak"]
    run = _step_by_name(job["steps"], "Build module-enabled NGINX")["run"]
    lines = run.splitlines()
    start = next(i for i, line in enumerate(lines) if "cbindgen --quiet" in line)
    # Rebuild only the shell command continued by trailing backslashes.  A
    # line without one ends the command, so a crate dir split onto its own
    # line cannot pass as an argument after --output.
    parts = []
    for line in lines[start:]:
        part = line.strip()
        parts.append(part)
        if not part.endswith("\\"):
            break
    else:
        raise AssertionError("unterminated cbindgen continuation")
    command = " ".join(part.rstrip("\\").rstrip() for part in parts)
    assert command.startswith(
        "cbindgen --quiet --config components/rust-converter/cbindgen.toml"
    )
    assert "--crate nginx-markdown-converter" in command
    assert "--output components/rust-converter/include/markdown_converter.h" in command
    # Parse the logical command so comments are discarded and shell quoting is
    # resolved.  The crate directory must be a positional argument, not text
    # inside a comment or a substring of an option value.
    args = shlex.split(command, comments=True)
    value_options = {"-c", "--config", "--crate", "--output", "--lang", "--profile"}
    positional = []
    index = 1  # skip the executable
    while index < len(args):
        if args[index] in value_options:
            index += 2
            continue
        if args[index].startswith("-"):
            index += 1
            continue
        positional.append(args[index])
        index += 1
    assert positional == ["components/rust-converter"], args


def test_package_smoke_checks_compiled_product_version() -> None:
    """The release smoke gate must assert the compiled product version."""
    workflow = _workflow_text("release-packages.yml")
    assert "EXPECTED_PRODUCT_VERSION" in workflow
    assert "components/rust-converter/Cargo.toml" in workflow
    script = (
        Path(__file__).resolve().parents[4]
        / "packaging"
        / "scripts"
        / "smoke-test-basic.sh"
    ).read_text(encoding="utf-8")
    assert 'product_version' in script
    assert "EXPECTED_PRODUCT_VERSION" in script

def test_release_publish_uses_release_notes_when_announcement_absent(tmp_path: Path) -> None:
    """A release tag without an announcement file still publishes notes."""
    publish = _workflow_data("release-packages.yml")["jobs"]["publish"]
    step = _step_by_name(
        publish["steps"], "Resolve release announcement and prerelease flag"
    )
    notes = tmp_path / "docs" / "releases" / "1.0.0-rc.1-release-notes.md"
    notes.parent.mkdir(parents=True)
    notes.write_text("# Release Notes\n", encoding="utf-8")
    output = tmp_path / "github-output"
    env = os.environ | {
        "GITHUB_OUTPUT": str(output),
        "RELEASE_VERSION": "1.0.0-rc.1",
    }
    subprocess.run(
        ["bash", "-c", step["run"]],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "path=docs/releases/1.0.0-rc.1-release-notes.md" in output.read_text(
        encoding="utf-8"
    )

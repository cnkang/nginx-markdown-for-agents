"""Regression guards for CI workflow trigger coverage.

These tests ensure corpus benchmark automation keeps running when benchmark
tooling under tools/corpus changes.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
import json
import re
import subprocess
from pathlib import Path

import yaml

# The benchmark container receives no GITHUB_WORKSPACE and mounts the
# checkout at /workspace, so its candidate binding is pinned to this exact
# supported form; any other form (including repository-selection arguments)
# must fail the guard.
CANDIDATE_SHA_BINDING = 'CANDIDATE_SHA="$(git -c safe.directory=/workspace rev-parse HEAD)"'
BENCHMARK_CONTAINER_MARKER = "bash -se <<'CONTAINER_SCRIPT'"
BENCHMARK_SCRIPT = "tools/perf/run_module_benchmark.sh"

# GitHub Actions references must pin a full commit SHA because version tags
# remain mutable between runs.  The guard checks the pin shape instead of one
# literal SHA so a dependency bump does not invalidate the release gate.
SHA_PINNED_ACTION_RE = re.compile(r"[^@\s]+@[0-9a-f]{40}")


def _benchmark_container_script(workflow: str) -> str:
    """The heredoc block of the benchmark container step."""
    start = workflow.index(BENCHMARK_CONTAINER_MARKER)
    end = workflow.index("CONTAINER_SCRIPT", start + len(BENCHMARK_CONTAINER_MARKER))
    return workflow[start:end]


def _ci_workflow_text() -> str:
    repo_root = Path(__file__).resolve().parents[3]
    ci_path = repo_root / ".github" / "workflows" / "ci.yml"
    return ci_path.read_text(encoding="utf-8")


def _ci_workflow_data() -> dict[str, object]:
    """Load ci.yml without YAML 1.1 coercing the on key to True."""
    # BaseLoader keeps workflow keys and path values as strings.  The fallback
    # also makes the assertion explicit if a different YAML loader is used.
    data = yaml.load(_ci_workflow_text(), Loader=yaml.BaseLoader)  # noqa: S506
    return data


def _requirement_version(repo_root: Path, filename: str, package: str) -> str:
    """Return the exact pin for ``package`` from a requirements file."""
    requirement_file = repo_root / filename
    prefix = f"{package}=="
    for line in requirement_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.lower().startswith(prefix.lower()):
            return stripped.split("==", 1)[1].strip()
    raise AssertionError(f"{package} is not pinned in {requirement_file}")


def _release_gate_step(repo_root: Path, name: str) -> dict[str, object]:
    """Return one named step from the release packages release-gate job."""
    workflow = yaml.safe_load(
        (repo_root / ".github" / "workflows" / "release-packages.yml").read_text(
            encoding="utf-8"
        )
    )
    steps = workflow["jobs"]["release-gate"]["steps"]
    return next(item for item in steps if item.get("name") == name)


def _workflow_trigger_paths(workflow: dict[str, object], event: str) -> set[str]:
    """Return paths for one top-level pull_request or push trigger."""
    triggers = workflow.get("on", workflow.get(True))
    assert isinstance(triggers, dict)
    trigger = triggers[event]
    assert isinstance(trigger, dict)
    paths = trigger["paths"]
    assert isinstance(paths, list)
    return set(paths)


def _filter_covers_trigger(filter_pattern: str, trigger_pattern: str) -> bool:
    """Return whether a top-level trigger pattern covers an internal filter."""
    if trigger_pattern == "**" or filter_pattern == trigger_pattern:
        return True
    if filter_pattern.endswith("/**") and trigger_pattern.endswith("/**"):
        filter_root = filter_pattern[:-3].rstrip("/")
        trigger_root = trigger_pattern[:-3].rstrip("/")
        return filter_root == trigger_root or filter_root.startswith(
            f"{trigger_root}/"
        )
    return fnmatchcase(filter_pattern, trigger_pattern)


def test_top_level_paths_cover_all_internal_change_filters() -> None:
    """Every paths-filter pattern must be reachable from both CI triggers."""
    workflow = _ci_workflow_data()
    triggers = {
        "pull_request": _workflow_trigger_paths(workflow, "pull_request"),
        "push": _workflow_trigger_paths(workflow, "push"),
    }
    changes_steps = workflow["jobs"]["changes"]["steps"]
    filter_step = next(
        step for step in changes_steps if step.get("name") == "Filter changed paths"
    )
    filters = yaml.load(  # noqa: S506
        filter_step["with"]["filters"], Loader=yaml.BaseLoader
    )

    for filter_name, patterns in filters.items():
        for pattern in patterns:
            for event, trigger_paths in triggers.items():
                assert any(
                    _filter_covers_trigger(pattern, trigger)
                    for trigger in trigger_paths
                ), (
                    f"internal filter {filter_name!r} contains {pattern!r}, "
                    f"but {event}.paths cannot trigger it"
                )


def test_performance_requirements_trigger_both_workflow_events() -> None:
    """Perf/release dependency changes must run the top-level CI workflow."""
    workflow = _ci_workflow_data()
    filter_step = next(
        step
        for step in workflow["jobs"]["changes"]["steps"]
        if step.get("name") == "Filter changed paths"
    )
    filters = yaml.load(  # noqa: S506
        filter_step["with"]["filters"], Loader=yaml.BaseLoader
    )
    for path in ("requirements-perf.txt", "requirements-release.txt"):
        for event in ("pull_request", "push"):
            assert path in _workflow_trigger_paths(workflow, event)
        assert path in filters["perf"]


def test_changes_job_exposes_corpus_tools_output() -> None:
    """changes.outputs must include corpus_tools."""
    text = _ci_workflow_text()
    assert "corpus_tools: ${{ steps.filter.outputs.corpus_tools }}" in text


def test_paths_filter_tracks_tools_corpus_tree() -> None:
    """paths-filter rules must track tools/corpus changes."""
    text = _ci_workflow_text()
    assert "corpus_tools:" in text
    assert "- 'tools/corpus/**'" in text


def test_corpus_benchmark_job_triggers_on_corpus_tools_changes() -> None:
    """Corpus benchmark gate must run when corpus_tools output is true."""
    text = _ci_workflow_text()
    assert "needs.changes.outputs.corpus_tools == 'true'" in text


def test_runtime_regressions_context_matches_protected_required_check() -> None:
    """The runtime job must retain the protected-main check context.

    The job still runs the SSI and filter-ordering steps; those details are
    intentionally not part of the branch-protection context name.
    """
    text = _ci_workflow_text()
    assert "name: Runtime Regressions (IMS + Chunked + Large)" in text
    assert (
        "name: Runtime Regressions (IMS + Chunked + SSI + Filter Ordering + Large)"
        not in text
    )
    assert "Run native SSI and filter-ordering qualification" in text


def test_release_gate_installs_and_preflights_pinned_dependencies() -> None:
    """Tag releases must install exact Python release-gate dependencies."""
    repo_root = Path(__file__).resolve().parents[3]
    workflow = (repo_root / ".github" / "workflows" / "release-packages.yml").read_text(
        encoding="utf-8"
    )
    release_requirements = (
        repo_root / "requirements-release.txt"
    ).read_text(encoding="utf-8")
    jsonschema_requirement = next(
        line.strip()
        for line in release_requirements.splitlines()
        if line.strip().startswith("jsonschema[format]==")
    )
    version_match = re.fullmatch(
        r"jsonschema\[format\]==([^\s;#]+)", jsonschema_requirement
    )
    assert version_match is not None
    jsonschema_version = version_match.group(1)
    brotli_version = _requirement_version(
        repo_root, "requirements-perf.txt", "Brotli"
    )
    pyyaml_version = _requirement_version(
        repo_root, "requirements-release.txt", "PyYAML"
    )

    setup_python = _release_gate_step(repo_root, "Set up Python for release gates")
    uses = setup_python["uses"]
    assert isinstance(uses, str)
    assert uses.startswith("actions/setup-python@")
    assert SHA_PINNED_ACTION_RE.fullmatch(uses), (
        f"release-gate setup-python must pin a full commit SHA, got {uses!r}"
    )
    assert "python3 -m pip install --requirement requirements-release.txt" in workflow
    # The preflight must assert every pinned version the gate relies on:
    # brotli and PyYAML from the start, plus jsonschema, whose transitive
    # closure is the newest entry in requirements-release.txt.  Each expected
    # value is read from the requirements file, so a partial bump cannot
    # desynchronize the release gate from the installed pins.
    assert "version(\"jsonschema\")" in workflow
    assert "jsonschema.__version__" not in workflow
    assert f'"{brotli_version} {pyyaml_version} "*' in workflow
    assert (
        f"requires Brotli=={brotli_version} and PyYAML=={pyyaml_version}"
        in workflow
    )
    assert f"requires jsonschema=={jsonschema_version}" in workflow
    assert jsonschema_requirement in release_requirements.splitlines()


def test_requirements_files_agree_on_shared_pins() -> None:
    """Shared pins must not diverge between requirements files."""
    repo_root = Path(__file__).resolve().parents[3]
    observed: dict[str, set[str]] = {}
    for filename in ("requirements-dev.txt", "requirements-release.txt"):
        for package in ("jsonschema[format]", "pyyaml"):
            version = _requirement_version(repo_root, filename, package)
            observed.setdefault(package.lower(), set()).add(version)

    divergent = {
        package: sorted(versions)
        for package, versions in observed.items()
        if len(versions) != 1
    }
    assert not divergent, f"requirements files disagree on shared pins: {divergent}"


def test_ci_python_pins_match_requirements_files() -> None:
    """CI install lines must carry the pins declared in requirements files.

    The docs-check and unit-test jobs install a subset of the Python
    dependencies directly.  Duplicated literals drifted from the requirements
    files before, so every direct pin is now bound to its source of truth.
    """
    repo_root = Path(__file__).resolve().parents[3]
    ci = _ci_workflow_text()
    jsonschema_version = _requirement_version(
        repo_root, "requirements-release.txt", "jsonschema[format]"
    )
    pyyaml_version = _requirement_version(
        repo_root, "requirements-release.txt", "PyYAML"
    )
    pytest_version = _requirement_version(repo_root, "requirements-dev.txt", "pytest")
    xdist_version = _requirement_version(
        repo_root, "requirements-dev.txt", "pytest-xdist"
    )

    assert (
        f"'jsonschema[format]=={jsonschema_version}' PyYAML=={pyyaml_version}" in ci
    )
    assert (
        f"pytest=={pytest_version} pytest-xdist=={xdist_version} "
        f"PyYAML=={pyyaml_version}" in ci
    )

    sonar = (
        repo_root / ".github" / "workflows" / "sonarcloud.yml"
    ).read_text(encoding="utf-8")
    assert f"pytest=={pytest_version} pytest-xdist=={xdist_version}" in sonar


def test_release_gate_installs_checksum_pinned_helm_in_order() -> None:
    """Helm setup must verify the pinned archive before extraction/install."""
    repo_root = Path(__file__).resolve().parents[3]
    workflow = yaml.safe_load(
        (repo_root / ".github" / "workflows" / "release-packages.yml").read_text(
            encoding="utf-8"
        )
    )
    steps = workflow["jobs"]["release-gate"]["steps"]
    step = next(
        item for item in steps
        if item.get("name") == "Install pinned Helm for manifest validation"
    )
    run = step["run"]

    assert step.get("shell") == "bash"
    assert "https://get.helm.sh/helm-v3.19.0-linux-amd64.tar.gz" in run
    assert (
        "a7f81ce08007091b86d8bd696eb4d86b8d0f2e1b9f6c714be62f82f96a594496  "
        "/tmp/helm.tgz"
    ) in run
    assert "sha256sum -c -" in run
    assert "tar -xzf /tmp/helm.tgz -C /tmp" in run
    assert "sudo install -m 0755 /tmp/linux-amd64/helm /usr/local/bin/helm" in run
    assert "helm version --short" in run

    download = run.index("curl --proto '=https'")
    checksum = run.index("sha256sum -c -")
    extraction = run.index("tar -xzf /tmp/helm.tgz")
    installation = run.index("sudo install -m 0755")
    version_check = run.index("helm version --short")
    assert download < checksum < extraction < installation < version_check


def test_release_gate_requires_exact_tag_sha_checks() -> None:
    """Publication must bind the tag SHA to protected-main required checks."""
    repo_root = Path(__file__).resolve().parents[3]
    workflow = (repo_root / ".github" / "workflows" / "release-packages.yml").read_text(
        encoding="utf-8"
    )

    for snippet in (
        "Verify tag SHA is main CI-approved",
        "rules/branches/${DEFAULT_BRANCH}?per_page=100",
        "gh api --paginate --slurp",
        "verify_tag_sha_checks.py",
        "commits/${TAG_SHA}/check-runs",
        "commits/${TAG_SHA}/status",
        "--statuses-file",
    ):
        assert snippet in workflow
    gate = (repo_root / "tools" / "release" / "gates" / "verify_tag_sha_checks.py").read_text(
        encoding="utf-8"
    )
    assert "has no active required status checks; refusing tag release" in gate
    assert "passed all required checks" in gate
    assert "/branches/${DEFAULT_BRANCH}/protection" not in workflow
    assert "rulesets?includes_parents=true" not in workflow


def test_release_gate_declares_statuses_read_permission() -> None:
    """The release-gate job must declare statuses: read for the Commit Status API."""
    repo_root = Path(__file__).resolve().parents[3]
    workflow = (repo_root / ".github" / "workflows" / "release-packages.yml").read_text(
        encoding="utf-8"
    )

    assert "statuses: read" in workflow


def test_release_gate_generates_candidate_bound_hey_report() -> None:
    """Release qualification must create hey evidence at the candidate SHA."""
    repo_root = Path(__file__).resolve().parents[3]
    workflow = (repo_root / ".github" / "workflows" / "release-packages.yml").read_text(
        encoding="utf-8"
    )

    benchmark = workflow.index("tools/perf/run_module_benchmark.sh")
    gate = workflow.index(
        "make release-perf-evidence-blocking BASELINE_VERSION=hey"
    )
    assert benchmark < gate
    container_script = _benchmark_container_script(workflow)
    assert BENCHMARK_SCRIPT in container_script, (
        "expected the benchmark to run inside its CONTAINER_SCRIPT block"
    )
    assert CANDIDATE_SHA_BINDING in container_script, (
        "CANDIDATE_SHA must be bound to the checkout HEAD in the benchmark "
        "container script"
    )
    paired_runner = (repo_root / "tools/perf/run_paired_module_benchmark.sh").read_text(
        encoding="utf-8"
    )
    assert "tools/perf/run_paired_module_benchmark.sh" in container_script
    for snippet in (
        '--env GITHUB_RUN_ATTEMPT',
        'SOURCE_RUN="${CANDIDATE_RUN}"',
        'CANDIDATE_SHA="${CANDIDATE_SHA}"',
    ):
        assert snippet in workflow
    for snippet in (
        "tools/perf/validate_module_probe_artifacts.py",
        "tools/perf/finalize_module_baseline.py",
        '--source-git-commit "${sha}"',
        '--source-run "${SOURCE_RUN}"',
        '--baseline "${dst_final}"',
    ):
        assert snippet in paired_runner
    assert (
        "EVIDENCE_GATE_BENCHMARK_REPORT="
        "perf/reports/module-candidate.json"
    ) in workflow


def test_release_benchmark_container_provisions_pinned_threshold_toolchain() -> None:
    """A clean release benchmark container can build the Rust evaluator."""
    root = Path(__file__).resolve().parents[3]
    workflow = (root / ".github/workflows/release-packages.yml").read_text(encoding="utf-8")
    container_script = _benchmark_container_script(workflow)
    install = 'install-verified-rustup.sh --arch amd64 --toolchain "${RUST_TOOLCHAIN}"'
    assert "--env RUST_TOOLCHAIN" in workflow[:workflow.index(BENCHMARK_CONTAINER_MARKER)]
    assert container_script.index(install) < container_script.index(BENCHMARK_SCRIPT)
    assert 'export PATH="${HOME}/.cargo/bin:${PATH}"' in container_script
    assert 'resolve_approved_executable' in container_script


def test_benchmark_candidate_binding_rejects_deviations() -> None:
    """Only the exact in-container binding satisfies the guard."""
    open_marker = "bash -se <<'CONTAINER_SCRIPT'\n"
    close_marker = "CONTAINER_SCRIPT\n"

    def block_of(body: str) -> str:
        return _benchmark_container_script(open_marker + body + close_marker)

    good = block_of(
        BENCHMARK_SCRIPT + "\n" + CANDIDATE_SHA_BINDING + "\n"
    )
    assert BENCHMARK_SCRIPT in good
    assert CANDIDATE_SHA_BINDING in good
    assert CANDIDATE_SHA_BINDING not in _benchmark_container_script(
        open_marker + BENCHMARK_SCRIPT + "\n" + close_marker + CANDIDATE_SHA_BINDING
    )
    wrong = block_of(
        BENCHMARK_SCRIPT + "\n"
        + 'CANDIDATE_SHA="$(git -C /elsewhere rev-parse HEAD)"\n'
    )
    assert CANDIDATE_SHA_BINDING not in wrong


# ---------------------------------------------------------------------------
# Nightly perf workflow guards (canonical module baseline generation)
# ---------------------------------------------------------------------------


def _nightly_perf_text() -> str:
    repo_root = Path(__file__).resolve().parents[3]
    return (repo_root / ".github" / "workflows" / "nightly-perf.yml").read_text(
        encoding="utf-8"
    )


def _module_baseline_job(text: str) -> str:
    """Return only the canonical module-baseline job block."""
    start = text.index("\n  module-performance:")
    return text[start:]


def test_nightly_perf_uses_tracked_canonical_environment() -> None:
    """The nightly baseline must read reviewed environment metadata."""
    repo_root = _repo_root()
    environment_path = repo_root / "release" / "performance" / (
        "canonical-environment.json"
    )
    environment = json.loads(environment_path.read_text(encoding="utf-8"))

    assert environment["schema_version"] == 1
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", environment["nginx_version"])
    block = _module_baseline_job(_nightly_perf_text())
    assert "release/performance/canonical-environment.json" in block
    assert "artifacts/" not in block


def test_canonical_checkout_preserves_docs_merge_base() -> None:
    """The nested docs gate resolves STYLE_BASE from origin/main history."""
    steps = yaml.safe_load(_nightly_perf_text())["jobs"]["module-performance"]["steps"]
    checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"].get("fetch-depth") == 0


def test_canonical_nginx_supports_representation_subrequests() -> None:
    """The canonical gate runs the Rust smoke suite against this NGINX."""
    block = _module_baseline_job(_nightly_perf_text())
    build = block.split("- name: Build module-enabled NGINX", 1)[1].split("- name:", 1)[0]
    assert "--with-http_auth_request_module" in build
    assert "make release-gates-check-canonical" in block


def test_nightly_perf_generates_raw_baseline() -> None:
    """The workflow must delegate paired raw baseline generation to the runner."""
    block = _module_baseline_job(_nightly_perf_text())
    paired_runner = (_repo_root() / "tools/perf/run_paired_module_benchmark.sh").read_text(
        encoding="utf-8"
    )
    assert "tools/perf/run_paired_module_benchmark.sh" in block
    assert "run_module_benchmark.sh" in block
    assert "--output \"${raw_path}\"" in paired_runner
    assert "module-${role}-raw.json" in paired_runner


def test_nightly_perf_uses_finalizer_with_raw_input_and_output() -> None:
    """The finalizer must read --raw-input and write --output (not in-place)."""
    block = _module_baseline_job(_nightly_perf_text())
    assert "finalize_module_baseline.py" in block
    assert "--raw-input" in block
    assert "--output" in block
    # Must not use the old in-place --input flag.
    assert "--input perf/reports/module-candidate.json" not in block


def test_nightly_perf_records_raw_digest() -> None:
    """The finalizer computes source_artifact_sha256 from the raw file."""
    block = _module_baseline_job(_nightly_perf_text())
    # The finalizer CLI does not take --source-artifact-sha256; it computes
    # the digest internally.  Guard against re-introducing an in-place copy
    # that bypasses the raw binding.
    assert "cp perf/reports/module-candidate-raw.json" not in block


def test_nightly_perf_validates_finalized_baseline() -> None:
    """The workflow must run evidence-gate validation on the finalized baseline."""
    block = _module_baseline_job(_nightly_perf_text())
    assert "_validate_benchmark_evidence" in block
    assert "canonical module baseline validation failed" in block


def test_nightly_perf_selects_matching_baseline_version() -> None:
    """Keep the frozen reference independent of the candidate."""
    block = _module_baseline_job(_nightly_perf_text())
    assert "MODULE_BASELINE_VERSION=hey" in block
    assert "EVIDENCE_GATE_REQUIRE_CANDIDATE_HEAD=1" in block
    for workflow in (block, (_repo_root() / ".github/workflows/release-packages.yml").read_text()):
        assert "--output perf/baselines/" not in workflow
        assert "EVIDENCE_GATE_BENCHMARK_REPORT=perf/reports/module-candidate.json" in workflow
    wrapper = (_repo_root() / "tools/perf/run_evidence_gate.sh").read_text()
    assert "export EVIDENCE_GATE_REQUIRE_CANDIDATE_HEAD=1" in wrapper
    assert "REQUIRE_BASELINE_HEAD=1" not in wrapper


def test_nightly_perf_uploads_raw_and_finalized() -> None:
    """The workflow must upload both raw and finalized baseline files."""
    block = _module_baseline_job(_nightly_perf_text())
    upload_start = block.index("- name: Upload canonical module baseline")
    debug_start = block.index("- name: Upload debug artifacts on failure")
    upload_block = block[upload_start:debug_start]
    assert "perf/reports/evidence-hey.json" in upload_block
    assert "perf/reports/module-candidate.json" in upload_block
    assert "perf/reports/module-candidate-raw.json" in upload_block
    assert "perf/reports/module-candidate-raw-probes/" in upload_block
    assert "if-no-files-found: error" in upload_block
    assert "retention-days: 30" in upload_block
    assert "retention-days: 14" not in upload_block
    assert "perf/baselines/module-baseline-091-probes/" not in block


def test_nightly_perf_uploads_debug_artifacts_on_failure() -> None:
    """The workflow must retain debug artifacts when benchmark or validation fails."""
    block = _module_baseline_job(_nightly_perf_text())
    assert "module-performance-debug-" in block
    debug_start = block.index("- name: Upload debug artifacts on failure")
    debug_block = block[debug_start:]
    assert "if: failure()" in debug_block
    assert "perf/reports/module-candidate-raw-probes/" in debug_block
    assert "perf/baselines/module-baseline-091-probes/" not in debug_block


def test_nightly_perf_uploads_canonical_only_after_canonical_gates() -> None:
    """A canonical artifact must not survive a later gate failure."""
    block = _module_baseline_job(_nightly_perf_text())
    upload = block.index("- name: Upload canonical module baseline")
    evidence_gate = block.index("make perf-evidence-check")
    release_gates = block.index("make release-gates-check-canonical")

    assert evidence_gate < upload
    assert release_gates < upload


def test_nightly_reuses_the_candidate_baseline_measurement() -> None:
    """The canonical 092 gate must reuse its validated candidate measurement."""
    block = _module_baseline_job(_nightly_perf_text())
    evidence_gate = block.index("make perf-evidence-check")
    release_gates = block.index("make release-gates-check-canonical")
    report = (
        "CANDIDATE_BENCHMARK_REPORT="
        "perf/reports/module-candidate.json"
    )
    evidence_report = (
        "EVIDENCE_GATE_BENCHMARK_REPORT="
        "perf/reports/module-candidate.json"
    )

    assert report in block
    assert evidence_report in block
    assert evidence_gate < release_gates


def test_nightly_perf_verifies_probe_completeness_before_finalization() -> None:
    """Deleting the raw probe gate must make this workflow guard fail."""
    block = _module_baseline_job(_nightly_perf_text())
    verify = block.index("- name: Verify raw module probe artifacts")
    finalize = block.index("- name: Finalize canonical module baseline")
    verify_block = block[verify:finalize]

    assert "validate_module_probe_artifacts.py" in verify_block
    assert "--probe-dir perf/reports/module-candidate-raw-probes" in verify_block
    assert verify < finalize


def test_nightly_perf_cross_checks_probes_against_finalized_baseline() -> None:
    """Finalized response correctness must be checked before baseline gates."""
    block = _module_baseline_job(_nightly_perf_text())
    cross_check = block.index("- name: Cross-check finalized baseline response probes")
    validate = block.index("- name: Validate canonical module baseline")
    evidence = block.index("- name: Run canonical performance evidence check")
    cross_check_block = block[cross_check:validate]

    assert "validate_module_probe_artifacts.py" in cross_check_block
    assert "--baseline perf/reports/module-candidate.json" in cross_check_block
    assert cross_check < validate < evidence


def test_nightly_perf_records_run_attempt_in_source_run() -> None:
    """The source_run URL must include the run attempt for traceability."""
    text = _nightly_perf_text()
    assert "github.run_attempt" in text
    assert "/attempts/" in text


# ---------------------------------------------------------------------------
# Makefile release-gate baseline execution guards
# ---------------------------------------------------------------------------

def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _make_dry_run(target: str) -> str:
    """Return the dry-run recipe text for a make target.

    Runs ``make -n`` so the guards reflect the actual commands make would
    execute without needing NGINX_BIN or other environment prerequisites.
    """
    result = subprocess.run(
        ["make", "-n", target],
        cwd=_repo_root(),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def _blocking_evidence_invocations(text: str) -> list[tuple[int, str]]:
    """Return (line_index, baseline_version) for each distinct blocking
    evidence recipe invocation.

    A blocking evidence recipe is identified by a
    ``release-perf-evidence-blocking BASELINE_VERSION=0NN`` make call.  Each
    such call represents exactly one blocking evidence execution against the
    named baseline (the helper's internal if/else branches select one path at
    run time).  This avoids double-counting the sibling NGINX_BIN and
    --allow-skip-module lines that share a single baseline within one recipe.
    """
    invocations: list[tuple[int, str]] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.search(
            r"release-perf-evidence-blocking\s+BASELINE_VERSION=([a-zA-Z0-9_-]+)", line
        )
        if m:
            invocations.append((i, m.group(1)))
    return invocations


def test_canonical_gate_uses_only_hey() -> None:
    """Historical ab reports cannot qualify the current workload."""
    invocations = _blocking_evidence_invocations(
        _make_dry_run("release-gates-check-canonical")
    )
    baselines = [b for _, b in invocations]
    assert baselines == ["hey"], (
        f"expected only the hey blocking evidence run, got {baselines}"
    )


def test_make_092_alias_uses_hey() -> None:
    """The complete 092 gate must run its hey blocking invocation once."""
    invocations = _blocking_evidence_invocations(
        _make_dry_run("release-gates-check-092")
    )
    baselines = [b for _, b in invocations]
    assert baselines == ["hey"], (
        f"expected baseline hey exactly once, got {baselines}"
    )
    assert "091" not in baselines, (
        f"the 0.9.1 gate was reinstated; it cannot pass on this fixture: {baselines}"
    )


def test_release_workflow_gates_only_on_hey() -> None:
    """The tag release job must not reintroduce the unrunnable 0.9.1 gate."""
    workflow = (
        _repo_root() / ".github" / "workflows" / "release-packages.yml"
    ).read_text(encoding="utf-8")
    invocations = _blocking_evidence_invocations(workflow)
    baselines = [b for _, b in invocations]
    assert "091" not in baselines, (
        f"the release workflow still gates on 091: {baselines}"
    )
    assert baselines == ["hey"], baselines


def test_091_baseline_is_marked_ineligible_with_a_reason() -> None:
    """The retained 0.9.1 baseline must say why it is excluded.

    Dropping the gate call without this would leave a baseline that silently
    looks eligible, so a future change could re-add the comparison without
    knowing it cannot pass.
    """
    baseline = json.loads(
        (
            _repo_root() / "perf" / "baselines" / "module-baseline-091.json"
        ).read_text(encoding="utf-8")
    )
    policy = baseline.get("baseline_policy")
    assert isinstance(policy, dict), "the 0.9.1 baseline lost its policy block"
    assert policy.get("release_gate_eligible") is False, (
        "the 0.9.1 baseline must be marked ineligible while its gate is not run"
    )
    reason = policy.get("release_gate_exclusion_reason")
    assert isinstance(reason, str), f"the exclusion reason is not a string: {reason!r}"
    assert reason.strip(), "an ineligible baseline must record why"
    # The measurement itself must stay untouched: only the policy changes.
    measured = policy.get("source_git_commit")
    assert measured == "0847c287c1b744a3f80b7b7fe6ccf3e897223377", (
        f"the 0.9.1 measurement provenance changed: {measured}"
    )


def test_make_092_gate_runs_hey_evidence_before_static_checks() -> None:
    """The hey blocking evidence must run before the 092 static/contract
    checks so a NO_GO verdict blocks the rest of the gate."""
    text = _make_dry_run("release-gates-check-092")
    invocations = _blocking_evidence_invocations(text)
    pos_hey = next(i for i, b in invocations if b == "hey")
    static_markers = [
        "public-surface-drift-check",
        "validate_release_gates_092.py",
        "detect_version_consistency.sh",
    ]
    lines = text.splitlines()
    for marker in static_markers:
        marker_line = next(
            (i for i, line in enumerate(lines[pos_hey:], start=pos_hey)
             if marker in line),
            None,
        )
        assert marker_line is not None, f"missing static check marker: {marker}"
        assert marker_line > pos_hey, (
            f"{marker} (line {marker_line}) must run after hey evidence "
            f"(line {pos_hey})"
        )


def test_make_release_perf_evidence_blocking_requires_baseline() -> None:
    """The shared helper must fail when BASELINE_VERSION is omitted."""
    result = subprocess.run(
        ["make", "-n", "release-perf-evidence-blocking"],
        cwd=_repo_root(),
        capture_output=True,
        text=True,
    )
    # The dry-run still emits the guard; the actual exit code is only
    # observable at execution time, but the recipe must contain the
    # fail-closed branch for a missing BASELINE_VERSION.
    assert "requires BASELINE_VERSION" in result.stdout + result.stderr


# ---------------------------------------------------------------------------
# PR CI blocking release contract gate coverage
# ---------------------------------------------------------------------------

def test_pr_ci_has_blocking_092_contract_checks() -> None:
    """PR CI must expose an independent blocking release contract job."""
    text = _ci_workflow_text()
    assert "  release-contract-gates:" in text
    job = yaml.safe_load(text)["jobs"]["release-contract-gates"]
    assert any("make release-contract-check" in step.get("run", "") for step in job["steps"])
    recipe = _make_dry_run("release-contract-check")
    for check in (
        "public-surface-drift-check",
        "validate_release_gates_092.py",
        "detect_version_consistency.sh",
        "reason-codegen-check",
        "unit-streaming_impl",
    ):
        assert check in recipe


def test_pr_ci_092_contract_checks_are_blocking() -> None:
    """The release contract checks in PR CI must not be marked
    continue-on-error."""
    text = _ci_workflow_text()
    # The independent contract-gate job must not be allowed to pass through
    # a continue-on-error setting.
    job_start = text.index("  release-contract-gates:")
    job_block = text[job_start:]
    # Find the end of the contract job by locating the next job at the
    # same indentation level (two-space indent).
    remaining = text[job_start + len("  release-contract-gates:"):]
    next_job_match = re.search(r"\n  [a-z][a-z0-9-]*:", remaining)
    if next_job_match:
        job_block = job_block[:next_job_match.start() + len("  release-contract-gates:")]
    assert "continue-on-error: true" not in job_block, (
        "release-contract-gates must not set "
        "continue-on-error: true"
    )


def test_required_context_propagates_contract_result() -> None:
    jobs = yaml.safe_load(_ci_workflow_text())["jobs"]
    job = jobs["release-contract-gates"]
    assert job["name"] == "Release Contract Gates"
    assert "if" not in job
    legacy = jobs["legacy-contract-context"]
    assert legacy["name"] == "0.9.2 Contract Gates"
    assert legacy["needs"] == "release-contract-gates"
    assert legacy["if"] == "always()"
    assert "continue-on-error" not in legacy
    step, = legacy["steps"]
    assert step["env"]["RESULT"] == "${{ needs.release-contract-gates.result }}"
    assert step["run"] == 'test "$RESULT" = success'
    assert "continue-on-error" not in step
    assert "if" not in step


def test_tag_workflow_uses_hey_blocking_evidence() -> None:
    """The tag-only release-gate job must run only hey
    blocking evidence and must not default-skip module evidence."""
    repo_root = _repo_root()
    workflow = (
        repo_root / ".github" / "workflows" / "release-packages.yml"
    ).read_text(encoding="utf-8")
    gate_start = workflow.index("  release-gate:")
    gate_block = workflow[gate_start:]
    # Bound the block to the release-gate job only: the next job key at the
    # same two-space indentation ends this job's block.
    next_job_match = re.search(r"\n  [a-z][a-z0-9-]*:", gate_block[len("  release-gate:"):])
    if next_job_match:
        gate_block = gate_block[:next_job_match.start() + len("  release-gate:")]
    invocations = re.findall(
        r"make release-perf-evidence-blocking BASELINE_VERSION=([a-zA-Z0-9_-]+)",
        gate_block,
    )
    assert "perf/reports/evidence-hey.json" in gate_block.split(
        "- name: Upload canonical performance evidence", 1
    )[1].split("- name:", 1)[0]
    assert invocations == ["hey"], (
        "tag release-gate must run exactly the hey blocking evidence gate; "
        f"got {invocations}"
    )
    assert "make -C components/nginx-module/tests unit-streaming_impl" in gate_block
    assert "make -C components/nginx-module/tests unit-otel_impl" not in gate_block
    assert "RELEASE_GATE_ALLOW_SKIP_MODULE=1" not in gate_block, (
        "tag release-gate job must not default-skip module evidence"
    )

    publish_start = workflow.index("  publish:")
    publish_block = workflow[publish_start:]
    assert (
        "needs: [release-gate, musl-build, ubuntu-native, "
        "integrity-checksums, integrity-signature, "
        "official-docker-release-gate, rc-release-gates, "
        "fuzz-qualification]"
    ) in publish_block
    assert "github.event_name == 'workflow_dispatch'" in publish_block
    assert "needs.release-gate.result == 'success'" in publish_block
    assert "needs.fuzz-qualification.result == 'success'" in publish_block, (
        "a tag publish must require the fuzz qualification to succeed"
    )
    assert "needs.rc-release-gates.result == 'success'" in publish_block, (
        "a tag publish must require the candidate gates to succeed"
    )


# ---------------------------------------------------------------------------
# Baseline measurement provenance preparation (harness-tooling job)
# ---------------------------------------------------------------------------


def _harness_tooling_steps() -> list[dict[str, object]]:
    """Return the ordered step list of the harness-tooling job."""
    workflow = _ci_workflow_data()
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    job = jobs["harness-tooling"]
    assert isinstance(job, dict)
    steps = job["steps"]
    assert isinstance(steps, list)
    return steps


def _step_index(
    steps: list[dict[str, object]],
    field: str,
    needle: str,
    description: str,
) -> int:
    """Return the index of the first step whose `field` contains `needle`."""
    for index, step in enumerate(steps):
        if needle in str(step.get(field, "")).lower():
            return index
    raise AssertionError(
        f"harness-tooling has no step {description}; "
        f"steps: {[step.get('name') for step in steps]}"
    )


def test_harness_tooling_prepares_provenance_before_security_checks() -> None:
    """Provenance preparation must precede the blocking provenance gate.

    ``make harness-security-checks`` runs detect_baseline_hand_edit.py, which
    needs the measurement commit object of every finalized baseline.  Without
    a preparation step ahead of it the job asks a gate to verify history the
    job never made available.
    """
    steps = _harness_tooling_steps()
    gate_index = _step_index(
        steps,
        "run",
        "make harness-security-checks",
        "running make harness-security-checks",
    )
    prepare_index = _step_index(
        steps,
        "name",
        "provenance",
        "named for baseline measurement provenance preparation",
    )
    assert prepare_index < gate_index, (
        f"provenance preparation (step {prepare_index}) must run before "
        f"make harness-security-checks (step {gate_index})"
    )


def _harness_tooling_step(field: str, needle: str, description: str) -> dict[str, object]:
    """Return the first harness-tooling step whose `field` contains `needle`."""
    steps = _harness_tooling_steps()
    step = steps[_step_index(steps, field, needle, description)]
    assert isinstance(step, dict)
    return step


def test_harness_tooling_checkout_fetches_full_history() -> None:
    """Rule 61 resolves measurement commits in this job, so it needs history.

    A default checkout is shallow, where detect_baseline_hand_edit.py answers
    "indeterminate" instead of deciding — which fails the gate closed rather
    than passing it.  ``fetch-depth: 0`` plus tags is what makes every
    measurement commit reachable through a normal fetch and lets the anchor
    check take its constant-time fast path.

    The comparison normalizes to text deliberately: this module loads ci.yml
    with ``yaml.BaseLoader``, which keeps the value as the string ``'0'``,
    while a plain ``safe_load`` would yield the integer ``0``.  Both spell full
    history.  A depth of 1, or the key going missing, does not.
    """
    step = _harness_tooling_step(
        "uses", "actions/checkout", "checking out the repository"
    )
    inputs = step.get("with")
    assert isinstance(inputs, dict), step
    assert str(inputs.get("fetch-depth")) == "0", inputs
    assert str(inputs.get("fetch-tags")).lower() == "true", inputs


def test_harness_tooling_provenance_step_proves_objects_are_present() -> None:
    """Preparation must verify each measurement commit and fail when it cannot.

    Fetching is best effort; the verdict belongs to ``git cat-file -e``.  A
    ``|| true``, a ``continue-on-error``, or the loss of the non-zero exit
    would each turn the step into a fetch attempt that reports nothing, and the
    blocking gate behind it would then be asked to verify history the job never
    made available.
    """
    step = _harness_tooling_step(
        "name", "provenance", "named for measurement provenance preparation"
    )
    run = str(step.get("run", ""))
    assert "git cat-file -e" in run, run
    assert "exit 1" in run, run
    assert "|| true" not in run, run
    assert "continue-on-error" not in run, run
    assert "continue-on-error" not in step, sorted(step)


def test_release_source_provenance_is_built_and_required() -> None:
    """The release run must build source provenance from the released commit.

    A digest of an archive generated by the hosting service anchors nothing and
    cannot be recorded before the tag exists.  The workflow therefore builds the
    bundle itself from the released commit, records its digest, publishes the
    bundle, and fails the release when that digest is missing.  The registry under
    packaging/ stays as an audit record: when it holds an entry the run compares
    it with the digest it built and fails on disagreement.
    """
    repo_root = Path(__file__).resolve().parents[3]
    workflow = (repo_root / ".github" / "workflows" / "release-packages.yml").read_text(
        encoding="utf-8")
    assert "git archive --format=tar" in workflow, (
        "the run must build the source bundle from the repository"
    )
    assert "gzip -n" in workflow, "the bundle must be byte-reproducible"
    assert '"${GH_SHA}" | gzip -n' in workflow, (
        "the bundle must come from the exact released commit"
    )
    assert "--source-sha" in workflow
    assert "packaging/source-archive-digests.sha256" in workflow, (
        "the registry stays as an audit record"
    )
    assert 'if [[ -n "${RECORDED_SHA}" && "${RECORDED_SHA}" != "${SOURCE_SHA}" ]]' in workflow, (
        "a registry entry must agree with the digest this run built"
    )
    assert "::error title=Source bundle missing::" in workflow, (
        "a tag release without a digest must fail rather than warn"
    )
    assert "Source archive digest not recorded" not in workflow, (
        "the old warn-and-continue path must not come back"
    )
    assert 'sha256sum "${bundle}" | awk' in workflow, (
        "the digest must be computed from the bundle this run built"
    )
    # The abandoned design downloaded the tag archive and hashed the response.
    assert "archive/refs/tags" not in workflow, (
        "the release run must not derive the source digest from a remote archive"
    )


def test_harness_security_checks_step_stays_blocking() -> None:
    """Requirement 3.8: the step running the provenance gate must block.

    ``make harness-security-checks`` runs detect_baseline_hand_edit.py.  A
    ``continue-on-error`` on this step, or a ``|| true`` inside it, would keep
    the job green while the gate reports violations.
    """
    step = _harness_tooling_step(
        "run", "make harness-security-checks", "running the harness security checks"
    )
    assert "continue-on-error" not in step, sorted(step)
    run = str(step.get("run", ""))
    assert "|| true" not in run, run


def test_paired_measurements_share_host_driver_and_nginx():
    block = _module_baseline_job(_nightly_perf_text())
    assert "runs-on: ubuntu-24.04" in block
    assert 'test "${HOST_KIND}" = github-hosted' in block
    assert 'test "${RUNNER_OS}/${RUNNER_ARCH}" = Linux/X64' in block
    assert "refs/tags/perf-baseline/module-baseline-hey^{commit}" in block
    assert 'build_module "${ref}" "${ref}/nginx"' in block
    assert 'build_module "${GITHUB_WORKSPACE}" "${NGINX_SRC}"' in block
    assert 'REFERENCE_MODULE_SO="${ref}/nginx/objs/ngx_http_markdown_filter_module.so"' in block
    assert "REFERENCE_REPO_DIR=" not in block
    assert "CANDIDATE_REPO_DIR=" not in block
    assert "tools/perf/run_paired_module_benchmark.sh" in block
    paired_script = (
        _repo_root() / "tools" / "perf" / "run_paired_module_benchmark.sh"
    ).read_text(encoding="utf-8")
    assert 'worktree_parent="${RUNNER_TEMP:-${TMPDIR:-/tmp}}"' in paired_script
    assert 'cp "${REPO_ROOT}/tools/perf/run_module_benchmark.sh"' in paired_script
    assert "ROUNDS=3" in block
    assert "EVIDENCE_GATE_PAIRED_COMPARISON=perf/reports/paired-comparison.json" in block
    assert "python3 tools/perf/compare_module_pair.py --rounds 3" in block
    assert "perf/reports/paired-*" in block


def test_release_workflow_builds_reference_and_runs_dual_layer_gate():
    workflow = (
        _repo_root() / ".github" / "workflows" / "release-packages.yml"
    ).read_text(encoding="utf-8")
    assert "build/ngx_http_markdown_filter_module_reference.so" in workflow
    assert "REFERENCE_MODULE_SO=/workspace/module-runtime/ngx_http_markdown_filter_module_reference.so" in workflow
    assert "tools/perf/run_paired_module_benchmark.sh" in workflow
    assert "EVIDENCE_GATE_PAIRED_COMPARISON=perf/reports/paired-comparison.json" in workflow
    assert "perf/reports/paired-comparison.json" in workflow
    assert "perf/reports/paired-environment.txt" in workflow

"""Regression checks for the lifecycle matrix runner's fail-closed contract.

These cases do not start a container.  They exercise the parts of the runner
that decide whether a target may run and whether a driver result may be read as
a pass: catalogue validation, target selection, result validation, and the
overall verdict.  The container-level drivers are covered by the shell tests in
this directory and by an actual matrix run.
"""

import json
from pathlib import Path

import pytest

from tools.release.lifecycle import matrix


REPO_ROOT = Path(__file__).resolve().parents[4]


def catalogue_document(**overrides):
    """Return a minimal valid catalogue document."""
    target = {
        "id": "alpha",
        "family": "nginx-org-deb",
        "driver": "run_nginx_org_deb_lifecycle.sh",
        "image": "debian:12",
        "arch": "amd64",
        "libc": "glibc",
        "nginx": {
            "origin": "nginx.org",
            "source_kind": "nginx.org",
            "version": "1.30.9",
        },
        "module_artifact": {
            "family": "deb",
            "artifact_glob": "*{release_version}*{arch}.deb",
            "module_path": "/usr/lib/nginx/modules/ngx_http_markdown_filter_module.so",
        },
        "execution": {"reference": "emulated"},
        "required_assertions": ["build", "load"],
    }
    document = {
        "schema_version": matrix.SCHEMA_VERSION,
        "required_target_ids": ["alpha"],
        "targets": [target],
        "release_artifacts": {
            "sums_filename": "SHA256SUMS",
            "signature_filename": "SHA256SUMS.asc",
            "release_key": "packaging/nginx-markdown-for-agents-release.asc",
            "signer_fingerprint": "15C792438EAA762B421E60D21E8D41E7D19A8A75",
        },
    }
    document.update(overrides)
    return document


def write_catalogue(tmp_path, document):
    path = tmp_path / "catalogue.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_repository_catalogue_is_valid():
    data = matrix.load_catalogue(Path(matrix.DEFAULT_CATALOGUE))

    assert len(data["targets"]) == 10
    assert len(data["required_target_ids"]) == 10


@pytest.mark.parametrize("baseline_release", ["0.9.4", "0.9.5", "1.0.0-rc.1", "1.0.0-rc.2", "1.0.0-rc.3"])
def test_ubuntu_artifact_plan_uses_release_specific_revisions(tmp_path, baseline_release):
    catalogue = matrix.load_catalogue(Path(matrix.DEFAULT_CATALOGUE))
    baseline_dir, candidate_dir = tmp_path / "baseline", tmp_path / "candidate"
    for directory in (baseline_dir, candidate_dir):
        directory.mkdir()
        for sums_key in ("sums_filename", "signature_filename"):
            (directory / catalogue["release_artifacts"][sums_key]).touch()

    revisions = {
        "24.04": ("1.24.0-2ubuntu7.21", "1.24.0-2ubuntu7.23"),
        "26.04": ("1.28.3-2ubuntu1.14", "1.28.3-2ubuntu1.16"),
    }
    expected = {}
    for suite, (baseline_revision, candidate_revision) in revisions.items():
        if baseline_release in ("0.9.5", "1.0.0-rc.3"):
            baseline_revision = candidate_revision
        for arch in ("amd64", "arm64"):
            template = (
                "nginx-module-markdown-for-agents-ubuntu_{release}"
                f"_ubuntu-{suite}_nginx-{{revision}}_{arch}.deb"
            )
            baseline = baseline_dir / template.format(
                release=baseline_release, revision=baseline_revision
            )
            candidate = candidate_dir / template.format(
                release="1.0.0-rc.3", revision=candidate_revision
            )
            baseline.touch()
            candidate.touch()
            # Decoy with a candidate revision must not be selected for the baseline.
            (baseline_dir / template.format(
                release=baseline_release, revision=candidate_revision
            )).touch()
            expected[suite, arch] = (baseline, candidate)

    plans = matrix.build_plans(
        catalogue, baseline_dir, candidate_dir, baseline_release, "1.0.0-rc.3", "arm64"
    )
    ubuntu_plans = [plan for plan in plans if plan.target["family"] == "ubuntu-native-deb"]
    assert len(ubuntu_plans) == len(expected)
    for plan in ubuntu_plans:
        nginx = plan.target["nginx"]
        assert not plan.errors
        artifacts = (plan.baseline_artifact, plan.candidate_artifact)
        assert artifacts == expected[nginx["suite"], plan.target["arch"]]
        assert nginx["package_selector"] == f"nginx={revisions[nginx['suite']][1]}"


def test_unknown_ubuntu_baseline_fails_closed():
    catalogue = matrix.load_catalogue(Path(matrix.DEFAULT_CATALOGUE))
    ubuntu = next(t for t in catalogue["targets"] if t["family"] == "ubuntu-native-deb")

    with pytest.raises(matrix.ArtifactError, match="baseline.*no Ubuntu package revision"):
        matrix._expand_artifact_glob(ubuntu, "0.0.0", baseline=True)


@pytest.mark.parametrize(
    ("release", "revision"),
    [("0.9.4", "1.*"), ("０.9.4", "1.0"), ("0.9.4", "１.0")],
)
def test_invalid_ubuntu_baseline_revision_fails_closed(tmp_path, release, revision):
    catalogue = matrix.load_catalogue(Path(matrix.DEFAULT_CATALOGUE))
    ubuntu = next(t for t in catalogue["targets"] if t["family"] == "ubuntu-native-deb")
    ubuntu["nginx"]["baseline_package_revisions"][release] = revision
    path = write_catalogue(tmp_path, catalogue)

    with pytest.raises(matrix.CatalogueError, match="invalid Ubuntu baseline package revision"):
        matrix.load_catalogue(path)


def test_missing_required_target_fails_closed(tmp_path):
    document = catalogue_document(required_target_ids=["alpha", "beta"])

    path = write_catalogue(tmp_path, document)

    with pytest.raises(matrix.CatalogueError, match="missing required target"):
        matrix.load_catalogue(path)


def test_unrequired_target_fails_closed(tmp_path):
    document = catalogue_document()
    document["targets"].append(dict(document["targets"][0], id="beta"))

    path = write_catalogue(tmp_path, document)

    with pytest.raises(matrix.CatalogueError, match="unrequired target"):
        matrix.load_catalogue(path)


def test_duplicate_target_id_fails_closed(tmp_path):
    document = catalogue_document(required_target_ids=["alpha", "alpha"])

    path = write_catalogue(tmp_path, document)

    with pytest.raises(matrix.CatalogueError, match="duplicates"):
        matrix.load_catalogue(path)


def test_unknown_family_fails_closed(tmp_path):
    document = catalogue_document()
    document["targets"][0]["family"] = "made-up-family"

    path = write_catalogue(tmp_path, document)

    with pytest.raises(matrix.CatalogueError, match="unknown family"):
        matrix.load_catalogue(path)


def test_unknown_architecture_fails_closed(tmp_path):
    document = catalogue_document()
    document["targets"][0]["arch"] = "riscv64"

    path = write_catalogue(tmp_path, document)

    with pytest.raises(matrix.CatalogueError, match="unsupported arch"):
        matrix.load_catalogue(path)


def test_missing_driver_fails_closed(tmp_path):
    document = catalogue_document()
    document["targets"][0]["driver"] = "does_not_exist.sh"

    path = write_catalogue(tmp_path, document)

    with pytest.raises(matrix.CatalogueError, match="driver is missing"):
        matrix.load_catalogue(path)


def test_missing_assertions_fail_closed(tmp_path):
    document = catalogue_document()
    document["targets"][0]["required_assertions"] = []

    path = write_catalogue(tmp_path, document)

    with pytest.raises(matrix.CatalogueError, match="non-empty list"):
        matrix.load_catalogue(path)


def test_invalid_assertion_id_fails_closed(tmp_path):
    document = catalogue_document()
    document["targets"][0]["required_assertions"] = ["Build Phase"]

    path = write_catalogue(tmp_path, document)

    with pytest.raises(matrix.CatalogueError, match="invalid assertion id"):
        matrix.load_catalogue(path)


def test_missing_signer_fingerprint_fails_closed(tmp_path):
    document = catalogue_document()
    del document["release_artifacts"]["signer_fingerprint"]

    path = write_catalogue(tmp_path, document)

    with pytest.raises(matrix.CatalogueError, match="signer_fingerprint"):
        matrix.load_catalogue(path)


def test_invalid_json_fails_closed(tmp_path):
    path = tmp_path / "catalogue.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(matrix.CatalogueError, match="not valid JSON"):
        matrix.load_catalogue(path)


def test_missing_catalogue_file_fails_closed(tmp_path):
    with pytest.raises(matrix.CatalogueError, match="cannot read catalogue"):
        matrix.load_catalogue(tmp_path / "absent.json")


class Args:
    """Minimal argument carrier for target selection."""

    def __init__(self, targets="", allow_partial=False):
        self.targets = targets
        self.allow_partial = allow_partial


def plans(*target_ids):
    return {target_id: object() for target_id in target_ids}


def test_selection_defaults_to_every_required_target():
    selected, refusal = matrix.select_targets(
        Args(), plans("alpha", "beta"), ["alpha", "beta"]
    )

    assert selected == ["alpha", "beta"]
    assert refusal is None


def test_unknown_target_is_refused():
    selected, refusal = matrix.select_targets(
        Args(targets="alpha,gamma"), plans("alpha", "beta"), ["alpha", "beta"]
    )

    assert selected == ["alpha", "gamma"]
    assert "unknown required target" in refusal


def test_omitting_a_required_target_is_refused():
    _, refusal = matrix.select_targets(
        Args(targets="alpha"), plans("alpha", "beta"), ["alpha", "beta"]
    )

    assert "refusing to skip required target" in refusal


def test_omitting_a_required_target_needs_explicit_partial():
    selected, refusal = matrix.select_targets(
        Args(targets="alpha", allow_partial=True),
        plans("alpha", "beta"),
        ["alpha", "beta"],
    )

    assert selected == ["alpha"]
    assert refusal is None


def plan_for(execution_class="emulated"):
    return matrix.TargetPlan(
        target={
            "id": "alpha",
            "family": "nginx-org-deb",
            "arch": "amd64",
            "image": "debian:12",
            "required_assertions": ["build", "load"],
        },
        execution_class=execution_class,
    )


def passing_result():
    return {
        "schema_version": matrix.SCHEMA_VERSION,
        "target_id": "alpha",
        "family": "nginx-org-deb",
        "arch": "amd64",
        "execution_class": "emulated",
        "state": "PASS",
        "counts": {"failed": 0},
        "assertions": [
            {"id": "build", "status": "PASS"},
            {"id": "load", "status": "PASS"},
        ],
    }


def test_clean_pass_result_is_accepted():
    state, errors = matrix.validate_target_result(plan_for(), passing_result(), 0)

    assert state == "PASS"
    assert errors == []


def test_missing_result_json_fails():
    state, errors = matrix.validate_target_result(plan_for(), None, 0)

    assert state == "FAIL"
    assert "no result JSON" in errors[0]


def test_wrong_module_family_fails():
    result = passing_result()
    result["family"] = "nginx-org-rpm"

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "FAIL"
    assert any("family mismatch" in error for error in errors)


def test_wrong_architecture_fails():
    result = passing_result()
    result["arch"] = "arm64"

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "FAIL"
    assert any("arch mismatch" in error for error in errors)


def test_emulated_execution_cannot_claim_native():
    result = passing_result()
    result["execution_class"] = "native"

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "FAIL"
    assert any("execution_class mismatch" in error for error in errors)


def test_missing_required_assertion_fails():
    result = passing_result()
    result["assertions"] = [{"id": "build", "status": "PASS"}]

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "FAIL"
    assert any("missing required assertions" in error for error in errors)


def test_failed_load_module_assertion_fails():
    """A driver that reports a failed load must not be read as a pass."""
    result = passing_result()
    result["assertions"][1]["status"] = "FAIL"

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "FAIL"
    assert any("not PASS" in error for error in errors)


def test_failed_rollback_assertion_fails():
    """A rollback that did not pass must not be read as a pass."""
    result = passing_result()
    result["assertions"].append({"id": "rollback_version", "status": "FAIL"})

    state, _ = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "PASS", "unrequired assertions do not fail the target"

    result["state"] = "FAIL"
    result["assertions"][1]["status"] = "FAIL"
    state, errors = matrix.validate_target_result(plan_for(), result, 1)

    assert state == "FAIL"
    assert errors


def test_pass_with_nonzero_driver_exit_fails():
    state, errors = matrix.validate_target_result(plan_for(), passing_result(), 3)

    assert state == "FAIL"
    assert any("driver returned 3" in error for error in errors)


def test_pass_with_failed_count_fails():
    result = passing_result()
    result["counts"] = {"failed": 2}

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "FAIL"
    assert any("counts.failed" in error for error in errors)


def test_unknown_state_fails():
    result = passing_result()
    result["state"] = "OK"

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "FAIL"
    assert any("invalid state" in error for error in errors)


def test_blocked_without_reason_fails():
    result = passing_result()
    result["state"] = "BLOCKED"

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "FAIL"
    assert any("blocked_reason" in error for error in errors)


def test_blocked_with_reason_is_preserved():
    result = passing_result()
    result["state"] = "BLOCKED"
    result["blocked_reason"] = "image pull failed"

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "BLOCKED"
    assert errors == []


def test_duplicate_assertion_id_fails():
    result = passing_result()
    result["assertions"].append({"id": "build", "status": "PASS"})

    state, errors = matrix.validate_target_result(plan_for(), result, 0)

    assert state == "FAIL"
    assert any("duplicate assertion" in error for error in errors)


@pytest.mark.parametrize(
    "state,code,expected",
    [
        ("PASS", 0, "PASS"),
        ("FAIL", 1, "FAIL"),
        ("NOT_RUN", 3, "NOT_RUN"),
        ("BLOCKED", 2, "BLOCKED"),
    ],
)
def test_summary_precedence(state, code, expected):
    overall, exit_code, counts = matrix.summarize_records([{"state": state}])

    assert overall == expected
    assert exit_code == code
    assert counts[state] == 1


def test_fail_outranks_blocked_and_not_run():
    records = [
        {"state": "PASS"},
        {"state": "NOT_RUN"},
        {"state": "BLOCKED"},
        {"state": "FAIL"},
    ]

    overall, exit_code, counts = matrix.summarize_records(records)

    assert (overall, exit_code) == ("FAIL", 1)
    assert counts == {"PASS": 1, "FAIL": 1, "BLOCKED": 1, "NOT_RUN": 1}


def test_not_run_is_not_success():
    overall, exit_code, _ = matrix.summarize_records([{"state": "NOT_RUN"}])

    assert overall == "NOT_RUN"
    assert exit_code == 3


@pytest.mark.parametrize(
    "target_arch,reference_arch,expected",
    [
        ("amd64", "amd64", "native"),
        ("arm64", "arm64", "native"),
        ("amd64", "arm64", "emulated"),
        ("arm64", "amd64", "emulated"),
    ],
)
def test_execution_class_follows_the_host(target_arch, reference_arch, expected):
    assert matrix.classify_execution(target_arch, reference_arch) == expected


def test_unknown_execution_arch_is_rejected():
    with pytest.raises(matrix.CatalogueError, match="unsupported target architecture"):
        matrix.classify_execution("s390x", "arm64")


def test_docker_is_an_approved_lifecycle_executable(monkeypatch, tmp_path):
    """The lifecycle runner resolves Docker through the shared allowlist."""
    from tools.lib import executable_validation

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text("#!/bin/sh\n", encoding="utf-8")
    docker.chmod(0o755)
    monkeypatch.setattr(
        executable_validation, "_APPROVED_EXECUTABLE_DIRS", (bin_dir,)
    )
    monkeypatch.setattr(
        executable_validation.shutil, "which", lambda _name: str(docker)
    )

    assert executable_validation.resolve_approved_executable("docker") == str(docker)
    assert matrix.resolve_docker() == str(docker)


def test_docker_path_shadowing_is_rejected(monkeypatch, tmp_path):
    """A writable PATH entry cannot supply the lifecycle runner's Docker."""
    from tools.lib import executable_validation

    fake_docker = tmp_path / "docker"
    fake_docker.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_docker.chmod(0o755)
    monkeypatch.setattr(
        executable_validation.shutil, "which", lambda _name: str(fake_docker)
    )

    assert executable_validation.resolve_approved_executable("docker") is None
    assert not matrix._docker_available()


@pytest.mark.parametrize(
    "driver",
    [
        "run_nginx_org_deb_lifecycle.sh",
        "run_nginx_org_rpm_lifecycle.sh",
        "run_official_nginx_lifecycle.sh",
        "run_ubuntu_native_deb_lifecycle.sh",
    ],
)
def test_lifecycle_driver_phase_labels_are_literals(driver):
    """Drivers define their phase labels instead of self-referencing unset values."""
    text = (
        Path(matrix.__file__).resolve().parent / driver
    ).read_text(encoding="utf-8")
    for name, value in (
        ("PHASE_BASELINE", "baseline"),
        ("PHASE_CANDIDATE", "candidate"),
        ("PHASE_ROLLBACK", "rollback"),
        ("ASSERT_CLEANUP_COMPLETED", "cleanup_completed"),
    ):
        assert f'readonly {name}="{value}"' in text
        assert f'readonly {name}="${{{name}}}"' not in text


def test_ubuntu_driver_restores_site_config_after_replacement():
    """Replacement removes the site config; both later phases recreate it."""
    text = (
        Path(matrix.__file__).resolve().parent / "run_ubuntu_native_deb_lifecycle.sh"
    ).read_text(encoding="utf-8")
    assert text.count('write_lifecycle_site_config "${SITE_CONF}"') == 3


@pytest.mark.parametrize(
    "driver",
    ["run_nginx_org_deb_lifecycle.sh", "run_ubuntu_native_deb_lifecycle.sh"],
)
def test_deb_cleanup_checks_installed_status_not_residual_config(driver):
    """Removing a DEB leaves config-files state; cleanup must test installed only."""
    text = (Path(matrix.__file__).resolve().parent / driver).read_text(
        encoding="utf-8"
    )
    assert "dpkg-query -W -f='${db:Status-Status}'" in text
    assert 'if installed_package_version "${PACKAGE_NAME}"' not in text


def test_rpm_payload_lookup_accepts_both_archive_name_styles():
    """RPM payloads store module paths with or without a leading ./ prefix."""
    text = (
        Path(matrix.__file__).resolve().parent / "lib" / "rpm_helpers.sh"
    ).read_text(encoding="utf-8")
    assert 'local pattern="*${member##*/}"' in text
    assert '--to-stdout "${package_member}"' not in text


def test_container_timeout_reuses_approved_docker(monkeypatch, tmp_path):
    """Run and cleanup both use the resolved executable."""
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if len(calls) == 1:
            raise matrix.subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(matrix, "resolve_docker", lambda: "/usr/bin/docker")
    monkeypatch.setattr(matrix.subprocess, "run", run)
    rc, _ = matrix._run_container(["docker", "run"], tmp_path / "log", "test", 1)
    assert rc == 124
    assert calls == [
        ["/usr/bin/docker", "run"],
        ["/usr/bin/docker", "rm", "-f", "test"],
    ]


def test_ubuntu_replacement_pins_old_inode_for_both_transitions():
    """The old master no longer holds the module open during apt removal."""
    driver = Path(matrix.__file__).parent / "run_ubuntu_native_deb_lifecycle.sh"
    text = driver.read_text(encoding="utf-8")
    body = text.split("replace_module_deb() {", 1)[1].split('} 9<"${MODULE_PATH}"', 1)
    assert len(body) == 2
    assert body[0].index("apt-get remove") < body[0].index('install_module_deb "$@"')
    for phase in ("CANDIDATE", "ROLLBACK"):
        assert f'replace_module_deb "${{PHASE_{phase}}}"' in body[1]
        assert f'lc_assert_inode_changed "${{PHASE_{phase}}}"' in body[1]


def test_docker_refusal_blocks_only_one_target(monkeypatch, tmp_path):
    """Preflight passes, the first launch is refused, and the next succeeds."""
    docker = "/usr/bin/docker"
    approvals = iter([docker, None, docker])
    calls = []
    refused = plan_for()
    refused.target["id"] = "refused"
    catalogue = catalogue_document(required_target_ids=["refused", "alpha"])
    args = matrix.build_parser().parse_args(
        ["--baseline-dir", str(tmp_path), "--candidate-dir", str(tmp_path)]
    )

    def run(command, **kwargs):
        calls.append(command[:3])
        if command[1] == "run":
            output_dir, = tmp_path.iterdir()
            (output_dir / "alpha.json").write_text(
                json.dumps(passing_result()), encoding="utf-8"
            )
        return matrix.subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(matrix, "RESULTS_ROOT", tmp_path)
    monkeypatch.setattr(matrix, "build_plans", lambda *args: [refused, plan_for()])
    monkeypatch.setattr(
        matrix, "build_docker_command", lambda plan, *args: ["docker", "run", plan.target_id]
    )
    monkeypatch.setattr(matrix, "resolve_approved_executable", lambda name: next(approvals))
    monkeypatch.setattr(matrix.subprocess, "run", run)

    assert matrix.run_matrix(args, catalogue) == 2
    assert calls == [[docker, "info"], [docker, "run", "alpha"]]
    summary_path, = tmp_path.glob("*/summary.json")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["state"] == "BLOCKED"
    blocked, passed = summary["targets"]
    assert blocked["state"] == "BLOCKED"
    assert blocked["container_exit_code"] == 125
    log = summary_path.parent / "refused.log"
    assert blocked["log"] == str(log)
    assert "approved location" in log.read_text(encoding="utf-8")
    assert passed["state"] == "PASS"

@pytest.mark.parametrize("baseline,candidate", [
    ("0.9.5", "1.0.0-rc.3"), ("1.0.0-rc.3", "1.0.0"),
    ("1.0.0-rc.9", "1.0.0-rc.10"),
])
def test_upgrade_order(baseline, candidate):
    matrix.validate_upgrade(baseline, candidate)
    with pytest.raises(ValueError):
        matrix.validate_upgrade(candidate, baseline)


@pytest.mark.parametrize("version", ["../0.9.5", "1.0.0", "1.0.0-rc.01", "1.0.0+build"])
def test_invalid_or_equal_baseline(version):
    with pytest.raises(ValueError):
        matrix.validate_upgrade(version, "1.0.0")


def test_rehearsal_never_weakens_published_plan(tmp_path):
    catalogue = matrix.load_catalogue(matrix.DEFAULT_CATALOGUE)
    original = catalogue["targets"][0]["required_assertions"].copy()
    args = (catalogue, tmp_path, tmp_path, "0.9.5", "1.0.0", "arm64")
    plan = matrix.build_plans(*args, rehearsal_sums="a" * 64)[0]
    required = plan.target["required_assertions"]
    assert "candidate_brotli_body" in required
    assert "candidate_dispatch_sums" in required
    assert "baseline_signed_sums_signature_valid" in required
    assert "rollback_signed_sums_signature_valid" in required
    assert "candidate_artifact_sha256" in required
    assert "candidate_signed_sums_signature_valid" not in required
    assert any("baseline" in message and ".asc" in message for message in plan.errors)
    (tmp_path / "SHA256SUMS.asc").touch()
    plan = matrix.build_plans(*args, rehearsal_sums="a" * 64)[0]
    assert any("unexpected signature" in message for message in plan.errors)
    assert matrix.build_plans(*args)[0].target["required_assertions"] == original


def test_artifact_must_be_a_flat_regular_file(tmp_path):
    (tmp_path / "package").touch()
    (tmp_path / "link").symlink_to(tmp_path / "package")
    for name in ("link", "../package"):
        with pytest.raises(matrix.ArtifactError):
            matrix.resolve_artifact(tmp_path, name, "alpha")


@pytest.mark.parametrize("field,value", [
    ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_REF", "refs/heads/other"),
    ("GITHUB_SHA", "b" * 40), ("VERIFIED_REHEARSAL_SUMS", "invalid"),
])
def test_rehearsal_requires_verified_dispatch(monkeypatch, field, value):
    parser = matrix.build_parser()
    args = parser.parse_args(["--candidate-sha", "a" * 40])
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_REPOSITORY", "cnkang/nginx-markdown-for-agents")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setenv("VERIFIED_REHEARSAL_SUMS", "c" * 64)
    matrix._validate_rehearsal(args, parser)
    assert args.rehearsal_sums == "c" * 64
    monkeypatch.setenv(field, value)
    with pytest.raises(SystemExit, match="2"):
        matrix._validate_rehearsal(args, parser)


@pytest.mark.parametrize("version", ["0.9.6", "1.0.0-rc.4"])
def test_preparation_rehearsal_requires_exact_pin(monkeypatch, version):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_REPOSITORY", "cnkang/nginx-markdown-for-agents")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/rehearsal/brotli-package-pairs")
    monkeypatch.setenv("GITHUB_SHA", "f" * 40)
    branch = f"release/prepare-{version}"
    monkeypatch.setitem(matrix.PREPARATION_PINS, version, (branch, None))
    with pytest.raises(ValueError):
        matrix.rehearsal_branch(version, "a" * 40)
    monkeypatch.setitem(matrix.PREPARATION_PINS, version, (branch, "a" * 40))
    assert matrix.rehearsal_branch(version, "a" * 40) == branch
    for other_version, sha in ((version, "b" * 40), ("0.9.7", "a" * 40)):
        with pytest.raises(ValueError):
            matrix.rehearsal_branch(other_version, sha)
    monkeypatch.setenv("GITHUB_REPOSITORY", "other/repo")
    with pytest.raises(ValueError):
        matrix.rehearsal_branch(version, "a" * 40)
    monkeypatch.setenv("GITHUB_REPOSITORY", "cnkang/nginx-markdown-for-agents")
    for ref in ("main", branch):
        monkeypatch.setenv("GITHUB_REF", f"refs/heads/{ref}")
        with pytest.raises(ValueError):
            matrix.rehearsal_branch(version, "a" * 40)

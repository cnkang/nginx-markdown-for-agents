"""Regression checks for the Docker benchmark CLI and report handling."""

import json
import os
import stat
import sys
from unittest.mock import Mock

import pytest

from tools.perf import docker_module_benchmark as benchmark


IMAGE_ID = "sha256:" + "a" * 64
DIGEST = "sha256:" + "b" * 64
IMAGE_ROW = {"ID": IMAGE_ID, "Repository": "nginx", "Tag": "local", "Digest": DIGEST}


@pytest.fixture
def docker_stub(monkeypatch, tmp_path):
    image = {
        "Id": IMAGE_ID,
        "RepoDigests": [],
        "Architecture": "arm64",
        "Config": {"Labels": {}},
    }
    stub = Mock(
        side_effect=[json.dumps(IMAGE_ROW), json.dumps([image]), "a" * 64, "{}"]
    )
    monkeypatch.setattr(benchmark, "docker", stub)
    monkeypatch.setattr(benchmark, "scenario", Mock(return_value={"error_rate": 0.0}))
    monkeypatch.setattr(benchmark, "REPO_ROOT", tmp_path)
    return stub


def set_options(monkeypatch, output):
    monkeypatch.setattr(
        sys, "argv", ["benchmark", "--image=nginx:local", "--output", str(output)]
    )


def test_new_report_and_image_operand(monkeypatch, tmp_path, docker_stub):
    output = tmp_path / "report.json"
    set_options(monkeypatch, output)

    assert benchmark.main() == 0
    assert docker_stub.call_args_list[0].args == (
        "image",
        "ls",
        "--all",
        "--digests",
        "--no-trunc",
        "--format",
        "{{json .}}",
    )
    assert docker_stub.call_args_list[1].args == ("image", "inspect", "--", IMAGE_ID)
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert len(json.loads(output.read_text())["scenarios"]) == 4


@pytest.mark.parametrize(
    "reference",
    [
        "nginx:local",
        "docker.io/library/nginx:local",
        f"nginx@{DIGEST}",
        IMAGE_ID,
        "a" * 12,
    ],
)
def test_resolves_existing_local_references(monkeypatch, reference):
    monkeypatch.setattr(benchmark, "docker", Mock(return_value=json.dumps(IMAGE_ROW)))
    assert benchmark.resolve_local_image(reference) == IMAGE_ID


def test_resolves_only_latest_for_untagged_references(monkeypatch):
    other_id = "sha256:" + "c" * 64
    latest = dict(IMAGE_ROW, Tag="latest", ID=other_id)
    inventory = "\n".join(map(json.dumps, (IMAGE_ROW, latest)))
    monkeypatch.setattr(benchmark, "docker", Mock(return_value=inventory))
    assert benchmark.resolve_local_image("nginx") == other_id


@pytest.mark.parametrize("reference", ["nginx:missing", "a" * 12])
def test_rejects_unknown_or_ambiguous_local_reference(monkeypatch, reference):
    alternate = dict(IMAGE_ROW, ID=IMAGE_ID[:-1] + "b", Tag="other")
    inventory = "\n".join(map(json.dumps, (IMAGE_ROW, alternate)))
    monkeypatch.setattr(benchmark, "docker", Mock(return_value=inventory))
    with pytest.raises(ValueError, match="unambiguous reference"):
        benchmark.resolve_local_image(reference)


def test_rejects_option_like_image(monkeypatch, tmp_path, docker_stub):
    output = tmp_path / "report.json"
    monkeypatch.setattr(
        sys, "argv", ["benchmark", "--image=--format", "--output", str(output)]
    )

    with pytest.raises(SystemExit) as result:
        benchmark.main()

    assert result.value.code == 2
    docker_stub.assert_not_called()
    assert not output.exists()


def test_rejects_invalid_report_filename(monkeypatch, tmp_path, docker_stub):
    output = tmp_path / "report name.json"
    set_options(monkeypatch, output)

    with pytest.raises(SystemExit) as result:
        benchmark.main()

    assert result.value.code == 2
    docker_stub.assert_not_called()
    assert not output.exists()


@pytest.mark.parametrize("use_symlink", [False, True])
def test_report_preserves_existing_files(
    monkeypatch, tmp_path, docker_stub, use_symlink
):
    existing = tmp_path / "existing.json"
    existing.write_text("keep me", encoding="utf-8")
    output = existing
    if use_symlink:
        output = tmp_path / "report.json"
        output.symlink_to(existing)
    set_options(monkeypatch, output)

    with pytest.raises(SystemExit) as result:
        benchmark.main()

    assert result.value.code == 2
    assert existing.read_text(encoding="utf-8") == "keep me"


@pytest.mark.parametrize("symlink_parent", [False, True])
def test_report_stays_inside_checkout(
    monkeypatch, tmp_path, docker_stub, symlink_parent
):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    monkeypatch.setattr(benchmark, "REPO_ROOT", checkout)
    outside = tmp_path / "outside"
    outside.mkdir()
    parent = outside
    if symlink_parent:
        parent = checkout / "alias"
        parent.symlink_to(outside, target_is_directory=True)
    set_options(monkeypatch, parent / "report.json")

    with pytest.raises(SystemExit) as result:
        benchmark.main()

    assert result.value.code == 2
    assert not (outside / "report.json").exists()
    docker_stub.assert_not_called()


@pytest.mark.parametrize("outside", [False, True])
def test_report_refuses_dangling_link(monkeypatch, tmp_path, docker_stub, outside):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    monkeypatch.setattr(benchmark, "REPO_ROOT", checkout)
    target = (tmp_path if outside else checkout) / "missing.json"
    output = checkout / "report.json"
    output.symlink_to(target)
    set_options(monkeypatch, output)

    with pytest.raises(SystemExit) as result:
        benchmark.main()

    assert result.value.code == 2
    assert output.is_symlink()
    assert not target.exists()


def test_failed_http_request_closes_connection(monkeypatch):
    connection = Mock()
    connection.request.side_effect = OSError("connection failed")
    monkeypatch.setattr(
        benchmark.http.client, "HTTPConnection", Mock(return_value=connection)
    )

    assert benchmark.request(8080, benchmark.HTML_TYPE, benchmark.HTML_TYPE) is None
    connection.close.assert_called_once()


@pytest.mark.parametrize("paragraphs", [0, 99, 100])
@pytest.mark.parametrize("title", [b"", b"Benchmark\n\n"])
def test_markdown_request_requires_complete_fixture(monkeypatch, paragraphs, title):
    body = (
        title
        + b"# Benchmark fixture\n\n"
        + (b"A typical paragraph with **formatted text**.\n\n" * paragraphs)
    )
    response = Mock(status=200)
    response.getheader.return_value = benchmark.MARKDOWN_TYPE
    response.read.side_effect = [body[:1], body[1:]]
    connection = Mock()
    connection.getresponse.return_value = response
    monkeypatch.setattr(
        benchmark.http.client, "HTTPConnection", Mock(return_value=connection)
    )

    result = benchmark.request(8080, benchmark.MARKDOWN_TYPE, benchmark.MARKDOWN_TYPE)

    assert (result is not None) == (paragraphs == 100)


@pytest.fixture
def restrictive_umask():
    original_mask = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(original_mask)


def test_mounted_fixture_is_readable(
    monkeypatch, tmp_path, docker_stub, restrictive_umask
):
    output = tmp_path / "report.json"
    set_options(monkeypatch, output)
    mounted_modes = []

    def check_fixture(_image_id, root, *_arguments):
        mounted_modes.append(stat.S_IMODE((root / "fixture.html").stat().st_mode))
        return {"error_rate": 0.0}

    monkeypatch.setattr(benchmark, "scenario", check_fixture)
    assert benchmark.main() == 0
    assert mounted_modes == [0o644] * 4
    assert stat.S_IMODE(output.stat().st_mode) == 0o600


def test_mounted_config_is_readable(monkeypatch, tmp_path, restrictive_umask):
    def check_container_start(command, *_arguments):
        if command == "run":
            assert stat.S_IMODE((tmp_path / "nginx.conf").stat().st_mode) == 0o644
            return "test-container"
        if command == "port":
            return "127.0.0.1:8080"
        return ""

    monkeypatch.setattr(benchmark, "docker", check_container_start)
    monkeypatch.setattr(benchmark, "measure", Mock(return_value={"error_rate": 0.0}))
    mode = benchmark.ARM_UNLOADED
    assert benchmark.scenario(IMAGE_ID, tmp_path, mode, benchmark.HTML_TYPE, 1, 1) == {
        "error_rate": 0.0
    }


@pytest.mark.parametrize(
    "mode,loads_module,filter_directive",
    [
        (benchmark.ARM_UNLOADED, False, ""),
        (benchmark.ARM_LOADED_FILTER_OFF, True, "markdown_filter off;"),
        (benchmark.ARM_LOADED_FILTER_ON, True, "markdown_filter on;"),
    ],
)
def test_arm_configuration_separates_loading_from_enabling(
    mode, loads_module, filter_directive
):
    configuration = benchmark.arm_configuration(mode)

    assert bool(configuration["load_module"]) is loads_module
    assert configuration["filter_directive"] == filter_directive


def test_unsupported_arm_mode_is_rejected():
    with pytest.raises(ValueError, match="unsupported arm mode"):
        benchmark.arm_configuration("loaded")


@pytest.mark.parametrize(
    "mode,accept,expected",
    [
        (benchmark.ARM_UNLOADED, benchmark.HTML_TYPE, benchmark.HTML_TYPE),
        (benchmark.ARM_UNLOADED, benchmark.MARKDOWN_TYPE, benchmark.HTML_TYPE),
        (benchmark.ARM_LOADED_FILTER_OFF, benchmark.MARKDOWN_TYPE, benchmark.HTML_TYPE),
        (benchmark.ARM_LOADED_FILTER_ON, benchmark.HTML_TYPE, benchmark.HTML_TYPE),
        (
            benchmark.ARM_LOADED_FILTER_ON,
            benchmark.MARKDOWN_TYPE,
            benchmark.MARKDOWN_TYPE,
        ),
    ],
)
def test_expected_type_follows_the_arm(mode, accept, expected):
    assert benchmark.expected_type(mode, accept) == expected


def test_overhead_scenario_set_measures_module_residency(
    monkeypatch, tmp_path, docker_stub
):
    output = tmp_path / "overhead.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "benchmark",
            "--image=nginx:local",
            "--scenario-set=overhead",
            "--output",
            str(output),
        ],
    )
    measured = []

    def record(_image_id, _root, mode, accept, _requests, _concurrency):
        measured.append((mode, accept))
        return {"error_rate": 0.0}

    monkeypatch.setattr(benchmark, "scenario", record)

    assert benchmark.main() == 0
    assert [label for label, _, _ in benchmark.OVERHEAD_ARMS] == [
        "html_unloaded",
        "html_loaded_filter_off",
        "html_loaded_filter_on",
        "markdown_loaded_filter_on",
    ]
    # The ladder must go unloaded -> loaded+off -> loaded+on -> conversion so a
    # reader can subtract consecutive rungs.
    assert measured == [
        (benchmark.ARM_UNLOADED, benchmark.HTML_TYPE),
        (benchmark.ARM_LOADED_FILTER_OFF, benchmark.HTML_TYPE),
        (benchmark.ARM_LOADED_FILTER_ON, benchmark.HTML_TYPE),
        (benchmark.ARM_LOADED_FILTER_ON, benchmark.MARKDOWN_TYPE),
    ]
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["scenario_set"] == "overhead"
    assert len(report["scenarios"]) == 4

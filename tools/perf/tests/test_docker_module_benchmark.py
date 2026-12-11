"""Regression checks for the Docker benchmark CLI and report handling."""

import json
import sys
from unittest.mock import Mock

import pytest

from tools.perf import docker_module_benchmark as benchmark


@pytest.fixture
def docker_stub(monkeypatch):
    image = {
        "Id": "sha256:" + "a" * 64,
        "RepoDigests": [],
        "Architecture": "arm64",
        "Config": {"Labels": {}},
    }
    stub = Mock(side_effect=[json.dumps([image]), "a" * 64, "{}"])
    monkeypatch.setattr(benchmark, "docker", stub)
    monkeypatch.setattr(benchmark, "scenario", Mock(return_value={"error_rate": 0.0}))
    return stub


def set_options(monkeypatch, output):
    monkeypatch.setattr(
        sys, "argv", ["benchmark", "--image=--format", "--output", str(output)]
    )


def test_new_report_and_image_operand(monkeypatch, tmp_path, docker_stub):
    output = tmp_path / "report.json"
    set_options(monkeypatch, output)

    assert benchmark.main() == 0
    assert docker_stub.call_args_list[0].args == ("image", "inspect", "--", "--format")
    assert len(json.loads(output.read_text())["scenarios"]) == 4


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


def test_failed_http_request_closes_connection(monkeypatch):
    connection = Mock()
    connection.request.side_effect = OSError("connection failed")
    monkeypatch.setattr(
        benchmark.http.client, "HTTPConnection", Mock(return_value=connection)
    )

    assert benchmark.request(8080, benchmark.HTML_TYPE, benchmark.HTML_TYPE) is None
    connection.close.assert_called_once()

"""Regression checks for the slow-client benchmark tool."""

import socket
import threading

from unittest.mock import Mock

import pytest

from tools.perf import slow_client_benchmark as slow


def stub_response(body, content_type, status=200):
    """Return a stub HTTP response object for the fetch tests."""
    response = Mock(status=status)
    response.getheader.return_value = content_type
    response.read.side_effect = [body[:1], body[1:]]
    connection = Mock()
    connection.getresponse.return_value = response
    return connection


@pytest.mark.parametrize(
    "options,message",
    [
        (["--concurrency", "65"], "require 1-64 concurrent clients"),
        (["--requests", "7"], "require at least as many requests"),
        (["--slow-clients", "0"], "require 1-32 slow clients"),
        (["--abort-clients", "4"], "require 0 <= abort-clients < slow-clients"),
        (["--slow-rate-bytes-per-second", "0"], "require a positive slow-client byte rate"),
    ],
)
def test_invalid_client_settings_stop_before_docker(options, message, tmp_path, capsys, monkeypatch):
    """The CLI rejects invalid load settings before inspecting an image."""
    resolve = Mock()
    monkeypatch.setattr(slow, "resolve_local_image", resolve)
    output = tmp_path / "report.json"
    with pytest.raises(SystemExit) as error:
        slow.main(["--image", "nginx:local", "--output", str(output), *options])
    assert error.value.code == 2
    assert message in capsys.readouterr().err
    resolve.assert_not_called()
    assert not output.exists()


SMALL_FIXTURE = b"<html>fixture</html>"
LARGE_FIXTURE = b"<html>" + b"x" * 4096 + b"</html>"


@pytest.mark.parametrize(
    "accept,body,content_type,fixture,expected",
    [
        (slow.HTML_TYPE, SMALL_FIXTURE, slow.HTML_TYPE, SMALL_FIXTURE, True),
        (slow.HTML_TYPE, b"<html>other</html>", slow.HTML_TYPE, SMALL_FIXTURE, False),
        (
            slow.MARKDOWN_TYPE,
            b"# title formatted text",
            slow.MARKDOWN_TYPE,
            LARGE_FIXTURE,
            True,
        ),
        (
            slow.MARKDOWN_TYPE,
            LARGE_FIXTURE,
            slow.HTML_TYPE,
            LARGE_FIXTURE,
            False,
        ),
        (
            slow.MARKDOWN_TYPE,
            LARGE_FIXTURE,
            slow.MARKDOWN_TYPE,
            LARGE_FIXTURE,
            False,
        ),
    ],
)
def test_fetch_accepts_only_the_expected_representation(
    monkeypatch, accept, body, content_type, fixture, expected
):
    """fetch must reject a pass-through and an oversized body, not just count bytes."""
    monkeypatch.setattr(
        slow.http.client,
        "HTTPConnection",
        Mock(return_value=stub_response(body, content_type)),
    )

    outcome = slow.fetch(8080, accept, fixture)

    assert (outcome is not None) is expected


def test_fetch_returns_none_on_connection_failure(monkeypatch):
    connection = Mock()
    connection.request.side_effect = OSError("refused")
    monkeypatch.setattr(
        slow.http.client, "HTTPConnection", Mock(return_value=connection)
    )

    assert slow.fetch(8080, slow.HTML_TYPE, b"<html>fixture</html>") is None
    connection.close.assert_called_once()


def test_normal_batch_uses_the_representation_probe(monkeypatch):
    """A stubbed probe proves the batch path reaches a defined function."""
    calls = []

    def probe(port, accept, fixture):
        calls.append((port, accept))
        return (0.001, 0.002)

    monkeypatch.setattr(slow, "fetch", probe)

    summary = slow.normal_batch(8080, slow.HTML_TYPE, b"fixture", 3, 2)

    assert summary["succeeded"] == 3
    assert calls == [(8080, slow.HTML_TYPE)] * 3


def chunked_response(body):
    """Return a chunked HTTP response carrying ``body``."""
    return (
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: text/markdown\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"\r\n"
        + b"%x\r\n" % len(body)
        + body
        + b"\r\n0\r\n\r\n"
    )


def test_build_fixture_is_exactly_the_requested_size():
    fixture = slow.build_fixture(65536)

    assert len(fixture) == 65536
    assert fixture.startswith(b"<!doctype html>")
    assert fixture.endswith(b"</body></html>")


def test_build_fixture_rejects_an_impossible_size():
    with pytest.raises(ValueError, match="too small"):
        slow.build_fixture(8)


def test_build_request_carries_the_representation():
    request = slow.build_request("/fixture.html", slow.MARKDOWN_TYPE)

    assert request.startswith(b"GET /fixture.html HTTP/1.1\r\n")
    assert b"Accept: text/markdown\r\n" in request
    assert request.endswith(b"\r\n\r\n")


def test_parse_head_splits_headers_from_body():
    head, remainder = slow.parse_head(
        b"HTTP/1.1 200 OK\r\nContent-Type: text/markdown\r\n\r\nhello"
    )

    assert head["status"] == 200
    assert head["headers"]["content-type"] == "text/markdown"
    assert remainder == b"hello"


def test_parse_head_waits_for_the_terminator():
    assert slow.parse_head(b"HTTP/1.1 200 OK\r\n") == (None, b"HTTP/1.1 200 OK\r\n")


@pytest.mark.parametrize(
    "headers,body,expected",
    [
        ({"transfer-encoding": "chunked"}, b"data\r\n0\r\n\r\n", True),
        ({"transfer-encoding": "chunked"}, b"data\r\n", False),
        ({"content-length": "4"}, b"abcd", True),
        ({"content-length": "4"}, b"abc", False),
        ({}, b"abcd", False),
    ],
)
def test_body_complete_follows_the_framing(headers, body, expected):
    assert slow.body_complete(headers, body) is expected


def run_pair(server):
    """Run ``server`` against one socketpair peer and return the outcome."""
    client, peer = socket.socketpair()
    thread = threading.Thread(target=server, args=(peer,), daemon=True)
    thread.start()
    try:
        progress = ({"first_byte": 0}, threading.Lock())
        return slow.read_throttled(client, 10**9, None, progress), progress
    finally:
        client.close()
        peer.close()
        thread.join(timeout=5)


def test_read_throttled_reports_a_complete_chunked_body():
    body = b"# heading\n\nbody\n"

    def server(peer):
        peer.sendall(chunked_response(body))
        peer.close()

    outcome, progress = run_pair(server)

    assert outcome["completed"] is True
    assert outcome["status"] == 200
    assert outcome["chunked"] is True
    assert outcome["content_type"] == "text/markdown"
    assert outcome["body_complete"] is True
    assert outcome["first_byte_seconds"] is not None
    assert progress[0]["first_byte"] == 1


def test_read_throttled_treats_abort_as_cancellation():
    def server(peer):
        peer.sendall(
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: text/markdown\r\n"
            b"Transfer-Encoding: chunked\r\n"
            b"\r\n"
        )
        try:
            for _ in range(64):
                peer.sendall(b"1000\r\n" + b"y" * 4096 + b"\r\n")
            peer.sendall(b"0\r\n\r\n")
        except BrokenPipeError:
            # The client cancelled, which is exactly what the test asserts.
            pass
        peer.close()

    client, peer = socket.socketpair()
    thread = threading.Thread(target=server, args=(peer,), daemon=True)
    thread.start()
    try:
        outcome = slow.read_throttled(
            client, 10**9, 4096, ({"first_byte": 0}, threading.Lock())
        )
    finally:
        client.close()
        peer.close()
        thread.join(timeout=5)

    assert outcome["completed"] is False
    assert outcome["bytes_received"] >= 4096
    assert outcome["body_complete"] is False


def outcome(**overrides):
    """Return one slow-reader outcome with the fields correctness reads."""
    base = {
        "completed": True,
        "content_type": slow.MARKDOWN_TYPE,
        "chunked": True,
        "first_byte_seconds": 0.1,
        "body_complete": True,
    }
    base.update(overrides)
    return base


def phase(succeeded=10, requests=10):
    """Return one normal-client phase with the requested success count."""
    return {
        "requests": requests,
        "succeeded": succeeded,
        "error_rate": (requests - succeeded) / requests if requests else 0.0,
    }


def phases(outcomes, **overrides):
    """Return a phase mapping that satisfies every correctness check."""
    base = {
        "control": phase(),
        "under_slow_clients": phase(),
        "recovery": phase(),
        "all_readers_started_before_load": True,
        "resource_series": {
            "baseline": {"worker_rss_kib": 1000},
            "under_slow_clients": {"worker_rss_kib": 3000},
            "after_drain": {"worker_rss_kib": 1200},
        },
        "slow_client_outcomes": outcomes,
    }
    base.update(overrides)
    return base


def arguments(**overrides):
    """Return the argument subset correctness reads."""
    base = {"slow_clients": 2, "abort_clients": 1, "max_rss_delta_kib": None}
    base.update(overrides)
    return type("Args", (), base)()


def test_assess_correctness_accepts_a_clean_run():
    result = slow.assess_correctness(
        phases([outcome(), outcome(completed=False, body_complete=False)]),
        arguments(),
    )

    assert result["failed"] == []
    assert result["rss_delta_kib"] == 200


@pytest.mark.parametrize(
    "overrides,expected",
    [
        ({"control": phase(succeeded=5)}, "control_errors_zero"),
        (
            {"under_slow_clients": phase(succeeded=5)},
            "pressured_errors_zero",
        ),
        ({"recovery": phase(succeeded=5)}, "recovery_errors_zero"),
        (
            {"all_readers_started_before_load": False},
            "all_readers_started_before_load",
        ),
    ],
)
def test_assess_correctness_catches_phase_failures(overrides, expected):
    result = slow.assess_correctness(
        phases([outcome(), outcome(completed=False, body_complete=False)], **overrides),
        arguments(),
    )

    assert expected in result["failed"]


@pytest.mark.parametrize(
    "outcomes,expected",
    [
        ([outcome(first_byte_seconds=None)], "every_reader_got_first_byte"),
        (
            [outcome(body_complete=False)],
            "every_completed_reader_got_terminated_body",
        ),
        (
            [outcome(content_type=slow.HTML_TYPE)],
            "every_reader_streamed_markdown",
        ),
        ([outcome(chunked=False)], "readers_streamed_rather_than_buffered"),
        ([outcome(error="reset")], "no_reader_errors"),
        (
            [outcome(), outcome()],
            "completed_reader_count_matches",
        ),
        (
            [
                outcome(),
                outcome(completed=False, body_complete=False),
                outcome(completed=False, body_complete=False),
            ],
            "cancelled_reader_count_matches",
        ),
    ],
)
def test_assess_correctness_catches_reader_failures(outcomes, expected):
    result = slow.assess_correctness(
        phases(outcomes), arguments(slow_clients=2, abort_clients=1)
    )

    assert expected in result["failed"]


def test_rss_bound_is_only_checked_when_requested():
    clean = phases([outcome(), outcome(completed=False, body_complete=False)])

    assert "rss_drained_within_bound" not in slow.assess_correctness(
        clean, arguments()
    )["checks"]
    assert slow.assess_correctness(
        clean, arguments(max_rss_delta_kib=100)
    )["failed"] == ["rss_drained_within_bound"]
    assert slow.assess_correctness(clean, arguments(max_rss_delta_kib=500))["failed"] == []


def test_rss_delta_is_unknown_without_samples():
    assert (
        slow.rss_delta({"baseline": {}, "after_drain": {}}) is None
    )

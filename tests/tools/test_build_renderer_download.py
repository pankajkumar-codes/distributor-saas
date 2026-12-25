"""scripts/build_renderer.py asks a busy package server again instead of failing the build (#787)."""

import hashlib
import importlib.util
import io
import urllib.error
from pathlib import Path

import pytest

URL = "https://packages.example/file.conda"
SPEC = importlib.util.spec_from_file_location("build_renderer", Path(__file__).parents[2] / "scripts" / "build_renderer.py")
build_renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_renderer)


def http(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(URL, code, "refused", {}, None)


@pytest.fixture
def server(monkeypatch, tmp_path):
    """Plays the given answers in order; returns the waits between the tries."""
    waits: list[int] = []

    def play(*answers):
        left = list(answers)

        def urlopen(url, timeout):
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer)

        monkeypatch.setattr(build_renderer.urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(build_renderer.time, "sleep", waits.append)
        monkeypatch.setattr(build_renderer, "CACHE", tmp_path)
        return waits

    return play


def test_a_busy_server_or_a_lost_connection_is_asked_again(server):
    waits = server(http(503), http(429), ConnectionResetError(), b"ok")
    assert build_renderer.fetch(URL, hashlib.sha256(b"ok").hexdigest()) == b"ok"
    assert waits == [2, 4, 8]


def test_a_server_that_stays_busy_fails_after_five_tries(server):
    waits = server(*[http(503)] * 5)
    with pytest.raises(urllib.error.HTTPError):
        build_renderer.download(URL)
    assert waits == [2, 4, 8, 16]


def test_a_missing_file_fails_at_once(server):
    waits = server(http(404))
    with pytest.raises(urllib.error.HTTPError):
        build_renderer.download(URL)
    assert waits == []


def test_a_wrong_checksum_is_never_retried(server):
    waits = server(b"tampered", b"ok")
    with pytest.raises(SystemExit, match="sha256 mismatch"):
        build_renderer.fetch(URL, hashlib.sha256(b"ok").hexdigest())
    assert waits == []

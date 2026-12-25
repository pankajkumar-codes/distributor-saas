"""The first request's one-time work happens while the Lambda instance starts (#788)."""

import json
import logging

import pytest
from mangum import Mangum

from app import api


@pytest.fixture()
def on_lambda(monkeypatch):
    built = []
    monkeypatch.setattr(api, "on_lambda", lambda: True)
    monkeypatch.setattr(api.db, "engine", lambda: built.append("engine"))
    return built


def test_off_lambda_it_does_nothing(monkeypatch):
    monkeypatch.setattr(api, "on_lambda", lambda: False)
    monkeypatch.setattr(api, "handler", lambda *_: pytest.fail("the warm-up ran outside Lambda"))
    monkeypatch.setattr(api.db, "engine", lambda: pytest.fail("the engine was built outside Lambda"))
    api.warm_up()


def test_the_warm_up_event_is_a_health_check_the_app_answers():
    # A new adapter, as in a new instance: an earlier test may have closed the event loop the module's own one uses.
    answer = Mangum(api.asgi, lifespan="off")(api._WARM_UP_EVENT, None)
    assert answer["statusCode"] == 200
    assert json.loads(answer["body"]) == {"status": "ok"}


def test_on_lambda_it_answers_a_health_check_and_builds_the_engine(monkeypatch, on_lambda):
    events = []
    monkeypatch.setattr(api, "handler", lambda event, context: events.append(event))
    api.warm_up()
    assert events == [api._WARM_UP_EVENT]
    assert on_lambda == ["engine"]


def test_a_failed_warm_up_is_logged_and_never_stops_the_start(monkeypatch, on_lambda, caplog):
    def broken():
        raise RuntimeError("no settings")

    monkeypatch.setattr(api.db, "engine", broken)
    with caplog.at_level(logging.ERROR):
        api.warm_up()
    assert "warm-up failed" in caplog.text

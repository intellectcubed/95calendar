"""The API key check: protected routes need the X-API-Key header, /health does not."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.api_key import API_KEY_ENV, install_api_key_check, key_is_valid


def make_app():
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "healthy"}

    @app.get("/")
    def command():
        return {"ok": True}

    @app.post("/calendar/day/{d}/apply")
    def apply(d: str):
        return {"applied": d}

    install_api_key_check(app)
    return app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv(API_KEY_ENV, "s3cret-key")
    return TestClient(make_app())


def test_key_must_match_exactly():
    assert key_is_valid("abc", "abc")
    assert not key_is_valid("abd", "abc")
    assert not key_is_valid("", "abc")
    assert not key_is_valid(None, "abc")


def test_no_key_configured_refuses_everything(monkeypatch):
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    client = TestClient(make_app())
    assert client.get("/", headers={"X-API-Key": "anything"}).status_code == 401
    assert key_is_valid("", "") is False


def test_protected_routes_refuse_a_missing_key(client):
    assert client.get("/").status_code == 401
    assert client.post("/calendar/day/20251110/apply").status_code == 401


def test_protected_routes_refuse_a_wrong_key(client):
    assert client.get("/", headers={"X-API-Key": "wrong"}).status_code == 401


def test_protected_routes_accept_the_right_key(client):
    assert client.get("/", headers={"X-API-Key": "s3cret-key"}).json() == {"ok": True}
    assert client.post("/calendar/day/20251110/apply", headers={"X-API-Key": "s3cret-key"}).status_code == 200


def test_health_needs_no_key(client):
    assert client.get("/health").json() == {"status": "healthy"}


def test_key_in_the_url_is_not_accepted(client):
    assert client.get("/?key=s3cret-key").status_code == 401

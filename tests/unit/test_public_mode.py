"""Hosted tour mode: the read-only gate, the owner unlock, and keeping the agent unloaded.

No model, Jev or network call happens here. Unlocked routes are exercised only through
paths that stop before any model call (reset, and a run with an unknown profile).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import public_mode
from public_mode import MAX_OWNER_MISSES, OWNER_HEADER, OWNER_WINDOW_SECONDS, Gate

ROOT = Path(__file__).resolve().parents[2]
OWNER = {OWNER_HEADER: "correct horse"}


@pytest.fixture
def build(monkeypatch):
    """Import a fresh server.py under the given environment, with the agent unloaded."""

    def _build(
        public: bool = True, owner_key: str | None = "correct horse", hosts: str = ""
    ):
        monkeypatch.setenv("SWITCHBOARD_PUBLIC", "1" if public else "0")
        for name, value in (
            ("SWITCHBOARD_OWNER_KEY", owner_key),
            ("SWITCHBOARD_ALLOWED_HOSTS", hosts),
        ):
            if value:
                monkeypatch.setenv(name, value)
            else:
                monkeypatch.delenv(name, raising=False)
        sys.modules.pop("app.live", None)
        sys.modules.pop("server", None)
        import server

        # No `with`: that would run the startup hook. localhost is an allowed host.
        return server, TestClient(server.server, base_url="http://localhost")

    yield _build
    sys.modules.pop("app.live", None)
    sys.modules.pop("server", None)


# --- the read-only gate ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/run"),
        ("post", "/api/demo/reset"),
        ("post", "/api/approve/some-run"),
        ("post", "/api/anything-new"),
        ("put", "/api/run"),
        ("delete", "/api/run"),
        ("patch", "/"),
    ],
)
def test_every_write_is_refused_for_a_visitor(build, method, path):
    _, client = build()
    resp = getattr(client, method)(path, **({"json": {}} if method != "delete" else {}))
    assert resp.status_code == 403
    assert resp.json()["detail"] == public_mode.PUBLIC_REFUSAL


def test_reads_work_for_a_visitor(build):
    _, client = build()
    assert client.get("/").status_code == 200
    health = client.get("/api/health").json()
    assert health == {"mode": "public", "key": "missing", "owner_denied": False}
    profiles = client.get("/api/profiles")
    assert profiles.status_code == 200
    assert [p["id"] for p in profiles.json()["profiles"]] == [
        "user_a",
        "user_b",
        "manager",
    ]


def test_a_public_visitor_never_loads_the_agent(build):
    _, client = build()
    client.get("/")
    client.get("/api/health")
    client.get("/api/profiles")
    client.post("/api/run", json={"text": "hi"})  # refused
    assert (
        client.get("/api/stream/not-a-run").status_code == 404
    )  # no import to answer this
    assert "app.live" not in sys.modules


def test_security_headers_and_no_cache(build):
    _, client = build()
    resp = client.get("/api/health")
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["Cache-Control"] == "no-cache"


def test_an_unlisted_host_is_refused(build):
    _, _ = build(hosts="switchboard.example")
    import server

    client = TestClient(server.server, base_url="http://evil.example")
    assert client.get("/api/health").status_code == 400
    ok = TestClient(server.server, base_url="http://switchboard.example")
    assert ok.get("/api/health").status_code == 200


# --- the owner unlock -----------------------------------------------------------------


def test_the_owner_can_reach_a_listed_route_and_the_agent_loads(build):
    _, client = build()
    resp = client.post(
        "/api/run", json={"text": "hello", "profile": "nobody"}, headers=OWNER
    )
    assert (
        resp.status_code == 400
    )  # past the gate, stopped at the handler, no model call
    assert resp.json()["detail"] == "unknown profile"
    assert "app.live" in sys.modules


def test_the_owner_can_reset_the_demo_data(build):
    _, client = build()
    resp = client.post("/api/demo/reset", headers=OWNER)
    assert resp.status_code == 200
    assert resp.json() == {"status": "reset"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/anything-new"),
        ("put", "/api/run"),
        ("delete", "/api/run"),
        ("post", "/"),
    ],
)
def test_the_owner_may_do_only_what_is_listed(build, method, path):
    _, client = build()
    resp = getattr(client, method)(path, headers=OWNER)
    assert resp.status_code == 403


def test_owner_health_shows_owner_mode_without_a_key_value(build, monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "ts-secret-value")
    _, client = build()
    body = client.get("/api/health", headers=OWNER)
    assert body.json() == {"mode": "owner", "key": "present", "owner_denied": False}
    assert "ts-secret-value" not in body.text
    assert "correct horse" not in body.text


def test_a_wrong_passphrase_is_refused_and_reported_as_denied(build):
    _, client = build()
    bad = {OWNER_HEADER: "nope"}
    assert client.post("/api/demo/reset", headers=bad).status_code == 403
    assert client.get("/api/health", headers=bad).json()["owner_denied"] is True


def test_with_no_passphrase_configured_there_is_no_unlock(build):
    _, client = build(owner_key=None)
    assert (
        client.post("/api/demo/reset", headers={OWNER_HEADER: "anything"}).status_code
        == 403
    )
    assert client.post("/api/demo/reset", headers={OWNER_HEADER: ""}).status_code == 403


# --- lockout --------------------------------------------------------------------------


def test_repeated_misses_lock_the_unlock_then_it_recovers():
    now = [1000.0]
    gate = Gate(public=True, owner_key="right", clock=lambda: now[0])
    for _ in range(MAX_OWNER_MISSES):
        assert gate.check_owner("wrong") is False
    assert gate.check_owner("right") is False  # locked, even for the right passphrase
    now[0] += OWNER_WINDOW_SECONDS + 1
    assert gate.check_owner("right") is True  # the window has passed


def test_a_right_passphrase_does_not_count_as_a_miss():
    gate = Gate(public=True, owner_key="right")
    for _ in range(MAX_OWNER_MISSES * 2):
        assert gate.check_owner("right") is True


def test_local_mode_has_no_gate(build):
    gate = Gate(public=False)
    assert gate.check_owner("") is True
    _, client = build(public=False, owner_key=None)
    # Not refused: it reaches the handler, which rejects the unknown profile.
    resp = client.post("/api/run", json={"text": "hi", "profile": "nobody"})
    assert resp.status_code == 400
    assert client.get("/api/health").json()["mode"] == "local"


# --- configuration --------------------------------------------------------------------


def test_a_bad_public_flag_stops_startup():
    with pytest.raises(ValueError, match="SWITCHBOARD_PUBLIC"):
        public_mode.from_env({"SWITCHBOARD_PUBLIC": "yes"})


def test_from_env_reads_hosts_and_key():
    gate = public_mode.from_env(
        {
            "SWITCHBOARD_PUBLIC": "1",
            "SWITCHBOARD_OWNER_KEY": " k ",
            "SWITCHBOARD_ALLOWED_HOSTS": "a.dev, b.dev ,",
        }
    )
    assert (
        gate.public
        and gate.owner_key == "k"
        and gate.allowed_hosts == ("a.dev", "b.dev")
    )
    assert public_mode.from_env({}).public is False


def test_the_exported_profile_menu_matches_policy():
    """The tour serves a stored copy. If policy.toml changes, re-run scripts/export_profiles.py."""
    from app import identity

    stored = json.loads(
        (ROOT / "recordings" / "profiles.json").read_text(encoding="utf-8")
    )
    assert stored == {"profiles": identity.catalog(), "default": "user_a"}


def test_the_gate_module_does_not_import_the_agent():
    """public_mode.py must stay light: importing it may not pull in app/ (which builds the agent)."""
    source = (ROOT / "public_mode.py").read_text(encoding="utf-8")
    assert "from app" not in source and "import app" not in source


# --- the page: a visitor can type nothing ----------------------------------------------


def _body_tag(html: str) -> str:
    """The real <body ...> tag, not the same text inside a comment."""
    import re

    return re.search(r"^<body[^>]*>", html, re.MULTILINE).group(0)


def test_the_public_page_is_marked_tour_only_before_first_paint(build):
    _, client = build()
    assert _body_tag(client.get("/").text) == '<body class="tour-only">'


def test_the_local_page_is_not_marked(build):
    _, client = build(public=False, owner_key=None)
    assert _body_tag(client.get("/").text) == "<body>"


def test_the_page_hides_input_and_guards_runs():
    """The composer, chips and persona menu are hidden by CSS, and runLive refuses in the page too."""
    source = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert ".tour-only #chips, .tour-only #form { display: none; }" in source
    assert ".tour-only .id-btn { pointer-events: none; }" in source
    assert "if (isTourOnly()) return;" in source
    assert 'id="tour-start"' in source  # the one thing a visitor can do: play the tour
    assert "x-switchboard-owner" in source  # the owner unlock sends the passphrase


def test_the_owner_form_stays_hidden_unless_asked_for():
    source = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert '<form class="owner-form" id="owner-form" hidden>' in source
    assert "location.hash !== '#owner'" in source


def test_on_a_phone_the_tour_note_is_pinned_to_the_viewport():
    source = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert ".tour-only .composer { position: fixed;" in source


def test_a_replayed_approval_makes_no_real_request():
    source = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert (
        "replaying && typeof url === 'string' && url.startsWith('/api/approve/')"
        in source
    )

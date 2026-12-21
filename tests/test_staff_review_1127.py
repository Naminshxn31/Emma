"""The staff server after the review of 27 Nov evening (staff-page reviewer, verified): a cross-site POST, a bad body, a
press from a stale page, the watcher's read, the old reset under card 2, the logo answer, a film under a restart, and the
cue cache that made /ceremony/state slow."""
from __future__ import annotations

import time

import pytest

from app import ceremony_restart, event_script
from tests.test_ceremony_restart_button import _card_two_closed, _finish, srv  # noqa: F401 -- fixtures

NEXT = "/ceremony/order/next"


def test_a_cross_site_post_is_refused_and_our_own_pages_are_not(srv, monkeypatch):     # noqa: F811
    from app import event_order

    pressed = []

    async def nxt(expect=None):
        pressed.append(expect)
        return {"ok": True}

    monkeypatch.setattr(event_order, "next", nxt)
    r = srv.post(NEXT, json={}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403 and r.json()["error"] == "cross_site" and pressed == []
    r = srv.post(NEXT, json={}, headers={"Sec-Fetch-Site": "same-site"})      # (the robot's other listener)
    assert r.status_code == 403 and pressed == []
    assert srv.post(NEXT, json={}, headers={"Sec-Fetch-Site": "same-origin"}).json() == {"ok": True}
    assert srv.post(NEXT, json={}).json() == {"ok": True}                   # (no header: a script, not a browser page)
    assert len(pressed) == 2


@pytest.mark.parametrize("raw", [b"{not json", b"[1, 2]", b"x" * 5000])
def test_a_bad_body_is_a_400_never_the_next_step_whatever_it_is(srv, monkeypatch, raw):    # noqa: F811
    from app import event_order

    pressed = []

    async def nxt(expect=None):
        pressed.append(expect)
        return {"ok": True}

    monkeypatch.setattr(event_order, "next", nxt)
    r = srv.post(NEXT, content=raw, headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and pressed == []


@pytest.mark.parametrize("path,body", [(NEXT, {}), ("/ceremony/order/step", {"n": 1, "i": 0}),
                                       ("/ceremony/order/skip", {"n": 1, "i": 0}), ("/ceremony/restart", {}),
                                       ("/ceremony/order/reset", {})])
def test_a_press_from_a_page_whose_state_is_stale_does_nothing(srv, monkeypatch, path, body):   # noqa: F811
    from app import event_order

    touched = []

    async def anything(*a, **k):
        touched.append(a)
        return {"ok": True}

    for name in ("next", "press", "skip"):
        monkeypatch.setattr(event_order, name, anything)
    monkeypatch.setattr(event_order, "reset_order", lambda: touched.append("reset") or {"ok": True})
    monkeypatch.setattr(ceremony_restart, "restart", anything)
    old = {**body, "seen": time.time() - 60}
    r = srv.post(path, json=old).json()
    assert r["ok"] is False and r["error"] == "stale_page" and touched == [], path
    fresh = srv.post(path, json={**body, "seen": time.time() - 1}).json()
    assert fresh.get("error") != "stale_page" and touched, path


def test_the_watchers_read_holds_no_walk_alive(srv, monkeypatch):      # noqa: F811
    """Review 27 Nov evening: scripts/ceremony_watch.py polled /ceremony/state every 3 s -- the walk's dead man's switch
    (EVENT_WALK_HEARTBEAT_S) stayed fed after every staff phone had gone, and a roaming walk went on."""
    from app import event_walk

    beats = []
    monkeypatch.setattr(event_walk, "heartbeat", lambda: beats.append(1))
    assert srv.get("/ceremony/state?watch=1").status_code == 200 and beats == []
    assert srv.get("/ceremony/state").status_code == 200 and beats == [1]
    from pathlib import Path

    watch = (Path(__file__).resolve().parents[1] / "scripts" / "ceremony_watch.py").read_text(encoding="utf-8")
    assert "/ceremony/state?watch=1" in watch


def test_the_old_reset_never_resets_under_card_two(srv):      # noqa: F811
    from app import ceremony_follow, event_order

    _finish()
    _card_two_closed()
    marks = dict(event_order.STATE["marks"])
    r = srv.post("/ceremony/order/reset", json={}).json()
    assert r["ok"] is False and r["error"] == "card2_on" and "เริ่มต้นใหม่" in r["error_th"]
    assert event_order.STATE["marks"] == marks
    ceremony_follow.stop("test")
    assert srv.post("/ceremony/order/reset", json={}).json() == {"ok": True}


def test_the_old_reset_asks_the_restarts_gate(srv, monkeypatch):      # noqa: F811
    from app import event_walk

    monkeypatch.setattr(event_walk, "walking", lambda: True)
    r = srv.post("/ceremony/order/reset", json={}).json()
    assert r["ok"] is False and r["busy"] == "walking"


def test_the_logo_says_whether_a_hall_screen_got_it(srv, monkeypatch):     # noqa: F811
    from app import face_mirror

    monkeypatch.setattr(face_mirror, "logo", lambda: None)
    monkeypatch.setattr(face_mirror, "hall_up", lambda: False)
    r = srv.post("/event/big-screen", json={"want": "logo"}).json()
    assert r["ok"] is False and r["error"] == "no_hall_page"
    monkeypatch.setattr(face_mirror, "hall_up", lambda: True)
    assert srv.post("/event/big-screen", json={"want": "logo"}).json() == {"ok": True, "want": "logo"}


def test_a_restart_waits_for_a_film_on_the_hall_screen(srv, monkeypatch):     # noqa: F811
    from app import event_clips

    monkeypatch.setattr(event_clips, "active", lambda: True)
    r = srv.post("/ceremony/restart", json={}).json()
    assert r["ok"] is False and r["busy"] == "film" and r["error_th"] == ceremony_restart.BUSY_TH["film"]


def test_the_cues_are_normalised_once_per_file_and_handed_out_as_copies(srv, monkeypatch):     # noqa: F811
    calls = []
    real = event_script._normalise
    monkeypatch.setattr(event_script, "_normalise", lambda raw: calls.append(1) or real(raw))
    event_script.reset()
    first = event_script.cues()
    n = len(calls)
    assert n == len(first) > 0
    again = event_script.cues()
    assert len(calls) == n and again == first and again[0] is not first[0]   # (cached; a copy each time)
    again[0]["en"] = "changed by a caller"
    assert event_script.cues()[0]["en"] == first[0]["en"]
    doc = event_script.load()
    assert event_script.cues(doc) == first and len(calls) == 2 * n          # (a document handed in: never the cache)
    event_script.reset()
    event_script.cues()
    assert len(calls) == 3 * n

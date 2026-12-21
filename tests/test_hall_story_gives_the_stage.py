"""A story left up on the hall gives the stage to the debut and to "ขึ้นโลโก้" (1 Dec 2026, the owner's photo of the LED wall
during card 1 in the gamepad mode: "หน้าจอตอนกระแทกค้างหรืออะไรไม่ตรงเลย" -- a still building on the screen through the hit;
"ขึ้นโลโก้ก็เหมือนกัน").

An off-script answer of the ceremony's call (CEREMONY_OFFSCRIPT_STORIES, present_story) puts a story on the hall:
body.mirror-story, and voice-preview.html's rule `html.mirror.mirror-show body.mirror-story > .cs-stage.cs-idle-on:not(.cs-up)`
hides the film's whole stage under it. The debut adds no `cs-up`: it played hidden -- its sound alone in the room -- and the
held logo / the event's backdrop of "ขึ้นโลโก้" were hidden the same way. Nothing in the ceremony took the story down, and
face_mirror handed it again to a hall page reopened meanwhile (`_join`: `_state["story"]`).

Now the debut (`ceremony_reveal`) and the staff's logo (`mirror_logo`) take it down on the page, and the server forgets it,
so a page that joins after them is not handed it again. Run on the real /mirror page and the real mirror_server, in
Chromium. Seen RED with the change undone (the page's two endStory() lines / the two `story=None`)."""
from __future__ import annotations

import asyncio
import secrets
import socket
import time

import pytest

from app import ceremony_reveal, face_mirror, stories
from app.config import settings
from tests.test_ceremony_acts import real  # noqa: F401 -- fixture, used by name

STORY = "sky_pool_where"          # one of data/ceremony/offscript_stories.json's topics

LOOK = """() => { const st = document.querySelector('.cs-stage');
  return {story: document.body.classList.contains('mirror-story'),
          stage: !!st && getComputedStyle(st).visibility === 'visible' && +getComputedStyle(st).opacity > 0.5,
          dbt: !!st && st.classList.contains('cs-dbt-on'), rest: document.documentElement.classList.contains('mirror-rest')}; }"""


def _story_result() -> dict:
    catalog = stories.load_catalog()
    payload = stories.page_payload(stories.available(catalog)[STORY], catalog)
    return {"type": "tool_result", "result": {"ok": True, "screen": "story", "topic": STORY, "story": payload}}


@pytest.fixture
def hall_call(real, monkeypatch):
    """The ceremony's call up, its screens empty; the owner has listened to the debut's mix."""
    monkeypatch.setattr(settings, "mirror_token", secrets.token_urlsafe(12))
    monkeypatch.setattr(settings, "catwalk_music", False)
    monkeypatch.setattr(settings, "ceremony_follow_host", False)
    monkeypatch.setattr(ceremony_reveal, "_listened", lambda: True)
    face_mirror.reset()
    ceremony_reveal.reset()
    yield
    face_mirror.reset()
    ceremony_reveal.reset()


def test_the_server_forgets_the_story_on_the_debut_and_the_logo(hall_call):
    face_mirror.call_started()
    face_mirror.publish_json({"type": "ready", "profile": "ceremony", "output_rate": 24000})
    face_mirror.publish_json(_story_result())
    assert any('"screen": "story"' in m for m in face_mirror.snapshot())
    face_mirror.logo()
    assert not any('"screen": "story"' in m for m in face_mirror.snapshot()), "the logo: a joining screen gets no story"
    face_mirror.publish_json(_story_result())
    face_mirror.reveal({**ceremony_reveal.info(), "seq": 1})
    assert not any('"screen": "story"' in m for m in face_mirror.snapshot()), "the debut: a joining screen gets no story"


def _chromium():
    try:
        from playwright.async_api import async_playwright  # noqa: F401
    except ImportError:
        pytest.skip("playwright is not installed -- NOT checked here: that a story left up gives the stage to the debut")


async def _page_run(press: str) -> list:
    import uvicorn
    from playwright.async_api import async_playwright

    from app import mirror_server

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(mirror_server.app, host="127.0.0.1", port=port, lifespan="off",
                                           log_level="warning", access_log=False))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    face_mirror.call_started()
    face_mirror.publish_json({"type": "ready", "profile": "ceremony", "output_rate": 24000})
    seen = []
    try:
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(headless=True, args=["--autoplay-policy=no-user-gesture-required",
                                                                        "--disable-webgl", "--disable-3d-apis"])
            except Exception as exc:                                         # noqa: BLE001
                pytest.skip("headless Chromium is not installed (%s) -- NOT checked here" % str(exc).splitlines()[0])
            page = await browser.new_page(viewport={"width": 1280, "height": 720})
            await page.goto("http://127.0.0.1:%d/mirror?token=%s&sound=1&show=1" % (port, settings.mirror_token))
            await page.wait_for_function("() => !!window.CeremonyShow && !!document.querySelector('.cs-idle video')",
                                         timeout=20000)
            for _ in range(100):
                if face_mirror.screens():
                    break
                await asyncio.sleep(0.05)
            face_mirror.publish_json(_story_result())
            await page.wait_for_function("() => document.body.classList.contains('mirror-story')", timeout=10000)
            await asyncio.sleep(1.0)                                         # (the stage's own fade under it: .35 s)
            seen.append(("story", await page.evaluate(LOOK)))
            if press == "debut":
                r = await ceremony_reveal.start()
                assert r["ok"], r
                await asyncio.sleep(r["impact_in_s"] + 1.0)                  # (past its hit: the lit debut)
            else:
                face_mirror.logo()
                await asyncio.sleep(1.5)
            seen.append((press, await page.evaluate(LOOK)))
            await browser.close()
    finally:
        server.should_exit = True
        await task
    return seen


@pytest.mark.timeout(120)
@pytest.mark.parametrize("press", ["debut", "logo"])
def test_a_story_left_up_gives_the_stage(press, hall_call):
    """The real page: a story up (the stage hidden under it, as designed for an off-script answer), then the debut's
    press -- past its hit the stage is SEEN, the debut on it, no story -- or "ขึ้นโลโก้": the stage seen, at rest."""
    _chromium()
    seen = asyncio.run(_page_run(press))
    before, after = seen[0][1], seen[1][1]
    assert before["story"] and not before["stage"], before                  # (the stage under a story: the old rule, kept)
    assert not after["story"] and after["stage"], after
    if press == "debut":
        assert after["dbt"], after
    else:
        assert after["rest"], after

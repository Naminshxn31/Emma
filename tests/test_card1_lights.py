"""The ceremony's lights (owner 25 Nov 2026 ~18:30 "เพิ่มปิดไฟได้เลย ให้มันอยู่ตอนเปิดตัวการ์ดแรกเลย", ~18:40 "ตอนหุ่นเดินถึง
คุณมิกิ เปิดไฟอันแรกพอ / แล้วการ์ดสองก็เปิดไฟที่อันแรกพอ เพราะเป็นที่มิกิอยู่ ส่วนการ์ด 3 ก็เปิดอันที่สามเพิ่มมา").

Two Shelly 2PM Gen4 on the robot's Wi-Fi, local RPC without auth. CEREMONY_LIGHTS = "moment:on|off:ip/ch,...;..." --
card1 (the press: all off), miki (her arrival at Khun Miki: the counter on), card2 (the counter on), spot.beside_globe
(card 3: the lights all round on). Empty = nothing is sent. Never a reason for anything to stop.

Card 1's press is the one moment waited for (owner 25 Nov ~21:50 after rehearsing it: "จะมีตอนแรกที่เพลงมาก่อนที่ไฟจะดับอีก"):
the debut's music (the screen's start) only after its switches answered, LIGHTS_FIRST_CAP_S at most; every time of the
run counts from the screen's start, not the press. Every other moment is never waited for."""
from __future__ import annotations

import asyncio
import inspect
import json
import threading
import time

import pytest

from app import event_host, event_order, event_tour, event_walk
from app.config import settings
from tests.test_ceremony_opening import _mark, _polls, _run, _until, stage  # noqa: F401 -- `stage`: the fixture, by name

# ~20:19 after rehearsal card 1 "ตอนท่านางงามให้เปิดไฟหนึ่งปิดไฟสามเลยดีกว่า": the wave = 1 on, 3 off
ROBOT = ("card1:off:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0;wave:on:192.168.79.61/0;wave:off:192.168.79.62/0;"
         "miki:on:192.168.79.61/0;"
         # 29 Nov owner: "ตอนการ์ด 2 ให้ปิดไฟทั้งหมด ... ให้คนโฟกัสที่จอใหญ่" (was the counter on)
         "card2:off:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0;spot.beside_globe:on:192.168.79.62/0;"
         # 27 Nov owner: "ตอนหุ่นไปถึงลูกโลก แล้วหุ่นหันแล้วก็ให้ดับไฟทั้งหมด" (event_host._arrived_show)
         "arrive.beside_globe:off:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0;"
         "lobby_off:off:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0;"
         "lobby_on:on:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0")


def test_targets_take_private_ipv4_and_a_channel_only():
    assert event_tour.lights_targets("") == []
    assert event_tour.lights_targets("192.168.79.61/0, 192.168.79.61/1,192.168.79.62/0") == [
        ("192.168.79.61", 0), ("192.168.79.61", 1), ("192.168.79.62", 0)]
    # a public address, a host name, loopback, a path, a channel out of range, a repeat: left out
    assert event_tour.lights_targets("8.8.8.8/0,example.com/0,127.0.0.1/0,192.168.79.62/0/x,10.0.0.5/9,"
                                     "10.0.0.5/1,10.0.0.5/1,192.168.79.13") == [("10.0.0.5", 1)]


def test_the_owners_plan_reads_moment_by_moment():
    plan = event_tour.lights_plan(ROBOT)
    assert plan == {
        "card1": [(False, [("192.168.79.61", 0), ("192.168.79.61", 1), ("192.168.79.62", 0)])],
        "wave": [(True, [("192.168.79.61", 0)]), (False, [("192.168.79.62", 0)])],
        "miki": [(True, [("192.168.79.61", 0)])],
        "card2": [(False, [("192.168.79.61", 0), ("192.168.79.61", 1), ("192.168.79.62", 0)])],
        "spot.beside_globe": [(True, [("192.168.79.62", 0)])],
        "arrive.beside_globe": [(False, [("192.168.79.61", 0), ("192.168.79.61", 1), ("192.168.79.62", 0)])],
        "lobby_off": [(False, [("192.168.79.61", 0), ("192.168.79.61", 1), ("192.168.79.62", 0)])],
        "lobby_on": [(True, [("192.168.79.61", 0), ("192.168.79.61", 1), ("192.168.79.62", 0)])],
    }
    assert event_tour.lights_plan("card1:dim:192.168.79.61/0;x:on:;:on:10.0.0.1/0;miki:ON:10.0.0.2/1") == {
        "miki": [(True, [("10.0.0.2", 1)])]}


def test_the_robots_setting_is_the_owners_plan():
    from pathlib import Path

    env = (Path(__file__).resolve().parents[1] / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    line = next(l for l in env.splitlines() if l.startswith("CEREMONY_LIGHTS="))
    assert event_tour.lights_plan(line.split("=", 1)[1]) == event_tour.lights_plan(ROBOT)


class _Shelly:
    """urllib.request.urlopen faked: the switches' own answers. `slow` {ip: s}: its Set answers that late; `hang`: its
    Set never answers until `release` is set (then urllib's own TimeoutError); `log`: ("light", ip, ch) appended when a
    switch's read-back answered (its whole answer), in order with whatever else the test logs."""

    def __init__(self, *, down=(), no_status=(), slow=None, hang=(), log=None):
        self.calls, self.state = [], {}
        self.down, self.no_status = set(down), set(no_status)
        self.slow, self.hang, self.log = dict(slow or {}), set(hang), log
        self.release = threading.Event()
        self.first = None                                # time.monotonic() of the first request

    def __call__(self, url, timeout=None):
        self.first = self.first or time.monotonic()
        self.calls.append(url)
        ip = url.split("/")[2]
        if ip in self.down:
            raise OSError("no route")
        if "Switch.Set" in url:
            if ip in self.hang:
                self.release.wait(5.0)
                raise TimeoutError()
            time.sleep(self.slow.get(ip, 0.0))
            ch = int(url.split("id=")[1].split("&")[0])
            self.state[(ip, ch)] = "on=true" in url
            return _Body({"was_on": True})
        if ip in self.no_status:
            raise TimeoutError()
        ch = int(url.split("id=")[1])
        if self.log is not None:
            self.log.append(("light", ip, ch))
        return _Body({"id": ch, "output": self.state.get((ip, ch), True)})


class _Body:
    def __init__(self, doc):
        self.doc = doc

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.doc).encode("utf-8")


def _moment(monkeypatch, name, plan=ROBOT, **shelly):
    import urllib.request

    fake = _Shelly(**shelly)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(settings, "ceremony_lights", plan)
    rows = []
    monkeypatch.setattr(event_tour.turnlog, "record", lambda event, **kw: rows.append((event, kw)))

    async def go():
        sent = event_tour.lights_moment(name)
        await asyncio.gather(*list(event_host._tasks))
        return sent

    return asyncio.run(go()), fake, rows


def test_card_1s_press_switches_every_light_off_and_one_row_says_what_each_did(monkeypatch):
    sent, fake, rows = _moment(monkeypatch, "card1", down={"192.168.79.62"})
    assert sent is True
    assert "http://192.168.79.61/rpc/Switch.Set?id=0&on=false" in fake.calls
    assert "http://192.168.79.61/rpc/Switch.Set?id=1&on=false" in fake.calls
    (event, kw), = rows
    assert kw["phase"] == "lights" and kw["moment"] == "card1" and kw["want"] == "off" and kw["done"] == 2 and kw["of"] == 3
    assert {(r["ip"], r["ch"]): r["state"] for r in kw["results"]}[("192.168.79.62", 0)] == "failed"


def test_the_wave_switches_light_1_on_and_light_3_off_each_with_its_own_row(monkeypatch):
    sent, fake, rows = _moment(monkeypatch, "wave")
    assert sent is True
    assert sorted(c for c in fake.calls if "Switch.Set" in c) == [
        "http://192.168.79.61/rpc/Switch.Set?id=0&on=true", "http://192.168.79.62/rpc/Switch.Set?id=0&on=false"]
    assert sorted((kw["want"], kw["done"], kw["of"]) for _, kw in rows) == [("off", 1, 1), ("on", 1, 1)]
    assert all(kw["moment"] == "wave" for _, kw in rows)


def test_khun_miki_and_card_3_switch_their_lights_on(monkeypatch):
    for moment, url in (("miki", "http://192.168.79.61/rpc/Switch.Set?id=0&on=true"),
                        ("spot.beside_globe", "http://192.168.79.62/rpc/Switch.Set?id=0&on=true")):
        sent, fake, rows = _moment(monkeypatch, moment)
        assert sent is True and [c for c in fake.calls if "Switch.Set" in c] == [url], (moment, fake.calls)
        assert rows[0][1]["want"] == "on" and rows[0][1]["done"] == 1


# ---- scene 8's lights cues (owner 26 Nov ~01:15 "อยากให้เชื่อมตอนคุยไม่เห็นปิดเปิดไฟได้") ---------------------------

def _now(monkeypatch, name, cap=None, plan=ROBOT, **shelly):
    import urllib.request

    fake = _Shelly(**shelly)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(settings, "ceremony_lights", plan)
    rows = []
    monkeypatch.setattr(event_tour.turnlog, "record", lambda event, **kw: rows.append((event, kw)))

    async def go():
        out = await event_tour.lights_now(name, cap)
        fake.release.set()
        await asyncio.gather(*list(event_host._tasks), return_exceptions=True)
        return out

    return asyncio.run(go()), fake, rows


def test_lobby_off_and_on_switch_all_three_and_say_done_only_when_every_switch_reads_back(monkeypatch):
    out, fake, rows = _now(monkeypatch, "lobby_off")
    assert out["state"] == "done" and (out["done"], out["of"]) == (3, 3)
    assert sorted(c for c in fake.calls if "Switch.Set" in c) == [
        "http://192.168.79.61/rpc/Switch.Set?id=0&on=false", "http://192.168.79.61/rpc/Switch.Set?id=1&on=false",
        "http://192.168.79.62/rpc/Switch.Set?id=0&on=false"]
    assert rows and rows[0][1]["moment"] == "lobby_off"          # its row, as every moment's
    out, fake, _ = _now(monkeypatch, "lobby_on")
    assert out["state"] == "done" and all(s["want"] == "on" and s["state"] == "on" for s in out["switches"])


def test_lights_now_is_partial_or_failed_never_done_when_a_switch_does_not_read_back(monkeypatch):
    out, _, _ = _now(monkeypatch, "lobby_off", down={"192.168.79.62"})
    assert out["state"] == "partial" and (out["done"], out["of"]) == (2, 3)
    out, _, _ = _now(monkeypatch, "lobby_off", no_status={"192.168.79.62"})
    assert out["state"] == "partial"                              # "sent" (took it, state not read) is not done
    assert {(s["ip"], s["ch"]): s["state"] for s in out["switches"]}[("192.168.79.62", 0)] == "sent"
    out, _, _ = _now(monkeypatch, "lobby_off", down={"192.168.79.61", "192.168.79.62"})
    assert out["state"] == "failed" and out["done"] == 0


def test_lights_now_waits_the_cap_at_most_and_says_no_answer(monkeypatch):
    t0 = time.monotonic()
    out, _, _ = _now(monkeypatch, "lobby_off", cap=0.3, hang={"192.168.79.62"})
    assert time.monotonic() - t0 < 3.0
    # one task per entry of the moment: a switch that hangs holds its entry -- none of it known within the cap
    assert out["state"] == "failed" and out["done"] == 0 and out["of"] == 3
    assert {s["state"] for s in out["switches"]} == {"no_answer"}


def test_lights_now_with_nothing_set_is_none_and_sends_nothing(monkeypatch):
    out, fake, rows = _now(monkeypatch, "lobby_off", plan="")
    assert out["state"] == "none" and fake.calls == [] and rows == []


def test_a_moment_with_nothing_set_sends_nothing(monkeypatch):
    sent, fake, rows = _moment(monkeypatch, "card1", plan="")
    assert sent is False and fake.calls == [] and rows == []
    sent, fake, rows = _moment(monkeypatch, "spot.guest_1")
    assert sent is False and fake.calls == []


def test_the_moments_are_where_the_owner_put_them_and_only_card_1s_press_waits():
    # (the press itself is `_ceremony_press` since review 27 Nov #2: begin_ceremony holds `pressing` round it)
    begin = inspect.getsource(event_tour.begin_ceremony) + inspect.getsource(event_tour._ceremony_press)
    # with the screen: the lights waited for BEFORE the screen's start, and the hit counted from that start's answer
    assert begin.index('await lights_first("card1")') < begin.index("await ceremony_reveal.start()") \
        < begin.index('STATE["impact"] = time.monotonic() + impact_in') \
        < begin.index('turnlog.record("event_tour", phase="pressed"') < begin.index("_ceremony_run(seq, sc)")
    # without it (no music): sent with the press, never waited for
    assert begin.index('lights_moment("card1")') < begin.index("_ceremony_run(seq, sc)")
    assert "await lights_moment" not in begin
    hand = inspect.getsource(event_tour._handshake)
    gate = hand[hand.index("if first and STATE.get(\"owner\") == \"ceremony\":"):]
    assert gate.index('lights_moment("miki")') < gate.index("music(\"hit\")") if "music(\"hit\")" in gate else True
    assert 'lights_moment("miki")' in hand and hand.index('lights_moment("miki")') < hand.index('event_host._gesture("handshake")')
    wave = inspect.getsource(event_tour._wave_and_line)
    assert wave.index('lights_moment("wave")') < wave.index("event_pageant.start(") < wave.index("event_cues.play_line(")
    spot = inspect.getsource(event_host.go_spot)
    assert 'event_tour.lights_moment("spot." + spot_id)' in spot
    # once a walk of the press has STARTED (review 27 Nov #6 -- they went with the press, a refused walk switched them):
    # after the walk's start answered ok, or the meet's walk in did (tests/test_card3_meet.py, the behaviour)
    # (the walk's start is `_start_gate_again` since the walking audit of 29 Nov: event_walk.start, asked again while the
    # map's gates refuse it -- its answer is the last start's)
    assert "event_walk.start(" in inspect.getsource(event_host._start_gate_again)
    assert spot.index("_start_gate_again(") < spot.index('if walk.get("ok"):\n        lights()')
    meet = inspect.getsource(event_host._meet)
    assert meet.index("_start_gate_again(") < meet.index('if not walk.get("ok"):') < meet.index("on_walk()")
    for src in (hand, wave, spot):
        assert "await lights_moment" not in src and "await event_tour.lights_moment" not in src
        assert "lights_first" not in src                 # every other moment: never waited for


# ---- card 1's press: the lights first, then the music (owner 25 Nov ~21:50) ---------------------------------------

CARD1 = "card1:off:192.168.79.61/0,192.168.79.61/1,192.168.79.62/0"


def _fake(monkeypatch, plan=CARD1, **shelly):
    import urllib.request

    fake = _Shelly(**shelly)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(settings, "ceremony_lights", plan)
    return fake


def _rows(monkeypatch):
    rows = []
    monkeypatch.setattr(event_tour.turnlog, "record", lambda event, **kw: rows.append((event, kw)))
    return rows


def _states(kw):
    return {(r["ip"], r["ch"]): r["state"] for r in kw["results"]}


def test_lights_first_waits_for_every_switch_and_its_row_is_there(monkeypatch):
    _fake(monkeypatch, slow={"192.168.79.61": 0.2, "192.168.79.62": 0.2})
    rows = _rows(monkeypatch)

    async def go():
        got = await event_tour.lights_first("card1")
        return got, list(rows)

    (waited, answered), seen = asyncio.run(go())
    assert answered is True and waited >= 0.15
    (_, kw), = seen                                      # the row was written before the wait ended
    assert kw["moment"] == "card1" and kw["want"] == "off" and kw["done"] == 3 and kw["of"] == 3


def test_a_switch_that_never_answers_holds_lights_first_the_cap_at_most_and_is_not_cancelled(monkeypatch):
    monkeypatch.setattr(event_tour, "LIGHTS_FIRST_CAP_S", 0.3)
    fake = _fake(monkeypatch, hang={"192.168.79.62"})
    rows = _rows(monkeypatch)

    async def go():
        began = time.monotonic()
        got = await event_tour.lights_first("card1")
        took = time.monotonic() - began
        before = list(rows)
        fake.release.set()                               # urllib's own timeout, later than the cap
        await asyncio.gather(*list(event_host._tasks))
        return got, took, before

    (waited, answered), took, before = asyncio.run(go())
    assert answered is False and 0.25 <= took < 0.8 and waited == pytest.approx(took, abs=0.05)
    assert before == []                                  # not answered by the cap ...
    (_, kw), = rows                                      # ... and still sent through: the cap cancelled nothing
    assert _states(kw) == {("192.168.79.61", 0): "off", ("192.168.79.61", 1): "off", ("192.168.79.62", 0): "failed"}


def test_lights_first_with_nothing_set_does_not_wait_at_all(monkeypatch):
    fake = _fake(monkeypatch, plan="")
    coro = event_tour.lights_first("card1")
    with pytest.raises(StopIteration) as done:
        coro.send(None)                                  # over on its first step: no await, not even a yield
    assert done.value.value == (None, None) and fake.calls == []


def _timed_start(monkeypatch, t):
    from app import ceremony_reveal

    stub = ceremony_reveal.start                         # the stage's stub (its log, its hit)

    async def start():
        t["start"] = time.monotonic()
        return await stub()

    monkeypatch.setattr(ceremony_reveal, "start", start)


def test_card_1s_music_starts_only_after_its_switches_answered(stage, monkeypatch):
    box = stage
    fake = _fake(monkeypatch, slow={"192.168.79.61": 0.3, "192.168.79.62": 0.3}, log=box["log"])
    rows = _rows(monkeypatch)
    t = {}
    _timed_start(monkeypatch, t)

    async def watch(b):
        assert await _until(lambda: any(e[0] == "walk" for e in b["log"]))
        t["walked"] = time.monotonic()
        await _red_stop()                                # the walk out was all this needed (the tour: ~12 s)

    _run(box, then=watch)
    log = box["log"]
    assert box["press"]["ok"], box["press"]
    start = log.index(("reveal", "start"))
    lights = [k for k, e in enumerate(log) if e[0] == "light"]
    assert len(lights) == 3 and max(lights) < start, log         # every switch answered, THEN the music
    assert t["start"] - fake.first >= 0.25
    # every time of the run moved with the wait: the page's "hit in" and the hit the walk out waits for count from the
    # screen's start, never from the press
    assert box["press"]["result"]["impact_in_s"] == box["impact_in"]
    assert t["walked"] - t["start"] >= box["impact_in"] - 0.05
    pressed, = [kw for ev, kw in rows if ev == "event_tour" and kw.get("phase") == "pressed"]
    assert pressed["lights_answered"] is True and pressed["lights_wait_s"] >= 0.25


async def _red_stop():
    event_order.staff_stopped()                          # the red stop: the order first ...
    await event_host.stop()                              # ... then the walk, the tour


def test_a_card_1_switch_that_never_answers_holds_the_music_by_the_cap_at_most(stage, monkeypatch):
    box = stage
    monkeypatch.setattr(event_tour, "LIGHTS_FIRST_CAP_S", 0.4)
    fake = _fake(monkeypatch, hang={"192.168.79.62"}, log=box["log"])
    rows = _rows(monkeypatch)
    t = {}
    _timed_start(monkeypatch, t)

    async def watch(b):
        fake.release.set()                               # its Set times out after the press, as urllib's would
        assert await _until(lambda: [kw for ev, kw in rows if kw.get("phase") == "lights"])
        await _red_stop()

    _run(box, then=watch)
    log = box["log"]
    assert box["press"]["ok"], box["press"]              # a dead switch is never a reason for the card to fail
    start = log.index(("reveal", "start"))
    assert sorted(e for e in log[:start] if e[0] == "light") == [("light", "192.168.79.61", 0),
                                                                 ("light", "192.168.79.61", 1)]
    assert 0.35 <= t["start"] - fake.first <= 0.6        # the cap, not the switch's own 3 s (twice)
    pressed, = [kw for ev, kw in rows if ev == "event_tour" and kw.get("phase") == "pressed"]
    assert pressed["lights_answered"] is False and pressed["lights_wait_s"] == pytest.approx(0.4, abs=0.1)
    lights, = [kw for ev, kw in rows if ev == "event_tour" and kw.get("phase") == "lights"]
    assert _states(lights)[("192.168.79.62", 0)] == "failed" and lights["done"] == 2   # its row came after all


def test_no_lights_set_starts_the_music_with_the_press(stage, monkeypatch):
    box = stage
    rows = _rows(monkeypatch)

    async def watch(b):
        await _red_stop()

    _run(box, then=watch)
    assert box["press"]["ok"] and ("reveal", "start") in box["log"]
    pressed, = [kw for ev, kw in rows if ev == "event_tour" and kw.get("phase") == "pressed"]
    assert pressed["lights_wait_s"] is None and pressed["lights_answered"] is None
    assert not [kw for ev, kw in rows if kw.get("phase") == "lights"]


def test_a_red_stop_while_the_switches_answer_starts_no_music_and_no_walk(stage, monkeypatch):
    box = stage
    fake = _fake(monkeypatch, slow={"192.168.79.61": 0.5, "192.168.79.62": 0.5}, log=box["log"])

    async def go():
        poll = asyncio.create_task(_polls(box))
        try:
            press = asyncio.create_task(event_order.press(1, 1))
            assert await _until(lambda: bool(fake.calls))
            await _red_stop()
            box["press"] = await press
            await asyncio.sleep(0.3)                     # nothing comes after it
        finally:
            poll.cancel()

    asyncio.run(go())
    assert box["press"]["ok"] is False and box["press"]["error"] == "staff", box["press"]
    assert ("reveal", "start") not in box["log"], box["log"]
    assert not [e for e in box["log"] if e[0] in ("walk", "rest", "pageant", "line")], box["log"]
    assert event_tour.STATE["ended"] == "staff" and _mark()["state"] == "failed"
    assert not event_walk.walking()


def test_the_tests_never_switch_real_lights():
    assert settings.ceremony_lights == ""


# ---- 25 Nov ~23:35 (owner "ตอนเปิดเพลงไฟยังไม่ดับเลย ให้ไฟดับก่อนเพลงก็ค่อยมา") ----------------------------------------
# At 23:30:02, 30 s after a server restart, all three switches failed (URLError at the 3 s timeout) and the music went at
# 1.53 s; the same switches answered 3/3 at 22:42-22:53 and ~0.1 s from the robot right after. The first contact failed.

def test_the_music_waits_up_to_3_5_s_for_the_lights():
    # (the tries' nominal timeouts fit the cap; urllib's timeout is per socket step, so a try can outlast it -- then the
    # music goes at the cap anyway, the switch's row comes later: never held longer for it)
    assert event_tour.LIGHTS_FIRST_CAP_S == 3.5
    assert sum(event_tour.LIGHTS_SET_TRIES) + event_tour.LIGHTS_RETRY_GAP_S <= event_tour.LIGHTS_FIRST_CAP_S


def test_a_clean_first_try_carries_no_retry_marks(monkeypatch):
    sent, fake, rows = _moment(monkeypatch, "card1")
    (_, kw), = rows
    assert all("tries" not in r and "first_reason" not in r for r in kw["results"]), kw["results"]


class _FlakyOnce(_Shelly):
    """The first Set of each switch channel fails (the first contact after a start); every later request answers."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.failed = set()

    def __call__(self, url, timeout=None):
        if "Switch.Set" in url and url not in self.failed:
            self.failed.add(url)
            self.calls.append(url)
            import urllib.error

            raise urllib.error.URLError("timed out")
        return super().__call__(url, timeout)


def test_a_set_that_fails_once_is_tried_again_and_the_room_goes_dark(monkeypatch):
    import urllib.request

    monkeypatch.setattr(event_tour, "LIGHTS_RETRY_GAP_S", 0.0)
    fake = _FlakyOnce()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(settings, "ceremony_lights", CARD1)
    rows = _rows(monkeypatch)

    async def go():
        return await event_tour.lights_first("card1")

    waited, answered = asyncio.run(go())
    assert answered is True
    (_, kw), = rows
    assert kw["done"] == 3 and set(_states(kw).values()) == {"off"}
    # a Set saved by its second try says so in the row (review 25 Nov: "3/3" must not read like a clean first try)
    assert all(r["tries"] == 2 and r["first_reason"] == "timed out" for r in kw["results"]), kw["results"]
    assert sum(1 for c in fake.calls if "Switch.Set" in c and "192.168.79.61" in c) == 4   # each channel: failed, kept


def test_a_failed_switch_says_why_not_only_the_class(monkeypatch):
    monkeypatch.setattr(event_tour, "LIGHTS_RETRY_GAP_S", 0.0)
    sent, fake, rows = _moment(monkeypatch, "card1", down={"192.168.79.62"})
    (_, kw), = rows
    bad, = [r for r in kw["results"] if r["ip"] == "192.168.79.62"]
    assert bad["state"] == "failed" and bad["why"] == "OSError" and bad["reason"] == "no route" and bad["tries"] == 2
    assert sum(1 for c in fake.calls if "192.168.79.62" in c) == 2                          # tried twice, no read-back


def test_the_ceremony_call_keeps_the_switches_in_touch_read_only(monkeypatch):
    import urllib.request

    fake = _Shelly(down={"192.168.79.62"})
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(settings, "ceremony_lights", ROBOT)
    rows = _rows(monkeypatch)
    looks = {"n": 0}

    def still():
        looks["n"] += 1
        return looks["n"] <= 1                                                            # one look, then the call ends

    asyncio.run(event_tour.lights_keep_warm(still))
    assert fake.calls and all("Switch.GetStatus" in c for c in fake.calls)               # never a Set
    assert sorted(c.split("/")[2] for c in fake.calls) == ["192.168.79.61", "192.168.79.62"]
    (_, kw), = rows
    assert kw["phase"] == "lights_check" and kw["answering"] == 1 and kw["of"] == 2


@pytest.mark.parametrize("body", [b"<html><body>router login</body></html>", b"", b'{"id":0}', b'["output"]',
                                  b'{"code":-103,"message":"Not found"}'])
def test_an_answer_that_is_not_a_shelly_switch_is_not_answering(monkeypatch, body):
    """Review 26 Nov round 6: any HTTP 200 was "answers" -- a router's page, a captive portal or another device at the
    switch's DHCP address read GO, and the Set at card 1 went nowhere. A Shelly's GetStatus carries its `output`."""
    import urllib.request

    def urlopen(url, timeout=None):
        assert "Switch.GetStatus" in url                    # read-only, always
        return _RawBody(body)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    r = event_tour._probe("192.168.79.61")
    assert r["ok"] is False and r["reason"] == "not a Shelly switch" and r["why"] == "NotShelly", r
    for doc in ({"id": 0, "output": True}, {"id": 0, "output": False}):
        monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout=None, d=doc: _Body(d))
        assert event_tour._probe("192.168.79.61")["ok"] is True, doc


def test_the_keep_warm_counts_a_not_shelly_answer_as_not_answering(monkeypatch):
    import urllib.request

    fake = _Shelly()

    def urlopen(url, timeout=None):
        if "192.168.79.62" in url:
            return _RawBody(b"<html>captive portal</html>")
        return fake(url, timeout)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(settings, "ceremony_lights", ROBOT)
    rows = _rows(monkeypatch)
    looks = {"n": 0}

    def still():
        looks["n"] += 1
        return looks["n"] <= 1

    asyncio.run(event_tour.lights_keep_warm(still))
    (_, kw), = rows
    assert kw["answering"] == 1 and kw["of"] == 2, kw
    bad, = [r for r in kw["results"] if not r["ok"]]
    assert bad["ip"] == "192.168.79.62" and bad["reason"] == "not a Shelly switch"


class _RawBody(_Body):
    def read(self):
        return self.doc


def test_no_lights_set_no_keeping_in_touch(monkeypatch):
    import urllib.request

    fake = _Shelly()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    monkeypatch.setattr(settings, "ceremony_lights", "")
    asyncio.run(event_tour.lights_keep_warm(lambda: True))                                # returns at once
    assert fake.calls == []


def test_the_ceremony_call_starts_keeping_the_lights_in_touch():
    from app import ceremony

    src = inspect.getsource(ceremony.claim)
    assert "_spawn(_keep_lights(session))" in src
    assert "lights_keep_warm(lambda: STATE[\"session\"] is session)" in inspect.getsource(ceremony._keep_lights)


def test_card_2_switches_every_light_off_for_the_big_screen(monkeypatch):
    """Owner 29 Nov: "ตอนการ์ด 2 ให้ปิดไฟทั้งหมดด้วยนะ จะได้ให้คนโฟกัสที่จอใหญ่เท่านั้น" (25-28 Nov it lit the counter)."""
    sent, fake, rows = _moment(monkeypatch, "card2")
    assert sent is True
    assert sorted(c for c in fake.calls if "Switch.Set" in c) == [
        "http://192.168.79.61/rpc/Switch.Set?id=0&on=false", "http://192.168.79.61/rpc/Switch.Set?id=1&on=false",
        "http://192.168.79.62/rpc/Switch.Set?id=0&on=false"]
    assert {kw["want"] for _, kw in rows} == {"off"}

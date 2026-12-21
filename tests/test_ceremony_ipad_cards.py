"""The iPad cards (owner 29 Nov 2026): "ทำการ์ดสำหรับกดง่ายๆในไอแพด โดยให้มันบอกด้วยว่าบทนี้หุ่นพึ่งพูดไป" -- he chose both:

(A) staff: client/ceremony-control.html ?ipad=1 -- every step of the running order a box; a tap is the press of
    "กดเอง"'s own buttons (pressStep); the line she just spoke "เพิ่งพูด", the next step "ถัดไป";
(B) Khun Miki: client/ceremony-prompter.html ?cards=1 -- his questions as cards, read only; the one she just
    answered "Emma just said", the next one highlighted.

Then, shown the first version (long lists the page scrolled to "ถัดไป"): "ไม่ต้องเลื่อนอะไร ต้องการ์ดเป็นช่องๆในการกด" --
both are ONE screen of boxes, at an iPad's sizes, and nothing scrolls by itself.

What these hold down:
* "just said" has ONE source, the server's (app/event_cues.py `just_said`), on both states (`just_said`): ids, times and
  the APPROVED line of the script only -- never a word anybody said; everything else in both answers as before;
* the prompter's `questions` (?cards=1 only) and which card a line belongs to (`answered_cue`), from the order's places;
* each view drawn from the real order / the real prompter state, its marks, a tap through the existing press with the
  existing two-tap rule (B: a tap sends nothing); every box on one screen, nothing scrolled, a new layout never under
  a finger and no tap right after it;
* the default views as they were: nothing of either view without its opt-in.

Without Playwright/Chromium the browser tests skip (tests.test_event_order_page's fixture says what is NOT checked).
"""
from __future__ import annotations

import asyncio
import copy
import json
import re
import time
from pathlib import Path

import pytest

from app import ceremony_follow as follow, ceremony_prompter as prompter, ceremony_restart, event_cues, event_script
from app.config import settings
from app.providers.base import ProviderEvent
from tests.test_ceremony_cards import _marked, _ready, real_order  # noqa: F401 -- fixtures
from tests.test_ceremony_follow import real_lines  # noqa: F401
from tests.test_ceremony_prompter import staff, viewing  # noqa: F401
from tests.test_event_cues import GREET, FakeProvider, _pcm, _session, _settle, face, rows, script, voice  # noqa: F401
from tests.test_event_order_page import BASE, Page, _mark, _state, chromium, real  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
#: Read once, module-wide: the browser tests serve THESE (a mutation run swaps them in memory, never on disk).
CONTROL = (ROOT / "client" / "ceremony-control.html").read_text(encoding="utf-8")
PROMPTER = (ROOT / "client" / "ceremony-prompter.html").read_text(encoding="utf-8")
STEP = "/ceremony/order/step"
#: The boxes' plain names (data/ceremony/floor1_ceremony.ipad.json -- what /ceremony/state?ipad=1 adds)
NAMES = json.loads((ROOT / "data" / "ceremony" / "floor1_ceremony.ipad.json").read_text(encoding="utf-8"))["labels"]
#: Khun Miki's line before each line of hers (data/ceremony/floor1_ceremony.prompter.json -- what ?ipad=1 adds as `ipad_host`)
HOST = {cue: {"say": " ".join(row["say"].split()), "topic": row.get("topic_en") or ""}
        for cue, row in json.loads((ROOT / "data" / "ceremony" / "floor1_ceremony.prompter.json")
                                   .read_text(encoding="utf-8"))["lines"].items() if isinstance(row.get("say"), str)}
JUST_KEYS = {"cue", "at", "step", "line", "lang", "line_th", "ended", "cut"}
#: /ceremony/prompter/state as it was before the iPad cards (27 Nov): the same keys, + `just_said`.
PROMPTER_KEYS = {"ok", "server_time", "enabled", "mode", "next", "then", "progress", "after_all", "follow", "now", "alerts"}


def _section(text: str, start: str, end: str) -> str:
    body = text[text.index(start):]
    return body[:body.index(end)]


def _selectors(css: str) -> list[str]:
    """Every selector of a stylesheet's rules (comments, @-rules and keyframe stops left out)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    for m in re.finditer(r"([^{};]+)\{", css):
        sel = m.group(1).strip()
        if sel.startswith("@") or re.fullmatch(r"(\d+%\s*,?\s*)+|from|to", sel):
            continue
        out += [s.strip() for s in sel.split(",") if s.strip()]
    return out


# ---- the server's one source: `just_said` -------------------------------------------------------------------------

def _said(cue: str, *, ago: float = 4.0, ok: bool = True, cut: bool = False, **more) -> None:
    event_cues.STATE["last"][cue] = {"mode": "recorded", "ok": ok, "error": None if ok else "busy", "by": "staff",
                                     "cut": cut, "fidelity": None, "at": time.time() - ago, **more}


def test_nothing_said_is_none_and_a_line_said_is_its_id_place_and_approved_words(real):
    assert event_cues.just_said() is None
    _said("s1_greet")
    js = event_cues.just_said()
    assert set(js) == JUST_KEYS
    c = event_script.cue("s1_greet")
    assert (js["cue"], js["step"], js["line"], js["lang"], js["line_th"]) == ("s1_greet", [1, 2], c["th"], "th", None)
    assert js["ended"] is True and js["cut"] is False and abs(js["at"] - (time.time() - 4)) < 1
    # a press that failed is not "said"; a newer one that went is
    _said("s4_recommend", ago=1, ok=False)
    assert event_cues.just_said()["cue"] == "s1_greet"


def test_the_line_being_said_now_and_the_red_stops_cut_line(real, monkeypatch):
    _said("s1_greet", ago=30)
    event_cues.STATE["runs"][7] = {"seq": 7, "id": "s1_greet", "phase": "speaking", "pressed": time.monotonic() - 2}
    js = event_cues.just_said()
    assert js["cue"] == "s1_greet" and js["ended"] is False and abs(js["at"] - (time.time() - 2)) < 1
    event_cues.STATE["runs"][7]["phase"] = "waiting"            # (waiting for her voice is not saying it)
    assert event_cues.just_said()["ended"] is True
    event_cues.STATE["runs"].clear()
    # a recorded line the red stop cut: the room heard its start -- said, and said to be cut
    event_cues.STATE["said"] = {"id": "s1_greet", "scene_th": None, "cut": True, "show": None, "at": time.monotonic() - 1}
    js = event_cues.just_said()
    assert js["cue"] == "s1_greet" and js["cut"] is True
    # her voice of it still playing on the page = not ended
    monkeypatch.setattr(event_cues, "_live_call", lambda: type("C", (), {"provider": "p"})())
    event_cues.STATE["audible"] = ("p", time.monotonic() + 5, False)
    assert event_cues.just_said()["ended"] is False


def test_long_ago_or_before_a_new_round_is_nothing_and_a_draft_has_no_words(real, tmp_path):
    _said("s1_greet", ago=event_cues.JUST_SAID_KEEP_S + 5)
    assert event_cues.just_said() is None
    _said("s1_greet", ago=60)
    ceremony_restart.LAST["at"] = time.time() - 10                # "เริ่มต้นใหม่" after the line: a new round
    try:
        assert event_cues.just_said() is None
    finally:
        ceremony_restart.LAST["at"] = None
    assert event_cues.just_said()["cue"] == "s1_greet"
    # the words are the SIGNED line only: changed after its approval = no words (its id and place still)
    script = Path(settings.ceremony_file)
    doc = json.loads(script.read_text(encoding="utf-8"))
    doc["cues"][0]["th"] = "สวัสดีค่ะ บทที่ยังไม่มีใครเซ็น"
    script.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    event_script.reset()
    js = event_cues.just_said()
    assert js["cue"] == "s1_greet" and js["step"] == [1, 2] and js["line"] is None


def test_both_states_carry_it_and_no_word_anybody_said(real):
    """Words anybody said sit beside what `just_said` reads (a run's, the recorded line's, card 2's): none of them
    reaches either state -- only the cue's id and its signed line."""
    secret = "Zanzibar marmalade 0812345678"
    _said("s1_greet")
    event_cues.STATE["said"] = {"id": "s1_greet", "cut": False, "at": time.monotonic() - 1, "text": secret}
    event_cues.STATE["runs"][3] = {"seq": 3, "id": "s1_greet", "phase": "speaking", "pressed": time.monotonic(),
                                   "heard": secret, "said": secret}
    follow.STATE.update(utt={1.0: secret}, ans=secret, pick={"words": secret})
    a = real.get("/ceremony/state")
    b = real.get("/ceremony/prompter/state")
    for r in (a, b):
        assert r.status_code == 200 and secret not in r.text and "Zanzibar" not in r.text
        js = r.json()["just_said"]
        assert set(js) == JUST_KEYS and js["cue"] == "s1_greet" and js["line"] == event_script.cue("s1_greet")["th"]
    assert a.json()["just_said"] == {**b.json()["just_said"], "at": a.json()["just_said"]["at"]}


def test_a_read_line_stays_just_said_after_a_refused_press_of_it(script, voice, rows, face, monkeypatch):  # noqa: F811
    """Review 29 Nov: a line Gemini READ lives only in `last` -- a later press of it refused (no call here) overwrote
    that with ok False and "เพิ่งพูด" fell back to an older line. `spoke` is the room's own record."""
    provider = FakeProvider()
    _session(provider)

    async def go():
        async def her_words():
            assert await _settle(lambda: provider.sent and provider.taps)
            provider.feed(ProviderEvent(kind="assistant_transcript", text=GREET))
            provider.feed(ProviderEvent(kind="audio", audio=_pcm(0.5)))

        words = asyncio.create_task(her_words())
        assert (await event_cues.play("s1_greet"))["ok"]
        await words
        provider.feed(ProviderEvent(kind="turn_complete"))
        assert await _settle(lambda: not event_cues.STATE["runs"])

    asyncio.run(go())
    event_cues.STATE["said"] = {"id": "s9_thanks", "cut": False, "at": time.monotonic() - 60}   # an older recorded line
    assert event_cues.just_said()["cue"] == "s1_greet"
    monkeypatch.setattr(event_cues, "_live_call", lambda: None)
    assert asyncio.run(event_cues.play("s1_greet"))["error"] == "no_call"          # pressed again: refused
    assert event_cues.STATE["last"]["s1_greet"]["ok"] is False
    js = event_cues.just_said()
    assert (js["cue"], js["line"], js["cut"]) == ("s1_greet", GREET, False)


def test_signing_in_keeps_the_views_opt_in_and_never_the_key(real):
    """Review 29 Nov: "?key=…&ipad=1" lost the opt-in at the sign-in hop. Every parameter but the key rides on -- and
    none that carries the key's value; url-encoded, so nothing of it closes a quote."""
    for asked, kept in (("/ceremony-control?key=staff-secret&ipad=1", "/ceremony-control?ipad=1"),
                        ("/ceremony-prompter?cards=1&key=staff-secret", "/ceremony-prompter?cards=1"),
                        ("/ceremony-control?key=staff-secret&copy=staff-secret&ipad=1", "/ceremony-control?ipad=1"),
                        ("/ceremony-control?key=staff-secret", "/ceremony-control"),
                        ("/ceremony-control?key=staff-secret&x=%3C%2Fscript%3E%27", "/ceremony-control?x=%3C%2Fscript%3E%27")):
        r = real.get(asked)
        assert r.status_code == 200 and "location.replace(%r)" % kept in r.text, (asked, r.text)
        assert "staff-secret" not in r.text and "</script>'" not in r.text
        assert "emma_event=" in r.headers.get("set-cookie", "")


def test_the_rest_of_the_ceremony_state_is_as_before(real, monkeypatch):
    """`just_said` is one key added; every other key of /ceremony/state the same, with it or without it."""
    _said("s1_greet", ago=10.25)
    with_it = real.get("/ceremony/state").json()
    monkeypatch.setattr(event_cues, "just_said", lambda now=None: None)
    without = real.get("/ceremony/state").json()
    assert with_it.pop("just_said")["cue"] == "s1_greet" and without.pop("just_said") is None
    for doc in (with_it, without):
        doc.pop("server_time")
    assert with_it == without


def test_the_prompter_state_is_as_before_and_its_cards_only_when_asked(viewing, staff):
    plain = staff.get("/ceremony/prompter/state")
    assert plain.status_code == 403                               # (behind the key, as before)
    staff.get("/ceremony-prompter?key=staff-secret")
    doc = staff.get("/ceremony/prompter/state").json()
    assert set(doc) == PROMPTER_KEYS | {"just_said"}
    cards = staff.get("/ceremony/prompter/state?cards=1").json()
    assert set(cards) == PROMPTER_KEYS | {"just_said", "questions"}
    for d in (doc, cards):
        d.pop("server_time")
    cards.pop("questions")
    assert cards == doc
    # in-process, as ceremony_watch and the tests call it: the plain answer
    assert "questions" not in prompter.view() and "questions" in prompter.view(cards=True)


# ---- the prompter's cards: every question, where it stands, the one she answered ------------------------------------

def test_every_question_is_a_card_in_order_with_next_then_and_the_one_she_answered(viewing):
    qs = prompter.questions()
    viewing(qs[0]["cue"], qs[1]["cue"])                           # the first two taken
    _said(qs[1]["cue"])                                           # ...and she just said the second one's line
    doc = prompter.view(cards=True)
    cards = doc["questions"]
    assert [c["cue"] for c in cards] == [q["cue"] for q in qs] and [c["no"] for c in cards] == list(range(1, len(qs) + 1))
    assert [c["where"] for c in cards[:4]] == ["done", "done", "next", "then"]
    assert cards[2]["cue"] == doc["next"]["cue"] and cards[3]["cue"] == doc["then"]["cue"]
    assert [c["cue"] for c in cards if c["answered"]] == [qs[1]["cue"]] == [doc["just_said"]["cue"]]
    assert all(set(c) >= {"cue", "no", "topic_en", "say", "where", "again", "answered"} for c in cards)


def test_a_line_after_a_question_is_its_answer_until_a_walk_or_a_card():
    qs = [{"cue": "q1", "n": 2, "i": 0}, {"cue": "q2", "n": 3, "i": 0}]
    flat = [(1, 0, "follow"), (2, 0, "cue"), (2, 1, "cue"), (2, 2, "manual"), (2, 3, "cue"), (3, 0, "cue"),
            (4, 0, "walk"), (4, 1, "cue")]
    assert prompter.answered_cue(qs, {"cue": "q2", "step": [3, 0]}, flat) == "q2"        # its own line
    assert prompter.answered_cue(qs, {"cue": "x", "step": [2, 1]}, flat) == "q1"         # a continuation
    assert prompter.answered_cue(qs, {"cue": "x", "step": [2, 3]}, flat) == "q1"         # after a staff tick
    assert prompter.answered_cue(qs, {"cue": "x", "step": [4, 1]}, flat) is None         # after a walk: nobody's
    assert prompter.answered_cue(qs, {"cue": "x_extra", "step": None}, flat) is None     # not in the order
    assert prompter.answered_cue(qs, None, flat) is None


# ---- (A) the staff's iPad cards ---------------------------------------------------------------------------------------

def _just(at, cue, *, line="She said this.", ended=True, cut=False) -> dict:
    """`just_said` as the server builds it (test_both_states_carry_it holds the keys to the real one)."""
    return {"cue": cue, "at": time.time() - 3, "step": list(at) if at else None, "line": line, "lang": "en",
            "line_th": None, "ended": ended, "cut": cut}


def _flat(order: dict) -> list:
    return [(sc["n"], st) for sc in order["scenes"] for st in sc["steps"]]


def _boxes(order: dict) -> list:
    """The iPad's boxes, as the page groups them (owner 30 Nov "บทไหนที่พูดพร้อมกันไม่ต้องเอาแยกไหม"): a line joins the box before
    it when the line before it in its scene leads a chain. [(n, [steps])]."""
    out = []
    for sc in order["scenes"]:
        steps = sc["steps"]
        for j, st in enumerate(steps):
            prev = steps[j - 1] if j else None
            if prev is not None and (prev.get("chain") or {}).get("role") == "lead" and st["do"] == "cue" and out:
                out[-1][1].append(st)
            else:
                out.append((sc["n"], [st]))
    return out


def _worded(order: dict) -> list:
    """The order's worded lines (a cue with its approved words), as (n, step) -- found by what they are."""
    return [(n, st) for n, st in _flat(order) if st["do"] == "cue" and st.get("line_th") and st.get("voice") != "live"]


def test_every_line_of_the_real_order_has_a_plain_name(real_order):  # noqa: F811
    """A line added to the ceremony file with no name would show her Thai line in its box: said here, so the names file
    is kept up with it. Every name short (a box holds two lines), none for a cue the order does not have."""
    cues = [st["cue"] for sc in real_order["scenes"] for st in sc["steps"] if st["do"] == "cue"]
    assert cues and not [c for c in cues if c not in NAMES], [c for c in cues if c not in NAMES]
    assert not [c for c in NAMES if c not in cues], [c for c in NAMES if c not in cues]
    assert all(0 < len(v) <= 30 for v in NAMES.values()), [v for v in NAMES.values() if len(v) > 30]


def test_the_names_reach_the_ipad_view_only(real, monkeypatch, tmp_path):
    """/ceremony/state?ipad=1 adds `ipad_labels` (app/ceremony_ipad.py); every other reader gets what it always got. A
    bad entry is dropped, a bad file is no names -- never an error in the poll."""
    from app import ceremony_ipad, event_script

    with_it = real.get("/ceremony/state?ipad=1").json()
    plain = real.get("/ceremony/state").json()
    assert "ipad_labels" not in plain and "ipad_host" not in plain
    assert with_it["ipad_host"] == ceremony_ipad.host_lines()
    base = event_script.path()
    if base is None:
        pytest.skip("no ceremony file on this machine -- the names' path is NOT checked")
    assert with_it["ipad_labels"] == ceremony_ipad.labels()
    fake = tmp_path / "x_ceremony.json"
    monkeypatch.setattr(event_script, "path", lambda: fake)
    (tmp_path / "x_ceremony.ipad.json").write_text(json.dumps({"labels": {
        "s01_l01": "ทักทาย", "BAD id": "x", "s01_l02": "ก" * 41, "s01_l03": 5, "s01_l04": "<b>x</b>"}}), encoding="utf-8")
    assert ceremony_ipad.labels() == {"s01_l01": "ทักทาย"}
    (tmp_path / "x_ceremony.ipad.json").write_text("{not json", encoding="utf-8")
    assert ceremony_ipad.labels() == {}
    assert real.get("/ceremony/state?ipad=1").json()["ipad_labels"] == {}


class IpadPage(Page):
    """The real page at /ceremony-control?<query>, at an iPad's size."""

    def __init__(self, browser, state, *, query="?ipad=1", size=(820, 1180), html=None, mode=None):
        super().__init__(browser, state, width=size[0], html=html if html is not None else CONTROL,
                         path="/ceremony-control" + query, mode=mode)
        self.page.set_viewport_size({"width": size[0], "height": size[1]})
        self.page.wait_for_timeout(2000)              # (past the resize's new layout and its IPAD_TAP_HOLD_MS)

    def _route(self, route):
        if route.request.url[len(BASE):].split("?")[0] == self.path.split("?")[0]:
            return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=self.html)
        return super()._route(route)


def _staged(real_order, k_just: int = 3):  # noqa: F811
    """The real order, every step ready, everything up to the k-th worded line done; that line just said, "ถัดไป" the
    step after it."""
    order = _ready(real_order)
    worded = _worded(order)
    n, st = worded[k_just]
    flat = [(sc["n"], s["i"]) for sc in order["scenes"] for s in sc["steps"]]
    upto = flat.index((n, st["i"]))
    marks = {"m%d_%d" % at: _mark("done") for at in flat[:upto + 1]}
    order = _marked(order, nxt=flat[upto + 1], last=(n, st["i"]), **marks)
    state = _state(order)
    state["just_said"] = _just((n, st["i"]), st["cue"])
    state["ipad_labels"] = NAMES
    state["ipad_host"] = HOST
    return state, (n, st["i"]), tuple(flat[upto + 1])


def test_every_step_of_the_real_order_is_a_card_with_just_said_and_next_marked(real_order, chromium):  # noqa: F811
    state, said, nxt = _staged(real_order)
    page = IpadPage(chromium, state)
    try:
        cards = page.page.locator("#ipadCards .icard")
        boxes = _boxes(state["order"])
        steps = [(n, members[0]["i"]) for n, members in boxes]
        assert cards.count() == len(boxes) < len(_flat(state["order"]))     # (chains: fewer boxes than steps)
        assert [cards.nth(k).get_attribute("data-step") for k in range(cards.count())] == ["%d:%d" % a for a in steps]
        # every box on ONE screen: above the stop bar, nothing scrolled
        assert page.page.evaluate(ON_SCREEN) == [True, 0], page.page.evaluate(ON_SCREEN)
        # a box's number is its place in the whole order, 1..N -- nobody knows the scenes (owner 29 Nov)
        assert [cards.nth(k).locator(".inum").inner_text() for k in range(cards.count())] == \
            [str(k + 1) for k in range(len(steps))]
        # the face in English (owner 30 Nov: "หน้าการ์ดขอเป็นภาษาอังกฤษ แล้วก็ให้ไฮไลท์คำด้วย จะได้รู้ว่า ... มิกิพูดไหม"): a line his
        # question opens shows HIS line without his call of her name, its [words to listen for] marked, its topic beside the
        # number; a line of hers with no question shows "Emma: " + her own English; a staff step its Thai label up to " — "
        flat = [(n, members[0]) for n, members in boxes]          # (a box's face is its first line's)
        faces = page.page.evaluate("""() => [...document.querySelectorAll('#ipadCards .icard')].map(b => {
            const l = b.querySelector('.iline'), t = b.querySelector('.itopic');
            return [l.textContent, [...l.querySelectorAll('mark')].map(m => m.textContent), t ? t.textContent : null,
                    b.classList.contains('has-host'), !!b.querySelector('.isub')]; })""")
        hosted = 0
        for k, (n, st) in enumerate(flat):
            text, marks, topic, has_host, has_sub = faces[k]
            if st["do"] == "cue" and st["cue"] in HOST:
                hosted += 1
                say = HOST[st["cue"]]["say"]
                plain = re.sub(r"[\[\]]", "", re.sub(r"^\s*Emma\s*,\s*|\s*,\s*Emma\s*(?=[.!?]*\s*$)", "", say))
                assert has_host and text.lower() == plain.lower(), (k, text, say)
                assert not text[:1].isalpha() or text[:1].isupper(), text            # ("How can you help us?")
                assert [m.lower() for m in marks] == [m.lower() for m in re.findall(r"\[([^\]]*)\]", say)], (k, marks, say)
                assert topic == HOST[st["cue"]]["topic"] and not has_sub, (k, topic)
                assert "Emma," not in text, text
            elif st["do"] == "cue" and st.get("line_en"):
                assert not has_host and text.startswith("Emma: ") and st["line_en"].endswith(text[len("Emma: "):]), (k, text)
                assert not re.match(r"(?i)(of course|certainly|absolutely)\b.{0,3}khun miki", text[len("Emma: "):]), text
            elif st["do"] != "cue":
                head = re.split(r"\s+(?:—|→)\s+", st["label_th"])[0]
                head = re.sub(r"^(.*\S)\s*\((การ์ด\s*\d+)\)$", r"\2 · \1", head)       # (the team's "การ์ด N" first)
                assert text == head and not re.search(r"\(การ์ด", text), (k, text)
        assert hosted >= 10, hosted                          # (his questions are most of the ceremony's boxes)
        just = page.page.locator("#ipadCards .icard.just")
        assert just.count() == 1 and just.get_attribute("data-step") == "%d:%d" % said
        assert "เพิ่งพูด" in just.locator(".ichip.just").inner_text()
        nx = page.page.locator("#ipadCards .icard.next")
        assert nx.count() == 1 and nx.get_attribute("data-step") == "%d:%d" % nxt
        assert nx.locator(".ichip.next").inner_text() == "ถัดไป"
        # the sticky line says both, the line in its approved words
        assert "She said this." in page.text("#ipadJust") and page.text("#ipadJustK") == "เพิ่งพูด"
        seq = next(k for k, (n, members) in enumerate(boxes) if any((n, m["i"]) == nxt for m in members)) + 1
        nst = next(st for n, st in _flat(state["order"]) if (n, st["i"]) == nxt)
        assert page.text("#ipadNext").startswith("%d · %s" % (seq, NAMES.get(nst.get("cue"), ""))), page.text("#ipadNext")
        # (the strip says the step in Thai for staff; the boxes are English)
        # the six tiles and the list are not a second way to press here; the red stop is
        assert page.page.locator("#cards").is_hidden() and page.page.locator("#order").is_hidden()
        assert page.visible("#stopBtn")
        # being said now: "กำลังพูด", the same card
        page.redraw({**state, "just_said": {**state["just_said"], "ended": False}})
        assert page.text("#ipadCards .icard.just .ichip.just") == "กำลังพูด" and page.text("#ipadJustK") == "กำลังพูด"
        assert page.sent == []
    finally:
        page.close()


def test_a_tap_is_the_press_of_the_list_with_its_two_taps(real_order, chromium):  # noqa: F811
    state, said, nxt = _staged(real_order)
    order = state["order"]
    flat = _flat(order)
    # a worded line further on, not done: one tap (out of its turn is "กดเอง"'s one tap)
    later = next((n, st) for n, st in flat[flat.index(next(x for x in flat if (x[0], x[1]["i"]) == nxt)) + 1:]
                 if st["do"] == "cue" and st.get("line_th") and not st.get("closes") and not st.get("chain"))
    # a step that moves her or ends the ceremony (whyTwoTaps' kinds), and one not ready
    moving = next((n, st) for n, st in flat if st["do"] in ("walk", "handoff", "follow", "opening") and not st.get("mark"))
    page = IpadPage(chromium, state)
    try:
        sel = "#icard-%d-%d" % (later[0], later[1]["i"])
        page.page.click(sel)
        page.page.wait_for_timeout(300)
        assert page.sent == [(STEP, {"n": later[0], "i": later[1]["i"]})]
        page.page.wait_for_timeout(1400)                             # (the order's gap after a press)
        page.clear_toast()
        # the line she just said, again: done = two taps ("again"), the second one past ARM_MIN_MS -- the box says
        # "แตะอีกครั้ง", the strip what the second tap does
        sel = "#icard-%d-%d" % said
        page.page.click(sel)
        page.page.wait_for_timeout(150)
        assert len(page.sent) == 1 and "armed" in page.page.locator(sel).get_attribute("class")
        assert page.text(sel + " .ichip") == "แตะอีกครั้ง"
        assert page.text("#ipadMsgK") == "แตะอีกครั้ง" and "แตะอีกครั้งเพื่อพูดบทนี้ (ทำไปแล้ว)" in page.text("#ipadMsg")
        page.page.click(sel)                                           # a double tap is not a second thought
        page.page.wait_for_timeout(100)
        assert len(page.sent) == 1
        page.page.wait_for_timeout(450)
        page.page.click(sel)
        page.page.wait_for_timeout(300)
        assert page.sent[-1] == (STEP, {"n": said[0], "i": said[1]})
        page.page.wait_for_timeout(1400)
        sel = "#icard-%d-%d" % (moving[0], moving[1]["i"])
        page.page.click(sel)
        page.page.wait_for_timeout(150)
        assert len(page.sent) == 2 and "armed" in page.page.locator(sel).get_attribute("class")
    finally:
        page.close()


def test_a_step_not_ready_says_why_and_sends_nothing(real_order, chromium):  # noqa: F811
    state, _, nxt = _staged(real_order)
    for sc in state["order"]["scenes"]:
        for st in sc["steps"]:
            if (sc["n"], st["i"]) == nxt:
                st.update(ready=False, why_th="ยังไม่อนุมัติ")
    page = IpadPage(chromium, state)
    try:
        sel = "#icard-%d-%d" % nxt
        # the box says it is not ready, the strip says why (it is "ถัดไป")
        assert "unready" in page.page.locator(sel).get_attribute("class") and "ยังไม่พร้อม" in page.text(sel)
        assert "ยังไม่อนุมัติ" in page.text("#ipadMsg")
        page.page.click(sel)
        said = page.toast()
        assert "ยังไม่พร้อม: ยังไม่อนุมัติ" in said and page.sent == []
        # this view has no "ข้ามขั้นนี้": the toast says where it is (review 29 Nov)
        assert "ออกจากมุมมองไอแพด" in said and 'จะข้ามให้กด "ข้ามขั้นนี้"' not in said
    finally:
        page.close()


def test_the_view_is_kept_on_the_device_presses_as_manual_and_leaves_the_page_as_it_was(real_order, chromium):  # noqa: F811
    state, _, _ = _staged(real_order)
    page = IpadPage(chromium, state, mode="order")                     # this phone kept "ตามลำดับ"
    try:
        assert page.page.evaluate("localStorage.getItem('emma.ceremony.ipad')") == "1"
        assert page.page.locator("#nextBtn").is_hidden()               # pressed as "กดเอง" in the view
        page.page.goto(BASE + "/ceremony-control")                       # no ?ipad: still the view (kept)
        page.page.wait_for_selector("#ipadCards .icard")
        assert page.page.evaluate("localStorage.getItem('emma.ceremony.view')") == "order"   # never written
        page.page.click("#ipadExit")
        page.page.wait_for_timeout(300)
        assert page.page.locator("#ipadBox").is_hidden() and "ipad" not in page.page.evaluate("document.body.className")
        assert page.visible("#nextBtn") and page.visible("#order")    # "ตามลำดับ" again, as kept
        assert page.page.evaluate("localStorage.getItem('emma.ceremony.ipad')") == "0"
        page.page.reload()
        page.page.wait_for_timeout(1500)
        assert page.page.locator("#ipadBox").is_hidden() and page.sent == []
    finally:
        page.close()


def test_without_the_opt_in_the_page_is_as_it_was(real_order, chromium):  # noqa: F811
    state, _, _ = _staged(real_order)
    page = Page(chromium, state, mode=None, html=CONTROL)
    try:
        assert page.page.locator("#ipadBox").is_hidden() and page.page.locator(".icard").count() == 0
        assert "ipad" not in page.page.evaluate("document.body.className")
        assert page.visible("#cards") and page.page.locator("#cards > button").count() >= 1   # the tiles, the default
        assert page.page.evaluate("localStorage.getItem('emma.ceremony.ipad')") is None
        assert page.page.evaluate("getComputedStyle(document.querySelector('main')).maxWidth") == "640px"
    finally:
        page.close()


RECT = "s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.top, r.bottom, r.left, r.right]; }"
#: a stop bar that grew (a note over its buttons), put in by the test itself -- no poll takes it away
GROW_BAR = """() => { const d = document.createElement('div'); d.id = 'testGrow'; d.style.height = '80px';
                      document.querySelector('.stopbar .bar').prepend(d); }"""
#: a header that grew (a lamp gone red, the banner): every box moves down at once, by the page's own flow
GROW_HEAD = """() => { const d = document.createElement('div'); d.id = 'testHead'; d.style.height = '70px';
                       document.querySelector('header').appendChild(d); }"""
#: [every box inside the screen and above the stop bar, the page's scroll]
ON_SCREEN = """() => { const bar = document.querySelector('.stopbar').getBoundingClientRect().top;
    const boxes = [...document.querySelectorAll('#ipadCards .icard')];
    return [boxes.length > 0 && boxes.every(b => { const r = b.getBoundingClientRect();
                                                   return r.top >= 0 && r.left >= 0 && r.right <= innerWidth && r.bottom <= bar; }),
            window.scrollY]; }"""


def test_a_poll_never_moves_the_page_under_an_armed_card(real_order, chromium):  # noqa: F811
    """Review 29 Nov (reproduced on the real order): a two-tap card armed, then a poll moved "ถัดไป" far down -- the page
    scrolled under the finger and the second tap at the same spot pressed another step (the globe, one tap). "ถัดไป" moves
    by itself whenever card 2 plays a line: a poll must never move the page, nor a box."""
    state, said, _ = _staged(real_order, k_just=2)                 # (a line with a box of its own)
    flat = [(sc["n"], st["i"]) for sc in state["order"]["scenes"] for st in sc["steps"]]
    page = IpadPage(chromium, state, size=(1180, 820))
    try:
        sel = "#icard-%d-%d" % said                                  # the line she just said: done = "again", two taps
        r = page.page.evaluate(RECT, sel)
        x, y = (r[2] + r[3]) / 2, (r[0] + r[1]) / 2
        page.page.mouse.click(x, y)                                  # the first tap: armed
        page.page.wait_for_timeout(200)
        assert page.sent == [] and "armed" in page.page.locator(sel).get_attribute("class")
        page.page.wait_for_timeout(1400)                             # staff hesitate; the finger is off the glass
        moved = copy.deepcopy(state)
        moved["order"]["next"] = list(flat[-3])                      # card 2 played on: "ถัดไป" far down the page
        y0 = page.page.evaluate("window.scrollY")
        page.redraw(moved)
        page.page.wait_for_timeout(600)
        assert page.page.evaluate("window.scrollY") == y0 and page.page.evaluate(RECT, sel) == r
        page.page.mouse.click(x, y)                                  # the second tap, the same spot
        page.page.wait_for_timeout(400)
        assert page.sent == [(STEP, {"n": said[0], "i": said[1]})]
    finally:
        page.close()


@pytest.mark.parametrize("size", [(820, 1180), (1180, 820), (1180, 740), (820, 1100)])
def test_every_box_is_on_one_screen_at_the_ipads_sizes_and_nothing_scrolls(real_order, chromium, size):  # noqa: F811
    """The owner, shown the first version: "ไม่ต้องเลื่อนอะไร ต้องการ์ดเป็นช่องๆในการกด". Every step of the real order on one
    screen, portrait and landscape, with Safari's bars (740 / 1100 high); "ถัดไป" far down the order changes nothing."""
    state, _, _ = _staged(real_order, k_just=0)
    flat = [(sc["n"], st["i"]) for sc in state["order"]["scenes"] for st in sc["steps"]]
    moved = copy.deepcopy(state)
    moved["order"]["next"] = list(flat[-2])
    page = IpadPage(chromium, moved, size=size)
    try:
        assert page.page.evaluate(ON_SCREEN) == [True, 0], (size, page.page.evaluate(ON_SCREEN))
        sizes = page.page.evaluate("""() => [...document.querySelectorAll('#ipadCards .icard')].map(b => {
            const r = b.getBoundingClientRect(), w = b.querySelector('.iline');
            return [r.width, r.height, parseFloat(getComputedStyle(b).fontSize), w.scrollWidth <= w.clientWidth + 1]; })""")
        # a box a finger hits, words a person reads, none cut sideways
        assert min(x[0] for x in sizes) >= 96 and min(x[1] for x in sizes) >= 64, sizes[:3]
        assert min(x[2] for x in sizes) >= 12 and all(x[3] for x in sizes)
        assert page.page.locator("#ipadGo").count() == 0                       # (no "go to ถัดไป": it is on screen)
    finally:
        page.close()


def test_a_new_layout_is_never_under_a_finger_and_takes_no_tap_right_after(real_order, chromium):  # noqa: F811
    """The boxes are laid out again when the room changes (the stop bar grew, the header's banner came): not while a
    finger is on the glass, and a tap right after they moved is not taken -- what is under the finger is not what it went
    for. (Turning the iPad moves everything with the screen: that is the person's own doing, not a layout's.)"""
    state, _, _ = _staged(real_order, k_just=0)
    flat = [(sc["n"], st["i"]) for sc in state["order"]["scenes"] for st in sc["steps"]]
    later = next((n, st) for n, st in _flat(state["order"])[len(flat) // 2:] if st["do"] == "cue" and not st.get("mark")
                 and not st.get("closes") and not st.get("chain"))
    sel = "#icard-%d-%d" % (later[0], later[1]["i"])
    page = IpadPage(chromium, state, size=(820, 1180))
    try:
        before = page.page.evaluate(RECT, sel)
        page.page.mouse.move(5, 300)
        page.page.mouse.down()                                       # a finger on the glass (off any box)
        page.page.evaluate(GROW_BAR)                                 # the stop bar grows: less room for the board
        page.page.wait_for_timeout(700)
        assert page.page.evaluate(RECT, sel) == before               # not under the finger
        page.page.mouse.up()
        page.page.wait_for_timeout(1500)                             # (FINGER_HOLD_MS, then it is laid out)
        after = page.page.evaluate(RECT, sel)
        assert after != before and page.page.evaluate(ON_SCREEN) == [True, 0]
        page.clear_toast()
        page.page.evaluate("document.getElementById('testGrow').remove()")   # the room back: laid out at once (no finger)
        page.page.wait_for_timeout(150)
        r = page.page.evaluate(RECT, sel)
        page.page.mouse.click((r[2] + r[3]) / 2, (r[0] + r[1]) / 2)  # a tap right after the boxes moved: not taken
        assert "การ์ดเพิ่งขยับ" in page.toast()
        assert page.sent == [] and "armed" not in page.page.locator(sel).get_attribute("class")
        page.page.wait_for_timeout(1300)
        page.page.mouse.click((r[2] + r[3]) / 2, (r[0] + r[1]) / 2)  # later: its press
        page.page.wait_for_timeout(300)
        assert page.sent == [(STEP, {"n": later[0], "i": later[1]["i"]})]
    finally:
        page.close()


def test_the_strip_over_the_boxes_never_changes_height(real_order, chromium):  # noqa: F811
    """The strip says different things (a long line of hers, the outage, an armed box): a row that grew would move every
    box under a finger. One line a row, whatever it says -- the boxes stay where they are."""
    state, _, _ = _staged(real_order)
    page = IpadPage(chromium, state, size=(820, 1180))
    try:
        head = "document.getElementById('ipadHead').offsetHeight"
        first = page.page.locator("#ipadCards .icard").first.get_attribute("id")
        h0, r0 = page.page.evaluate(head), page.page.evaluate(RECT, "#" + first)
        long = "A very long line of hers " * 12
        loud = {**state, "just_said": _just(None, "extra_line", line=long),
                "offline": {"on": True, "text_th": "เน็ตหลุด — " + "ข้อความยาวมาก " * 20, "back_th": "กลับมาแล้วจะบอก"}}
        page.redraw(loud)
        assert "เน็ตหลุด" in page.text("#ipadMsg") and long.strip() in page.text("#ipadJust")
        assert page.page.evaluate(head) == h0 and page.page.evaluate(RECT, "#" + first) == r0
    finally:
        page.close()


def test_a_taller_header_moves_every_box_and_the_next_tap_is_not_taken(real_order, chromium):  # noqa: F811
    """Review 29 Nov (shown in a browser): a tap on the strip, then a poll turned a lamp red 0.4 s later -- the header
    grew, every box moved down 71 px, the new layout waited for the finger (it had just lifted), and a tap aimed at a box
    pressed the line one row up. The board's own place is watched: moved = no tap for a second, layout or not."""
    state, _, _ = _staged(real_order, k_just=0)
    flat = [(sc["n"], st["i"]) for sc in state["order"]["scenes"] for st in sc["steps"]]
    later = next((n, st) for n, st in _flat(state["order"])[len(flat) // 2:] if st["do"] == "cue" and not st.get("mark")
                 and not st.get("closes") and not st.get("chain"))
    sel = "#icard-%d-%d" % (later[0], later[1]["i"])
    page = IpadPage(chromium, state, size=(820, 1180))
    try:
        r = page.page.evaluate(RECT, sel)
        page.page.click("#ipadNext")                                 # a finger on the strip, just lifted
        page.page.evaluate(GROW_HEAD)                                # a lamp went red: the header grew
        page.page.wait_for_timeout(150)
        assert page.page.evaluate(RECT, sel)[0] > r[0]               # (every box moved down)
        page.page.mouse.click((r[2] + r[3]) / 2, (r[0] + r[1]) / 2)  # aimed where the box WAS
        assert "การ์ดเพิ่งขยับ" in page.toast()
        page.page.wait_for_timeout(300)
        assert page.sent == []
    finally:
        page.close()


def test_the_last_press_that_went_wrong_is_said_in_the_strip_and_a_tap_shows_all_of_it(real_order, chromium):  # noqa: F811
    """Review 29 Nov: a failed step is rarely "ถัดไป" (the order moves past the last press) and a failed line is one tap
    in "กดเอง" -- its reason must be on screen before it is pressed again: the newest result's warning stays in the
    strip until another press. Two lines may cut a long one: a tap on the row shows all of it."""
    state, said, nxt = _staged(real_order)
    flat = _flat(state["order"])
    k = [(n, st["i"]) for n, st in flat].index(tuple(nxt))
    bad = next((n, st) for n, st in flat[k + 1:] if st["do"] == "cue" and not st.get("closes") and not st.get("chain"))
    bad[1]["mark"] = _mark("failed", error_th="ไม่มีสายเปิดที่หน้าหุ่น " + "รายละเอียดยาว " * 12, at=time.time() - 5)
    page = IpadPage(chromium, state, size=(820, 1180))
    try:
        num = page.text("#icard-%d-%d .inum" % (bad[0], bad[1]["i"]))
        assert page.text("#ipadMsgK") == "ล่าสุด"
        assert page.text("#ipadMsg").startswith(num + " · ไม่สำเร็จ: ไม่มีสายเปิดที่หน้าหุ่น")
        assert page.page.locator("#icard-%d-%d .iwarn" % (bad[0], bad[1]["i"])).count() == 1
        page.page.click("#ipadMsgRow")
        assert page.toast().endswith("รายละเอียดยาว")                 # (all of it, cut or not on the row)
        assert page.sent == []
        # the strip's height did not change for two lines of it
        assert page.page.evaluate("document.getElementById('ipadMsgRow').offsetHeight") == 44
    finally:
        page.close()


def test_a_short_landscape_screen_with_the_app_banner_still_fits_and_hand_steps_keep_what_to_do(real_order, chromium):  # noqa: F811
    """Review 30 Nov: at 1180x740 (Safari's bars) with the app banner, boxes 31-40 sat under the stop bar; and where the
    small line is hidden, a step staff do by hand lost what to do ("เล่นเองบนจอห้องหลังบท")."""
    state, _, _ = _staged(real_order, k_just=0)
    state["mode"] = {**(state.get("mode") or {}), "ceremony_app": False}      # the robot runs another app: the banner
    page = IpadPage(chromium, state, size=(1180, 740))
    try:
        assert page.visible("#appBanner")
        assert page.page.evaluate(ON_SCREEN) == [True, 0], page.page.evaluate(ON_SCREEN)
        hand = [(n, st) for n, st in _flat(state["order"]) if st["do"] == "manual" and " — " in st["label_th"]]
        assert hand
        for n, st in hand:
            sub = page.page.locator("#icard-%d-%d .isub" % (n, st["i"]))
            assert sub.is_visible() and sub.inner_text() == st["label_th"].split(" — ", 1)[1], st["label_th"]
    finally:
        page.close()


def test_a_broken_names_file_is_said_once_not_every_poll(monkeypatch, tmp_path, caplog):
    """Review 30 Nov: the cache was cleared on a bad file -- a traceback on every poll, a second per iPad."""
    from app import ceremony_ipad, event_script

    monkeypatch.setattr(event_script, "path", lambda: tmp_path / "y_ceremony.json")
    monkeypatch.setitem(ceremony_ipad._cache, "key", None)
    (tmp_path / "y_ceremony.ipad.json").write_text("{not json", encoding="utf-8")
    with caplog.at_level("WARNING", logger="condo_voice.ceremony_ipad"):
        assert [ceremony_ipad.labels() for _ in range(5)] == [{}] * 5
    assert len([r for r in caplog.records if r.name == "condo_voice.ceremony_ipad"]) == 1
    (tmp_path / "y_ceremony.ipad.json").write_text('{"labels": {"s01_l01": "ทักทาย"}}', encoding="utf-8")
    assert ceremony_ipad.labels() == {"s01_l01": "ทักทาย"}                 # (fixed: read again at once)


#: [board, status panel, lights panel] as [left, top, right, bottom]
PANELS = """() => ['#ipadCards', '#ipadHead', '#ipadLights'].map(s => { const r = document.querySelector(s).getBoundingClientRect();
                                                                     return [r.left, r.top, r.right, r.bottom]; })"""
LIGHTS = {"switches": [{"name_th": "เคาน์เตอร์", "state": "on", "age_s": 2},
                       {"name_th": "ไฟรอบๆ", "state": "off", "age_s": 2}]}


def test_the_owners_drawing_boxes_left_status_and_lights_right(real_order, chromium):  # noqa: F811
    """30 Nov, the owner's drawing ("ขอการ์ดประมาณนี้จะได้สั่งง่าย"): her lines' boxes on the left ("บท"), on the right the
    status ("สถานะ") with the lights under it ("สั่งเปิดปิดไฟ") -- an iPad held flat. Standing: the two panels over the boxes.
    The lights' two buttons are the header's own two-tap press (POST /event/lights)."""
    state, _, _ = _staged(real_order)
    state["lights"] = LIGHTS
    page = IpadPage(chromium, state, size=(1180, 820))
    try:
        board, status, lights = page.page.evaluate(PANELS)
        assert status[0] >= board[2] and lights[0] >= board[2], (board, status, lights)      # right of the boxes
        assert lights[1] >= status[3] - 1, (status, lights)                                  # under the status
        assert page.page.evaluate(ON_SCREEN) == [True, 0]
        assert board[2] - board[0] > 700                     # (the body carries .ipad too: it must not become the grid)
        listed = page.text("#ipadLightList")
        assert "เคาน์เตอร์ · เปิด" in listed and "ไฟรอบๆ · ปิด" in listed
        assert "หน้าหุ่น" in page.text("#ipadLamps") and "เซิร์ฟเวอร์" in page.text("#ipadLamps")
        page.page.click("#ipadLightsOff")                                # one tap: armed, nothing sent
        page.page.wait_for_timeout(200)
        assert page.sent == [] and page.text("#ipadLightsOff") == "แตะอีกครั้งเพื่อปิดไฟทั้งหมด"
        page.page.wait_for_timeout(500)
        page.page.click("#ipadLightsOff")                                # the second, deliberate tap
        page.page.wait_for_timeout(400)
        assert page.sent == [("/event/lights", {"want": "off"})]
        page.page.set_viewport_size({"width": 820, "height": 1180})      # standing
        page.page.wait_for_timeout(1500)
        board, status, lights = page.page.evaluate(PANELS)
        assert board[1] >= status[3] - 1 and board[1] >= lights[3] - 1, (board, status, lights)
        assert lights[0] >= status[2] - 1                                # side by side
        assert page.page.evaluate(ON_SCREEN) == [True, 0]
    finally:
        page.close()


def test_with_no_lights_set_up_the_panel_says_so_and_has_no_buttons(real_order, chromium):  # noqa: F811
    state, _, _ = _staged(real_order)
    state.pop("lights", None)
    page = IpadPage(chromium, state, size=(1180, 820))
    try:
        assert "ยังไม่ได้ตั้งไฟล็อบบี้" in page.text("#ipadLightList")
        assert page.page.locator("#ipadLightBtns").is_hidden()
    finally:
        page.close()


def test_the_control_panel_curtains_globe_and_big_screen_are_the_pages_own_presses(real_order, chromium):  # noqa: F811
    """Owner 30 Nov: "ไม่มีเปิดปิดม่าน และคุมลูกโลกหรอ" + "แล้วก็จอใหญ่ด้วย". Each iPad button IS its original's press (the
    header's curtain / big-screen buttons, the cards' globe box): two taps where those take two, its words and visibility
    the original's."""
    state, _, _ = _staged(real_order)
    state.update(lights=LIGHTS, curtains={"last": {"want": "close", "ago_s": 40, "ok": True}},
                 globe={"reach": "ok", "page": "playing", "loops": []},
                 screen_link={"connected": False, "can_open": True, "staff_open": True, "count": 0})
    page = IpadPage(chromium, state, size=(1180, 820))
    try:
        assert page.page.evaluate(ON_SCREEN) == [True, 0]
        board, status, panel = page.page.evaluate(PANELS)
        assert panel[3] <= page.page.evaluate("document.querySelector('.stopbar').getBoundingClientRect().top") + 1
        assert "ปิดม่านล่าสุด" in page.text("#ipadCurtainText")
        assert "กำลังเล่น" in page.text("#ipadGlobeText") and page.visible("#ipadGlobeStop")
        assert page.page.locator("#ipadGlobeOpen").is_hidden()          # (playing: its own stop, not "open")
        assert "ไม่ได้เชื่อม" in page.text("#ipadScreenText") and page.visible("#ipadScreenOpen")
        for btn, path, want in (("#ipadCurtainOpen", "/event/curtains", {"want": "open"}),
                                ("#ipadScreenOpen", "/event/big-screen", {"want": "open"})):
            before = len(page.sent)
            page.page.click(btn)                                         # one tap: armed -- the original's words
            page.page.wait_for_timeout(200)
            assert len(page.sent) == before and "แตะอีกครั้ง" in page.text(btn), page.text(btn)
            page.page.wait_for_timeout(500)
            page.page.click(btn)
            page.page.wait_for_timeout(500)
            assert page.sent[before:] == [(path, want)], page.sent[before:]
            page.clear_toast()
            page.page.wait_for_timeout(1300)
    finally:
        page.close()


def test_lines_said_straight_through_are_one_box_and_its_tap_presses_the_line_not_yet_said(real_order, chromium):  # noqa: F811
    """Owner 30 Nov: "บทไหนที่พูดพร้อมกันไม่ต้องเอาแยกไหม". A joke's set-up and its punchlines are one box ("+N"); a tap
    presses its first line not yet said -- the punchline that did not follow is the same box (the chain's retry)."""
    state, _, _ = _staged(real_order, k_just=0)
    boxes = [(n, m) for n, m in _boxes(state["order"]) if len(m) > 1]
    assert boxes, "the real order has no chain -- NOT checked"
    n, members = max(boxes, key=lambda b: len(b[1]))
    lead, second = members[0], members[1]
    page = IpadPage(chromium, state, size=(1180, 820))
    try:
        sel = "#icard-%d-%d" % (n, lead["i"])
        assert page.text(sel + " .ichain") == "+%d" % (len(members) - 1)
        for m in members[1:]:
            assert page.page.locator("#icard-%d-%d" % (n, m["i"])).count() == 0
        page.page.click(sel)
        page.page.wait_for_timeout(300)
        assert page.sent == [(STEP, {"n": n, "i": lead["i"]})]
        # the set-up said, the punchline did not follow: the same box presses it
        page.page.wait_for_timeout(1400)
        done = copy.deepcopy(state)
        for sc in done["order"]["scenes"]:
            for st in sc["steps"]:
                if sc["n"] == n and st["i"] == lead["i"]:
                    st["mark"] = _mark("done")
        page.redraw(done)
        page.page.click(sel)
        page.page.wait_for_timeout(300)
        assert page.sent[-1] == (STEP, {"n": n, "i": second["i"]}), page.sent
    finally:
        page.close()


def test_the_globe_is_played_from_the_panel_and_its_loop_clips_are_there(real_order, chromium):  # noqa: F811
    """Owner 30 Nov: "ลูกโลกเราจะกดเริ่มคลิปยังไง การ์ด 4 ไม่มี" + "แล้วก็คลิปอื่นด้วย". "▶ เล่นคลิปลูกโลก" = the order's globe step
    (as its box presses it); the globe's words name no "ช่อง 4"; "คลิปวน" lists the cards' own loop buttons (two taps each)."""
    state, _, _ = _staged(real_order, k_just=0)
    globe = next(((n, st) for n, st in _flat(state["order"]) if st["do"] == "globe"), None)
    if globe is None:
        pytest.skip("the order has no globe step -- the panel's play button is NOT checked")
    state.update(lights=LIGHTS, globe={"reach": "ok", "page": "loaded", "all": True,
                                       "loops": [{"id": "a", "label": "Ocean"}, {"id": "b", "label": "City"}]})
    page = IpadPage(chromium, state, size=(1180, 820))
    try:
        num = next(str(k + 1) for k, (n, m) in enumerate(_boxes(state["order"]))
                   if n == globe[0] and any(x["i"] == globe[1]["i"] for x in m))
        assert page.text("#ipadGlobePlay").endswith("(ช่อง %s)" % num), page.text("#ipadGlobePlay")
        assert "ช่อง 4" not in page.text("#ipadGlobeText") and "เล่นคลิป" in page.text("#ipadGlobeText")
        before = len(page.sent)
        page.page.click("#ipadGlobePlay")
        page.page.wait_for_timeout(300)
        sent = page.sent[before:]
        assert sent == [(STEP, {"n": globe[0], "i": globe[1]["i"]})] or "แตะอีกครั้ง" in page.text("#ipadGlobePlay"), sent
        page.page.wait_for_timeout(1400)
        page.clear_toast()
        assert page.page.locator("#ipadLoopPop").is_hidden()
        page.page.click("#ipadGlobeLoopsBtn")
        page.page.wait_for_timeout(200)
        items = page.page.locator("#ipadLoopList > button")
        assert page.visible("#ipadLoopPop") and items.count() == 3                  # (all + two)
        assert "Ocean" in items.nth(1).inner_text()
        before = len(page.sent)
        items.nth(1).click()                                                          # one tap: armed
        page.page.wait_for_timeout(200)
        assert len(page.sent) == before and "แตะอีกครั้ง" in page.page.locator("#ipadLoopList > button").nth(1).inner_text()
        page.page.wait_for_timeout(500)
        page.page.locator("#ipadLoopList > button").nth(1).click()
        page.page.wait_for_timeout(400)
        assert page.sent[before:] == [("/ceremony/globe-clip", {"op": "loop", "name": "a"})], page.sent[before:]
        page.page.click("#ipadLoopClose")
        page.page.wait_for_timeout(150)
        assert page.page.locator("#ipadLoopPop").is_hidden()
    finally:
        page.close()


EVERYTHING = {"lights": LIGHTS, "curtains": {"last": {"want": "close", "ago_s": 40, "ok": True}},
              "globe": {"reach": "ok", "page": "loaded", "loops": [{"id": "a", "label": "Ocean"}]},
              "screen_link": {"connected": False, "can_open": True, "staff_open": True, "count": 0}}
INSIDE = """(sels) => { const p = document.getElementById('ipadHead').getBoundingClientRect();
    return sels.map(q => { const r = document.querySelector(q).getBoundingClientRect();
                           return r.height > 0 && r.top >= p.top - 1 && r.bottom <= p.bottom + 1; }); }"""


def test_a_short_flat_ipad_with_every_control_still_shows_the_warning_and_both_rows(real_order, chromium):  # noqa: F811
    """Review 30 Nov: at 1180x740 with lights, curtains, globe and screen set up, the controls took the column and the
    message row -- an armed box's warning, read before the second tap -- showed 10 of its 62 px. It comes first now, and
    a short panel gives the rows one line each."""
    state, said, _ = _staged(real_order)
    state.update(EVERYTHING)
    page = IpadPage(chromium, state, size=(1180, 740))
    try:
        page.page.click("#icard-%d-%d" % said)                       # said = done: two taps -- armed
        page.page.wait_for_timeout(200)
        assert page.text("#ipadMsgK") == "แตะอีกครั้ง"
        assert page.page.evaluate(INSIDE, ["#ipadMsgRow", "#ipadJustRow", "#ipadHead .inext"]) == [True, True, True]
        # the warning row first under the title, whatever is cut when a column is shorter still
        tops = page.page.evaluate("""() => ['#ipadMsgRow', '#ipadJustRow'].map(q =>
            document.querySelector(q).getBoundingClientRect().top)""")
        assert tops[0] < tops[1], tops
        assert page.page.evaluate(ON_SCREEN) == [True, 0]
        assert page.page.evaluate("document.getElementById('ipadLights').getBoundingClientRect().bottom") <= \
            page.page.evaluate("document.querySelector('.stopbar').getBoundingClientRect().top") + 1
        # her own lines (no small line under) get the whole box: the two "The lobby lights are ..." boxes read apart
        full = page.page.evaluate("""() => [...document.querySelectorAll('#ipadCards .icard.full .iline')].map(l =>
            getComputedStyle(l).webkitLineClamp)""")
        board = page.page.evaluate("getComputedStyle(document.getElementById('ipadCards')).getPropertyValue('--ilines-full')")
        assert full and set(full) == {board.strip()}, (full, board)
        hers = page.page.evaluate("""() => [...document.querySelectorAll('#ipadCards .icard')]
            .filter(b => b.querySelector('.iline').textContent.startsWith('Emma: ')).map(b => b.classList.contains('full'))""")
        assert hers and all(hers), hers
    finally:
        page.close()


def test_controls_not_set_up_have_no_buttons_and_the_globe_shows_in_list_mode_too(real_order, chromium):  # noqa: F811
    """Review 30 Nov: the curtain copies stayed pressable with no curtains set up (#curtainOpen is never hidden itself --
    its row is); and the globe's box is drawn by the cards view only -- an iPad that kept "ตามลำดับ" must still get it."""
    state, _, _ = _staged(real_order)
    state.update(lights=LIGHTS, globe={"reach": "ok", "page": "playing", "loops": []})
    page = IpadPage(chromium, state, size=(1180, 820), mode="order")
    try:
        assert page.page.locator("#ipadCurtainOpen").is_hidden() and page.page.locator("#ipadCurtainClose").is_hidden()
        assert "ไม่มีม่าน" in page.text("#ipadCurtainText")
        assert page.page.locator("#ipadScreenOpen").is_hidden() and "ยังไม่ได้ตั้งจอใหญ่" in page.text("#ipadScreenText")
        assert page.visible("#ipadGlobeStop") and "กำลังเล่น" in page.text("#ipadGlobeText")
    finally:
        page.close()


def test_card_ones_tick_is_held_by_where_she_stands_and_list_only_buttons_are_said_so(real_order, chromium):  # noqa: F811
    """Review 29 Nov: the six cards hold card 1 (its in-box tick first) while the board says she is not where she should
    be (`opening.place_th`); the iPad's tick card is a card of its own -- the same hold. And words naming a button only
    the list has ("ข้ามขั้นนี้", "เริ่มโดยไม่มีจอเปิดตัว") say where it is."""
    state, _, _ = _staged(real_order, k_just=0)
    tick = opening = None
    for sc in state["order"]["scenes"]:
        for st in sc["steps"]:
            if st.get("in_box") and tick is None:
                tick = (sc["n"], st)
            if st["do"] == "opening" and opening is None:
                opening = (sc["n"], st)
    if tick is None or opening is None:
        pytest.skip("the order has no in-box tick or no opening -- the tick's hold is NOT checked")
    tick[1]["mark"] = None
    opening[1]["opening"] = {**(opening[1].get("opening") or {}), "place_th": "ตำแหน่งหุ่นไม่ตรงแผนที่"}
    opening[1].update(mark=None, ready=True, why_th="ไม่มีจอใหญ่ — กด 'เริ่มโดยไม่มีจอเปิดตัว' (แตะสองครั้ง)")
    page = IpadPage(chromium, state)
    try:
        sel = "#icard-%d-%d" % (tick[0], tick[1]["i"])
        assert "unready" in page.page.locator(sel).get_attribute("class") and "ยังไม่พร้อม" in page.text(sel)
        page.page.click(sel)
        assert "ตำแหน่งหุ่นไม่ตรงแผนที่" in page.toast() and page.sent == []
        # the opening's warning: a mark on its box, the words in the strip with its first (of two) taps
        op = "#icard-%d-%d" % (opening[0], opening[1]["i"])
        assert page.page.locator(op + " .iwarn").count() == 1
        page.page.wait_for_timeout(1300)
        page.page.click(op)
        page.page.wait_for_timeout(150)
        said = page.text("#ipadMsg")
        assert page.sent == [] and "เริ่มโดยไม่มีจอเปิดตัว" in said and "ออกจากมุมมองไอแพด" in said
        # what to read before the second tap comes first (review 29 Nov: one line showed a third of it)
        assert said.index("ไม่มีจอใหญ่") < said.index("แตะอีกครั้งเพื่อ"), said
    finally:
        page.close()


def test_a_line_with_no_card_here_and_no_words_is_not_an_empty_row(real_order, chromium):  # noqa: F811
    """Card 1's own lines and card 2's opener are no card here and carry no signed words: said as that (the row stays --
    its height is the board's), never an empty "นอกลำดับพิธี ·"; an extra line (no card, its words) is said with them."""
    state, _, _ = _staged(real_order)
    state["just_said"] = _just(None, "card_line", line=None)
    page = IpadPage(chromium, state)
    try:
        assert page.text("#ipadJust") == "บทที่ไม่มีการ์ดของตัวเอง (ของขั้นเปิดตัว / คุยสด)"
        assert "none" in page.page.locator("#ipadJustRow").get_attribute("class")
        assert page.page.locator(".icard.just").count() == 0
        page.redraw({**state, "just_said": _just(None, "extra_line", line="An extra answer.")})
        assert page.visible("#ipadJustRow") and page.text("#ipadJust") == "นอกลำดับพิธี · “An extra answer.”"
    finally:
        page.close()


def test_the_ipad_section_presses_only_through_pressstep_and_names_no_step():
    js = _section(CONTROL, "// ---- the iPad cards (owner 29 Nov 2026)", "// ---- the six cards")
    tap = _section(js, "    b.onclick = function () {", "    return b;")
    assert tap.index("if (ipadJustMoved())") < tap.index("if (now.held)") < tap.index("pressStep(now.pn != null ? now.pn : v.n,")
    # the panel's globe button presses the order's globe step the same way (pressStep), and nothing else in the view posts
    # the view never scrolls the page: its one scroll is the way out of it (to the page's top, as it was)
    assert js.count("scrollTo(") == 1 and "window.scrollTo(0, 0);" in js[js.index("$('ipadExit').onclick"):]
    assert "scrollBy(" not in js and "scrollIntoView" not in js and "ipadGo" not in CONTROL
    # the view asks for its boxes' names; the page without it asks what it always asked
    assert "fetch('/ceremony/state' + (ipadOn ? '?ipad=1' : '')," in CONTROL
    # a restart pressed in the view leaves the page where it is (its "what next" in the toast)
    restart = _section(CONTROL, "  async function pressRestart() {", "  $('restartBtn').onclick")
    assert restart.index("if (ipadOn) {") < restart.index("window.scrollBy(")
    # a new layout waits for no finger on the glass, and holds the taps after it
    fit = _section(js, "  function ipadFit() {", "  // The strip's third row")
    assert fit.index("if (ipadFitKey && fingerDown()) {") < fit.index("root.style.gridTemplateColumns")
    assert "ipadMovedAt = Date.now();" in fit
    for gone in ("post(", "fetch(", "orderPost(", "secondTap(", "act(", "localStorage.setItem(MODE_KEY"):
        assert gone not in js, gone
    assert not re.search(r"\bs\d{2}_l\d{2}\b|\[\s*\d+\s*,\s*\d+\s*\]", js)      # no cue id, no [n, i] written in
    assert CONTROL.count("renderIpad(s, o);") == 1 and CONTROL.count("renderIpad(s, null);") == 1
    style = CONTROL[CONTROL.index("<style>"):CONTROL.index("</style>")]
    ipad = style[style.index("/* The iPad cards (owner 29 Nov 2026"):]
    sels = _selectors(ipad)
    assert len(sels) > 40
    # every rule of it under the view's own names: nothing of the page as it was is restyled
    for sel in sels:
        assert re.search(r"body\.ipad|\.ipad\b|\.icard|\.ichip", sel), sel


# ---- (B) Khun Miki's question cards ------------------------------------------------------------------------------------

class Prompter:
    """The prompter page; its state answers `doc`; every request it makes is kept (`asked`, `posted`)."""

    def __init__(self, browser, doc: dict, *, query="?cards=1", size=(820, 1180), scheme="light", html=None):
        self.doc, self.asked, self.posted = doc, [], []
        self.ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, color_scheme=scheme)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(4000)
        body = html if html is not None else PROMPTER
        self.page.route("http://prompter.test/**", lambda route: self._route(route, body))
        self.page.goto("http://prompter.test/ceremony-prompter" + query)
        self.page.wait_for_timeout(1500)

    def _route(self, route, body):
        req = route.request
        path = req.url[len("http://prompter.test"):]
        if path.split("?")[0] == "/ceremony-prompter":
            return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)
        if req.method != "GET":
            self.posted.append(path)
            return route.fulfill(status=200, content_type="application/json", body="{}")
        self.asked.append(path)
        doc = {**self.doc, "server_time": time.time()}
        if "cards=1" not in path:
            doc.pop("questions", None)                       # (the server adds them only when asked)
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(doc))

    def close(self):
        self.ctx.close()


def _miki_doc(viewing, k_said: int = 1) -> dict:  # noqa: F811
    """The REAL prompter state (?cards=1) over the real lines: the first k_said+1 questions taken, she just said the
    k_said-th one's line."""
    qs = prompter.questions()
    viewing(*[q["cue"] for q in qs[:k_said + 1]])
    _said(qs[k_said]["cue"])
    return prompter.view(cards=True)


def test_every_question_is_a_card_the_next_one_highlighted_and_the_answered_one_said(viewing, chromium):  # noqa: F811
    doc = _miki_doc(viewing)
    page = Prompter(chromium, doc)
    try:
        cards = page.page.locator("#qcards .qc")
        assert cards.count() == len(doc["questions"])
        assert [cards.nth(k).get_attribute("data-cue") for k in range(cards.count())] == [q["cue"] for q in doc["questions"]]
        nx = page.page.locator("#qcards .qc.w-next")
        assert nx.count() == 1 and nx.get_attribute("data-cue") == doc["next"]["cue"]
        assert "ASK NEXT" in nx.inner_text()
        just = page.page.locator("#qcards .qc.just")
        answered = [q["cue"] for q in doc["questions"] if q["answered"]]
        assert just.count() == 1 and just.get_attribute("data-cue") == answered[0]
        assert "Emma just said" in just.inner_text()
        assert page.page.locator("#justLine").inner_text() == "“%s”" % doc["just_said"]["line"]
        assert page.page.evaluate("document.documentElement.classList.contains('cardsview')")
        assert page.page.locator("#next").is_hidden() and page.page.locator("#then").is_hidden()
        assert set(page.asked) == {"/ceremony/prompter/state?cards=1"}
        # being said now: "Emma is answering"
        page.doc = {**doc, "just_said": {**doc["just_said"], "ended": False}}
        page.page.wait_for_timeout(1300)
        assert "Emma is answering" in page.page.locator("#qcards .qc.just").inner_text()
        assert page.page.locator("#justTag").inner_text() == "EMMA IS SAYING"
    finally:
        page.close()


def test_a_tap_on_a_question_does_nothing_to_the_robot(viewing, chromium):  # noqa: F811
    page = Prompter(chromium, _miki_doc(viewing))
    try:
        for k in range(3):
            page.page.locator("#qcards .qc").nth(k).click()
        page.page.wait_for_timeout(500)
        assert page.posted == []
        # nothing on a card is a control
        assert page.page.locator("#qcards button, #qcards a, #qcards [onclick], #qcards [role=button]").count() == 0
    finally:
        page.close()


@pytest.mark.parametrize("size", [(820, 1180), (1180, 820)])
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_cards_fit_their_words_at_both_ipad_sizes_in_both_themes(viewing, chromium, size, scheme):  # noqa: F811
    """Every question on ONE screen ("ไม่ต้องเลื่อนอะไร"): each card inside the list's box, the list not scrollable, and
    every card's words whole (made smaller, never cut -- he reads his question off it)."""
    page = Prompter(chromium, _miki_doc(viewing), size=size, scheme=scheme)
    try:
        fits = page.page.evaluate("""() => {
            const d = document.documentElement, l = document.getElementById('qcards'), box = l.getBoundingClientRect(),
                  cards = [...document.querySelectorAll('#qcards .qc')];
            return [d.scrollHeight <= innerHeight + 1, d.scrollWidth <= innerWidth + 1,
                    cards.every(c => c.scrollHeight <= c.clientHeight + 1),
                    l.scrollHeight <= l.clientHeight + 1,
                    cards.length > 0 && cards.every(c => { const r = c.getBoundingClientRect();
                                                          return r.top >= box.top - 1 && r.bottom <= box.bottom + 1; }),
                    Math.min(...cards.map(c => parseFloat(getComputedStyle(c.querySelector('.qsay')).fontSize))),
                    getComputedStyle(document.body).backgroundColor]; }""")
        assert fits[:5] == [True, True, True, True, True] and fits[5] >= 9, fits
        # the NEXT card -- the one he reads -- not shrunk below the others (review 29 Nov: smallest of all, 13.5 vs 17-20 px)
        sizes = page.page.evaluate("""() => [...document.querySelectorAll('#qcards .qc')].map(c =>
            [c.classList.contains('w-next'), parseFloat(getComputedStyle(c.querySelector('.qsay')).fontSize)])""")
        nxt = [f for is_next, f in sizes if is_next]
        others = sorted(f for is_next, f in sizes if not is_next)
        assert nxt and nxt[0] >= others[len(others) // 2], (nxt, others)
        assert (fits[6] == "rgb(6, 8, 13)") is (scheme == "dark")      # the iPad's own setting, in the cards view
    finally:
        page.close()


def test_next_far_down_moves_nothing_every_question_stays_on_screen(viewing, chromium):  # noqa: F811
    """The first version scrolled his list to NEXT by itself; now every question is on screen and NEXT moving to the last
    one moves no card and scrolls nothing."""
    doc = _miki_doc(viewing, k_said=0)
    page = Prompter(chromium, doc, size=(1180, 820))
    try:
        where = "() => [...document.querySelectorAll('#qcards .qc')].map(c => c.getBoundingClientRect().top)"
        before = page.page.evaluate(where)
        later = copy.deepcopy(doc)
        last = later["questions"][-1]
        for q in later["questions"]:
            q["where"] = "next" if q is last else "done"
        later["next"] = {**later["next"], "cue": last["cue"]}
        page.doc = later
        page.page.wait_for_timeout(1600)
        assert page.page.locator("#qcards .qc.w-next").get_attribute("data-cue") == last["cue"]
        assert page.page.evaluate("document.getElementById('qcards').scrollTop") == 0
        assert page.page.evaluate(where) == before
        seen = page.page.evaluate("""() => { const l = document.getElementById('qcards').getBoundingClientRect(),
                                     r = document.querySelector('#qcards .qc.w-next').getBoundingClientRect();
                                     return [r.top >= l.top - 1, r.bottom <= l.bottom + 1]; }""")
        assert seen == [True, True], seen
        assert "scrollTo" not in PROMPTER[PROMPTER.index("// ---- the cards view"):PROMPTER.index("// ---- the poll ----")]
    finally:
        page.close()


def test_the_view_is_kept_and_its_own_button_gives_the_prompter_back(viewing, chromium):  # noqa: F811
    page = Prompter(chromium, _miki_doc(viewing))
    try:
        assert page.page.evaluate("localStorage.getItem('emma.prompter.view')") == "cards"
        page.page.goto("http://prompter.test/ceremony-prompter")            # no ?cards: still the cards (kept)
        page.page.wait_for_timeout(1300)
        assert page.page.locator("#qcards .qc").count() > 0
        page.page.click("#viewSwitch")
        page.asked.clear()
        page.page.wait_for_timeout(1300)
        assert not page.page.evaluate("document.documentElement.classList.contains('cardsview')")
        assert page.page.locator("#cardsView").is_hidden() and page.page.locator("#next").is_visible()
        assert set(page.asked) == {"/ceremony/prompter/state"} and page.posted == []
        assert page.page.evaluate("localStorage.getItem('emma.prompter.view')") == "prompter"
    finally:
        page.close()


def test_without_the_opt_in_the_prompter_is_as_it_was(viewing, chromium):  # noqa: F811
    page = Prompter(chromium, _miki_doc(viewing), query="")
    try:
        assert not page.page.evaluate("document.documentElement.classList.contains('cardsview')")
        assert page.page.locator("#cardsView").is_hidden() and page.page.locator("#viewSwitch").is_hidden()
        assert page.page.locator("#next").is_visible() and page.page.locator("#then").is_visible()
        assert set(page.asked) == {"/ceremony/prompter/state"}              # what it always asked
        assert page.page.evaluate("localStorage.getItem('emma.prompter.view')") is None
    finally:
        page.close()


def test_the_cards_view_puts_no_server_word_through_innerhtml_and_reads_no_heard_field():
    script = PROMPTER[PROMPTER.index("<script>"):]
    cards = _section(script, "// ---- the cards view (owner 29 Nov 2026", "// ---- the poll ----")
    assert "innerHTML" not in cards and "insertAdjacentHTML" not in cards
    assert not re.search(r"\.(utt|words|ans|said|text|caption|heard_text|heard|transcript)\b", cards)
    assert "fetch(" not in cards and "addEventListener(\"click\"" not in cards.replace(
        '$("viewSwitch").addEventListener("click"', "")                  # (its one control is its own way out)
    style = PROMPTER[PROMPTER.index("<style>"):PROMPTER.index("</style>")]
    view = style[style.index("/* The cards view (owner 29 Nov 2026"):]
    sels = _selectors(view)
    assert len(sels) > 30
    for sel in sels:
        assert re.search(r"cardsview|#cardsView|#viewSwitch|#justBox|\.justsaid|\.qcards|\.qc\b|\.qchip|\.viewsw", sel), sel


#: (aa relaying the owner, 30 Nov 2026 event day: "แก้ให้ด้วยช่องสถานะเลื่อนไม่ได้ไม่เห็นอะไรเลย พยายามทำให้มัน responsive")
#: Every button of the two side panels reachable the way a person reaches it: wheel / swipe over the panel (or the page
#: when the panel is not on screen), never a script scrolling a clipped box -- then the button wholly in sight, between
#: the header (sticky: the page scrolls under it) and the stop bar, and the one thing under its middle.
TOP_EDGE = """(() => { const h = document.querySelector('header');
    return getComputedStyle(h).position === 'sticky' ? Math.max(0, h.getBoundingClientRect().bottom) : 0; })()"""
REACH = """async (id) => {
    const el = document.getElementById(id);
    if (!el || el.offsetParent === null) return 'hidden';
    const bar = document.querySelector('.stopbar').getBoundingClientRect().top, top = """ + TOP_EDGE + """;
    const clips = []; for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const o = getComputedStyle(p).overflowY; if (o !== 'visible') clips.push(p); }
    const seen = () => { const r = el.getBoundingClientRect();
        if (r.top < top || r.bottom > Math.min(bar, innerHeight) || r.left < 0 || r.right > innerWidth) return false;
        return clips.every(c => { const k = c.getBoundingClientRect(); return r.top >= k.top - 1 && r.bottom <= k.bottom + 1; }); };
    return seen() ? 'ok' : 'scroll'; }"""
FULL_CONTROLS = {"lights": LIGHTS, "curtains": {"last": {"want": "close", "ago_s": 40, "ok": True}},
                 "globe": {"reach": "ok", "page": "playing", "loops": []},
                 "screen_link": {"connected": False, "can_open": True, "staff_open": True, "count": 0}}
#: (the status panel's rows first: "ไม่เห็นอะไรเลย" was them -- 12 to 68 px of a 151 px panel on a short iPad screen)
SIDE_BUTTONS = ["ipadMsgRow", "ipadJustRow", "ipadNext", "ipadLamps", "ipadExit", "ipadLightsOn", "ipadLightsOff", "ipadCurtainOpen", "ipadCurtainClose", "ipadGlobePlay",
                "ipadGlobeStop", "ipadGlobeClose", "ipadScreenOpen", "ipadScreenLogo", "ipadScreenClose"]


def _reach_by_hand(page, bid: str) -> bool:
    """Wheel over the button's panel while the panel is on screen, else over the page, until the button is in sight
    (given up once three turns of the wheel move nothing)."""
    still, last = 0, None
    for _ in range(40):
        got = page.page.evaluate(REACH, bid)
        if got in ("ok", "hidden"):
            return True
        at = page.page.evaluate("(id) => Math.round(document.getElementById(id).getBoundingClientRect().top)", bid)
        still = still + 1 if at == last else 0
        last = at
        if still >= 3:
            return False
        pt = page.page.evaluate("""(id) => { const p = document.getElementById(id).closest('.ipanel'), k = p.getBoundingClientRect(),
            bar = document.querySelector('.stopbar').getBoundingClientRect().top, top = """ + TOP_EDGE + """,
            lo = Math.max(k.top, top), hi = Math.min(k.bottom, bar), r = document.getElementById(id).getBoundingClientRect();
            return hi - lo > 30 ? [k.left + k.width / 2, (lo + hi) / 2, r.top < lo ? -1 : 1]
                                : [innerWidth / 2, (top + bar) / 2, r.top < top ? -1 : 1]; }""", bid)
        page.page.mouse.move(pt[0], pt[1])
        page.page.mouse.wheel(0, 160 * pt[2])
        page.page.wait_for_timeout(60)
    return False


@pytest.mark.parametrize("size", [(1180, 820), (1180, 740), (1180, 680), (1133, 640), (1366, 1024), (820, 1180), (768, 1024),
                                  (768, 900), (390, 844), (390, 660), (844, 390)])
def test_every_side_panel_button_can_be_reached_by_scrolling_at_every_size(real_order, chromium, size):  # noqa: F811
    state, _, _ = _staged(real_order)
    state.update(copy.deepcopy(FULL_CONTROLS))
    page = IpadPage(chromium, state, size=size)
    try:
        missed = [b for b in SIDE_BUTTONS if not _reach_by_hand(page, b)]
        assert missed == [], (size, missed)
        for b in SIDE_BUTTONS:                                    # the one thing under its middle: it, not the stop bar
            if page.page.evaluate(REACH, b) == "ok":
                assert page.page.evaluate("""(id) => { const el = document.getElementById(id), r = el.getBoundingClientRect(),
                    t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!t && el.contains(t); }""", b), (size, b)
    finally:
        page.close()


@pytest.mark.parametrize("size", [(390, 844), (820, 1180), (1180, 820)])
def test_a_presss_message_is_a_strip_not_a_sheet_over_the_page(real_order, chromium, size):  # noqa: F811
    """Owner 1 Dec 07:27 (a phone in the iPad view, "เสียงเพลง 45%"): "ขึ้นใหญ่เกินบังการกดรอบต่อไป". The view puts the toast
    at the top; paintBar sets its bottom inline (above the stop bar) -- both = a box from the top to the bar."""
    state, _, _ = _staged(real_order)
    state.update(copy.deepcopy(FULL_CONTROLS))
    page = IpadPage(chromium, state, size=size)
    try:
        box = page.page.evaluate("""() => { const t = document.getElementById('toast');
            t.textContent = 'เสียงเพลง 45%'; t.classList.add('show'); const r = t.getBoundingClientRect();
            return [r.top, r.height, t.style.bottom]; }""")
        assert box[2], "paintBar set no bottom: the case this test is about did not happen"
        assert box[1] < 90, (size, box)
    finally:
        page.close()

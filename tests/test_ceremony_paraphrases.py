"""Every way Khun Miki may ask each line plays that line (owner 28 Nov ~04:00, after the rehearsal: "เพิ่มประโยคพวกนั้นเข้าบทเลย
ไม่ใช่แค่บทนี้นะ ทุกบทเลย ทุกความเป็นไปได้ทั้งหมด ... หาทุกคำถามที่เป็นไปได้ทั้งหมด ทุกประโยค แล้วก็เทสด้วย ทำแล้วก็ปรับเลย").

tests/data/ceremony_paraphrases_en.json: per cue (the 18 lines of his script and the 43 extra lines) the English sentences
written for it by seven readers (written to the cue's own answer, then measured), through card 2's REAL decision
(ceremony_follow._decide_inner) with the robot's switches -- her name first, the script shown, the extra lines on as on the
robot (all 43 signed) -- each at its cue's own turn (everything before it played; an extra line at the turns in
`extra_turns`). What each sentence must do there:

* `positives` -- play that cue and nothing else (said as written; without her name: after a bare "Emma.");
* `reply` -- without her name, as his answer in the window of her question (her line before it ends with "?");
* `elsewhere` -- play the cue named (another line answers it as well or better: judged one by one);
* `misses` -- play nothing (left on purpose, or what only code could reach: written down, not hidden);
* `negatives` -- near its words, asking something else: play nothing (`reply_negatives`: in her question's window too);
  `negatives_elsewhere` -- play the cue named;
* `pinned` -- what a sentence does turn by turn ("turn|reply" = in her window), judged one by one (`judged` says why for
  a reader's negative that plays a line).
* `anywhere` (the review of 28 Nov) -- talk at the ceremony that tonight's first patterns played a line on (thanks for
  "the technology presentation" played the technology FILM, "you really brighten up the room" the lights, "where is the
  buffet?" the nearest restaurants, "say hello to Khun Dor Haim" the executives ...): nothing at any of its `turns`, said
  with her name and after a bare "Emma.".

And the eval's OFF_SCRIPT lines and ceremony_follow_en.json's off-script lines play nothing at four turns (`OFF_PLAYS`:
the three that an extra line or her own question answers, as before tonight).

Measured (CHANGELOG 28 Nov): the seven groups' 2,775 sentences played their own line 2,217 -> 2,730, another line 99 -> 4;
their 1,435 near sentences played the line itself 184 -> 3. The robot's real English captions of 24-28 Nov were replayed
on the old and the new files (never stored here). After the independent review (same night): its 76 fresh asks and the
fixer's 32 played their line 94 of 108 -> 105; of the 223 fresh near sentences in `anywhere`, 69 played a line on the
first patterns (17 an act line: the film, the lights) -- none does now.
"""
from __future__ import annotations

import asyncio
import functools
import importlib.util
import json
import random
import re as _re
import time
import types
from pathlib import Path

import pytest

from app import ceremony, ceremony_call as call_, ceremony_extra as extra, ceremony_follow as follow
from app import event_cues, event_order, event_script
from app.config import settings
from tests.test_ceremony_follow import real_lines  # noqa: F401 -- fixture

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "tests" / "data" / "ceremony_paraphrases_en.json").read_text(encoding="utf-8"))
EXTRA_HOST = ROOT / "data" / "ceremony" / "floor1_ceremony.extra.host.json"
CUES = sorted(DATA["cues"])
HOST_CUES = [c for c in CUES if not c.startswith(extra.PREFIX)]


@functools.lru_cache(maxsize=None)
def _compiled(pattern, flags=0):
    return _re.compile(pattern, flags)


def _cached_re() -> types.ModuleType:
    """`re` with each pattern string compiled once. Speed only: re.search(p, s, f) IS re.compile(p, f).search(s).
    Why: ceremony_call / ceremony_follow pass ~960 pattern STRINGS to re.search, past re's 512-entry cache -- every call
    recompiles every pattern (a decision ~60 ms instead of ~7 ms on the PC). `test_the_speed_up_changes_no_decision`
    holds it to plain `re`."""
    m = types.ModuleType("re_cached")
    for k in dir(_re):
        if not k.startswith("__"):
            setattr(m, k, getattr(_re, k))
    for name in ("search", "match", "fullmatch", "finditer"):
        def f(p, s, flags=0, _n=name):
            return getattr(p if isinstance(p, _re.Pattern) else _compiled(p, flags), _n)(s)
        setattr(m, name, f)
    return m


FAST_RE = _cached_re()


def _fresh_script() -> None:
    """The script read again now the stories are on (what real_lines read before was checked with them off)."""
    from app import stories

    stories.reset()
    event_script.reset()
    event_script._source_cache.clear()
    follow.reset()


@pytest.fixture
def card2(real_lines, monkeypatch):                                                  # noqa: F811
    """Card 2's decision alone, on the robot's switches, the extra lines on: `card2.said(turn, text)` / `card2.press(turn,
    *captions, reply_from=)` -> the cues pressed."""
    for key, value in (("ceremony_english_only", True), ("ceremony_follow_host", True), ("ceremony_follow_answer_all", True),
                       ("ceremony_script_show_only", True), ("ceremony_answer_named", True), ("ceremony_name_first", True),
                       ("ceremony_follow_cues", True), ("ceremony_free_talk", False), ("ceremony_extra_lines", True),
                       ("stories_enabled", True)):
        monkeypatch.setattr(settings, key, value)
    _fresh_script()
    # Every line of the script as servable as it is on the robot: here a line whose number is sourced from the project
    # report (gitignored, conftest points its approval away) is not -- s04_l06 ("... 155 metres ...") -- and then her
    # question at its end opens no window for his answer (ceremony_follow._reply_cue reads the line it said).
    every = {c["id"]: c for c in event_script.cues(event_script.load()) if event_script.approved(c)}
    monkeypatch.setattr(event_script, "servable", lambda *a, **k: every)
    host = json.loads(EXTRA_HOST.read_text(encoding="utf-8"))
    rules = {k: {"means": v["means"], "not": v["not"], "not_all": host["never"], "next": [], "alike": None, "tell": False}
             for k, v in host["lines"].items()}
    monkeypatch.setattr(extra, "rules", lambda: rules)                   # every extra line, as if signed (the robot: 43)
    monkeypatch.setattr(follow, "_recorded", lambda cue: False)
    monkeypatch.setattr(follow, "_gate_why", lambda recorded=False: None)
    monkeypatch.setattr(follow, "OFF_SCRIPT_WAIT_S", 0.0)
    monkeypatch.setattr(follow, "TAIL_GRACE_S", 0.0)
    monkeypatch.setattr(follow, "_to_logo", lambda why: None)
    monkeypatch.setattr(follow, "_host_talking", lambda: False)
    monkeypatch.setattr(follow, "_prompter_on", lambda: False)
    monkeypatch.setattr(event_cues, "line_audible", lambda *a, **k: False)
    monkeypatch.setattr(event_order, "_settle", lambda scenes: None)

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(ceremony, "_clear_adhoc_picture", nothing)
    monkeypatch.setattr(call_, "re", FAST_RE)
    monkeypatch.setattr(follow, "re", FAST_RE)
    out = types.SimpleNamespace(pressed=[], now=1000.0, marks={})

    async def play(cand, res, by, skipped=None):
        out.pressed.append(cand["cue"])
        follow.STATE["spent"], follow.STATE["utt"] = max(follow.STATE["utt"], default=follow.STATE["spent"]), {}
        if cand.get("n") is not None:
            out.marks[event_order._key(cand["n"], cand["i"])] = {"state": "done", "at": time.time()}
        event_cues.STATE["said_log"] = [{"id": cand["cue"], "at": time.monotonic()}]
        return {"ok": True}

    monkeypatch.setattr(follow, "_play", play)
    monkeypatch.setitem(event_cues.STATE, "said_log", [])
    monkeypatch.setitem(event_order.STATE, "marks", {})
    monkeypatch.setitem(event_order.STATE, "last", None)
    monkeypatch.setitem(event_order.STATE, "chain", None)
    where = {d["cue"]: (d["n"], d["i"]) for d in follow._all_host_cues()}
    # (one loop for the whole test: a new loop per sentence opens a socket pair each time on Windows)
    loop = asyncio.new_event_loop()

    def turn(at: str, reply_from: str | None) -> None:
        keep = {k: follow._stock.get(k) for k in ("lines", "compiled", "distinct")}
        follow.reset()
        for k, v in keep.items():
            if v is not None:
                follow._stock[k] = v
        follow.STATE["on"], follow.STATE["paused"] = True, None
        out.marks = {}
        event_order.STATE["marks"], event_order.STATE["chain"] = out.marks, None
        flat = event_order._flat(event_order._scenes())
        k = len(flat) if at == "end" else flat.index(where[at])
        for st in flat[:k]:
            out.marks[event_order._key(*st)] = {"state": "done", "at": 0}
        event_order.STATE["last"] = flat[k - 1] if k else None
        event_cues.STATE["said_log"] = [{"id": reply_from, "at": time.monotonic() - 1.0}] if reply_from else []

    def press(at: str, *parts, reply_from: str | None = None, gap: float = 3.0) -> list:
        """He says `parts` (one caption each, `gap` s apart) with the order standing at `at` ("end" = all played)."""
        turn(at, reply_from)
        out.pressed = []
        for text in parts:
            out.now += gap
            for m in out.marks.values():
                if m.get("at"):
                    m["at"] -= gap
            follow.STATE["utt"][out.now] = text
            follow.STATE["dropped"] = False
            follow._note_call(out.now, text, out.now + 0.5)
            loop.run_until_complete(follow._decide_inner())
            left = [t for t in asyncio.all_tasks(loop) if not t.done()]
            for t in left:
                t.cancel()
            if left:
                loop.run_until_complete(asyncio.gather(*left, return_exceptions=True))
        return list(out.pressed)

    def said(at: str, text: str) -> list:
        """As he would say it: with her name as written, without it after a bare "Emma." (the call holds)."""
        return press(at, text) if call_.NAME.search(text) else press(at, "Emma.", text)

    out.press, out.said = press, said
    out.reply_from = {c: DATA["reply_windows"][c] for c in DATA["reply_windows"]}
    yield out
    loop.close()


#: Lines of his script out of the running order and back to draft: whatever the data file says they played, they now
#: play NOTHING -- their own words included, at every turn (`_turns`). s07_l07, the water-quality dashboard: owner 30 Nov
#: (via chat a5) "บทนั้นบอกให้เอาออกแล้ว หุ่นจะไม่มีเป็นอันขาด". The data file keeps what each sentence did before.
OUT_OF_ORDER = {"s07_l07"}


def _want(cue) -> list:
    """What a sentence the data file says plays `cue` plays now."""
    return [] if cue is None or cue in OUT_OF_ORDER else [cue]


def _turns(cue: str) -> list:
    if cue in OUT_OF_ORDER:
        return DATA["anywhere"]["turns"]                 # no turn of its own any more: every turn there is
    return DATA["extra_turns"] if cue.startswith(extra.PREFIX) else [cue]


def test_a_line_out_of_the_order_is_a_draft_and_its_words_are_checked(real_lines):                   # noqa: F811
    """OUT_OF_ORDER is the real file's: not pressed anywhere in the order, a draft (never said by any road), and the data
    file still has its sentences (so the 'plays nothing' checks below are not empty)."""
    order = {st.get("cue") for sc in event_script.order() for st in sc["steps"]}
    for cue in OUT_OF_ORDER:
        assert cue not in order and cue not in event_script.servable(), cue
        assert len(DATA["cues"][cue]["positives"]) >= 50, cue


def test_the_data_file_names_every_line_and_the_reply_windows_are_the_real_ones(real_lines, monkeypatch):  # noqa: F811
    host = {c for c, r in follow.lines().items() if r["kind"] == "host"}
    # (19 since 30 Nov evening: s08_curtain_close, his "close the curtains" after the open pair -- owner "เพิ่มปิดม่านมาด้วย
    # เพราะในบทวันนี้เขามีสั่งแต่เราไม่มีบทตอบ"; its sentences were written for it then, tests/test_ceremony_curtain_close.py)
    assert host == set(HOST_CUES) and len(host) == 19
    assert set(CUES) - host == set(json.loads(EXTRA_HOST.read_text(encoding="utf-8"))["lines"]) and len(CUES) == 62
    # (her line before the cue ends with "?": the window his bare answer has -- ceremony_follow._reply_cue)
    script = {c["id"]: c for c in event_script.cues(event_script.load())}
    asks = {c for c in script if (script[c].get("en") or "").strip().endswith("?")}
    for cue, prev in DATA["reply_windows"].items():
        assert prev in asks and event_script.approved(script[prev]), (cue, prev)
    # ...and every host line that comes right after a line of hers that asks him is in the list
    flat = event_order._flat(event_order._scenes())
    steps = [event_order._find(event_order._scenes(), n, i) or {} for n, i in flat]
    said = [st["cue"] for st in steps if st.get("do") == "cue" and st.get("cue")]
    windows = {said[k + 1]: said[k] for k in range(len(said) - 1) if said[k] in asks and said[k + 1] in host}
    assert windows == DATA["reply_windows"]


@pytest.mark.parametrize("cue", CUES)
def test_his_words_play_the_line(card2, cue):
    row, bad = DATA["cues"][cue], []
    for at in _turns(cue):
        for text in row["positives"]:
            got = card2.said(at, text)
            if got != _want(cue):
                bad.append(("positive", at, text, got))
        for text in ([] if cue in OUT_OF_ORDER else row.get("reply") or []):
            got = card2.press(at, text, reply_from=card2.reply_from[cue])
            if got != [cue]:
                bad.append(("reply", at, text, got))
        for text, other in (row.get("elsewhere") or {}).items():
            got = card2.said(at, text)
            if got != _want(other):
                bad.append(("elsewhere", at, text, got, other))
        for text in row.get("misses") or []:
            got = card2.said(at, text)
            if got:
                bad.append(("miss now plays", at, text, got))
    assert not bad, bad


@pytest.mark.parametrize("cue", [c for c in CUES if DATA["cues"][c].get("pinned")])
def test_what_was_judged_one_by_one_still_does_what_it_did(card2, cue):
    """`pinned`: a sentence whose outcome differs by turn, or a reader's negative that plays a line and was judged right
    (`judged` in the data file says why) -- {turn: cue} and {"turn|reply": cue} in her question's window."""
    bad = []
    for text, want in DATA["cues"][cue]["pinned"].items():
        for key, cue_there in want.items():
            at, _, mode = key.partition("|")
            for turn in (DATA["anywhere"]["turns"] if at in OUT_OF_ORDER else [at]):
                got = (card2.press(turn, text, reply_from=card2.reply_from[cue]) if mode == "reply"
                       else card2.said(turn, text))
                if got != _want(cue_there):
                    bad.append((key, turn, text, got, cue_there))
    assert not bad, bad


@pytest.mark.parametrize("cue", CUES)
def test_near_words_asking_something_else_do_not_play_it(card2, cue):
    row, bad = DATA["cues"][cue], []
    for at in _turns(cue):
        for text in row["negatives"]:
            got = card2.said(at, text)
            if got:
                bad.append(("negative", at, text, got))
        for text in row.get("reply_negatives") or []:
            got = card2.press(at, text, reply_from=card2.reply_from[cue])
            if got:
                bad.append(("negative in her window", at, text, got))
        for text, other in ({} if cue in OUT_OF_ORDER else row.get("negatives_elsewhere") or {}).items():
            got = card2.said(at, text)
            if got != _want(other):
                bad.append(("negative elsewhere", at, text, got, other))
    assert not bad, bad


@pytest.mark.parametrize("at", DATA["anywhere"]["turns"])
def test_talk_around_the_ceremony_plays_nothing_at_any_turn(card2, at):
    """`anywhere`: with her name as written, and after a bare "Emma." without it (the call holds)."""
    bad = []
    for text in DATA["anywhere"]["negatives"]:
        got = card2.press(at, text)
        if got:
            bad.append(("named", text, got))
        bare = call_.NAME.sub("", text).strip(" ,.")
        got = card2.press(at, "Emma.", bare)
        if got:
            bad.append(("held", bare, got))
    assert not bad, bad


def _off_script() -> list:
    spec = importlib.util.spec_from_file_location("eval_ceremony_follow", ROOT / "scripts" / "eval_ceremony_follow.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    en = json.loads((ROOT / "tests" / "data" / "ceremony_follow_en.json").read_text(encoding="utf-8"))
    return [t for t in mod.OFF_SCRIPT if _re.search("[A-Za-z]", t)] + en["off_en"]


#: ceremony_follow_en.json's off_en was written on 25 Nov, before the extra lines (24 Nov ~19:20 on the robot, signed later):
#: two of its questions are what two extra lines answer -- by design, and so before tonight's patterns too. And at the
#: sea-view turn "My wife and children love the beach here." is his answer to her "what kind of view?" (as before).
OFF_PLAYS = {"Which floor is the sky pool on?": "x_sky_pool_where", "Can you tell us more about the developer?": "x_developer",
             ("s05_l06", "My wife and children love the beach here."): "s05_l06"}


@pytest.mark.parametrize("at", ["s02_l03", "s05_l06", "s08_l06", "s09_l02"])
def test_off_script_talk_plays_nothing(card2, at):
    """(s05_l06: the sea-view turn; s08_l06 / s09_l02: the lights, the film -- real switches.)"""
    bad = []
    for t in _off_script():
        want = OFF_PLAYS.get((at, t)) or OFF_PLAYS.get(t)
        got = card2.said(at, t)
        if got != ([want] if want else []):
            bad.append((t, got, want))
    assert not bad, bad


def test_the_speed_up_changes_no_decision(card2, monkeypatch):
    """The cached `re` of the fixture gives the very decisions plain `re` gives (a sample, every cue)."""
    rng = random.Random(28)
    sample = []
    for cue in CUES:
        row = DATA["cues"][cue]
        sample += [(rng.choice(_turns(cue)), t) for t in rng.sample(row["positives"], min(2, len(row["positives"])))]
        sample += [(rng.choice(_turns(cue)), t) for t in row["negatives"][:1]]
    sample = rng.sample(sample, 40)
    fast = [card2.said(at, t) for at, t in sample]
    monkeypatch.setattr(call_, "re", _re)
    monkeypatch.setattr(follow, "re", _re)
    plain = [card2.said(at, t) for at, t in sample]
    assert fast == plain


@pytest.mark.parametrize("at", ["s07_l02", "s08_l06", "end"])
def test_the_executives_line_is_the_companys_management_team_not_the_teams_that_use_a_page(card2, at):
    """30 Nov (chat aa): with s07_l07 (the dashboard) out of the order, two of its sentences fell to x_executives -- the
    team that looks after the project is not the company's executives. x_executives' `not` +2 (extra.host.json)."""
    for text in ("Emma, how does this help the management team?", "Emma, how can the management team use this?"):
        assert card2.said(at, text) == [], (at, text)
    if at == "end":
        return                                           # (after the thank-you nothing plays at all: test_ceremony_closing_*)
    for text in ("Emma, who is on the management team of Empire Group?", "Emma, tell us about the management team.",
                 "Emma, how does the management team help the company?"):
        assert card2.said(at, text) == ["x_executives"], (at, text)

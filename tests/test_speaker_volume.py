"""speaker_volume: the robot's speaker louder/quieter by a guest's words (owner 22 Dec 2026; app/speaker_volume.py,
app/tools/volume.py, the page's relay, MainActivity.volume + VolumeRules.java).

Robot 22 Dec 14:46: a guest said "громкость маленькая" and Emma promised to speak louder -- nothing she could do.
The tests drive the real tool with a fake robot face page that answers the way the page + app would.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import re
import subprocess
import time
from pathlib import Path

import pytest

from app import heard, robot_face_link as link, speaker_volume
from app.config import settings
from app.tools import registry as reg

ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / "apps" / "emma-robot-android" / "app" / "src" / "main" / "java" / "com" / "emma" / "robot" / "control"


def _tool():
    import app.tools.volume as module

    entry = reg.get("speaker_volume")
    if entry is None or entry.handler is not module.speaker_volume:
        reg._REGISTRY.pop("speaker_volume", None)
        importlib.reload(module)
        entry = reg.get("speaker_volume")
    return entry


class Page:
    """The robot face's socket: answers a speaker_volume step like the page + app (VolumeRules' numbers)."""

    def __init__(self, level=6, top=15, answer=True):
        self.level, self.top, self.answer = level, top, answer
        self.sent: list[dict] = []
        self.session = None

    async def send_text(self, text):
        frame = json.loads(text)
        self.sent.append(frame)
        if frame.get("type") != "speaker_volume" or not self.answer:
            return
        before = self.level
        step = max(1, round(self.top * 0.15))
        floor = max(1, round(self.top * 0.2))
        if frame["step"] == "up":
            self.level = min(self.top, self.level + step)
        elif frame["step"] == "down":
            self.level = self.level if self.level <= floor else max(floor, self.level - step)
        elif frame["step"] == "max":
            self.level = self.top
        asyncio.get_running_loop().call_soon(
            speaker_volume.receive, self.session,
            {"type": "speaker_volume_ack", "seq": frame["seq"], "ok": True, "level": self.level, "max": self.top,
             "before": before, "reason": None})


class Face:
    def __init__(self, page=None, volume=True):
        self.ws = page or Page()
        self.ws.session = self
        link.claim(self)
        link.receive(self, {"type": "body_caps", "enabled": True, "allow_direction_known": False, "gestures": {},
                            "volume": volume})


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.setattr(settings, "tool_groups", "knowledge,volume")
    return _tool()


def run(face, action):
    async def scenario():
        reg.robot_face_session.set(face)
        heard.bind_session(face)
        return await _tool().handler(action=action)

    return asyncio.run(scenario())


def say(face, text):
    heard.mark_activity(face)
    heard.record(text, face, utterance_id="u%d" % time.monotonic_ns())


# ---- the words ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, action, step", [
    ("Громкость маленькая.", "louder", "up"),                 # robot 22 Dec 14:46
    ("Говорите громче, пожалуйста", "louder", "up"),
    ("เสียงเบาไปหน่อยค่ะ", "louder", "up"),
    ("พูดดังขึ้นหน่อยได้ไหม", "louder", "up"),
    ("ไม่ค่อยได้ยินเลย", "louder", "up"),
    ("Can you speak up? I can't hear you.", "louder", "up"),
    ("louder please", "loudest", "up"),                        # "loudest" without a word for the top: one step
    ("เปิดดังสุดเลย", "loudest", "max"),
    ("Turn it up to maximum", "loudest", "max"),
    ("声音太小了，大声一点", "louder", "up"),
    ("เสียงดังไปค่ะ เบาลงหน่อย", "quieter", "down"),
    ("It's too loud", "quieter", "down"),
    ("Потише, пожалуйста", "quieter", "down"),
    ("太吵了", "quieter", "down"),
    ("เปิดเสียงเต็มที่", "loudest", "max"),
    ("音量开到最大", "loudest", "max"),
    ("声音小一点", "quieter", "down"),
])
def test_the_guests_words_give_the_step(text, action, step):
    assert speaker_volume.heard_step(text, action) == step


# Review 22 Dec: เสียงดัง is ONE token, so every phrasing built on it was "not heard" and the tests above passed on
# a second word in the sentence (เบาลง, เบาไป). Each phrasing here stands alone -- and the tokenizer is asked first,
# so a test that stops seeing the one-token form says so instead of passing on something else.
@pytest.mark.parametrize("text, action, step", [
    ("เสียงดังไป", "quieter", "down"),
    ("เสียงดังเกินไป", "quieter", "down"),
    ("เสียงดังมากเลย", "quieter", "down"),
    ("เสียงดังจัง", "quieter", "down"),
    ("พูดเสียงดังหน่อย", "louder", "up"),
    ("เปิดเสียงดังขึ้นหน่อย", "louder", "up"),
    ("เสียงดังกว่านี้หน่อย", "louder", "up"),
    ("ขอเสียงดังๆ", "louder", "up"),
    ("เปิดเสียงดังสุด", "loudest", "max"),
    ("เสียงเบาหน่อยได้ไหม", "quieter", "down"),       # "เสียงเบา" alone is the volume, not "it is too quiet"
    ("เบาเสียงลงหน่อย", "quieter", "down"),
])
def test_the_one_token_thai_phrasings_stand_alone(text, action, step):
    from app.tools.retrieval import tokenize

    words = tokenize(text)
    assert "เสียงดัง" in words or "เสียง" in words, words
    assert speaker_volume.heard_step(text, action) == step
    other = {"up": "quieter", "max": "quieter", "down": "louder"}[step]
    assert speaker_volume.heard_step(text, other) is None


@pytest.mark.parametrize("text, action", [
    ("เสียงดังไปค่ะ", "louder"),             # too loud is not louder
    ("Потише, пожалуйста", "louder"),
    ("ราคาเท่าไหร่คะ", "louder"),             # nothing about the volume
    ("ห้องนี้กว้างแค่ไหน", "quieter"),
    ("ไม่ต้องเพิ่มเสียงนะ", "louder"),          # taken back
    ("Don't turn it up", "louder"),
    ("不要大声", "louder"),
    ("louder please", "quieter"),
    ("", "louder"),
    # review 22 Dec: words that are not about the speaker, or say no direction of their own
    ("ห้องนี้มีลำโพงไหม", "louder"),           # a speaker in the room
    ("Does the room have a speaker?", "quieter"),
    ("Какая маленькая квартира", "louder"),   # a small flat, not a small volume
    ("Слишком громко", "louder"),
    ("房间太小了", "louder"),                  # a small room
    ("有大一点的房间吗", "louder"),            # a bigger room
    ("小一点的房间", "quieter"),
    ("I want the max size room", "loudest"),  # "max" alone is not the speaker's top
    ("I want the max size room", "louder"),
    ("เต็มที่เลยค่ะ", "loudest"),
    ("你的声音很好听", "louder"),               # her voice is nice: 声音 alone names nothing to change
    ("你的声音很好听", "quieter"),
    ("Is there a speaker in the gym?", "louder"),
])
def test_other_words_move_nothing(text, action):
    assert speaker_volume.heard_step(text, action) is None


@pytest.mark.parametrize("text, action, step", [
    ("Говори громко", "louder", "up"),         # bare громко / тихо name the volume; the model's way stands
    ("Говори громко", "quieter", "down"),
    ("тихо", "louder", "up"),
    ("volume max", "loudest", "max"),         # a weak top word with the volume named
    ("louder, max", "loudest", "max"),
    ("max", "loudest", None),
])
def test_bare_words_name_the_volume_and_the_weak_top_needs_a_request(text, action, step):
    assert speaker_volume.heard_step(text, action) == step


# ---- the tool -------------------------------------------------------------------------------------------------

def test_louder_by_the_guests_words_reaches_the_app_and_says_what_it_read_back(tool):
    face = Face(Page(level=6))
    say(face, "Громкость маленькая.")
    out = run(face, "louder")
    assert out["ok"] is True and out["changed"] is True and out["level"] == 8 and out["max"] == 15
    assert "ดังขึ้นแล้ว" in out["instruction"] and "ห้ามบอกตัวเลข" in out["instruction"]
    assert [f["step"] for f in face.ws.sent if f["type"] == "speaker_volume"] == ["up"]


def test_one_sentence_moves_the_speaker_once(tool):
    face = Face(Page(level=6))
    say(face, "เสียงเบาไปค่ะ")
    assert run(face, "louder")["ok"] is True
    again = run(face, "louder")
    assert again["reason"] == "not_heard"
    assert len([f for f in face.ws.sent if f["type"] == "speaker_volume"]) == 1


def test_at_the_top_she_says_so(tool):
    face = Face(Page(level=15))
    say(face, "louder please")
    out = run(face, "louder")
    assert out["ok"] is True and out["changed"] is False and "ดังสุดแล้ว" in out["instruction"]


def test_not_heard_asks_and_sends_nothing(tool):
    face = Face(Page())
    say(face, "ราคาเท่าไหร่คะ")
    out = run(face, "louder")
    assert out["ok"] is False and out["reason"] == "not_heard" and "ห้ามบอกว่าปรับแล้ว" in out["instruction"]
    assert face.ws.sent == []


def test_an_older_apk_is_never_asked_and_she_points_at_staff(tool):
    face = Face(Page(), volume=False)
    say(face, "เสียงเบาไปค่ะ")
    out = run(face, "louder")
    assert out["hardware"] == "unsupported" and "พนักงาน" in out["instruction"]
    assert "ห้ามสัญญาว่าจะพูดดังขึ้นเอง" in out["instruction"]
    assert face.ws.sent == []


def test_no_answer_from_the_page_is_not_claimed(tool, monkeypatch):
    monkeypatch.setattr(speaker_volume, "ACK_TIMEOUT_S", 0.2)
    face = Face(Page(answer=False))
    say(face, "เสียงเบาไปค่ะ")
    out = run(face, "louder")
    assert out["ok"] is False and out["reason"] == "no_answer" and "ห้ามบอกว่าปรับแล้ว" in out["instruction"]


def test_a_wordless_sound_after_the_words_does_not_void_them(tool):
    face = Face(Page(level=6))
    t = time.monotonic()
    heard.record("เสียงเบาไปค่ะ", face, utterance_id="u1", now=t - 2.5)
    heard.mark_activity(face, now=t - 2.0)
    heard.mark_activity_end(face, now=t - 1.5)
    assert run(face, "louder")["ok"] is True


def test_an_ack_is_matched_by_seq_and_whitelisted():
    async def scenario():
        session = object()
        fut = asyncio.get_running_loop().create_future()
        speaker_volume._PENDING[(id(session), 7)] = fut
        speaker_volume.receive(session, {"seq": 8, "ok": True, "level": 9, "max": 15})          # not waited for
        assert not fut.done()
        speaker_volume.receive(session, {"seq": 7, "ok": True, "level": 9, "max": 15, "before": 7,
                                         "reason": "<script>", "extra": "x"})
        got = fut.result()
        speaker_volume._PENDING.clear()
        return got

    got = asyncio.run(scenario())
    assert got == {"ok": True, "level": 9, "max": 15, "before": 7, "reason": None}


# ---- who sees it ----------------------------------------------------------------------------------------------

def test_the_tool_is_the_robot_faces_on_a_sales_call_with_the_group(tool, monkeypatch):
    assert tool.group == "volume"
    params = tool.parameters["properties"]
    assert list(params) == ["action"] and params["action"]["enum"] == ["louder", "quieter", "loudest"]
    face = reg.robot_face_session.set(object())
    try:
        assert reg.allowed(tool) is True
        for profile, ok in (("condo", True), ("event", False), ("ceremony", False), ("joke", False), ("emma", False)):
            token = reg.session_profile.set(profile)
            try:
                assert reg.allowed(tool) is ok, profile
            finally:
                reg.session_profile.reset(token)
        monkeypatch.setattr(settings, "tool_groups", "knowledge")
        assert reg.allowed(tool) is False                     # opt-in group
        monkeypatch.setattr(settings, "tool_groups", "")
        assert reg.allowed(tool) is False                     # blank = the sales room's default: not loaded
    finally:
        reg.robot_face_session.reset(face)
    monkeypatch.setattr(settings, "tool_groups", "knowledge,volume")
    assert reg.allowed(tool) is False                         # a desktop tab is not the robot


def test_the_prompt_line_comes_and_goes_with_the_tool(tool, monkeypatch):
    from app import prompts

    face = reg.robot_face_session.set(object())
    try:
        with_tool = prompts._robot_face_block()
        assert prompts.VOLUME_FACE_LINE in with_tool and "เสียงลำโพงได้ตรงๆ" in with_tool
        monkeypatch.setattr(settings, "tool_groups", "knowledge")
        without = prompts._robot_face_block()
        assert prompts.VOLUME_FACE_LINE not in without and "speaker_volume" not in without
    finally:
        reg.robot_face_session.reset(face)


def test_the_robot_env_names_the_group():
    env = (ROOT / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    groups = re.search(r"^TOOL_GROUPS=(.*)$", env, re.M).group(1).split(",")
    assert "volume" in groups and "lights" not in groups


# ---- the page -------------------------------------------------------------------------------------------------

def _node():
    import shutil

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required: the page's volume relay was NOT run -- which steps reach the app and the "
                    "put-back at call end are unchecked")
    return node


def _harness(*args, stdin=None):
    out = subprocess.run([_node(), str(ROOT / "tests" / "face_nav_model.cjs"), str(ROOT / "client" / "voice-preview.html"),
                          *args], input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_page_builds_only_the_closed_set_and_whitelists_the_answer():
    got = _harness("model", stdin=json.dumps([
        {"fn": "volumeMessage", "args": ["up"]}, {"fn": "volumeMessage", "args": ["max"]},
        {"fn": "volumeMessage", "args": ["set:15"]}, {"fn": "volumeMessage", "args": ["UP"]},
        {"fn": "volumeSetMessage", "args": [6]}, {"fn": "volumeSetMessage", "args": [0]},
        {"fn": "volumeSetMessage", "args": [100]}, {"fn": "volumeSetMessage", "args": [6.5]},
        {"fn": "allowedMessage", "args": ["emma-face:volume:up"]},
        {"fn": "allowedMessage", "args": ["emma-face:volume:set:6"]},
        {"fn": "allowedMessage", "args": ["emma-face:volume:set:06"]},
        {"fn": "allowedMessage", "args": ["emma-face:volume:set:100"]},
        {"fn": "allowedMessage", "args": ["emma-face:volume:loud"]},
        {"fn": "volumeAckFrame", "args": [{"seq": 3}, {"ok": True, "level": 8, "max": 15, "before": 6, "x": 1}]},
        {"fn": "volumeAckFrame", "args": [{"seq": 3}, {"ok": False, "reason": "refused"}]},
        {"fn": "volumeAckFrame", "args": [{"seq": 3}, None]},
        {"fn": "volumeAckFrame", "args": [{}, {"ok": True, "level": 8, "max": 15}]},
    ]))
    assert got[:4] == ["emma-face:volume:up", "emma-face:volume:max", None, None]
    assert got[4:8] == ["emma-face:volume:set:6", None, None, None]
    assert got[8:13] == [True, True, False, False, False]
    assert got[13] == {"type": "speaker_volume_ack", "seq": 3, "ok": True, "level": 8, "max": 15, "before": 6,
                       "reason": None}
    assert got[14]["ok"] is False and got[14]["reason"] == "refused"
    assert got[15]["ok"] is False and got[15]["reason"] == "no_answer"
    assert got[16] is None


def test_the_page_relays_on_a_new_apk_and_puts_the_level_back_when_the_call_ends():
    got = _harness("scenario", "volume")
    new = got["caps"]
    assert new["caps"] is True
    assert [(a["seq"], a["ok"], a["level"]) for a in new["acks"][:2]] == [(1, True, 8), (2, True, 10)]
    assert new["acks"][2]["ok"] is False and len(new["acks"]) == 3            # set:15 refused; no seq: no answer
    assert new["beforeDetach"] == 10 and new["after"] == 6                    # the call's first level, put back
    assert new["prompts"] == ["emma-face:volume:up", "emma-face:volume:up", "emma-face:volume:set:6"]
    old = got["old_apk"]
    assert old["prompts"] == [] and old["after"] == 6                         # never asked
    assert all(a["ok"] is False and a["reason"] == "no_volume" for a in old["acks"])


def test_the_page_relays_the_step_and_does_not_count_it_as_her_answer():
    page = (ROOT / "client" / "voice-preview.html").read_text(encoding="utf-8")
    assert "evt.type !== 'speaker_volume') serverSeq++;" in page
    assert "case 'speaker_volume':" in page and "window.EmmaRobotBridge.volume(evt, robotSender(ws))" in page
    assert "volume: r.volume === true" in page


# ---- the app --------------------------------------------------------------------------------------------------

_VOLUME_MAIN = r"""
package com.emma.robot.control;
public class VolumeMain {
    static void p(String k, int v) { System.out.println(k + "=" + v); }
    public static void main(String[] a) {
        p("up6", VolumeRules.target("up", 6, 15, -1));
        p("up14", VolumeRules.target("up", 14, 15, -1));
        p("up15", VolumeRules.target("up", 15, 15, -1));
        p("up1", VolumeRules.target("up", 1, 15, -1));
        p("down6", VolumeRules.target("down", 6, 15, -1));
        p("down4", VolumeRules.target("down", 4, 15, -1));
        p("down3", VolumeRules.target("down", 3, 15, -1));
        p("down2", VolumeRules.target("down", 2, 15, -1));
        p("max", VolumeRules.target("max", 6, 15, -1));
        p("set6", VolumeRules.target("set", 12, 15, 6));
        p("set2", VolumeRules.target("set", 12, 15, 2));
        p("set99", VolumeRules.target("set", 12, 15, 99));
        p("set0", VolumeRules.target("set", 12, 15, 0));
        p("bogus", VolumeRules.target("loud", 6, 15, -1));
        p("nokind", VolumeRules.target(null, 6, 15, -1));
        p("nomax", VolumeRules.target("up", 0, 0, -1));
        p("back", VolumeRules.putBack(6, 8, 8) ? 1 : 0);         // still the guest's level: back to 6
        p("backtouched", VolumeRules.putBack(6, 8, 10) ? 1 : 0); // somebody changed it since: theirs
        p("backnone", VolumeRules.putBack(-1, 8, 8) ? 1 : 0);
        p("backsame", VolumeRules.putBack(8, 8, 8) ? 1 : 0);
        p("backmin", (int) (VolumeRules.BACK_AFTER_MS / 60000L));
    }
}
"""


def test_volume_rules_step_floor_and_top(tmp_path):
    from tests.test_emma_robot_body_nav_app import _javac

    tools = _javac()
    if tools is None:
        pytest.skip("no JDK found: VolumeRules was NOT compiled or run -- the speaker's step, floor and top are "
                    "unchecked")
    javac, java = tools
    (tmp_path / "VolumeMain.java").write_text(_VOLUME_MAIN, encoding="utf-8")
    subprocess.run([javac, "-encoding", "UTF-8", "-d", str(tmp_path), str(JAVA / "VolumeRules.java"),
                    str(tmp_path / "VolumeMain.java")], check=True, capture_output=True)
    out = subprocess.run([java, "-cp", str(tmp_path), "com.emma.robot.control.VolumeMain"], check=True,
                         capture_output=True, text=True, encoding="utf-8").stdout
    got = {k: int(v) for k, v in (line.split("=") for line in out.split())}
    assert got == {"up6": 8, "up14": 15, "up15": 15, "up1": 3, "down6": 4, "down4": 3, "down3": 3, "down2": 2,
                   "max": 15, "set6": 6, "set2": 2, "set99": 15, "set0": -1, "bogus": -1, "nokind": -1,
                   "back": 1, "backtouched": 0, "backnone": 0, "backsame": 0, "backmin": 10,
                   "nomax": -1}


def test_the_app_answers_the_closed_set_and_says_so_in_its_caps():
    face = (JAVA / "EmmaFace.java").read_text(encoding="utf-8")
    for kind in ("get", "up", "down", "max"):
        suffix = "" if kind == "get" else ":" + kind
        assert 'case "emma-face:volume%s":\n                return bridge.volume("%s", -1);' % (suffix, kind) in face
    assert 'Pattern.compile("emma-face:volume:set:([0-9]{1,2})")' in face
    assert 'bridge.volume("set", Integer.parseInt(volume.group(1)))' in face
    main = (JAVA / "MainActivity.java").read_text(encoding="utf-8")
    body = re.search(r"@Override public String volume\(String kind, int level\) \{(.*?)\r?\n    \}", main, re.S).group(1)
    assert "VolumeRules.target(kind, before, max, level)" in body and "STREAM_MUSIC" in body
    assert body.index("setStreamVolume") < body.index("int after = am.getStreamVolume")        # read back after
    assert "catch (RuntimeException" in body
    caps = (JAVA / "BodyController.java").read_text(encoding="utf-8")
    assert '.put("volume", true)' in caps


def test_the_app_puts_a_raised_level_back_itself():
    """Review 22 Dec: the page's put-back lives in page memory -- a reload, a dead renderer, the PIN lock or a call
    that never ends left the guest's level on the speaker. The app re-arms a timer on every voice step, the page's
    "set" cancels it, the app going away runs it, and it only undoes a level nobody changed since."""
    main = (JAVA / "MainActivity.java").read_text(encoding="utf-8")
    body = re.search(r"@Override public String volume\(String kind, int level\) \{(.*?)\r?\n    \}", main, re.S).group(1)
    step = body[body.index('} else if (!"get".equals(kind)) {'):]
    assert "if (volumeBase < 0) volumeBase = before;" in step and "volumeVoiceLevel = after;" in step
    assert step.index("ui.removeCallbacks(volumeBack)") < step.index(
        "ui.postDelayed(volumeBack, VolumeRules.BACK_AFTER_MS)")
    put = body[body.index('if ("set".equals(kind)) {'):body.index('} else if (!"get".equals(kind)) {')]
    assert "ui.removeCallbacks(volumeBack)" in put and "volumeBase = -1;" in put
    back = main[main.index("private final Runnable volumeBack"):]
    back = back[:back.index("\n    };")]
    assert "VolumeRules.putBack(base, voice, now)" in back and "setStreamVolume(AudioManager.STREAM_MUSIC, base" in back
    destroy = main[main.index("protected void onDestroy() {"):]
    destroy = destroy[:destroy.index("super.onDestroy();")]
    assert "ui.removeCallbacks(volumeBack);" in destroy and "volumeBack.run();" in destroy

"""A picture held for her reply goes up with that reply's first played event -- or never.

Owner 30 Nov 2026 (the Emma Event app on the robot): "บางทีขึ้นแต่ภาพแต่ไม่มีเสียง". Robot log 30 Nov: 6 of the
22 stories present_story put on the face were never voiced. In 5 a voice segment opened 0-3 s after the
picture, before her first word (staff talking in the room in 3, the guest going on in 2): Gemini dropped the
reply it was about to give and answered those words, and the face held the story, silent, for 3-10 s until her
next sound took it down. In 1 Gemini said nothing for 8 s (REPLY_STALL nudge). 29 Nov: 1 of 23 (a second
story in the same reply replaced the first after 1 s). Every voiced one went up 0-2 s before her first audio.

NoiseReplyGate.hold_picture is the server's "the picture rides on her voice" (the ceremony's off-script story
uses it, gemini._hold_story): these tests hold its rules -- the picture is the reply's, not the next one's.
"""
from __future__ import annotations

import pytest

from app import turnlog
from app.providers import transcript_filter as tf
from app.providers.base import ProviderEvent
from app.providers.transcript_filter import NoiseReplyGate


def _t(text):
    return ProviderEvent(kind="assistant_transcript", text=text)


def _a(n=4800):
    return ProviderEvent(kind="audio", audio=b"\x01\x00" * (n // 2))


def _story(topic="project_concept"):
    # the shape a held present_story result would have (a tool_result), or the ceremony's story_picture
    return ProviderEvent(kind="tool_result", text="present_story",
                         data={"ok": True, "screen": "story", "topic": topic, "story": {"id": topic}})


@pytest.fixture
def rows(monkeypatch):
    got = []
    monkeypatch.setattr(turnlog, "record", lambda event, **f: got.append((event, f)))
    return got


def _asked_and_called(rms=0.3, words="อยากรู้ข้อมูลโครงการ"):
    """The guest asked (one segment, a caption), she called a tool -- the state present_story's result meets."""
    g = NoiseReplyGate(0.06)
    g.segment(rms)
    g.heard(words)
    g.tool_call()
    return g


def test_the_picture_goes_out_right_before_her_first_word_and_once(rows):
    g = _asked_and_called()
    pic = _story()
    g.hold_picture(pic)
    first = _t("โครงการของเรา")
    assert g.push(first) == [pic, first]
    second = _a()
    assert g.push(second) == [second]
    assert g.close() == ([], None)
    assert not [r for r in rows if r[0] == "story_unvoiced"]


def test_a_voice_before_her_first_word_takes_the_picture_with_the_reply_it_cut(rows):
    """30 Nov 17:26:29: present_story(project_concept), somebody else's voice opened within a second, Gemini cut the
    reply and answered the new words -- the story must not ride on that answer, nor stand silent before it."""
    g = _asked_and_called()
    g.hold_picture(_story())
    g.segment(0.03)                      # joins the words the tool's reply is owed to -- still new words
    assert g._picture is None
    g.reset()                            # Gemini's `interrupted` for the reply it dropped
    g.heard("ประโยคสังเคราะห์ของคนอื่น")
    answer = _t("คำตอบของคำใหม่ค่ะ")
    assert g.push(answer) == [answer]
    assert ("story_unvoiced", {"topic": "project_concept", "why": "voice"}) in rows


def test_a_reply_cut_before_its_first_word_takes_its_picture(rows):
    """An `interrupted` (or a recorded line / a stop) with no voice segment of ours first: the reply the picture
    was held for is gone, the next one is another answer."""
    g = _asked_and_called()
    g.hold_picture(_story("location_beach"))
    g.reset()
    later = _a()
    assert g.push(later) == [later]
    assert ("story_unvoiced", {"topic": "location_beach", "why": "cut"}) in rows


def test_the_tools_own_empty_turn_end_keeps_it_for_the_reply_that_tells_it(rows):
    """gemini-3.8 completes the turn that calls the tool (13 of 15) -- sometimes after the result is back."""
    g = _asked_and_called()
    pic = _story()
    g.hold_picture(pic)
    assert g.close() == ([], None)
    assert g._picture is pic
    first = _a()
    assert g.push(first) == [pic, first]
    assert not rows


def test_a_picture_older_than_the_hold_never_goes_up(rows, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(tf.time, "monotonic", lambda: clock[0])
    g = _asked_and_called()
    g.hold_picture(_story())
    clock[0] += tf.PICTURE_HOLD_S + 0.5
    late = _a()
    assert g.push(late) == [late]
    assert ("story_unvoiced", {"topic": "project_concept", "why": "stale"}) in rows
    # within the hold (REPLY_STALL's nudge at 8 s, her reply after it) it still goes with her
    g = _asked_and_called()
    pic = _story()
    g.hold_picture(pic)
    clock[0] += 9.0
    reply = _a()
    assert g.push(reply) == [pic, reply]


def test_a_second_story_in_the_same_reply_is_the_one_told(rows):
    """29 Nov 16:09:44: present_story twice in one reply -- the first went up for 1 s, unvoiced."""
    g = _asked_and_called()
    g.hold_picture(_story("facilities_overview"))
    second = _story("facilities_level3")
    g.hold_picture(second)
    first = _a()
    assert g.push(first) == [second, first]
    assert ("story_unvoiced", {"topic": "facilities_overview", "why": "replaced"}) in rows


def test_a_dropped_reply_drops_its_picture_with_a_row(rows):
    g = NoiseReplyGate(0.06, quiet=lambda: "walking")
    g.segment(0.3)
    g.heard("ขอดูสระว่ายน้ำ")
    g.tool_call()
    g.hold_picture(_story("pools_all"))
    assert g.push(_a()) == []
    assert g._picture is None
    assert ("story_unvoiced", {"topic": "pools_all", "why": "dropped_walking"}) in rows


def test_a_server_turn_drops_it(rows):
    g = _asked_and_called()
    g.hold_picture(_story())
    g.text_turn()
    assert g._picture is None and ("story_unvoiced", {"topic": "project_concept", "why": "server"}) in rows


def test_a_story_never_told_is_not_just_told(rows):
    """stories.last_shown keeps a told story from being handed back for SHOWN_WINDOW_S: one whose picture never went
    up with her voice was not told."""
    from app import stories

    stories._mark_shown("project_concept")
    g = _asked_and_called()
    g.hold_picture(_story("project_concept"))
    g.segment(0.03)
    assert stories.last_shown() is None
    # a story marked since stays marked
    stories._mark_shown("pools_all")
    g = _asked_and_called()
    g.hold_picture(_story("project_concept"))
    g.reset()
    assert stories.last_shown() == "pools_all"
    stories._SHOWN.clear()


def test_analyze_log_counts_the_stories_her_voice_never_told(capsys):
    """Synthetic rows only (the logs hold strangers' speech)."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / "analyze_log.py"
    spec = importlib.util.spec_from_file_location("analyze_log_pictures", path)
    al = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(al)
    report = {"event": "story_report", "topic": "pools_all", "lag_ms": [10], "fps": 60.0, "p95_ms": 16.8}
    al.stories([{**report, "audio_s": 32.4}, {**report, "audio_s": 0.0, "interrupted": True},
                {"event": "story_unvoiced", "topic": "location_beach", "why": "voice"},
                {"event": "story_unvoiced", "topic": "unit_count", "why": "voice"},
                {"event": "story_unvoiced", "topic": "room_types", "why": "stale"}])
    out = capsys.readouterr().out
    assert "up with none of her voice under it: 1" in out
    assert "held for her voice, never shown: 3 (voice 2, stale 1)" in out
    al.stories([{"event": "story_unvoiced", "topic": "x", "why": "cut"}])          # no story up at all: still said
    assert "never shown: 1 (cut 1)" in capsys.readouterr().out


def test_nothing_held_writes_no_row(rows):
    g = _asked_and_called()
    g.segment(0.2)
    g.reset()
    g.text_turn()
    g.push(_a())
    g.close()
    assert not [r for r in rows if r[0] == "story_unvoiced"]

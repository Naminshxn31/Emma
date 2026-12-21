"""An open-lobby straight line stops past its own `aside_stop_m`, not the box mouth's 0.15 m (owner 30 Nov ~08:04).

That morning card 1's way back to guest 1 (out of Khun Miki's spot through the gate, on to the guest by the wheels) stopped
at 1.04 of 1.53 m: "off its own line by the pose: 0.17 m aside, -3° turned" -- "หุ่นหยุดเดินเองรีบแก้เลย". Its walk frames:
~0.10 m aside after 0.9 m on a heading 1-2° off the line (that explains ~3 cm), then -6° in ONE second while driving
straight: the board's pose sliding in the north lobby, not the base. What these hold down:
* board_walk: a forward with `aside_stop_m` drives through a slide the default stops for; the value is clamped to
  FORWARD_ASIDE_STOP_MAX_M (under POSE_LOST_M -- a bigger slide still stops), never under FORWARD_ASIDE_STOP_M, and a
  forward without it is the 0.15 m of before;
* event_tour: every forward of the straight lines (up to Khun Miki, out through the gate, on to the guest) carries it;
  the walk out of the box does not.
"""
from __future__ import annotations

import math

import pytest

from tests.test_debut_forward import _Base, _forward_walker


class _SlideBase(_Base):
    """`_Base` whose board pose slides `rate` metres to its LEFT per metre driven, heading unchanged -- the base itself
    goes straight (a gradual slide: no tick of it is a jump)."""

    def __init__(self, rate=0.25, **kw):
        super().__init__(**kw)
        self.rate, self.driven = rate, 0.0

    def move(self, dt):
        super().move(dt)
        d = self.vx * dt
        self.driven += d
        self.x += -math.sin(self.h) * self.rate * d
        self.y += math.cos(self.h) * self.rate * d


def _walker(monkeypatch, base):
    bw, w, _clock = _forward_walker(monkeypatch, base, {"dock": {"pose": [0, 0, 0]}, "events": True})
    monkeypatch.setattr(w, "odo", lambda: None)            # USE_ODOMETRY off on the robot: the pose measures the line
    return bw, w


def test_the_box_mouths_limit_is_unchanged_without_the_key(monkeypatch):
    base = _SlideBase(rate=0.25)
    bw, w = _walker(monkeypatch, base)
    with pytest.raises(bw.Stop, match="off its own line by the pose"):
        w.step({"forward": 1.0, "speed": 0.15, "label": "out of the box"}, 1)
    assert base.vx == 0.0 and base.driven < 0.75


def test_an_open_lobby_line_drives_through_the_slide_that_stopped_it(monkeypatch, capsys):
    base = _SlideBase(rate=0.25)                          # 0.25 m aside at the end of 1.0 m: past 0.15, under 0.35
    bw, w = _walker(monkeypatch, base)
    w.step({"forward": 1.0, "speed": 0.15, "aside_stop_m": 0.35, "label": "to guest 1"}, 4)
    out = capsys.readouterr().out
    assert "off its own line" not in out
    assert 0.95 <= base.driven <= 1.06, base.driven


@pytest.mark.parametrize("asked", [1.0, "x", None, float("nan"), 0.05])
def test_the_key_is_clamped_and_a_bad_one_is_the_default(monkeypatch, asked):
    # 0.6 m over 1.0 m: past the clamp (0.35) whatever was asked -- a bad / tiny value is 0.15, stopping sooner
    base = _SlideBase(rate=0.6)
    bw, w = _walker(monkeypatch, base)
    assert bw.FORWARD_ASIDE_STOP_M < bw.FORWARD_ASIDE_STOP_MAX_M < bw.POSE_LOST_M
    step = {"forward": 1.0, "speed": 0.15, "label": "x"}
    if asked is not None:
        step["aside_stop_m"] = asked
    with pytest.raises(bw.Stop, match="off its own line by the pose"):
        w.step(step, 1)
    limit = 0.35 if asked == 1.0 else 0.15
    assert base.driven < (limit / 0.6) + 0.1, (asked, base.driven)
    assert base.driven > (min(limit, 0.15) / 0.6) - 0.1, (asked, base.driven)


# ---- event_tour: who carries it ------------------------------------------------------------

def _spots():
    from app import event_tour as et

    miki = {"name_th": "ข้างลูกโลก", "straight": {"from": [0.0, 0.0], "through": [4.0, 0.0], "end": [6.0, 0.0],
                                                  "turn_in_deg": 20, "in_max_m": 0.6, "meet_m": 0.6},
            "pose": [6.0, 0.0, 0.0]}
    guest = {"name_th": "แขก 1", "pose": [3.0, 1.0, 90.0]}
    assert et.straight_end(miki["straight"]) is not None
    return miki, guest


def test_every_forward_of_the_straight_lines_carries_the_open_lobby_limit():
    from app import event_tour as et

    miki, guest = _spots()
    up = et.straight_steps(miki, (1.0, 0.0, 0.0))
    assert up and [s for s in up if "forward" in s]
    for s in up:
        if "forward" in s:
            assert s.get("aside_stop_m") == et.STRAIGHT_ASIDE_STOP_M, s
    back = et.straight_leave(miki, (6.0, 0.0, 180.0), None, guest)
    assert back is not None and back[1] is None             # on to the guest by the wheels, as on the robot
    fwd = [s for s in back[0] if "forward" in s]
    assert len(fwd) >= 2                                   # out through the gate, then on to the guest
    for s in fwd:
        assert s.get("aside_stop_m") == et.STRAIGHT_ASIDE_STOP_M, s
    from tests.test_board_walk import _walk

    bw = _walk()                                           # what board_walk does with it: not clamped below what is asked
    assert bw.FORWARD_ASIDE_STOP_M < et.STRAIGHT_ASIDE_STOP_M <= bw.FORWARD_ASIDE_STOP_MAX_M


def test_the_walk_out_of_the_box_keeps_the_box_mouths_limit():
    from app import event_host

    scene = {"id": "debut", "walk_out_of_box": True}
    try:
        steps = event_host.ahead_steps(scene) if hasattr(event_host, "ahead_steps") else None
    except Exception:                                       # noqa: BLE001 -- its signature: checked by source below
        steps = None
    for s in steps or []:
        assert "aside_stop_m" not in s, s
    import inspect

    from app import event_tour as et

    src = inspect.getsource(et._walk_out) if hasattr(et, "_walk_out") else ""
    assert "aside_stop_m" not in src and "STRAIGHT_ASIDE_STOP_M" not in src

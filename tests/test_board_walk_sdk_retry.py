"""One bad SDK answer on a lidar read must not end a walk (25 Nov 2026 ~20:00, floor 1: three practice walks stopped
mid-glide on "the board stopped answering (SdkError)"; standing still, 737 lidar + odometry reads in 90 s had none).
The frame is read once more ON THE SAME CONNECTION (~20:40: closing it for a new one stopped a glide "Bad file
descriptor" -- the glide's VelocitySession holds it); a second failure, or a connection the board closed, is the walk's."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _bw():
    spec = importlib.util.spec_from_file_location("board_walk_sdk_retry", ROOT / "scripts" / "board_walk.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Sdk:
    def __init__(self, n):
        self.n, self.closed = n, False

    def close(self):
        self.closed = True


def _walker(bw, monkeypatch, answers):
    import app.slamware_sdk as sw

    w = bw.Walker.__new__(bw.Walker)
    w.sdk = None
    made, said = [], []

    def _sdk():
        if w.sdk is None:
            w.sdk = _Sdk(len(made))
            made.append(w.sdk)
        return w.sdk

    monkeypatch.setattr(w, "_sdk", _sdk, raising=False)
    monkeypatch.setattr(w, "say", lambda text: said.append(text), raising=False)
    calls = []

    def laser_scan(sdk, timeout=None):
        calls.append(sdk.n)
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(sw, "laser_scan", laser_scan)
    return w, made, said, calls


def test_one_bad_lidar_answer_is_read_again_on_the_same_connection(monkeypatch):
    import app.slamware_sdk as sw

    bw = _bw()
    frame = {"laser_points": [], "pose": {}}
    w, made, said, calls = _walker(bw, monkeypatch, [sw.SdkError("no answer to 'getlaserscan' within 3.0 s"), frame])
    assert w._laser() is frame
    # the glide's VelocitySession holds this connection: never closed, never replaced
    assert calls == [0, 0] and len(made) == 1 and not made[0].closed
    assert "within 3.0 s" in said[0]


def test_a_second_bad_answer_is_the_walks(monkeypatch):
    import app.slamware_sdk as sw

    bw = _bw()
    w, made, said, calls = _walker(bw, monkeypatch, [sw.SdkError("one"), sw.SdkError("two")])
    with pytest.raises(sw.SdkError, match="two"):
        w._laser()
    assert calls == [0, 0] and len(made) == 1 and not made[0].closed


def test_no_answer_is_waited_for_twice_more_with_longer_time(monkeypatch):
    # 21:10 25 Nov: "no answer to 'getlaserscan' within 3.0 s" twice in a row ended card 1's walk to the corner
    import app.slamware_sdk as sw

    bw = _bw()
    frame = {"laser_points": [], "pose": {}}
    slow = "no answer to 'getlaserscan' within 3.0 s"
    w, made, said, calls = _walker(bw, monkeypatch, [sw.SdkError(slow), sw.SdkError(slow), frame])
    assert w._laser() is frame and calls == [0, 0, 0]
    w, made, said, calls = _walker(bw, monkeypatch, [sw.SdkError(slow)] * 3)
    with pytest.raises(sw.SdkError):
        w._laser()
    assert calls == [0, 0, 0]                            # three tries, then the walk's
    assert bw.LASER_RETRY_S > 3.0


def test_a_connection_the_board_closed_or_a_socket_error_is_not_read_again(monkeypatch):
    import app.slamware_sdk as sw

    bw = _bw()
    w, made, said, calls = _walker(bw, monkeypatch, [sw.SdkError("board closed the SDK connection during 'getlaserscan'")])
    with pytest.raises(sw.SdkError, match="closed"):
        w._laser()
    assert calls == [0] and said == []
    w, made, said, calls = _walker(bw, monkeypatch, [OSError(9, "Bad file descriptor")])
    with pytest.raises(OSError):
        w._laser()
    assert calls == [0] and said == []


def test_the_stop_says_the_errors_own_words():
    src = (ROOT / "scripts" / "board_walk.py").read_text(encoding="utf-8")
    assert 'w.say("STOP: the board stopped answering (%s: %s)" % (type(e).__name__, str(e)[:200]))' in src
    assert "rl.scan_points(self._laser())" in src and "rl.scan_points(laser_scan(self._sdk()))" not in src

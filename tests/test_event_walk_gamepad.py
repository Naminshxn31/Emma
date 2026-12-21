"""A server walk never starts while staff drive her by gamepad (owner 30 Nov evening: the debut driven by gamepad after
card 1's walk out of the box; chat 3c's app MainActivity.faceDrive + robot_face_link.hand_drive). One reader --
event_walk._hand_driving -- for start_refusal, robot_chassis's fence and event_host."""
from __future__ import annotations

import pytest

from app import event_drive, event_walk, robot_face_link


@pytest.fixture
def no_drive_page(monkeypatch):
    monkeypatch.setattr(event_drive, "active", lambda: False)
    monkeypatch.setattr(event_drive, "driven_within", lambda s: False)


def test_the_gamepad_moving_is_a_driver(no_drive_page, monkeypatch):
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "moving")
    assert event_walk._hand_driving() is True


def test_the_gamepad_armed_and_still_is_no_driver_past_the_gap(no_drive_page, monkeypatch):
    """Owner 1 Dec (chose it): "กลับแท่น" pressed after driving was refused while the pad stood armed -- still is no driver
    once its last move is HAND_DRIVE_GAP_S behind (the board's action of its last command gone); a push during the walk
    takes the wheels over in the app."""
    clock = {"t": 100.0}
    drive = {"s": "moving"}
    monkeypatch.setattr(robot_face_link, "_clock", lambda: clock["t"])
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: drive["s"])
    robot_face_link._note_hand_drive()
    assert event_walk._hand_driving() is True
    drive["s"] = "still"
    clock["t"] = 101.0
    robot_face_link._note_hand_drive()                  # the frame that says it stopped moving
    clock["t"] = 101.0 + event_walk.HAND_DRIVE_GAP_S - 0.1
    assert event_walk._hand_driving() is True, "just stopped: its last command may still be the board's action"
    clock["t"] = 101.0 + event_walk.HAND_DRIVE_GAP_S + 0.1
    assert event_walk._hand_driving() is False, "armed and still: the walk goes"
    robot_face_link._note_hand_drive()
    assert event_walk._hand_driving() is False


def test_armed_still_from_the_start_is_no_driver(no_drive_page, monkeypatch):
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "still")
    robot_face_link._note_hand_drive()
    assert event_walk._hand_driving() is False


def test_off_is_the_drive_page_alone_as_before(no_drive_page, monkeypatch):
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "off")
    assert event_walk._hand_driving() is False
    monkeypatch.setattr(event_drive, "driven_within", lambda s: True)
    assert event_walk._hand_driving() is True


def test_an_unreadable_gamepad_falls_back_to_the_drive_page(no_drive_page, monkeypatch):
    def boom():
        raise RuntimeError("face link")

    monkeypatch.setattr(robot_face_link, "hand_drive", boom)
    assert event_walk._hand_driving() is False


def test_start_refusal_names_it(no_drive_page, monkeypatch):
    monkeypatch.setattr(event_walk.settings, "event_walk_enabled", True)
    monkeypatch.setattr(event_walk, "walking", lambda: False)
    monkeypatch.setattr(event_walk, "pose_busy", lambda: False)
    monkeypatch.setattr(event_walk, "_other_walker", lambda: False)
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "moving")
    assert event_walk.start_refusal() == "hand_drive"
    assert event_walk.start_refusal(going_home=True) == "hand_drive"     # home too: two drivers never
    monkeypatch.setattr(robot_face_link, "hand_drive", lambda: "off")
    assert event_walk.start_refusal() != "hand_drive"

"""A glide out of the box goes out by the dock's approach too (29 Nov, the simulator's layout 20261129 on the box by the
multimedia door: "event dock -> beside_globe" set off on its first glide point and turned ~75 deg in the box's mouth, the
base on the box's front-left post -- only `to` walks went out by the approach). event_host.leave_the_dock, pure."""
from app import event_host as eh

#: the box by the multimedia door (floor1.json's dock entry of 29 Nov): the approach on the dock line, at card 1's corner
DOCK = {"pose": [-12.70, -6.58, -17.7], "approach": [-9.89, -7.45], "leave_by_approach": True}
ON_DOCK = (-12.70, -6.58)
GLOBE = {"glide": [[-8.1, -0.25], [-6.52, 0.37]], "steer_in": True, "speed": 0.6, "face": -178, "label": "ข้างลูกโลก"}


def test_a_glide_from_the_box_goes_straight_out_to_the_approach_first():
    got = eh.leave_the_dock([{"do": "undock"}, dict(GLOBE)], ON_DOCK, DOCK)
    assert got[0] == {"do": "undock"} and len(got) == 2
    assert got[1]["glide"] == [[-9.89, -7.45], [-8.1, -0.25], [-6.52, 0.37]]
    # the rest of the step as it was
    assert {k: v for k, v in got[1].items() if k != "glide"} == {k: v for k, v in GLOBE.items() if k != "glide"}


def test_a_glide_that_goes_by_the_approach_first_already_is_left_as_it_is():
    step = {"glide": [[-9.89, -7.42], [-8.92, -4.24]], "speed": 0.6}
    assert eh.leave_the_dock([dict(step)], ON_DOCK, DOCK) == [step]


def test_the_debuts_walk_straight_out_of_the_box_is_left_as_it_is():
    # its `forward` IS the way out along the lane; the corner glide after it is the owner's route
    steps = [{"forward": 1.3, "speed": 0.15}, {"glide": [[-9.0, -6.2]], "face": 80.0, "after_box": True}]
    assert eh.leave_the_dock([dict(s) for s in steps], ON_DOCK, DOCK) == steps


def test_away_from_the_box_nothing_is_put_in():
    assert eh.leave_the_dock([dict(GLOBE)], (-8.92, -4.24), DOCK) == [GLOBE]


def test_a_to_walk_goes_out_by_the_approach_as_our_own_glide():
    # walking audit 29 Nov: the approach as a glide along the lane (it was the board's MoveTo -- the simulator's by-hand
    # walk to Khun Miki from 1.3 m out turned there with the arms 0.05-0.15 m from the south wall; glided 0.21-0.22)
    got = eh.leave_the_dock([{"do": "undock"}, {"to": [-8.92, -4.24], "face": 0}], ON_DOCK, DOCK)
    assert got[0] == {"do": "undock"} and got[2] == {"to": [-8.92, -4.24], "face": 0}
    assert got[1]["glide"] == [[-9.89, -7.45]] and got[1]["lane"] is True and "to" not in got[1]


def test_no_leave_by_approach_no_change():
    dock = dict(DOCK, leave_by_approach=False)
    assert eh.leave_the_dock([dict(GLOBE)], ON_DOCK, dock) == [GLOBE]

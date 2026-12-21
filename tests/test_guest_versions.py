"""Guests on the robot across a change of the booth's notice (consent.GUEST_VERSIONS, 28 Nov 2026).

The staff-phone scan and the souvenir photo need the next notice (event-guest-v2). booth_photos.py's switch-over list
found that the robot kept and purged guests by its own EVENT_GUEST alone: a booth on v2 with a robot on v1 = every new
guest refused ("bad_consent", queued at the booth), and a robot on v2 = every v1 guest's rows dropped as orphans at the
next purge with their records kept past their date. These pin the set: both versions in, the guest's own version kept,
anything else still refused, and each guest's date honoured whichever notice they agreed to.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import consent, guests
from tests.test_guests import payload, record, robot  # noqa: F401 -- the robot's stores in tmp_path


def _at(version, name="คุณแขก", seed=1, days=3.0, at=None):
    doc = payload(name, seed=seed, consent=record(name, days=days, at=at))
    doc["consent"]["consent_version"] = version
    return doc


@pytest.mark.parametrize("robot_on", ["event-guest-v1", "event-guest-v2"])
def test_a_guest_of_either_notice_goes_in_with_the_version_they_agreed_to(robot, monkeypatch, robot_on):  # noqa: F811
    monkeypatch.setattr(consent, "EVENT_GUEST", robot_on)
    for i, version in enumerate(("event-guest-v1", "event-guest-v2")):
        name = "แขก%d" % i
        assert guests.add(_at(version, name=name, seed=10 + i))["state"] == "recorded"
        assert consent.load()[name]["consent_version"] == version      # copied from the booth, not the robot's
        assert consent.status(name) == consent.OK


# v3 is known since 29 Nov (the project computer's copy), v4 since 30 Nov (the staff phone's queue): the next is v5.
@pytest.mark.parametrize("version", ["event-guest-v5", "event-guest-v4.draft", "event-guest-v3.draft", "event-guest-v2.draft", consent.VERSION, consent.STAFF_ATTESTED, ""])
def test_any_other_version_is_still_refused(robot, version):  # noqa: F811
    assert guests.add(_at(version))["error"] == "bad_consent"
    assert guests.load().names == [] and consent.load() == {}


def test_a_v1_guest_scanning_again_under_v2_is_the_same_guest_not_a_colleague(robot):  # noqa: F811
    assert guests.add(_at("event-guest-v1"))["ok"]
    later = datetime.now(timezone.utc).astimezone() + timedelta(minutes=5)
    assert guests.add(_at("event-guest-v2", at=later))["state"] == "recorded"
    assert consent.load()["คุณแขก"]["consent_version"] == "event-guest-v2"


def test_a_colleagues_record_is_still_not_a_guests_to_rewrite(robot):  # noqa: F811
    consent.record("คุณแขก", by="คุณแขก")                               # a colleague by that name (face-policy-v1)
    before = consent.load()["คุณแขก"]
    reply = guests.add(_at("event-guest-v2"))
    assert reply.get("state") == "held" and reply.get("why") == "name_taken", (reply, before)
    assert consent.load()["คุณแขก"]["consent_version"] == before["consent_version"] != "event-guest-v2"


def test_after_the_switch_v1_guests_stay_until_their_own_date(robot, monkeypatch):  # noqa: F811
    assert guests.add(_at("event-guest-v1", name="แขกเก่า", seed=1, days=10))["ok"]
    monkeypatch.setattr(consent, "EVENT_GUEST", "event-guest-v2")       # the booth and the robot moved to v2
    assert guests.add(_at("event-guest-v2", name="แขกใหม่", seed=2, days=3))["ok"]
    now = datetime.now(timezone.utc).astimezone()
    assert guests.purge(now) == {"rows": 0, "records": 0}               # nobody's date yet: the v1 rows are no orphans
    assert set(guests.load().names) == {"แขกเก่า", "แขกใหม่"}
    assert guests.purge(now + timedelta(days=5)) == {"rows": 2, "records": 1}     # the v2 guest's date
    assert set(guests.load().names) == {"แขกเก่า"}
    assert guests.purge(now + timedelta(days=11)) == {"rows": 2, "records": 1}    # and the v1 guest's own
    assert guests.load().names == [] and consent.load() == {}


@pytest.mark.parametrize("version", ["event-guest-v3", "event-guest-v4"])
def test_a_v3_or_v4_guest_goes_in_under_their_own_notice(robot, version):  # noqa: F811
    """The owner approved v4 on 30 Nov ("อนุมัติ v4 แล้ว"): the robot takes its guests -- and v3's, scanned before."""
    assert guests.add(_at(version))["state"] == "recorded"
    assert consent.load()["คุณแขก"]["consent_version"] == version and consent.status("คุณแขก") == consent.OK

"""The morning check never asks to sign a line the owner took OUT of the ceremony (30 Nov 2026, s07_l07 -- the dashboard
line: "บทนั้นบอกให้เอาออกแล้ว หุ่นจะไม่มีเป็นอันขาด"; app/event_readiness.py `_ceremony_rows`).

Its row read "บทพิธีอนุมัติแล้ว 28/29 — เจ้าของต้องเซ็น ... s07_l07" (red) on the robot that morning: staff told to sign the one
line that must never play. What these hold down:
* a line out of the order and unsigned = said as taken out, not counted, not "to sign", not "not heard";
* a line IN the order that is unsigned is still red, as before;
* a line out of the order that IS signed (the quotation's backup) is counted as before.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import event_readiness, event_script
from app.config import settings

ROOT = Path(__file__).resolve().parent.parent
REAL = ROOT / "data" / "ceremony" / "floor1_ceremony.json"


def _rows():
    return {r["th"].split(" ")[0]: r for r in event_readiness._ceremony_rows()}


def _approved_row(rows):
    return next(r for k, r in rows.items() if k == "บทพิธีอนุมัติแล้ว")


def test_the_real_file_says_s07_l07_taken_out_and_asks_nobody_to_sign_it(monkeypatch):
    monkeypatch.setattr(settings, "ceremony_file", "data/ceremony/floor1_ceremony.json")   # read only
    rows = event_readiness._ceremony_rows()
    signed = next(r for r in rows if r["th"].startswith("บทพิธีอนุมัติแล้ว"))
    heard = next(r for r in rows if r["th"] == "เสียงอัดของบทพิธีฟังแล้ว")
    # (other lines' readiness here depends on the test's settings -- only what this rule changes is asserted)
    to_sign, _sep, out = signed["detail_th"].partition("เอาออกจากพิธีแล้ว")
    assert "s07_l07" in out and "s07_l07" not in to_sign, signed
    total = len([c for c in event_script.cues(event_script.load(REAL)) if c.get("th")])
    assert signed["th"].endswith("/%d บท" % (total - 1)), signed["th"]          # not counted
    assert "s07_l07" not in heard["detail_th"], heard


@pytest.fixture
def doc_copy(tmp_path, monkeypatch):
    def write(edit):
        doc = json.loads(REAL.read_text(encoding="utf-8"))
        edit(doc)
        path = tmp_path / "ceremony.json"
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setattr(settings, "ceremony_file", str(path))
        assert event_script.load() is not None, "the copy must load where the check reads it"
        return doc
    return write


def _order_cues(doc):
    return [st["cue"] for sc in event_script.order(doc) for st in sc["steps"] if st.get("do") == "cue" and st.get("cue")]


def test_an_unsigned_line_in_the_order_is_still_red(doc_copy):
    real = event_script.load(REAL)
    first = _order_cues(real)[0]

    def unsign(doc):
        for c in doc["cues"]:
            if c["id"] == first:
                c["approved_by"] = c["approved_at"] = c["approved_sha256"] = None
    doc_copy(unsign)
    signed = next(r for r in event_readiness._ceremony_rows() if r["th"].startswith("บทพิธีอนุมัติแล้ว"))
    assert signed["ok"] is False and first in signed["detail_th"] and "ต้องเซ็น" in signed["detail_th"]


def test_a_signed_line_out_of_the_order_is_counted_as_before(doc_copy):
    real = event_script.load(REAL)
    in_order = set(_order_cues(real))
    out_signed = [c["id"] for c in event_script.cues(real) if c.get("th") and c["id"] not in in_order
                  and event_script.approved(c)]
    assert out_signed, "the real file has a signed line outside the order (the quotation's backup)"
    doc_copy(lambda doc: None)
    signed = next(r for r in event_readiness._ceremony_rows() if r["th"].startswith("บทพิธีอนุมัติแล้ว"))
    total = len([c for c in event_script.cues(real) if c.get("th")])
    assert signed["th"].endswith("/%d บท" % (total - 1)), signed["th"]          # all but s07_l07 counted
    to_sign, _sep, out = signed["detail_th"].partition("เอาออกจากพิธีแล้ว")
    assert not [c for c in out_signed if c in out], (out_signed, out)               # a signed one is never "taken out"

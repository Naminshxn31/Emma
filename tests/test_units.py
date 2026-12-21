"""
The unit card — a screen of our own HTML, and the rule that keeps it honest.

The card exists so the sales team can see the shape of the thing before their
spreadsheet arrives. That makes it the single most dangerous screen in the
project: a plausible-looking price, in a showroom, on something a customer
can photograph. Every test here is about the difference between showing a
number and inventing one.
"""
from __future__ import annotations

import json

import pytest

from app.config import settings
from app.tools import units


@pytest.fixture(autouse=True)
def _fresh():
    units.reset()
    yield
    units.reset()


def test_the_model_picks_the_room_never_the_price(monkeypatch):
    """The safety design in one line. A tool shaped
    `show_unit(room=..., price=...)` would hand "ห้ามแต่งข้อมูลโครงการเอง
    เด็ดขาด" to a machine that mishears numbers. Same shape as
    data/documents/catalogue.json: the assistant picks from a list the sales
    team owns, it does not compose the contents."""
    from app.tools import load_tools

    entry = next(t for t in load_tools() if t.name == "show_unit")
    assert set(entry.parameters["properties"]) == {"room"}, \
        "the only thing the model may choose is which room"
    assert "ห้ามเดาราคา" in entry.description


def test_an_unknown_room_has_no_price_and_that_is_the_answer(monkeypatch, tmp_path):
    """A room that is not in the table has no price. Returning an error is
    the correct behaviour, and the instruction has to stop the model
    smoothing it over."""
    import json

    source = {
        "source_id": "local_unit_inventory", "project_id": settings.project_id,
        "approval_status": "approved", "approved_by": "test_reviewer",
        "approved_at": "2026-01-01T00:00:00+07:00",
        "effective_at": "2026-01-01T00:00:00+07:00",
        "disclosure_scope": "customer", "content_state": "existing",
        "units": [{"room": "A801", "status": "available"}],
    }
    path = tmp_path / "units.json"
    path.write_text(json.dumps(source), encoding="utf-8")
    monkeypatch.setattr(settings, "units_file", str(path))
    out = units.show_unit("Z999")
    assert out["ok"] is False and out["error"] == "unknown room"
    assert "ห้ามแต่งข้อมูลห้องขึ้นมาเอง" in out["instruction"]


def test_the_sample_table_is_off_by_default():
    """A showroom must never be one forgotten setting away from quoting
    invented prices. The watermark and the spoken warning are the second and
    third lines of defence; this is the first."""
    import inspect
    import re

    from app import config

    assert re.search(r'_get_bool\("UNITS_SAMPLE",\s*False\)',
                     inspect.getsource(config))


def test_with_no_table_at_all_it_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "units_sample", False)
    monkeypatch.setattr(settings, "units_file", str(tmp_path / "nope.json"))
    out = units.show_unit("A801")
    assert out["ok"] is False and out["error"] == "no unit table"
    assert "ส่งต่อทีมขาย" in out["instruction"]  # owner 12 Oct: natural handoff
    assert "ห้ามพูดว่าไม่มีข้อมูล" in out["instruction"]


def test_sample_data_is_blocked_before_reaching_emma(monkeypatch):
    """A development sample may load, but it is not customer data."""
    monkeypatch.setattr(settings, "units_sample", True)
    out = units.show_unit("A801")
    assert out["ok"] is False and out["error"] == "inventory not disclosable"
    assert out["policy_trace"]["reason"] == "sample_inventory"
    assert "unit" not in out and "price_thb" not in str(out)


def test_a_real_table_stops_being_a_sample_without_anyone_flipping_anything(
        monkeypatch, tmp_path):
    """Sample-ness is a property of the file, not of the setting that allowed
    it. The day the spreadsheet lands, the warning has to go on its own —
    leaving it to a second setting is leaving it to be forgotten."""
    import json

    real = tmp_path / "units.json"
    real.write_text(json.dumps({
        "source_id": "local_unit_inventory", "project_id": settings.project_id,
        "approval_status": "approved", "approved_by": "test_reviewer",
        "approved_at": "2026-01-01T00:00:00+07:00",
        "effective_at": "2026-01-01T00:00:00+07:00",
        "disclosure_scope": "customer", "content_state": "existing",
        "units": [{"room": "A801", "price_thb": 3100000, "status": "available"}],
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(settings, "units_file", str(real))
    monkeypatch.setattr(settings, "units_sample", True)   # still on, and irrelevant

    out = units.show_unit("A801")
    assert out["sample"] is False
    assert out["unit"]["source_id"] == "local_unit_inventory"
    assert "approved_by" not in out["unit"]
    assert "ตัวอย่าง" not in out["instruction"]


def test_an_unapproved_real_table_does_not_reach_emma(monkeypatch, tmp_path):
    """A confirmation warning is not a disclosure gate."""
    import json

    real = tmp_path / "units.json"
    real.write_text(json.dumps({
        "source_id": "local_unit_inventory", "project_id": settings.project_id,
        "units": [{"room": "A801", "price_thb": 3100000}],
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(settings, "units_file", str(real))
    out = units.show_unit("A801")
    assert out["ok"] is False and "unit" not in out
    assert out["policy_trace"]["reason"] == "missing_metadata"


def test_the_card_labels_what_is_missing_instead_of_hiding_it():
    """The card is going in front of the sales team. A blank that names what
    belongs in it asks for the spreadsheet more clearly than an email has."""
    from pathlib import Path

    js = (Path(__file__).resolve().parent.parent / "client" / "index.html").read_text(
        encoding="utf-8")
    body = js[js.index("function showUnit(u)"):]
    body = body[:body.index("\n//: Put a framed page")]
    assert "ภาพห้อง — รอจากฝ่ายขาย" in body
    assert "แปลนรายยูนิต — รอจากฝ่ายขาย" in body
    assert "ราคา — รอจากฝ่ายขาย" in body
    assert "ตัวอย่างเท่านั้น — ยังไม่ใช่ข้อมูลจริง" in body

    # Reading the renderer alone passes with the call site deleted — checked,
    # it did. The tool result is what actually puts the card on the stage.
    res = js[js.index("case 'tool_result': {"):]
    res = res[:res.index(chr(10) + "    }")]
    assert "showUnit(r.unit)" in res


def test_a_fallback_file_is_a_sample_even_without_saying_so(monkeypatch, tmp_path):
    """The `"sample": true` flag inside the file is a courtesy; where the file
    came from is the fact. A fallback that has lost its flag — copied,
    edited, written by hand — must still carry the warning, because the one
    thing that must not depend on someone remembering is this one."""
    import json
    from pathlib import Path

    plain = tmp_path / "borrowed.json"
    plain.write_text(json.dumps({
        "units": [{"room": "A801", "price_thb": 9999999}],
    }), encoding="utf-8")
    monkeypatch.setattr(units, "_table_path", lambda: (Path(plain), True))

    out = units.show_unit("A801")
    assert out["ok"] is False and "unit" not in out
    assert out["policy_trace"]["reason"] == "sample_inventory"


def test_the_card_is_its_own_group_not_part_of_the_slide_deck(monkeypatch):
    """Filing it under "slides" meant Emma's machine could not have the card
    without also getting `start_presentation` — and a tool the model can see
    is a tool it will eventually call, which is how a condo deck ends up
    being narrated in the owner's living room.

    Found the honest way: the card was built, and asking for room A801 got
    "เอมม่าไม่สามารถเปิดสไลด์ได้ค่ะ" because the module never loaded."""
    from app.tools import _TOOL_MODULES, _modules_to_load

    assert _TOOL_MODULES["app.tools.units"] == "units"
    assert _TOOL_MODULES["app.tools.slides"] == "slides"

    # Asking for the card must not drag the deck in with it.
    only_units = _modules_to_load({"units"})
    assert "app.tools.units" in only_units
    assert "app.tools.slides" not in only_units

    # And the gallery, which names no groups at all, still gets both.
    everything = _modules_to_load(None)
    assert "app.tools.units" in everything and "app.tools.slides" in everything


def test_a_sample_switch_with_no_tool_behind_it_is_said_out_loud(monkeypatch, caplog):
    """UNITS_SAMPLE=true and no `units` group loads nothing and says nothing:
    the assistant answers "เอมม่าทำสิ่งนั้นไม่ได้ค่ะ", which is exactly what it
    says when the feature was never built. Two very different problems with
    one symptom, and the boot log knew the difference all along."""
    import asyncio
    import logging

    import app.main as main
    from app import tools as tools_pkg

    monkeypatch.setattr(settings, "units_sample", True)
    monkeypatch.setattr(settings, "canva_url", "")
    monkeypatch.setattr(settings, "tool_groups", "smarthome")
    # `load_tools()` caches after the first call, and by now the suite has
    # loaded everything — so the real registry would report show_unit as
    # present no matter what TOOL_GROUPS says. Stand in for the machine that
    # actually has the setting on and the group off.
    monkeypatch.setattr(tools_pkg, "load_tools",
                        lambda: [type("T", (), {"name": "set_lights"})()])

    with caplog.at_level(logging.WARNING, logger="condo_voice"):
        asyncio.run(main._log_effective_config())
    assert "UNITS_SAMPLE is on" in caplog.text
    # And it prints the line to paste, rather than describing it.
    assert "TOOL_GROUPS=" in caplog.text and "units" in caplog.text


def test_a_misspelt_group_name_is_not_silent():
    """`TOOL_GROUPS=...,unit` loads exactly as much as leaving it out. Silence
    there means the only evidence of a typo is the assistant refusing to do
    something it was built to do."""
    from app.tools import unknown_groups

    assert unknown_groups({"smarthome", "unit"}) == {"unit"}
    assert unknown_groups({"smarthome", "units"}) == set()
    assert unknown_groups(None) == set(), "no list named means no typo possible"


# ============ the live inventory link ============
#
# A row captured from the real system on 2026-08-25, so the mapping is
# tested against the shape the DB actually sends, not a guess at it.
LIVE_ROW = {
    "unit_no": "A-203", "size_sqm": 33.72, "msize": 34.0, "view": "POOLABC",
    "side": None, "collection": "LAGOON", "unit_option": None,
    "base_price": 3690000.0, "promo_price": 3290000.0, "status": "available",
    "note": None, "updated_at": "2026-08-22T03:45:47.222261+00:00",
    "floors": {"floor_number": 2, "buildings": {
        "code": "A", "projects": {"slug": "embassy-world"}}},
    "unit_types": {"name": "1BR"},
}


def _live_on(monkeypatch, rows):
    calls = []

    def fake_get(params, **kw):          # (count=True: find_units' view answer)
        calls.append(params)
        return rows

    monkeypatch.setattr(settings, "inventory_url", "https://x.supabase.co")
    monkeypatch.setattr(settings, "inventory_key", "k")
    monkeypatch.setattr(units, "_live_get", fake_get)
    return calls


def test_spoken_room_numbers_reach_the_db_in_its_own_shape(monkeypatch):
    """Guests say "A801"; the pricelist writes "A-801". And bare digits are
    refused rather than guessed — two buildings can share a floor plan, and
    the wrong building's 801 shown confidently is worse than one clarifying
    question."""
    assert units._normalize_room("A801") == "A-801"
    assert units._normalize_room("a 801") == "A-801"
    assert units._normalize_room("A-801") == "A-801"
    assert units._normalize_room("801") is None

    calls = _live_on(monkeypatch, [LIVE_ROW])
    units.show_unit("A203")
    assert calls[0]["unit_no"] == "eq.A-203"

    bare = units.show_unit("801")
    assert bare["ok"] is False and bare["error"] == "bad room number"
    assert "ห้ามเดาตึกเอง" in bare["instruction"]


def test_the_live_card_carries_the_pricelists_own_meaning(monkeypatch):
    """promo_price is the selling price, base_price the list price, msize the
    customer-facing size — the mapping is the pricelist's semantics, checked
    against a captured real row. Mapping is tested on the internal card:
    the tool boundary strips prices by policy (next test), but the numbers
    must stay correct underneath because the budget filter runs on them."""
    u = units._card_from_live(LIVE_ROW)
    assert u["price_thb"] == 3290000.0 and u["base_price_thb"] == 3690000.0
    assert u["sqm"] == 34.0, "msize (customer-facing) wins over size_sqm"
    assert u["floor"] == 2 and u["building"] == "A" and u["type"] == "1BR"
    assert u["source"] == "live"

    _live_on(monkeypatch, [LIVE_ROW])
    out = units.show_unit("A203")
    assert out["sample"] is False
    assert "สด" in out["instruction"]


def test_prices_never_leave_the_server_unless_switched_on(monkeypatch):
    """The owner's instruction, verbatim: ห้ามโชว์ราคา — but "ถ้ามีเงินเท่านี้
    ซื้อห้องไหนได้บ้าง" must still work. So the price stays a server-side
    filter and is stripped from the payload: a field that is not sent cannot
    be leaked by a CSS mistake, and the model cannot read aloud a number it
    never received."""
    calls = _live_on(monkeypatch, [LIVE_ROW])
    out = units.show_unit("A203")
    assert "price_thb" not in out["unit"] and "base_price_thb" not in out["unit"]
    assert "ห้ามพูดหรือเดาตัวเลขราคา" in out["instruction"]

    lst = units.find_units(max_price_thb=3_500_000)
    assert calls[-1]["promo_price"] == "lte.3500000", "the filter still runs"
    assert all("price_thb" not in x for x in lst["units"])
    assert "ห้ามพูดหรือเดาราคา" in lst["instruction"]

    # The explicit opt-in for a machine whose policy is to show them.
    monkeypatch.setattr(settings, "units_show_price", True)
    units.reset()
    shown = units.show_unit("A203")
    assert shown["unit"]["price_thb"] == 3290000.0


def test_an_unreachable_inventory_is_said_not_papered_over(monkeypatch):
    """Falling back to the sample here would put invented prices on screen at
    the exact moment nobody can check them against the real system. Honest
    failure, same rule as mock-is-not-ok."""
    monkeypatch.setattr(settings, "inventory_url", "https://x.supabase.co")
    monkeypatch.setattr(settings, "inventory_key", "k")

    def boom(params):
        raise RuntimeError("network down")

    monkeypatch.setattr(units, "_live_get", boom)
    monkeypatch.setattr(settings, "units_sample", True)   # sample armed, and ignored
    out = units.show_unit("A203")
    assert out["ok"] is False and out["error"] == "inventory unreachable"
    assert "unit" not in out, "no card at all beats an invented one"
    assert "ห้ามบอกสถานะหรือราคาจากความจำ" in out["instruction"]


def test_the_cache_keeps_ว่าง_meaning_now(monkeypatch):
    """One fetch inside the TTL window, a fresh one after reset — 30s of
    cache is a courtesy to the DB, not a licence to serve yesterday."""
    calls = _live_on(monkeypatch, [LIVE_ROW])
    monkeypatch.setattr(settings, "inventory_cache_s", 60.0)
    units.show_unit("A203")
    units.show_unit("A-203")
    assert len(calls) == 1, "second ask inside the TTL must hit the cache"
    units.reset()
    units.show_unit("A203")
    assert len(calls) == 2


def test_find_units_defaults_to_available_and_never_widens(monkeypatch):
    """The question this answers is "what can I buy" — a sold unit in that
    list is an embarrassment at the desk. Availability is the default
    filter, not an option the model may drop."""
    calls = _live_on(monkeypatch, [LIVE_ROW])
    out = units.find_units(max_price_thb=3_500_000, building="a")
    p = calls[0]
    assert p["status"] == "eq.available"
    assert p["promo_price"] == "lte.3500000"
    assert p["unit_no"] == "like.A-*"
    assert out["screen"] == "unitlist" and out["count"] == 1

    # A range folds into PostgREST's and=() — one filter per key otherwise.
    calls.clear()
    units.find_units(min_price_thb=3_000_000, max_price_thb=4_000_000)
    assert calls[0]["and"] == "(promo_price.gte.3000000,promo_price.lte.4000000)"

    # And with no link configured, it says so instead of inventing a list.
    monkeypatch.setattr(settings, "inventory_url", "")
    off = units.find_units(max_price_thb=1)
    assert off["ok"] is False and "ห้ามแต่งรายการเอง" in off["instruction"]


def test_find_units_filters_two_bedrooms_without_inventing_a_building_or_view(monkeypatch):
    row = dict(LIVE_ROW)
    row["unit_no"] = "D-401"
    row["unit_types"] = {"name": "2 Bedroom"}
    calls = _live_on(monkeypatch, [row])

    out = units.find_units(bedrooms=2)

    params = calls[0]
    assert params["unit_types.name"] == "eq.2 Bedroom"
    assert "unit_types!inner(name)" in params["select"]
    assert "unit_no" not in params, "no customer building means no building filter"
    assert "view" not in params, "no customer view means no view filter"
    assert {item["type"] for item in out["units"]} == {"2 Bedroom"}


def test_find_units_schema_tells_the_model_not_to_invent_filters():
    from app.tools import load_tools

    entry = next(t for t in load_tools() if t.name == "find_units")
    bedrooms = entry.parameters["properties"]["bedrooms"]
    assert bedrooms["type"] == "integer" and bedrooms["minimum"] == 0
    assert "ห้ามอนุมานหรือเติม building/view เอง" in entry.description
    assert "ใส่เมื่อคำพูดลูกค้าระบุตึกเท่านั้น" in entry.parameters["properties"]["building"]["description"]
    # 29 Nov: a closed vocabulary instead of free text (the view filter tests below)
    assert "view_contains" not in entry.parameters["properties"]
    assert "ห้ามเดา" in entry.parameters["properties"]["view"]["description"]


def test_compare_unit_types_result_leads_with_use_not_inventory_numbers(monkeypatch):
    _live_on(monkeypatch, [LIVE_ROW])

    out = units.compare_unit_types()

    assert "เริ่มคำตอบด้วยความแตกต่างด้านการใช้งาน" in out["instruction"]
    assert "เป็นข้อมูลประกอบเมื่อเกี่ยวข้อง" in out["instruction"]
    assert "ห้ามสรุปว่าแบบใดเหมาะลงทุนหรืออยู่เอง" in out["instruction"]
    assert "ห้ามถามคำถามต่อท้าย" in out["instruction"]
    assert "เทียบให้ฟังสั้นๆ จากตัวเลข" not in out["instruction"]
    # replay of 20 Oct (27 Oct): "I want one bedroom." -> "There are 572 one-bedroom
    # units available"; the count is said only when the guest asks how many
    assert "พูดจำนวนห้องว่างเฉพาะเมื่อลูกค้าถามว่ามีกี่ห้องหรือเหลือกี่ห้อง" in out["instruction"]
    assert "ใช้จำนวน ขนาด" not in out["instruction"]


def test_pasted_annotation_junk_does_not_take_the_link_down(monkeypatch):
    """The first live outage of this link: the setup note's annotation arrow
    pasted into .env along with the value, and show_unit reported the sales
    system unreachable while it was fine. Values are copied by hand on
    purpose (secrets stay out of tooling), so hand-paste accidents are part
    of the design — and neither a URL nor a key may contain whitespace, so
    cutting at the first space loses nothing real."""
    # The helper, not Settings(): dataclass field defaults are evaluated
    # once at class definition, so a fresh Settings() would show the
    # machine's env, not the monkeypatched one — the first version of this
    # test "passed" against live values and proved nothing.
    from app.config import _get_token

    monkeypatch.setenv("JUNKY",
                       "https://x.supabase.co   ← ค่าจาก NEXT_PUBLIC_SUPABASE_URL")
    assert _get_token("JUNKY") == "https://x.supabase.co"
    monkeypatch.setenv("JUNKY", "sb_secret_abc   ← ค่าจาก SERVICE_ROLE")
    assert _get_token("JUNKY") == "sb_secret_abc"
    monkeypatch.setenv("JUNKY", "   ")
    assert _get_token("JUNKY") == ""


# ============ the live floor plan ============


def _verified_plan(monkeypatch):
    from app.runtime_policy import RuntimeResult

    monkeypatch.setattr(units, "_verified_plan_asset", lambda floor: RuntimeResult(
        True, settings.project_id, "floor_plan_assets",
        "verified_scoped_plan_asset", {"floor": floor, "path": "/fpg1.webp"}))


def test_the_plan_filters_by_floor_and_counts_only_the_asked_building(monkeypatch):
    """The image is a per-floor composite of every building, so the query
    filters by floor via the joined table — and when the guest asked about
    one building, the *numbers spoken* must be that building's, while other
    buildings stay visible but dimmed (the guest is looking at a map)."""
    rows = [
        {"unit_no": "F-101", "status": "available", "pos_x": 10, "pos_y": 10,
         "width": 2, "height": 3, "poly": None,
         "floors": {"floor_number": 1, "buildings": {
             "code": "F", "projects": {"slug": "embassy-world"}}}},
        {"unit_no": "A-101", "status": "sold", "pos_x": 50, "pos_y": 10,
         "width": 2, "height": 3, "poly": [[1, 2], [3, 4], [5, 6]],
         "floors": {"floor_number": 1, "buildings": {
             "code": "A", "projects": {"slug": "embassy-world"}}}},
    ]
    _verified_plan(monkeypatch)
    calls = _live_on(monkeypatch, rows)
    out = units.show_plan(1, building="f")
    assert calls[0]["floors.floor_number"] == "eq.1"
    assert "floors!inner" in calls[0]["select"],         "without !inner the floor filter silently returns every floor"
    assert out["counts"] == {"available": 1, "reserved": 0, "sold": 0},         "the spoken counts are the asked building's only"
    marks = {m["no"]: m for m in out["units"]}
    assert marks["A-101"]["dim"] is True and marks["F-101"]["dim"] is False
    assert marks["A-101"]["poly"], "rotated rooms keep their polygon"
    assert out["image"].endswith("/fpg1.webp")
    # And the policy holds here too: nothing about prices in the payload.
    assert "price" not in str(out).lower() or "ห้ามพูดราคา" in out["instruction"]


def test_a_floor_with_no_image_says_which_floors_exist(monkeypatch):
    _live_on(monkeypatch, [])
    out = units.show_plan(99)
    assert out["ok"] is False and out["error"] == "no plan image"
    assert "1" in out["instruction"], "name the floors that do exist"


def test_a_capped_list_is_never_spoken_as_the_total(monkeypatch):
    """Said on screen: "ทั้งหมด 8 ห้อง" about a budget that fits 105 — the
    query cap spoken as the answer. The budget page is 48 rows now: a full
    page still hedges, and fewer than a page IS the exact total, said as
    one."""
    calls = _live_on(monkeypatch, [LIVE_ROW] * 48)
    full = units.find_units(max_price_thb=10_000_000)
    assert full["capped"] is True and full["total"] is None
    assert "อาจมีมากกว่านี้" in full["instruction"]

    calls.clear()
    # three distinct rooms (three copies of one row are one room to the picker)
    three = [_live_row("B-10%d" % i, 34.0, 3_000_000 + i) for i in range(3)]
    monkeypatch.setattr(units, "_live_get", lambda p: list(three))
    few = units.find_units(max_price_thb=10_000_000)
    assert few["capped"] is False and few["total"] == 3
    # every room, said in words: no number of rooms reaches the model (29 Nov)
    assert "ทุกห้องในงบ" in few["instruction"] and "3 ห้อง" not in few["instruction"]


def test_the_boot_banner_tells_the_truth_about_the_link(monkeypatch):
    """Three states, three different mornings: off (file chain), live (with
    the unit count), and configured-but-unreachable — the one that already
    happened via a paste-damaged key, producing a robot that apologised for
    the sales system being down while it was fine."""
    monkeypatch.setattr(settings, "inventory_url", "")
    ok, msg = units.live_probe()
    assert ok and "OFF" in msg

    monkeypatch.setattr(settings, "inventory_url", "https://x.supabase.co")
    monkeypatch.setattr(settings, "inventory_key", "k")

    class R:
        headers = {"content-range": "0-0/1082"}

        def raise_for_status(self):
            pass

    import sys
    import types as t

    fake = t.ModuleType("httpx")
    fake.get = lambda *a, **kw: R()
    monkeypatch.setitem(sys.modules, "httpx", fake)
    ok, msg = units.live_probe()
    assert ok and "1082" in msg and "LIVE" in msg

    def boom(*a, **kw):
        raise ConnectionError("no route")

    fake.get = boom
    ok, msg = units.live_probe()
    assert not ok and "UNREACHABLE" in msg and "ConnectionError" in msg


def _live_row(no, msize, price):
    row = dict(LIVE_ROW)
    row.update({"unit_no": no, "msize": msize, "promo_price": price,
                "base_price": price})
    return row


def test_a_budget_question_reads_best_first_with_a_size_spread(monkeypatch):
    """Measured live, 2026-08-27: "มีเงิน 10 ล้าน ซื้อห้องไหนได้บ้าง" showed
    eight 25sqm studio twins — promo_price.asc put the whole answer in the
    cheapest band while the budget actually reached 59 LAGOON units of
    52sqm that were never shown. With a budget cap the query flips to
    descending, pulls the cheap end too when the page is full, and picks
    one unit per size before filling — the guest is choosing a room type,
    not a room number."""
    big = [_live_row(f"D-1{i:02d}", 52.0, 7_000_000 - i * 1000) for i in range(48)]
    small = [_live_row(f"F-1{i:02d}", 25.0, 2_500_000 + i * 1000) for i in range(48)]
    calls = []

    def fake_get(params):
        calls.append(dict(params))
        return big if "desc" in params["order"] else small

    from app.config import settings

    monkeypatch.setattr(settings, "inventory_url", "https://x.supabase.co")
    monkeypatch.setattr(settings, "inventory_key", "k")
    monkeypatch.setattr(units, "_live_get", fake_get)

    out = units.find_units(max_price_thb=10_000_000)
    assert calls[0]["order"] == "promo_price.desc"
    assert calls[0]["limit"] == "48"
    assert calls[1]["order"] == "promo_price.asc", \
        "a full page must fetch the cheap end so the spread covers the range"
    sizes = {u["sqm"] for u in out["units"]}
    assert sizes == {52.0, 25.0}, "one per size first — not eight twins"
    # Prices are stripped by policy before leaving the server, so order is
    # asserted through what survives: the 52sqm top end leads, the cheap
    # end trails.
    assert out["units"][0]["sqm"] == 52.0, "best-first for a budget"
    assert out["units"][-1]["room"].startswith("F-"), "cheap end included, last"
    assert out["capped"] is True and out["total"] is None
    assert "คละขนาด" in out["instruction"]


def test_a_full_page_stays_full_after_the_exclusions(monkeypatch):
    """Review 14 Oct: PostgREST applies `limit` before the exclusions are
    filtered out here, so a full 48-row page holding 5 of C-723..C-732 came
    back as 43 rows -- read as a short page: no cheap-end query, and the
    guest was told an exact "ทั้งหมด 43 ห้องในงบ". Fullness is the server's
    count."""
    raw = [_live_row(f"C-7{i:02d}", 52.0, 7_000_000 - i * 1000) for i in range(23, 71)]
    assert len(raw) == 48
    gone = frozenset(f"C-7{i}" for i in range(23, 28))
    calls = []

    def fake_get(params):
        calls.append(dict(params))
        return units._without_excluded(list(raw))

    from app.config import settings

    monkeypatch.setattr(settings, "inventory_url", "https://x.supabase.co")
    monkeypatch.setattr(settings, "inventory_key", "k")
    monkeypatch.setattr(units, "_excluded_units", lambda: gone)
    monkeypatch.setattr(units, "_live_get", fake_get)

    out = units.find_units(max_price_thb=10_000_000)
    assert len(calls) == 2, "a full page fetches the cheap end too"
    assert out["total"] is None and out["capped"] is True
    assert "อาจมีมากกว่านี้" in out["instruction"] and "43" not in out["instruction"]
    assert not {u["room"] for u in out["units"]} & gone, "the excluded units still never show"


def test_a_short_budget_answer_reports_its_exact_total(monkeypatch):
    """Fewer rows than the page means the list IS the answer — say the real
    total instead of hedging. The cap once got spoken as the total; the
    reverse (a known total hedged as 'maybe more') is the same dishonesty
    mirrored."""
    rows = [_live_row("B-101", 52.0, 6_900_000), _live_row("B-102", 34.0, 3_900_000)]
    from app.config import settings

    monkeypatch.setattr(settings, "inventory_url", "https://x.supabase.co")
    monkeypatch.setattr(settings, "inventory_key", "k")
    monkeypatch.setattr(units, "_live_get", lambda p: list(rows))

    out = units.find_units(max_price_thb=10_000_000)
    assert out["total"] == 2
    # the complete list is said complete -- in words, no count (29 Nov)
    assert "ทุกห้องในงบ" in out["instruction"] and "2 ห้อง" not in out["instruction"]


def test_no_budget_keeps_the_cheapest_first_default(monkeypatch):
    """No cap keeps the query order but does not make price part of speech."""
    calls = _live_on(monkeypatch, [LIVE_ROW] * 8)
    out = units.find_units(building="a")
    assert calls[0]["order"] == "promo_price.asc"
    assert calls[0]["limit"] == "8"
    assert "ราคา" not in out["instruction"], "a non-budget request must not introduce price"
    assert out["total"] is None


def test_the_unit_list_renders_cards_and_the_plan_labels_sold():
    """The owner's ask, 2026-08-27: the flat row list was hard to read from
    standing distance, and the plan "ยังไม่เหมือน" the sales team's own —
    theirs prints SOLD across the box, ours only tinted it. Cards in a
    grid; HTML labels (not SVG text — the stretched viewBox distorts
    glyphs)."""
    from pathlib import Path

    src = (Path(__file__).parent.parent / "client" / "index.html").read_text(
        encoding="utf-8")
    lst = src[src.index("function showUnitList"):]
    lst = lst[:lst.index("function showPlan")] if "function showPlan" in lst else lst[:6000]
    assert "repeat(auto-fill" in lst, "the list must be a card grid"

    plan = src[src.index("function showPlan"):]
    plan = plan[:plan.index("function showFrame")] if "function showFrame" in plan else plan[:8000]
    assert "'SOLD'" in plan and "'จอง'" in plan
    assert "document.createElementNS(NS, 'text')" not in plan, \
        "SVG text stretches with the viewBox — labels are HTML"


# ============ tap-to-reveal prices: two nationalities, zero model access ============


def test_price_pair_maps_the_pricelist_columns_correctly(monkeypatch):
    """Decoded from the pricing engine itself (condo-inventory
    lib/pricing.js): promo_price is Price CN/TN — the THAI price, pricelist
    column R — and base_price is Price FN, the FOREIGNER price, column S.
    The sales app's old card labelled them "ตั้ง/โปรฯ", a discount that
    never existed. Swapping these two silently misquotes every customer of
    the wrong nationality, so the mapping is pinned."""
    calls = _live_on(monkeypatch, [
        {"unit_no": "A-801", "promo_price": 2_790_000, "base_price": 3_190_000,
         "msize": 33.5, "floors": {"buildings": {
             "code": "A", "projects": {"slug": "embassy-world"}}}},
    ])
    out = units.price_pair("A801")
    assert out == {"room": "A-801", "thai": 2_790_000,
                   "foreign": 3_190_000, "sqm": 33.5}
    assert calls[0]["unit_no"] == "eq.A-801"

    # Bare numbers never guess a building; no live link means no answer.
    assert units.price_pair("801") is None
    from app.config import settings
    monkeypatch.setattr(settings, "inventory_url", "")
    assert units.price_pair("A801") is None


def test_price_pair_is_not_a_tool():
    """The whole design: prices reach the browser through /unit_price on a
    human's tap and NEVER through a tool result — the model cannot read a
    number it never received. price_pair registered as a tool would undo
    the standing ห้ามโชว์ราคา order in one decorator."""
    from app.tools import load_tools, registry

    load_tools()
    assert "price_pair" not in registry._REGISTRY
    assert "unit_price" not in registry._REGISTRY


def test_the_price_endpoint_sits_behind_the_same_token_gate(monkeypatch):
    """This endpoint hands out money figures; WS_TOKEN guards every socket
    for the same reason, and 'some browser on the LAN' must not be enough
    here either."""
    from fastapi.testclient import TestClient

    from app.config import settings
    from app.main import app

    monkeypatch.setattr(settings, "ws_token", "s3cret")
    monkeypatch.setattr(units, "price_pair",
                        lambda room: {"room": room, "thai": 1, "foreign": 2,
                                      "sqm": 3.0})
    client = TestClient(app)
    assert client.get("/unit_price", params={"room": "A801"}).status_code == 403
    assert client.get("/unit_price",
                      params={"room": "A801", "token": "wrong"}).status_code == 403
    ok = client.get("/unit_price", params={"room": "A801", "token": "s3cret"})
    assert ok.status_code == 200 and ok.json()["thai"] == 1

    monkeypatch.setattr(units, "price_pair", lambda room: None)
    assert client.get("/unit_price",
                      params={"room": "Z999", "token": "s3cret"}).status_code == 404


def test_the_reveal_buttons_never_reach_the_kiosk():
    """The robot's chest screen is the most public surface in the building
    and a passer-by's tap is not a sales decision. The buttons live in the
    live-source branch only, gated on body.kiosk, and the numbers come from
    /unit_price at tap time — the tool payload stays priceless."""
    from pathlib import Path

    src = (Path(__file__).parent.parent / "client" / "index.html").read_text(
        encoding="utf-8")
    fn = src[src.index("function showUnit("):]
    fn = fn[:fn.index("function showUnitList")]
    assert "ราคาคนไทย" in fn and "ราคาต่างชาติ" in fn
    assert "classList.contains('kiosk')" in fn
    assert "/unit_price?room=" in fn
    assert "u.source === 'live'" in fn


# ============ one project, not the whole inventory ============


def test_every_live_read_is_scoped_to_our_project(monkeypatch):
    """The sales team's inventory holds three projects since 2026-09-03
    (Embassy World, Embassy Life, Embassy One) with the same building codes
    and overlapping unit numbers. Measured 2026-09-11: the gallery screen
    listed A-1405 as one of ours — an Embassy Life unit. Every read carries
    the project filter, and the select embeds the path `!inner` at each hop
    (a filter on a left embed keeps the row and nulls the embed instead of
    dropping it — the floor-filter lesson, one level deeper)."""
    calls = []

    def fake_get(params, table="units", **kw):
        calls.append((table, dict(params)))
        return []

    monkeypatch.setattr(settings, "inventory_url", "https://x.supabase.co")
    monkeypatch.setattr(settings, "inventory_key", "k")
    monkeypatch.setattr(settings, "inventory_project", "embassy-world")
    # On, so the promotion reads below happen and get their scope checked.
    monkeypatch.setattr(settings, "units_promotions", True)
    monkeypatch.setattr(units, "_live_get", fake_get)
    _verified_plan(monkeypatch)
    units._live_cache.clear()

    units.show_unit("A1405")
    units.find_units()
    units.find_units(max_price_thb=5_000_000)
    units.find_units(view="pool")
    units.show_plan(1)
    units.compare_unit_types()
    units.list_promotions()
    units.price_pair("A1405")
    units._active_promotion("A-1405")
    assert len(calls) >= 8, "every live entry point above must reach the DB"
    for table, params in calls:
        via = "units." if table == "pricing_unit_promotions" else ""
        assert params.get(via + "floors.buildings.projects.slug") == "eq.embassy-world", \
            (table, params)
        sel = params["select"]
        assert "floors!inner(" in sel and "buildings!inner(" in sel \
            and "projects!inner(slug)" in sel, (table, sel)


def test_inventory_setting_cannot_cross_the_active_project(monkeypatch):
    monkeypatch.setattr(settings, "inventory_project", "embassy-life")
    with pytest.raises(ValueError, match="does not match"):
        units._scoped({"select": "id"})


def test_a_blank_project_setting_means_ours_not_everything():
    """An unset knob must narrow, never widen (WS_TOKEN="" once meant "no
    door"). Blank INVENTORY_PROJECT is Embassy World. A subprocess, because
    Settings reads the environment at import and reloading app.config in
    this process would hand every other test a second `settings` object."""
    import os
    import subprocess
    import sys

    env = {**os.environ, "INVENTORY_PROJECT": "   "}
    out = subprocess.run(
        [sys.executable, "-c",
         "from app.config import settings; print(settings.inventory_project)"],
        env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
        cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent))
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.strip() == "embassy-world"



# ============ show_room_type: the room-type buttons (owner 12 Oct 2026) ============

def _typed_row(no, msize, kind="Studio"):
    row = _live_row(no, msize, 2_500_000)
    row["unit_types"] = {"name": kind}
    return row


def test_show_room_type_takes_only_a_kind():
    """The model picks a KIND, the server picks the room: no room number to
    mishear, and never a size or a price."""
    from app.tools import registry

    entry = registry.get("show_room_type")
    assert entry is not None
    assert set(entry.parameters["properties"]) == {"type"}
    assert entry.parameters["properties"]["type"]["enum"] == ["studio", "1br", "2br"]
    assert entry.parameters["required"] == ["type"]


def test_show_room_type_shows_a_typical_available_room_with_its_plan(monkeypatch):
    from app import unit_plans

    rows = [_typed_row("A-201", 29.0), _typed_row("A-202", 25.0), _typed_row("A-203", 25.0),
            _typed_row("A-204", 25.0), _typed_row("B-101", 24.0)]
    calls = _live_on(monkeypatch, rows)
    # A-202 has no sheet; A-203 does -- the typical size (25) with a plan wins.
    monkeypatch.setattr(unit_plans, "plan_url",
                        lambda room: "/unit-plan/" + "a" * 64 if room in ("A-203", "A-201") else None)

    out = units.show_room_type("studio")

    params = calls[0]
    assert params["status"] == "eq.available"
    assert params["unit_types.name"] == "eq.Studio"
    assert "unit_types!inner(name)" in params["select"]
    assert out["ok"] is True and out["screen"] == "unit"
    card = out["unit"]
    assert card["room"] == "A-203" and card["floorplan"] and card["example_of"] == "Studio"
    assert "price_thb" not in card and "base_price_thb" not in card, "prices never leave the server"
    assert out["room_type"] == {"type": "Studio", "sqm_min": 24.0, "sqm_max": 29.0}
    assert "ห้อง A-203" in out["instruction"] and "24 ถึง 29 ตร.ม." in out["instruction"]
    # live eval 12 Oct: "ยังว่าง 586 ห้อง", unasked -- the count stays here
    assert "5 ห้อง" not in json.dumps(out, ensure_ascii=False)
    assert "ห้ามพูดจำนวนห้องที่เหลือ" in out["instruction"]
    assert "ห้ามบรรยายสิ่งที่อยู่ในผัง" in out["instruction"] and "ห้ามพูดราคา" in out["instruction"]


def test_show_room_type_without_a_plan_never_claims_one(monkeypatch):
    from app import unit_plans

    _live_on(monkeypatch, [_typed_row("C-301", 52.0, "2 Bedroom")])
    monkeypatch.setattr(unit_plans, "plan_url", lambda room: None)
    out = units.show_room_type("2br")
    assert out["unit"]["room"] == "C-301" and not out["unit"].get("floorplan")
    assert "ห้ามพูดว่ามีผังให้ดู" in out["instruction"]


def test_a_view_question_over_the_example_room_goes_to_the_view_story(monkeypatch):
    """Robot 6 Nov 09:06: "มีรูปวิวไหม" right after the 1-bedroom card got no
    tool and the sales team for "ภาพวิว" -- the result's only word on views was
    the ban on describing the plan. Where the view story is offered, the
    result names it; anywhere else the result is the room's, byte for byte."""
    from app import prompts, stories, unit_plans

    _live_on(monkeypatch, [_typed_row("A-203", 34.0, "1 Bedroom")])
    monkeypatch.setattr(unit_plans, "plan_url", lambda room: None)
    monkeypatch.setattr(stories, "available", lambda catalog=None: {"views_collections": {}})
    monkeypatch.setattr(prompts, "_tool_visible", lambda name: name == "present_story")
    out = units.show_room_type("1br")
    assert out["instruction"].endswith(units.VIEW_STORY_CLAUSE)
    assert "ห้ามบรรยายสิ่งที่อยู่ในผัง" in out["instruction"], "the ban on describing the plan stays"
    # not the robot face (or no story tool): the room's instruction, unchanged
    monkeypatch.setattr(prompts, "_tool_visible", lambda name: False)
    room = units.show_room_type("1br")
    assert "present_story" not in room["instruction"]
    assert room["instruction"] + units.VIEW_STORY_CLAUSE == out["instruction"]
    # the story not offered (catalog unapproved, picture missing): nothing named
    monkeypatch.setattr(prompts, "_tool_visible", lambda name: name == "present_story")
    monkeypatch.setattr(stories, "available", lambda catalog=None: {})
    assert units.show_room_type("1br")["instruction"] == room["instruction"]


def test_show_room_type_refuses_to_guess(monkeypatch):
    out = units.show_room_type("penthouse")
    assert out["ok"] is False and "ห้ามเดา" in out["instruction"]
    # no live link: the approved sizes, the sales team, no "no data" and no screen claim
    monkeypatch.setattr(settings, "inventory_url", "")
    out = units.show_room_type("studio")
    assert out["ok"] is False and "แบบห้องและขนาด" in out["instruction"]
    assert "ห้ามพูดว่าไม่มีข้อมูล" in out["instruction"]
    # sold out: say so, offer the others, never "on screen"
    _live_on(monkeypatch, [])
    out = units.show_room_type("1br")
    assert out["ok"] is True and out["room_type"]["available"] == 0 and out["screen"] is None
    assert "ไม่มีห้องว่าง" in out["instruction"]
    assert "ห้ามบอกว่าขึ้นผังบนจอแล้ว" in out["instruction"]


def test_show_room_type_is_named_in_the_units_paragraph():
    """A tool the prompt never mentions is one the model reaches past: after
    "สตูดิโอค่ะ" it would call find_units and never show the plan."""
    from app import prompts

    assert "show_room_type" in prompts.UNITS_TOOLS_BLOCK


def test_a_pool_access_label_carries_its_approved_meaning(monkeypatch):
    """Robot 6 Nov 09:11: after the room-type table she offered "ห้องที่เชื่อมต่อกับสระว่ายน้ำ".
    The sales system's POOL ACCESS rooms are G-floor rooms on the pool side; the report forbids
    saying a room opens onto the pool. Wherever the label reaches her, its meaning goes with it."""
    from app import unit_plans

    monkeypatch.setattr(unit_plans, "plan_url", lambda room: None)
    plain = _typed_row("A-203", 34.0, "1 Bedroom")
    pool = _typed_row("A-101", 34.0, "1 Bedroom")
    pool["unit_option"] = "POOL ACCESS"
    _live_on(monkeypatch, [plain])
    assert units.POOL_ACCESS_NOTE not in units.compare_unit_types()["instruction"]
    assert units.POOL_ACCESS_NOTE not in units.show_room_type("1br")["instruction"]
    _live_on(monkeypatch, [plain, pool])
    assert units.compare_unit_types()["instruction"].endswith(units.POOL_ACCESS_NOTE)
    _live_on(monkeypatch, [pool])
    assert units.POOL_ACCESS_NOTE in units.show_room_type("1br")["instruction"]
    assert units.POOL_ACCESS_NOTE in units.show_unit_live("A101")["instruction"]
    assert units._pool_access_note("Pool Access") and units._pool_access_note("POOLACCESS")
    assert units._pool_access_note("POOLABC", "LAGOON", None) == ""


# ============ the view filter (boss's list 29 Nov, item 6) ============
#
# "หากอยากได้ swimming pool view ตึกไหน ห้องไหนได้บ้าง". The free-text
# view_contains matched nothing for its own example ("LAGOON" is a collection,
# not a view) and the answer was the eight cheapest rooms of one building.
# Labels below are the DB's own, read live on 29 Nov (our project).


def _view_row(no, view, building, floor=2, option=None):
    row = _live_row(no, 34.0, 3_100_000)
    row.update({"view": view, "unit_option": option,
                "floors": {"floor_number": floor, "buildings": {
                    "code": building, "projects": {"slug": "embassy-world"}}}})
    return row


POOL_ROWS = [_view_row("D-302", "POOLDEF", "D", 3), _view_row("A-203", "POOLABC", "A"),
             _view_row("A-204", "POOLABC", "A"), _view_row("A-206", "POOLABC", "A"),
             _view_row("B-201", "POOLABC", "B"), _view_row("E-208", "POOLDEF", "E"),
             _view_row("A-305", "POOLABC", "A", 3)]


def test_the_view_filter_is_a_closed_vocabulary_of_the_dbs_own_labels(monkeypatch):
    """The model picks a kind of view; the server owns the labels. Anything else
    (sea, LAGOON, a code she read off a card) is refused before any read."""
    from app.tools import registry

    entry = registry.get("find_units")
    assert entry.parameters["properties"]["view"]["enum"] == ["pool", "pool_access", "park"]
    assert units._VIEWS == {"pool": ("POOLABC", "POOLDEF"), "pool_access": ("POOL ACCESS",),
                            "park": ("PARK",)}
    calls = _live_on(monkeypatch, POOL_ROWS)
    for bad in ("sea", "LAGOON", "POOLABC"):
        out = units.find_units(view=bad)
        assert out["ok"] is False and out["error"] == "unknown view"
        assert "ห้ามพูดว่าไม่มีข้อมูล" in out["instruction"]
    assert calls == [], "a refused view never reaches the DB"


def test_a_view_question_names_the_buildings_not_the_cheap_end_of_one(monkeypatch):
    calls = _live_on(monkeypatch, POOL_ROWS)
    out = units.find_units(view="pool")
    p = calls[0]
    assert p["view"] == 'in.("POOLABC","POOLDEF")'
    assert p["status"] == "eq.available", "a view never widens past available"
    assert p["order"] == "unit_no.asc" and p["limit"] == "1000"
    assert out["ok"] is True and out["buildings"] == ["A", "B", "D", "E"]
    # one room per building first, then the second of each
    assert [u["room"] for u in out["units"]] == ["A-203", "B-201", "D-302", "E-208",
                                                 "A-204", "A-206", "A-305"]
    ins = out["instruction"]
    assert "อาคาร A, B, D, E" in ins and "A-203 (อาคาร A ชั้น 2)" in ins
    assert "ห้ามพูดจำนวนห้องที่เหลือ" in ins and "พบ" not in ins.split("ถ้าแนะนำ")[0]
    assert out["total"] is None
    # no price anywhere (UNITS_SHOW_PRICE off)
    dumped = json.dumps(out, ensure_ascii=False)
    assert "3100000" not in dumped and "price" not in json.dumps(out["units"])
    assert units.POOL_ACCESS_NOTE not in ins


def test_a_view_with_a_budget_keeps_the_budget_path(monkeypatch):
    calls = _live_on(monkeypatch, POOL_ROWS[:2])
    out = units.find_units(view="pool", max_price_thb=4_000_000)
    assert calls[0]["order"] == "promo_price.desc" and calls[0]["limit"] == "48"
    assert calls[0]["view"] == 'in.("POOLABC","POOLDEF")'
    assert "buildings" not in out and "ทุกห้องในรายการอยู่ในงบที่ถาม" in out["instruction"]


def test_no_view_answer_is_said_without_claiming_no_data(monkeypatch):
    _live_on(monkeypatch, [])
    out = units.find_units(view="park", building="c")
    assert out["ok"] is True and out["units"] == [] and out["buildings"] == []
    assert "ไม่พบห้อง" in out["instruction"] and "ห้ามพูดว่าไม่มีข้อมูล" in out["instruction"]


def test_excluded_units_name_no_building_in_a_view_answer(monkeypatch):
    """C-723..C-732 are in the sales system, not in the drawings: never shown,
    and a building they alone would bring is not named either."""
    rows = [_view_row("A-203", "POOLABC", "A"), _view_row("C-727", "POOLABC", "C", 7)]
    monkeypatch.setattr(units, "_excluded_units", lambda: frozenset({"C-727"}))
    _live_on(monkeypatch, [])
    monkeypatch.setattr(units, "_live_get", lambda params, **kw: units._without_excluded(rows))
    out = units.find_units(view="pool")
    assert out["buildings"] == ["A"] and [u["room"] for u in out["units"]] == ["A-203"]
    # ...and when the read did NOT drop it (a stand-in, another path), the view
    # answer applies the exclusions itself before naming buildings
    monkeypatch.setattr(units, "_live_get", lambda params, **kw: list(rows))
    out = units.find_units(view="pool")
    assert out["buildings"] == ["A"] and [u["room"] for u in out["units"]] == ["A-203"]


def test_a_pool_access_room_in_a_list_carries_the_label_meaning(monkeypatch):
    rows = [_view_row("B-105", "POOL ACCESS", "B", 1, option="POOL ACCESS")]
    calls = _live_on(monkeypatch, rows)
    out = units.find_units(view="pool_access")
    assert calls[0]["view"] == 'in.("POOL ACCESS")'
    assert out["instruction"].endswith(units.POOL_ACCESS_NOTE)
    plain = _live_on(monkeypatch, [LIVE_ROW])
    assert units.POOL_ACCESS_NOTE not in units.find_units()["instruction"]
    assert plain


# ---- review of the view filter, 29 Nov ----


def _page(rows, server_total):
    """A PostgREST page as _live_get(count=True) returns it."""
    page = units._Page(list(rows), raw_len=len(rows))
    page.server_total = server_total
    return page


def test_the_old_view_argument_is_mapped_or_refused_never_dropped(monkeypatch):
    """The registry drops an argument the handler does not take with only a
    warning: `find_units(view_contains="POOL")` (history, or invented) came
    back ok with the cheapest rooms of the whole project, read as pool view."""
    import asyncio

    from app.tools import registry

    calls = _live_on(monkeypatch, POOL_ROWS)
    out = asyncio.run(registry.dispatch("find_units", {"view_contains": "POOL"}))
    assert out["ok"] is True and calls[-1]["view"] == 'in.("POOLABC","POOLDEF")'
    assert out["buildings"] == ["A", "B", "D", "E"]
    for word, labels in (("PARK", 'in.("PARK")'), ("POOL ACCESS", 'in.("POOL ACCESS")'),
                         ("pool_access", 'in.("POOL ACCESS")'), ("pool", 'in.("POOLABC","POOLDEF")')):
        calls.clear()
        units.find_units(view_contains=word)
        assert calls[0]["view"] == labels, word
    calls.clear()
    for bad in ({"view_contains": "LAGOON"}, {"view_contains": "sea"}, {"view_contains": "POOLABC"},
                {"view": "park", "view_contains": "POOL"}):
        out = units.find_units(**bad)
        assert out["ok"] is False and out["error"] == "unknown view", bad
    assert calls == [], "an unmapped old view never reaches the DB unfiltered"
    # still not offered to the model
    assert "view_contains" not in registry.get("find_units").parameters["properties"]


_COUNT = __import__("re").compile(r"\d[\d,]*\s*(?:ห้อง|ยูนิต|units?\b|rooms?\b)|ทั้งหมด\s*\d|พบ\s*\d")


def test_no_number_of_rooms_reaches_the_model_on_any_path(monkeypatch):
    """Owner 12 Oct: never how many are left. The budget path still said
    "ทั้งหมด N ห้องในงบ", the plain one "พบ N ห้อง". Whether the list is every
    room or a sample stays, in words; the numbers go to the screen only."""
    from app.tools import registry

    shapes = {
        "plain_full": ([LIVE_ROW] * 8, {}),
        "plain_short": ([LIVE_ROW] * 3, {}),
        "budget_full": ([LIVE_ROW] * 48, {"max_price_thb": 9_000_000}),
        "budget_short": ([LIVE_ROW] * 3, {"max_price_thb": 9_000_000}),
        "view": (_page(POOL_ROWS, len(POOL_ROWS)), {"view": "pool"}),
        "view_budget": (POOL_ROWS[:3], {"view": "pool", "max_price_thb": 9_000_000}),
    }
    for name, (rows, kwargs) in shapes.items():
        _live_on(monkeypatch, rows)
        out = units.find_units(**kwargs)
        ins = out["instruction"]
        assert not _COUNT.search(ins), (name, _COUNT.search(ins))
        assert "ห้ามพูดจำนวนห้องที่เหลือหรือจำนวนห้องว่าง" in ins, name
        seen = registry.model_view("find_units", out)
        assert "total" not in seen and "count" not in seen, name
        assert "total" in out and "count" in out, "the screen still gets them"
    _live_on(monkeypatch, [LIVE_ROW] * 3)
    assert "ทุกห้องตามเงื่อนไข" in units.find_units()["instruction"]
    _live_on(monkeypatch, [LIVE_ROW] * 8)
    assert "อาจมีมากกว่านี้" in units.find_units()["instruction"]


def test_a_view_answer_says_every_room_only_when_it_is(monkeypatch):
    few = POOL_ROWS[:3]
    _live_on(monkeypatch, _page(few, 3))
    out = units.find_units(view="pool")
    assert "มีเท่าที่อยู่ในรายการ" in out["instruction"] and "ยังมีห้องอื่นอีก" not in out["instruction"]
    assert "อาจมีอาคารอื่นอีก" not in out["instruction"] and out["capped"] is False
    # every room read, more than the examples
    many = [_view_row("A-%d" % (200 + i), "POOLABC", "A") for i in range(12)]
    _live_on(monkeypatch, _page(many, 12))
    out = units.find_units(view="pool")
    assert "ยังมีห้องอื่นอีก" in out["instruction"] and "อาจมีอาคารอื่นอีก" not in out["instruction"]
    assert out["capped"] is True and len(out["units"]) == 8


def test_the_maybe_other_buildings_hedge_reads_the_servers_count(monkeypatch):
    """Not `page >= 1000`: the server's max-rows decides how many come back. Its
    Content-Range total says whether every matching room is in hand."""
    rows = POOL_ROWS[:3]
    for total, hedged in ((3, False), (500, True), (None, True)):
        _live_on(monkeypatch, _page(rows, total))
        out = units.find_units(view="pool")
        assert ("อาจมีอาคารอื่นอีก" in out["instruction"]) is hedged, total


def test_content_range_is_read_and_asked_for(monkeypatch):
    import httpx

    from app import inventory_auth

    class Resp:
        def __init__(self, cr):
            self.headers = {"content-range": cr} if cr is not None else {}

        def raise_for_status(self):
            return None

        def json(self):
            return [dict(LIVE_ROW)]

    for cr, total in (("0-999/1082", 1082), ("*/0", 0), ("0-2/*", None), (None, None)):
        assert units._with_server_total([], Resp(cr)).server_total == total, cr
    sent = []
    monkeypatch.setattr(inventory_auth, "configured", lambda: False)
    monkeypatch.setattr(settings, "inventory_url", "https://x.supabase.co")
    monkeypatch.setattr(settings, "inventory_key", "k")
    monkeypatch.setattr(httpx, "get", lambda url, params, headers, timeout: (
        sent.append(headers), Resp("0-0/7"))[1])
    rows = units._live_get({"select": "id"}, count=True)
    assert sent[-1].get("Prefer") == "count=exact" and units._server_total(rows) == 7
    units._live_get({"select": "id"})
    assert "Prefer" not in sent[-1], "only the view answer asks for a count"


def test_the_building_list_passes_the_checks_the_cards_pass(monkeypatch):
    """Review 29 Nov: `buildings` was read off raw rows, past the status check
    and the inventory policy the eight shown cards go through."""
    many = [_view_row("A-%d" % (200 + i), "POOLABC", "A") for i in range(10)]
    # the last A room by number: never among the eight examples, only in what
    # the building list is read from
    foreign = _view_row("A-999", "POOLABC", "A")
    foreign["floors"]["buildings"]["projects"]["slug"] = "embassy-life"
    sold = _view_row("A-998", "POOLABC", "A")
    sold["status"] = "sold"
    assert "A-999" not in [r["unit_no"] for r in units._spread_by_building(many + [foreign])]
    for bad, error in ((foreign, "inventory policy blocked"), (sold, "inventory policy blocked")):
        _live_on(monkeypatch, _page(many + [bad], 11))
        out = units.find_units(view="pool")
        assert out["ok"] is False and out["error"] == error, bad["unit_no"]
        assert "buildings" not in out


def test_the_view_description_keeps_the_guests_other_conditions():
    """"ให้ใส่ view อย่างเดียว" could make the model drop a bedroom count or a
    building the guest said in the same breath."""
    from app.tools import registry

    desc = registry.get("find_units").description
    assert "view อย่างเดียว" not in desc
    assert "คู่กับเงื่อนไขอื่นที่ลูกค้าพูดเองด้วย" in desc


def test_the_desk_unit_list_shows_no_number_of_rooms():
    """The stage card is read by whoever stands at it: "ห้องว่าง N ห้อง" was the
    count the owner does not want said, on screen."""
    from pathlib import Path

    src = (Path(__file__).parent.parent / "client" / "index.html").read_text(encoding="utf-8")
    fn = src[src.index("function showUnitList"):]
    fn = fn[:fn.index("\nfunction ", 10)]
    assert "r.total" not in fn and "r.count" not in fn
    assert "'ห้องว่างตอนนี้'" in fn


def test_the_view_filter_never_reads_as_the_project_having_no_sea_view():
    """Robot 1 Dec: "วิวทะเล ไม่มีในตัวกรองนี้" was read as the project having none, and a buyer asking for a partial
    sea view was told so twice. The approved view story says floors 7 and 8 see the sea."""
    from app.tools import registry

    view = registry.get("find_units").parameters["properties"]["view"]["description"]
    assert "วิวทะเล ไม่มี" not in view
    # a lookup, and its scope: some floors, some buildings -- never a yes for any room either (review 4 Dec)
    assert "search_condo_info" in view and "ห้ามตอบจากความจำ" in view
    assert "บางชั้นบางอาคาร" in view and "ห้ามบอกว่าทั้งโครงการไม่มี" in view


def test_a_sea_view_asked_of_the_filter_is_sent_to_the_project_data_not_denied(monkeypatch):
    monkeypatch.setattr(units, "live_configured", lambda: True)
    out = units.find_units(view="sea")
    text = out["instruction"]
    assert out["ok"] is False and "วิวทะเล: โครงการมีห้องที่เห็นทะเลบางชั้นบางอาคาร ค้น search_condo_info ก่อน" in text
    assert "ห้ามบอกว่าทั้งโครงการไม่มี" in text
    assert "ห้ามบอกว่าห้อง ชั้น หรืออาคารที่ผลไม่ได้เอ่ยถึงเห็นทะเล" in text


def test_a_budget_is_baht_in_every_language(monkeypatch):
    """Robot 1 Dec: "7 milliót" in a Hungarian call was searched as baht and said back as seven million forint."""
    from app.tools import registry

    for key in ("max_price_thb", "min_price_thb"):
        price = registry.get("find_units").parameters["properties"][key]["description"]
        assert "= บาท" in price and "ให้ถามงบเป็นบาทก่อน" in price, key
    monkeypatch.setattr(units, "live_configured", lambda: True)
    monkeypatch.setattr(units, "_live_get", lambda *a, **k: [])
    assert "พูดว่าบาททุกภาษา" in units.find_units(max_price_thb=7_000_000)["instruction"]
    assert "พูดว่าบาททุกภาษา" not in units.find_units(bedrooms=1)["instruction"]

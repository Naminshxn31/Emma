"""LIVE_START_PRICES (app/live_prices.py, owner 30 Nov 2026): the starting prices
she says come from the sales system, not the approved file's "ณ 30 ก.ย." figures.

Off = nothing changes (the sales room PC). On = the approved line's value is the
system's per-type minimum of AVAILABLE units in our scope (exclusions applied),
Thai = promo_price, foreign = base_price; unreachable / no unit = no figure and
the hand-off, never the file's number; a call older than a change gets the new
figure beside its tool results and in the price search.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone

import pytest

from app import live_prices, turnlog
from app.config import settings
from app.tools import registry

OLD = ("Studio เริ่มต้น 2.19 ล้านบาท (ผู้ซื้อชื่อคนไทย/นิติบุคคล) ชื่อต่างชาติเริ่มต้น 2.59 ล้านบาท · "
       "1 ห้องนอนเริ่มต้น 2.79 ล้านบาท · 2 ห้องนอนเริ่มต้น 4.69 ล้านบาท — ณ 30 ก.ย. 2026")
TODAY = (("Studio", 2_390_000, 2_890_000), ("1 ห้องนอน", 2_890_000, 3_390_000),
         ("2 ห้องนอน", 4_790_000, 5_290_000))


def _facts(tmp_path, *, approval="approved"):
    data = {"source_id": "project_facts", "project_id": "embassy_world",
            "approval_status": approval, "approved_by": "test_reviewer",
            "approved_at": "2026-01-01T00:00:00+07:00", "effective_at": "2026-01-01T00:00:00+07:00",
            "disclosure_scope": "customer", "content_state": "completed",
            "facts": [{"label": "ราคาเริ่มต้น", "value": OLD},
                      {"label": "เวลาทำการห้องขาย", "value": "9.00-18.00น. ทุกวัน"}]}
    path = tmp_path / "facts.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return str(path)


class Reads:
    """Stands in for the sales system read (live_prices._fetch)."""

    def __init__(self, prices=TODAY):
        self.prices, self.calls, self.fail = prices, 0, False

    def __call__(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError("inventory unreachable")
        return self.prices


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(settings, "live_start_prices", True)
    monkeypatch.setattr(settings, "live_start_prices_cache_s", 300.0)
    reads = Reads()
    monkeypatch.setattr(live_prices, "_fetch", reads)
    live_prices.reset()
    yield reads
    live_prices.reset()


def _in_call(fn, sid="call-1"):
    token = turnlog.session_id.set(sid)
    try:
        return fn()
    finally:
        turnlog.session_id.reset(token)


# ---- off: nothing changes -------------------------------------------------------------------


def test_off_renders_the_approved_line_and_never_reads_the_system(tmp_path, monkeypatch):
    from app.prompts import load_facts

    def no(*_a, **_k):
        raise AssertionError("the switch is off: the sales system must not be read")

    monkeypatch.setattr(live_prices, "_fetch", no)
    facts = _in_call(lambda: load_facts(_facts(tmp_path)))
    assert f"- ราคาเริ่มต้น: {OLD}" in facts
    assert "ระบบผังขาย" not in facts
    assert registry.model_view("search_condo_info", {"ok": True}) == {"ok": True}
    result = {"ok": True}
    assert registry.model_view("search_condo_info", result) is result


def test_off_the_search_declaration_is_the_same_object():
    from app.tools import knowledge

    description, parameters = knowledge._declare_search()
    assert description is knowledge.SEARCH_DESCRIPTION and parameters is knowledge.SEARCH_PARAMETERS


# ---- render -----------------------------------------------------------------------------------


def test_on_the_line_is_the_systems_figures_with_their_time(tmp_path, on):
    from app.prompts import load_facts

    facts = _in_call(lambda: load_facts(_facts(tmp_path)))
    line = next(x for x in facts.splitlines() if x.startswith("- ราคาเริ่มต้น:"))
    assert "Studio เริ่มต้น 2.39 ล้านบาท (ผู้ซื้อชื่อคนไทย/นิติบุคคล) ชื่อต่างชาติเริ่มต้น 2.89 ล้านบาท" in line
    assert "1 ห้องนอน เริ่มต้น 2.89 ล้านบาท (ผู้ซื้อชื่อคนไทย/นิติบุคคล) ชื่อต่างชาติเริ่มต้น 3.39 ล้านบาท" in line
    assert "2 ห้องนอน เริ่มต้น 4.79 ล้านบาท (ผู้ซื้อชื่อคนไทย/นิติบุคคล) ชื่อต่างชาติเริ่มต้น 5.29 ล้านบาท" in line
    assert "จากระบบผังขาย ณ " in line and " น." in line
    for stale in ("2.19", "2.59", "2.79", "4.69", "30 ก.ย."):
        assert stale not in facts, stale
    assert "search_condo_info" in line                      # the knowledge group is offered here
    assert "- เวลาทำการห้องขาย: 9.00-18.00น. ทุกวัน" in facts    # the other lines untouched


def test_the_route_to_the_search_leaves_with_the_search(tmp_path, on, monkeypatch):
    from app.prompts import load_facts

    monkeypatch.setattr(settings, "enabled_tool_groups", lambda: ["units"])
    facts = load_facts(_facts(tmp_path))
    assert "2.39 ล้านบาท" in facts and "search_condo_info" not in facts


def test_an_unapproved_file_gets_no_live_price_either(tmp_path, on):
    from app.prompts import FALLBACK_FACTS, load_facts

    assert load_facts(_facts(tmp_path, approval="draft")) == FALLBACK_FACTS
    assert on.calls == 0


def test_unreachable_is_no_figure_and_the_hand_off_never_the_files(tmp_path, on):
    from app.prompts import load_facts

    on.fail = True
    facts = load_facts(_facts(tmp_path))
    assert not any(x.startswith("- ราคาเริ่มต้น:") for x in facts.splitlines())
    assert "ยังไม่มีข้อมูลในชุดนี้: ราคาเริ่มต้น" in facts and "ส่งต่อทีมขาย" in facts
    for figure in ("2.19", "2.79", "4.69", "ล้านบาท"):
        assert figure not in facts, figure


def test_a_type_with_no_available_unit_gets_no_figure(tmp_path, on):
    from app.prompts import load_facts

    on.prices = (("Studio", None, None), ("1 ห้องนอน", 2_890_000, 3_390_000), ("2 ห้องนอน", 4_790_000, None))
    facts = load_facts(_facts(tmp_path))
    assert "Studio ราคาให้ทีมขายยืนยัน" in facts and "Studio เริ่มต้น" not in facts
    assert "2 ห้องนอน เริ่มต้น 4.79 ล้านบาท (ผู้ซื้อชื่อคนไทย/นิติบุคคล) ราคาชื่อต่างชาติให้ทีมขายยืนยัน" in facts
    assert "2.19" not in facts and "2.59" not in facts


def test_no_type_available_is_the_blank(tmp_path, on):
    from app.prompts import load_facts

    on.prices = tuple((label, None, None) for _db, label in live_prices.TYPES)
    facts = load_facts(_facts(tmp_path))
    assert "ยังไม่มีข้อมูลในชุดนี้: ราคาเริ่มต้น" in facts and "ล้านบาท" not in facts


def test_a_price_is_never_rounded():
    assert live_prices.baht(2_390_000) == "2.39 ล้านบาท"
    assert live_prices.baht(2_900_000) == "2.9 ล้านบาท"
    assert live_prices.baht(3_000_000) == "3 ล้านบาท"
    assert live_prices.baht(2_395_000) == "2,395,000 บาท"       # not "2.4", not "2.39"


def test_the_time_is_thai_whatever_the_clock_says():
    # the robot's own clock runs China time (CLAUDE.md)
    assert live_prices.stamp(datetime(2026, 11, 30, 11, 20, tzinfo=timezone.utc)) == "30 พ.ย. 2026 18:20 น."


# ---- cache ------------------------------------------------------------------------------------


def test_reads_are_cached_and_refreshed_after_the_window(tmp_path, on, monkeypatch):
    from app.prompts import load_facts

    path = _facts(tmp_path)
    load_facts(path)
    load_facts(path)
    assert on.calls == 1
    monkeypatch.setattr(settings, "live_start_prices_cache_s", 0.0)
    on.prices = (("Studio", 2_490_000, 2_990_000),) + TODAY[1:]
    assert "Studio เริ่มต้น 2.49 ล้านบาท" in load_facts(path)
    assert on.calls == 2


def test_a_failed_read_is_remembered_briefly(on, monkeypatch):
    on.fail = True
    assert not live_prices.current(5).ok
    assert not live_prices.current(5).ok
    assert on.calls == 1                                    # not every tool result
    q = live_prices._quote
    monkeypatch.setattr(live_prices, "_quote", live_prices.Quote(
        False, (), q.at, q.mono - live_prices.FAILED_TTL_S - 1))
    on.fail = False
    assert live_prices.current(5).any_figure() and on.calls == 2


def test_the_tool_result_hook_never_waits(on, monkeypatch):
    slow = Reads()

    def slow_read():
        time.sleep(1.0)
        return slow()

    monkeypatch.setattr(live_prices, "_fetch", slow_read)
    _in_call(lambda: live_prices._remember(("none",)))
    started = time.monotonic()
    assert _in_call(live_prices.call_note) is None          # refresh started, not waited for
    assert time.monotonic() - started < 0.5
    live_prices._worker.join(5)                              # no read landing in the next test


# ---- a call older than the change -------------------------------------------------------------


def test_a_long_call_gets_the_new_figure_beside_its_tool_results(tmp_path, on, monkeypatch):
    from app.prompts import load_facts

    _in_call(lambda: load_facts(_facts(tmp_path)))           # the call starts: 2.39
    result = {"ok": True, "found": True}
    assert _in_call(lambda: registry.model_view("search_condo_info", result)) is result

    monkeypatch.setattr(settings, "live_start_prices_cache_s", 0.0)
    on.prices = (("Studio", 2_490_000, 2_990_000),) + TODAY[1:]   # the sales team changes it
    live_prices.current(5)
    monkeypatch.setattr(settings, "live_start_prices_cache_s", 300.0)
    seen = _in_call(lambda: registry.model_view("present_story", {"ok": True}))
    assert "Studio เริ่มต้น 2.49 ล้านบาท" in seen["starting_prices"]
    assert "ห้ามเปิดเรื่องราคาเอง" in seen["starting_prices"]
    # the facts read again inside the same call (event_script's sources) is not this call's prompt
    _in_call(lambda: load_facts(_facts(tmp_path)))
    seen = _in_call(lambda: registry.model_view("present_story", {"ok": True}))
    assert "Studio เริ่มต้น 2.49 ล้านบาท" in seen["starting_prices"]
    # a call that started after the change has nothing to be told
    _in_call(lambda: load_facts(_facts(tmp_path)), sid="call-2")
    assert _in_call(lambda: registry.model_view("present_story", {"ok": True}), sid="call-2") == {"ok": True}
    # and a profile whose prompt has no price line (joke/emma) never gets one
    assert _in_call(lambda: registry.model_view("x", {"ok": True}), sid="call-3") == {"ok": True}


def test_a_long_call_is_told_to_stop_quoting_when_the_system_goes_away(tmp_path, on, monkeypatch):
    from app.prompts import load_facts

    _in_call(lambda: load_facts(_facts(tmp_path)))
    monkeypatch.setattr(settings, "live_start_prices_cache_s", 0.0)
    on.fail = True
    live_prices.current(5)
    seen = _in_call(lambda: registry.model_view("present_story", {"ok": True}))
    assert seen["starting_prices"] == live_prices.NO_FIGURE
    assert "ห้ามพูดตัวเลขราคาเริ่มต้น" in seen["starting_prices"]


def test_a_call_that_started_in_an_outage_gets_the_figures_when_it_ends(tmp_path, on, monkeypatch):
    from app.prompts import load_facts

    on.fail = True
    _in_call(lambda: load_facts(_facts(tmp_path)))
    on.fail = False
    monkeypatch.setattr(live_prices, "_quote", None)
    live_prices.current(5)
    seen = _in_call(lambda: registry.model_view("present_story", {"ok": True}))
    assert "Studio เริ่มต้น 2.39 ล้านบาท" in seen["starting_prices"]


# ---- the price question -----------------------------------------------------------------------


@pytest.fixture
def loaded(monkeypatch):
    import app.tools as tools_pkg
    from app.tools import slides as sl

    tools_pkg.load_tools()
    sl.reload_slides()
    from tests.approval_fixture import approved_slides

    monkeypatch.setattr(sl, "_slides", approved_slides(sl.load_slides()))
    return sl


def test_the_price_search_carries_the_figure_read_now(loaded, on):
    out = asyncio.run(registry.dispatch("search_condo_info", {"query": "ราคาเริ่มต้นสตูดิโอ"}))
    assert "Studio เริ่มต้น 2.39 ล้านบาท" in out["starting_prices"]
    assert out["instruction"].startswith("ราคาเริ่มต้นของแต่ละแบบห้องให้ตอบตาม starting_prices")
    assert "(ราคาเริ่มต้น ค่าใช้จ่าย" not in out["instruction"]      # one source per figure
    assert "ส่งต่อทีมขาย" in out["instruction"] and "ห้ามพูดว่าไม่มีข้อมูล" in out["instruction"]
    on.fail = True
    live_prices.reset()
    out = asyncio.run(registry.dispatch("search_condo_info", {"query": "how much is a studio price"}))
    assert out["starting_prices"] == live_prices.NO_FIGURE


def test_off_the_price_search_is_what_it_was(loaded):
    out = asyncio.run(registry.dispatch("search_condo_info", {"query": "ราคาเริ่มต้นสตูดิโอ"}))
    assert "starting_prices" not in out
    assert out["instruction"].startswith("คลังภาพไม่ใช่แหล่งราคา")
    assert "(ราคาเริ่มต้น ค่าใช้จ่าย" in out["instruction"]


def test_on_the_search_description_names_starting_prices(on):
    from app.tools import knowledge

    description, parameters = knowledge._declare_search()
    assert description.endswith(live_prices.SEARCH_CLAUSE) and parameters is knowledge.SEARCH_PARAMETERS


# ---- the read itself: scope, exclusions, columns ------------------------------------------------


class _Response:
    def __init__(self, rows):
        self._rows = rows
        self.headers = {"content-range": f"0-{len(rows) - 1}/{len(rows)}"}

    def raise_for_status(self):
        return None

    def json(self):
        return self._rows


def _row(unit, kind, thai, foreign, *, slug="embassy-world", status="available"):
    return {"unit_no": unit, "status": status, "promo_price": thai, "base_price": foreign,
            "floors": {"floor_number": 3, "buildings": {"code": unit[0], "projects": {"slug": slug}}},
            "unit_types": {"name": kind}}


@pytest.fixture
def system(monkeypatch):
    """The real _fetch over a stood-in PostgREST (units._live_get's own httpx path)."""
    import httpx

    from app.tools import units

    monkeypatch.setattr(settings, "inventory_url", "https://inventory.test")
    monkeypatch.setattr(settings, "inventory_key", "test-key")
    units.reset()
    sent = []
    rows: list[dict] = []

    def get(url, params=None, headers=None, timeout=None):
        sent.append(dict(params or {}))
        return _Response(list(rows))

    monkeypatch.setattr(httpx, "get", get)
    return rows, sent


def test_the_read_is_scoped_available_and_per_type(system):
    rows, sent = system
    rows += [_row("F-318", "Studio", 2_390_000, 2_890_000),
             _row("A-401", "Studio", 2_450_000, 2_850_000),       # cheaper FOREIGN, another unit
             _row("B-113", "1 Bedroom", 2_890_000, 3_390_000),
             _row("E-210", "2 Bedroom", 4_790_000, 5_290_000),
             _row("A-101", "Shop", 1_000_000, 1_000_000)]          # not a quoted type
    prices = live_prices._fetch()
    assert prices == (("Studio", 2_390_000, 2_850_000), ("1 ห้องนอน", 2_890_000, 3_390_000),
                      ("2 ห้องนอน", 4_790_000, 5_290_000))
    params = sent[0]
    assert params["status"] == "eq.available"
    assert params["floors.buildings.projects.slug"] == "eq.embassy-world"
    assert "projects!inner(slug)" in params["select"] and "unit_types!inner(name)" in params["select"]
    assert params["unit_types.name"] == 'in.("Studio","1 Bedroom","2 Bedroom")'


def test_thai_is_promo_price_and_foreign_is_base_price(system):
    rows, _sent = system
    rows.append(_row("F-318", "Studio", 2_390_000, 2_890_000))
    (label, thai, foreign), *_rest = live_prices._fetch()
    assert (thai, foreign) == (2_390_000, 2_890_000)
    q = live_prices.Quote(True, live_prices._fetch(), datetime(2026, 11, 30, 11, 20, tzinfo=timezone.utc), 0)
    assert "Studio เริ่มต้น 2.39 ล้านบาท (ผู้ซื้อชื่อคนไทย/นิติบุคคล) ชื่อต่างชาติเริ่มต้น 2.89 ล้านบาท" in live_prices.value(q)


def test_an_excluded_unit_never_sets_the_starting_price(system):
    rows, _sent = system
    rows += [_row("C-727", "1 Bedroom", 1_990_000, 2_490_000),     # in the system, not in the drawings
             _row("B-113", "1 Bedroom", 2_890_000, 3_390_000)]
    assert live_prices._fetch()[1] == ("1 ห้องนอน", 2_890_000, 3_390_000)


def test_another_projects_row_means_no_figures(system):
    rows, _sent = system
    rows += [_row("A-1405", "Studio", 1_500_000, 1_900_000, slug="embassy-life"),
             _row("F-318", "Studio", 2_390_000, 2_890_000)]
    with pytest.raises(ValueError):
        live_prices._fetch()


def test_an_implausible_price_is_not_a_starting_price(system):
    rows, _sent = system
    rows += [_row("F-301", "Studio", 0, 1), _row("F-318", "Studio", 2_390_000, 2_890_000)]
    assert live_prices._fetch()[0] == ("Studio", 2_390_000, 2_890_000)


def test_no_link_is_unreachable(monkeypatch):
    monkeypatch.setattr(settings, "live_start_prices", True)
    live_prices.reset()
    q = live_prices.current(5)                               # conftest: inventory_url blank
    assert q is not None and not q.ok and live_prices.prompt_value(0) is None

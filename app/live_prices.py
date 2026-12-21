"""Starting prices read live from the sales system (LIVE_START_PRICES).

Owner, 30 Nov 2026 evening: the sales team raised every Embassy World unit by
100,000 baht in condo-inventory that day (the pricelist imported ~18:05-18:11),
and chose "ดึงราคาเริ่มต้นสดจากระบบผังขาย". The figures Emma said aloud came
from the approved facts ("ราคาเริ่มต้น": Studio 2.19 / 2.59, 1 ห้องนอน 2.79,
2 ห้องนอน 4.69, "ณ 30 ก.ย. 2026") -- rendered into every call's prompt, stale
the moment the system changed. Measured that evening, read-only: Studio
2.39 / 2.89, 1 ห้องนอน 2.89 / 3.39, 2 ห้องนอน 4.79 / 5.29 (Thai / foreign);
the facts' Studio 2.19 was a unit sold since September.

What a starting price is here: per unit type the facts already quote (Studio /
1 bedroom / 2 bedroom -- the combined 3-4 bedroom rooms keep their own "ติดต่อ
เซลล์" rule), the cheapest AVAILABLE unit in our project's scope (units._scoped,
the inventory exclusions applied by units._live_get): Thai = min promo_price
(pricelist TN/CN), foreign = min base_price (FN) -- units.price_pair's notes.
Never a maximum, never a room number: the type's minimum only.

How the figure reaches a call -- measured, not assumed:
  * The prompt is built ONCE per call (session.run -> build_instructions) and
    every resume and fresh session inside the call re-sends that same string
    (GeminiProvider.instructions). Robot logs 9 Oct-30 Nov: calls up to 151
    min (standing line), the Event app's up to 40 min, the ceremony's 300.
  * The model says a starting price WITHOUT calling a tool: 6 of 6 replies
    carrying a figure in those logs had no tool call before them. So a note
    beside tool results alone does not reach the price answer.
  So three roads, all off with the switch:
  1. render: the approved line's value is replaced by the live figures + "ณ
     <time>" when the call starts (`prompt_value`), and tells her to check with
     search_condo_info before answering a price;
  2. the price question itself: search_condo_info's commercial branch carries
     `starting_prices` fetched now (knowledge.py), and its description names
     starting prices;
  3. any tool result of a call whose prompt figure is no longer what the system
     says carries `starting_prices` (`call_note`, registry.model_view) -- the
     road that does not depend on her obeying 1.
  The hole that stays: a price asked as the first thing after a change, in a
  call that started before it, answered without any tool call -- the prompt's
  figure, as old as the call. Only a live eval can say how often road 1 closes
  it (not run: shared key).

Unreachable, refused by the inventory policy, or no available unit of a type
= NO number for it (the facts' old figure never comes back while the switch is
on) and the usual hand-off to the sales team.

Never on the event loop for long: the render waits at most RENDER_WAIT_S for a
refresh in a thread; the tool-result hook never waits.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app import turnlog
from app.config import settings

logger = logging.getLogger("condo_voice.live_prices")

#: The approved facts line whose value this replaces.
LABEL = "ราคาเริ่มต้น"
#: (the sales DB's unit type, how the approved facts line names it), in the
#: facts' order. Names read from the live system (units._ROOM_TYPES).
TYPES = (("Studio", "Studio"), ("1 Bedroom", "1 ห้องนอน"), ("2 Bedroom", "2 ห้องนอน"))
#: A failed read is remembered this long: an outage answered quickly, the
#: system not asked every tool result.
FAILED_TTL_S = 30.0
#: The prompt build waits this long for a refresh (it runs on the event loop
#: at call start; a warm read measured 0.24-0.31 s from the PC, a cold one
#: with the sign-in ~1.0 s). Past it: no number this call until a tool result.
RENDER_WAIT_S = 2.0
#: search_condo_info runs in a worker thread, so the price question may wait.
SEARCH_WAIT_S = 4.0
#: A unit priced under this is a data error (a placeholder, a price typed in
#: thousands), not a starting price -- "เริ่มต้น 0 ล้านบาท" must not be said.
MIN_PLAUSIBLE_THB = 100_000
_PAGE = 1000
_TH = timezone(timedelta(hours=7))    # the robot's clock is China time: never local
_MONTHS = ("ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
           "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.")

#: In the prompt line only, and only where search_condo_info is offered.
ROUTE = (" (ก่อนตอบราคาให้เรียก search_condo_info ด้วยคำถามราคานั้นเพื่อเช็คราคาล่าสุด "
         "ถ้าผลมี starting_prices ให้พูดตามตัวเลขในผลนั้นแทนตัวเลขนี้)")
#: The search tool's description, switch on (knowledge._declare_search).
SEARCH_CLAUSE = (" ราคาเริ่มต้นของแต่ละแบบห้อง (สตูดิโอ / 1 ห้องนอน / 2 ห้องนอน) ให้เรียกเครื่องมือนี้ด้วยคำถามราคาก่อนตอบ "
                 "ผลมีราคาล่าสุดจากระบบผังขาย")
_NOTE_HEAD = ("ราคาเริ่มต้นล่าสุดจากระบบผังขาย ใช้แทนตัวเลขราคาเริ่มต้นใน system prompt "
              "เฉพาะเมื่อลูกค้าถามราคา ห้ามเปิดเรื่องราคาเอง: ")
NO_FIGURE = ("ตอนนี้ยังยืนยันราคาเริ่มต้นกับระบบผังขายไม่ได้ ห้ามพูดตัวเลขราคาเริ่มต้น "
             "(รวมตัวเลขใน system prompt) ถูกถามราคาห้ามพูดว่าไม่มีข้อมูล ให้ส่งต่อทีมขายอย่างเป็นธรรมชาติ")


@dataclass(frozen=True)
class Quote:
    """One read of the system. `prices`: ((facts label, thai|None, foreign|None), ...)."""
    ok: bool
    prices: tuple
    at: datetime
    mono: float

    def any_figure(self) -> bool:
        return self.ok and any(thai or foreign for _label, thai, foreign in self.prices)

    def signature(self) -> tuple:
        """What a call's prompt/context carries: the figures, or "no number"."""
        return ("figures", self.prices) if self.any_figure() else ("none",)


_lock = threading.Lock()
_quote: Quote | None = None
_worker: threading.Thread | None = None
#: turnlog session id -> the signature its prompt was built with (first render
#: wins: the prompt is built once per call). Bounded: calls come one by one.
_RENDERED: "OrderedDict[str, tuple]" = OrderedDict()
_RENDERED_MAX = 64
_NOTED: set[str] = set()


def enabled() -> bool:
    return bool(getattr(settings, "live_start_prices", False))


def reset() -> None:
    """Tests (conftest) -- module state outlives a test otherwise."""
    global _quote, _worker
    with _lock:
        _quote = None
        _worker = None
        _RENDERED.clear()
        _NOTED.clear()


def _ttl(q: Quote) -> float:
    return max(float(getattr(settings, "live_start_prices_cache_s", 300.0) or 0.0), 0.0) if q.ok else FAILED_TTL_S


def _fresh(q: Quote | None, now: float) -> bool:
    return q is not None and now - q.mono < _ttl(q)


def current(wait: float = 0.0) -> Quote | None:
    """The cached read while fresh; else a refresh in a thread, waited for up
    to `wait` seconds. None = nothing fresh to say yet (still refreshing)."""
    global _worker
    asked = time.monotonic()
    with _lock:
        if _fresh(_quote, asked):
            return _quote
        worker = _worker
        if worker is None or not worker.is_alive():
            worker = threading.Thread(target=_refresh, name="live-start-prices", daemon=True)
            _worker = worker
            worker.start()
    if wait > 0:
        worker.join(wait)
    with _lock:
        q = _quote
    # a read that landed while this caller waited is its answer even with a 0 s window
    return q if q is not None and (q.mono >= asked or _fresh(q, time.monotonic())) else None


def _refresh() -> None:
    global _quote
    started = time.monotonic()
    try:
        q = Quote(True, _fetch(), datetime.now(_TH), time.monotonic())
    except Exception as exc:                          # noqa: BLE001 -- unreachable = no number
        logger.warning("live starting prices: could not read the sales system (%s: %s) -- "
                       "no starting price is said until it answers", type(exc).__name__, exc)
        q = Quote(False, (), datetime.now(_TH), time.monotonic())
    with _lock:
        _quote = q
    turnlog.record("live_prices", ok=q.ok, ms=int((time.monotonic() - started) * 1000),
                   figures=[[label, thai, foreign] for label, thai, foreign in q.prices])


def _fetch() -> tuple:
    """Every available unit of the quoted types, our project only, exclusions
    applied (units._live_get), each row through the same inventory policy as
    a card (project scope + freshness) -- one bad row = no figures at all."""
    from app.runtime_policy import prepare_inventory_card
    from app.tools import units

    if not units.live_configured():
        raise RuntimeError("the sales system link is not configured")
    names = ",".join('"%s"' % db for db, _label in TYPES)
    select = "unit_no,status,promo_price,base_price," + units._SCOPE_EMBED + ",unit_types!inner(name)"
    rows: list[dict] = []
    offset = 0
    while True:
        page = units._live_get(units._scoped({
            "select": select, "status": "eq.available", "unit_types.name": f"in.({names})",
            "order": "unit_no.asc", "limit": str(_PAGE), "offset": str(offset)}), count=True)
        rows.extend(page)
        raw = units._page_len(page)
        total = units._server_total(page)
        offset += raw
        # The server's own count decides "is this every room" (max-rows may be
        # under _PAGE); without it, a short page is the last one.
        if raw == 0 or (offset >= total if total is not None else raw < _PAGE):
            break
        if offset > 50_000:
            raise RuntimeError("the sales system kept paging")
    for row in rows:
        if row.get("status") != "available":
            raise ValueError("unexpected inventory status")
        decision = prepare_inventory_card(
            units._card_from_live(row), expected_project_id=settings.project_id,
            max_age_seconds=settings.inventory_cache_s, allow_price=False)
        if not decision.allowed:
            raise ValueError("inventory policy refused a row: " + decision.reason)
    out = []
    for db, label in TYPES:
        mine = [r for r in rows if ((r.get("unit_types") or {}).get("name")) == db]
        out.append((label, _lowest(mine, "promo_price"), _lowest(mine, "base_price")))
    return tuple(out)


def _lowest(rows: list[dict], key: str) -> int | None:
    values, odd = [], 0
    for row in rows:
        try:
            value = float(row.get(key))
        except (TypeError, ValueError):
            continue
        if value >= MIN_PLAUSIBLE_THB:
            values.append(value)
        else:
            odd += 1
    if odd:
        logger.warning("live starting prices: %d available unit(s) with %s under %d baht skipped",
                       odd, key, MIN_PLAUSIBLE_THB)
    return int(round(min(values))) if values else None


def baht(value: int) -> str:
    """The facts' own way: 2,390,000 -> "2.39 ล้านบาท" (whole 10,000s); any
    other figure in full baht -- a starting price is never rounded."""
    if value % 10_000 == 0:
        return ("%.2f" % (value / 1_000_000)).rstrip("0").rstrip(".") + " ล้านบาท"
    return f"{value:,} บาท"


def stamp(at: datetime) -> str:
    at = at.astimezone(_TH)
    return f"{at.day} {_MONTHS[at.month - 1]} {at.year} {at:%H:%M} น."


def value(q: Quote) -> str:
    """The facts line's value from one read (only called with figures)."""
    parts = []
    for label, thai, foreign in q.prices:
        if thai and foreign:
            parts.append(f"{label} เริ่มต้น {baht(thai)} (ผู้ซื้อชื่อคนไทย/นิติบุคคล) "
                         f"ชื่อต่างชาติเริ่มต้น {baht(foreign)}")
        elif thai:
            parts.append(f"{label} เริ่มต้น {baht(thai)} (ผู้ซื้อชื่อคนไทย/นิติบุคคล) "
                         "ราคาชื่อต่างชาติให้ทีมขายยืนยัน")
        elif foreign:
            parts.append(f"{label} ราคาชื่อคนไทยให้ทีมขายยืนยัน ชื่อต่างชาติเริ่มต้น {baht(foreign)}")
        else:
            parts.append(f"{label} ราคาให้ทีมขายยืนยัน ห้ามพูดตัวเลขเอง")
    return (" · ".join(parts)
            + f" — ราคาห้องที่ยังว่างจากระบบผังขาย ณ {stamp(q.at)} เปลี่ยนตามห้องที่เหลือ")


def _search_offered() -> bool:
    groups = settings.enabled_tool_groups()
    return groups is None or "knowledge" in groups


def _remember(signature: tuple) -> None:
    sid = turnlog.session_id.get()
    if not sid:
        return
    with _lock:
        if sid not in _RENDERED:
            _RENDERED[sid] = signature
            while len(_RENDERED) > _RENDERED_MAX:
                old, _sig = _RENDERED.popitem(last=False)
                _NOTED.discard(old)


def prompt_value(wait: float = RENDER_WAIT_S) -> str | None:
    """The approved "ราคาเริ่มต้น" line's value for the prompt being built
    now, or None = render it as a blank (the facts' hand-off line). Remembers
    what this call's prompt says, for `call_note`."""
    q = current(wait)
    _remember(q.signature() if q is not None else ("none",))
    if q is None or not q.any_figure():
        return None
    return value(q) + (ROUTE if _search_offered() else "")


def search_note(wait: float = SEARCH_WAIT_S) -> str:
    """`starting_prices` for search_condo_info's price branch: read now."""
    q = current(wait)
    if q is None or not q.any_figure():
        return NO_FIGURE
    return _NOTE_HEAD + value(q)


def call_note() -> str | None:
    """`starting_prices` beside a tool result, when this call's prompt no
    longer says what the system says (or the system cannot be read now). None
    = nothing to add: same figures, not a call with a live price line, or a
    refresh still on its way (never waited for here: the event loop)."""
    if not enabled():
        return None
    sid = turnlog.session_id.get()
    if not sid:
        return None
    with _lock:
        rendered = _RENDERED.get(sid)
    if rendered is None:
        return None
    q = current(0.0)
    if q is None or q.signature() == rendered:
        return None
    note = _NOTE_HEAD + value(q) if q.any_figure() else NO_FIGURE
    with _lock:
        first = sid not in _NOTED
        _NOTED.add(sid)
    if first:
        turnlog.record("live_prices_note", figures=q.any_figure())
    return note

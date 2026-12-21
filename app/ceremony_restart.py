""""เริ่มต้นใหม่" on the ceremony's cards page (owner 27 Nov 2026, the first rehearsal: "จะกดซ้อมอีกรอบไม่ได้ แก้ด้วย", then
"ให้เอเจนท์ไปทำปุ่ม เริ่มต้นใหม่").

After one whole run the order was `finished` (its last step, the hand-over, done) and no card took a press. The reset that
existed -- POST /ceremony/order/reset, event_order.reset_order -- sat behind a small "เริ่มลำดับใหม่…" link in the end
banner that opened a <details> the cards view hides (`body.cards-folded #orderTools`): nobody found it, and it did not do
all of a new round either -- card 2 stayed paused "closing" after the thank-you line, and the next card-2 press RESUMED it
(ceremony_follow.start: on + same call + paused = resume) with the last round's jokes told, its auto-skipped lines and the
thank-you's "talk on after it" still in memory.

POST /ceremony/restart (app/event_control_server.py) is the whole of it, and BOOKKEEPING ONLY: nothing moves, nothing is
switched, played, opened or closed. Refused while anything of hers moves or runs (`refusal`). What it clears, and what it
must never touch, is decided per piece (`_reset_round` and the module notes below); what staff must still do before card 1
comes back as Thai lines (`todo_th`), built from the very /ceremony/state pieces the page already shows -- no new probe.

Never reset here (facts about the room and the robot, not about a round):
  * the box latch (app/event_box.py): single use, and only staff can say she is in the box -- after the reset card 1's
    tile takes the in-box tick as its first tap again (the tick's mark is gone with the order);
  * the board's pose, the dock pose, card 1's map check (app/card1_ready.py: its readings pause while she is known out of
    the box and come back once the tick re-arms; the press measures again anyway);
  * the lights, the curtains, the big screen's link, the globe laptop (app/globe_clip.py: card 3's arrival readies it),
    what the hall screen shows (app/face_mirror.py), the screen's debut (app/ceremony_reveal.py: a second start takes the
    old one down), the walk's music files (app/catwalk_music.py: files only -- the walk's music still PLAYING is turned
    off since 30 Nov: card 1's `hand_after_out` leaves it on with no card to end it, event_tour.walk_music_left_off);
  * the red stops' count (event_order.STATE["stops"]: card 1's two halves compare two readings of it, never its value).
Nothing to reset (each is per line or time-bound, and a new round's marks are newer): event_cues' `last` / `said_log`,
ceremony_extra's cache.
"""
from __future__ import annotations

import contextlib
import logging
import time

from app import turnlog

logger = logging.getLogger("condo_voice.ceremony_restart")

#: The reasons this module adds to event_host.CEREMONY_HOME_BUSY_TH's (the walk home's own keys, read from its table),
#: and its own "unknown" (the walk home's speaks of the walk home).
BUSY_TH = {
    "drive": "มีคนบังคับหุ่นเองอยู่ (จอย) — ปล่อยจอยก่อน",
    "box": "การ์ด 1 กำลังพาหุ่นออกจากกล่อง — รอให้จบหรือกดหยุดก่อน",
    "cue": "Emma กำลังพูดบทอยู่ — รอให้พูดจบหรือกดหยุดก่อน",
    "moving": "หุ่นกำลังเดินหรือทำท่าอยู่ — รอให้จบหรือกดหยุดก่อน",
    "answering": "Emma กำลังตอบอยู่ — รอให้ตอบจบก่อน",
    "film": "หนังกำลังเล่นบนจอใหญ่ — กด 'หยุดคลิป' ก่อน",
    "unknown": "อ่านสถานะหุ่นไม่ได้ — ลองกดใหม่อีกครั้ง",
}
ORDER_FAILED_TH = "ล้างลำดับพิธีไม่สำเร็จ — ลองกดอีกครั้ง (ส่วนอื่นล้างแล้ว)"
_ASK = object()
#: The last restart done (its `at`): /ceremony/state reads its to-do lines again on every poll while the page shows them.
LAST: dict = {"at": None}
#: ...for this long after the press (the page drops them at the next press anyway; review 27 Nov evening: never cleared,
#: every poll of the day read the robot's state for lines no page showed any more).
LAST_KEEP_S = 2 * 3600.0


def refusal() -> dict | None:
    """Why "เริ่มต้นใหม่" may not go now -- {"ok": False, "error": "busy", "busy": <key>, "error_th"} -- or None.

    The walk home's gate first (event_host._ceremony_home_busy, "nothing of the ceremony moves or is about to": a walk, card
    1's run, a press of the order on its way, a running mark, the pageant's hand, a line still heard, a reveal being
    started, an arm gesture up), then what it does not ask: someone driving her by hand, a press of the walk out of the box
    under way, a ceremony line pressed outside the order or still entering, a joke's punchline waiting to follow, a body
    moving that the app reports. Synchronous, and asked BEFORE the press's own `_back_to_script`: inside it this press's
    own script press would read as "a press on its way". A probe that raises refuses ("unknown")."""
    busy = None
    try:
        from app import event_host

        busy = event_host._ceremony_home_busy()
        if busy is None:
            busy = _more_busy()
    except Exception:                                    # noqa: BLE001 -- unknown = refused: not the default
        logger.exception("ceremony restart: the state could not be read")
        busy = "unknown"
    if busy is None:
        return None
    from app import event_host

    # (the reason alone, as every refusal of the order: the page says "เริ่มต้นใหม่ ไม่ได้: " before it)
    why = BUSY_TH.get(busy) or event_host.CEREMONY_HOME_BUSY_TH.get(busy) or BUSY_TH["unknown"]
    return {"ok": False, "error": "busy", "busy": busy, "error_th": why}


def _more_busy() -> str | None:
    from app import event_box, event_order

    try:
        from app import event_drive

        if event_drive.active():
            return "drive"
    except ImportError:                                  # (no hand drive on this machine)
        pass
    if event_box.pending():
        return "box"
    from app import event_clips

    if event_clips.active():
        return "film"                                    # (a new round under a film still on the hall screen: stop it first)
    if event_order._line_busy():
        return "cue"                                     # event_cues' runs, a press still entering, her voice of a line
    chain = event_order.STATE.get("chain") or {}
    task = chain.get("task")
    if chain.get("state") == "waiting" and task is not None and not task.done():
        return "cue"                                     # a joke's punchline still to follow by itself
    # (focus / robot_face_link themselves, not event_host.robot_moving(): that one reads a failing probe as "still" --
    # review 27 Nov -- here a probe that raises refuses, as `refusal` says)
    from app import focus, robot_face_link

    if focus._robot_moving() or robot_face_link.server_walking():
        return "moving"
    # her own live reply (card 2's or "ตอบสด"'s): the restart closes the window and the rest of her sentence would be cut
    # (review 27 Nov) -- the probe card 2's own gate uses (ceremony_follow._gate_why "answering")
    from app import ceremony, event_cues

    session = ceremony.active_session()
    provider = getattr(session, "provider", None) if session is not None else None
    if provider is not None and event_cues._asks(provider, "model_streaming"):
        return "answering"
    return None


async def restart(*, refused=_ASK) -> dict:
    """The press. `refused`: the endpoint's own `refusal()`, asked before its `_back_to_script` (see there); not given =
    asked here. Refused = nothing touched. Else every piece of a round is cleared at once (`_reset_round`, synchronous:
    nothing between the gate and the reset yields to another press). `at` = the server's clock of it (the page keeps its
    to-do lines until something of the order is pressed after this)."""
    if refused is _ASK:
        refused = refusal()
    if refused is not None:
        turnlog.record("ceremony_restart", ok=False, busy=refused.get("busy"))
        return refused
    done = _reset_round()
    if done.get("order") is False:
        # (the order itself could not be cleared: no new round -- said, and pressed again; the other pieces are cleared)
        turnlog.record("ceremony_restart", ok=False, busy="order_failed", **done)
        return {"ok": False, "error": "order_failed", "error_th": ORDER_FAILED_TH, "reset": done}
    turnlog.record("ceremony_restart", ok=True, **done)
    LAST["at"] = time.time()
    return {"ok": True, "restarted": True, "at": LAST["at"], "reset": done}


def _reset_round() -> dict:
    """Clear what one run of the ceremony leaves behind that would block or change the next. Each piece on its own (one
    that raises does not keep the rest from clearing); what was found is said back ({"follow": "off" | "on" | "paused:<why>",
    ...})."""
    from app import ceremony_follow, event_host, event_order, event_tour

    done: dict = {}
    # card 2 (app/ceremony_follow.py): OFF and cleared, so its next press is a fresh start() -- never resume(), which kept
    # the last round's memory (jokes told, auto-skipped lines, "talk on after the thank-you", the host's last words).
    # Its "closing" pause after the thank-you is what left the rehearsal's card 2 deaf.
    try:
        st = ceremony_follow.STATE
        done["follow"] = ("paused:%s" % st.get("paused")) if st.get("on") and st.get("paused") else (
            "on" if st.get("on") else "off")
        if st.get("on"):
            ceremony_follow.stop("restart")
        ceremony_follow.reset()
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony restart: card 2")
        done["follow"] = "error"
    # the order (app/event_order.py reset_order): every mark and `last` gone, the kept copy too, an order live window
    # closed -- the old "เริ่มลำดับใหม่". Its `gen` moves on: a lights confirm, a joke's watcher or card 2's opener still
    # waiting from the last round finds a fresh order and presses nothing.
    # (its own try, as every piece: review 27 Nov -- raising here left the rest uncleared and gave the page a 500)
    try:
        event_order.reset_order()
        done["order"] = True
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony restart: the order")
        done["order"] = False
    # ...and its per-round marks keyed by that gen (dead after it already; cleared so nothing reads an old round's)
    event_order.LIGHTS_RAN.clear()
    event_order.CURTAINS_RAN.clear()
    event_order.STATE.pop("opener_gen", None)
    # card 1's last press as the page shows it (event_tour.view: the opening's steps, "ทำต่อเอง" buttons of the last round)
    # and its note on disk (tour.json: read back after a server restart as the last round, "restarted"). Never while it
    # runs: `refusal` asks event_tour.active() first. Its curtain's "failed, the next press goes without it" mark too.
    try:
        event_tour.reset()
        with contextlib.suppress(OSError):
            event_tour._path().unlink(missing_ok=True)
        event_tour._CURTAIN["failed_at"] = None
        done["card1_view"] = True
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony restart: card 1's last round")
        done["card1_view"] = False
    # the walk's music card 1's `hand_after_out` leaves on under the gamepad's drive (owner 30 Nov via 3c): no card owns it
    # after that end -- a new round starts silent. Nothing on = nothing sent.
    done["walk_music_off"] = event_tour.walk_music_left_off("restart")
    # card 3's invitation at the counter ("the meet was done, on to the globe": it clears itself after any walk anyway)
    try:
        event_host._MEET_DONE.clear()
        done["card3_meet"] = True
    except Exception:                                    # noqa: BLE001
        logger.exception("ceremony restart: card 3's meet")
        done["card3_meet"] = False
    return done


# ---- what staff still do before card 1 ------------------------------------------------------------------------------

APP_TH = "เปิดแอป Emma Ceremony บนหุ่น — ปุ่มในแถบสีเหลืองด้านบน (แตะสองครั้ง) หรือเปิดเองที่หุ่น"
OFF_DOCK_TH = ("หุ่นยังไม่อยู่บนแท่นในกล่อง — เปิดประตูกล่องและเคลียร์ทางหน้ากล่องก่อน แล้วกด 'กลับแท่น' ล่างจอ "
               "(แตะสองครั้ง: หุ่นเดินเข้าแท่นในกล่องเอง) หรือเข็นเข้ากล่อง")
BOX_UNSURE_TH = "อ่านบอร์ดเดินไม่ได้ — ดูเองว่าหุ่นอยู่ในกล่อง บนแท่น หันออกทางประตู"
LOST_TH = "หุ่นไม่แน่ใจตำแหน่ง (Q %s) — เข็นเข้าแท่นแล้วกด 'ตั้งตำแหน่งที่แท่น'"
PLACE_TH = "การ์ด 1 ยังกดไม่ได้: %s"
TICK_TH = "ยังยืนยันว่าหุ่นอยู่ในกล่องไม่ได้: %s"
SCREEN_TH = "จอใหญ่ยังไม่เชื่อม — การ์ด 1 จะไม่มีจอเปิดตัว · เปิดหน้าจอใหญ่บนเครื่องจอ จนแถว 'จอใหญ่' ในสถานะเป็นสีเขียว"
SCREEN_OPEN_TH = " (หรือกด 'เปิดจอใหญ่' ในสถานะ)"
DEBUT_TH = "จอเปิดตัวยังไม่พร้อม: %s"
LIGHTS_TH = ("ไฟล็อบบี้ยังดับจากรอบก่อน — ถ้าต้องการให้สว่างระหว่างรอ กด 'เปิดไฟทั้งหมด' ในสถานะ (แตะสองครั้ง) · "
             "การ์ด 1 ดับไฟเองอีกครั้ง")
CARD_ONE_TH = "เมื่อพร้อม: แตะการ์ด 1 สองครั้ง — ยืนยันว่าหุ่นอยู่ในกล่อง แล้วการ์ด 1 เริ่มทันที"
NO_CARD_ONE_TH = "ลำดับกลับไปขั้นแรกแล้ว — กดตามลำดับได้เลย"


def _card_one(order: dict | None) -> tuple[dict | None, dict | None]:
    """(the in-box tick, the opening) of the order snapshot -- found by what they are, as the page finds them."""
    tick = opening = None
    for sc in (order or {}).get("scenes") or []:
        for st in sc.get("steps") or []:
            if tick is None and st.get("in_box"):
                tick = st
            if opening is None and st.get("do") == "opening":
                opening = st
    return tick, opening


def todo_th(state: dict) -> list[str]:
    """What staff still do before card 1, in Thai, from /ceremony/state's own pieces as the page reads them: `mode`
    (the ceremony app), `walk.health` (on the dock or not, Q), the order's card 1 (the tick's readiness, the opening's
    `place_th` -- card1_ready, the card's own gate), `screen_link` (connected, the debut), `lights`. The last line is
    always how card 1 starts. Never raises: a piece it cannot read says nothing."""
    out: list[str] = []
    try:
        if (state.get("mode") or {}).get("ceremony_app") is False:
            out.append(APP_TH)
        tick, opening = _card_one(state.get("order"))
        h = (state.get("walk") or {}).get("health") or {}
        if opening is not None or tick is not None:
            # in the box = on its dock (the dock is in the box): the page's own rule (standsOffDock) on the board's word.
            # Not on it is no refusal of card 1 (card1_ready gates on Q and the lidar's fit) -- the box is where she starts.
            if h.get("known") and h.get("board"):
                if h.get("docking") and h.get("docking") != "on_dock":
                    out.append(OFF_DOCK_TH)
            else:
                out.append(BOX_UNSURE_TH)
            place = ((opening or {}).get("opening") or {}).get("place_th")
            if place:
                out.append(PLACE_TH % place)             # its own words say what to do (the dock pose when the pose is bad)
            elif h.get("lost"):
                out.append(LOST_TH % h.get("q"))
            if tick is not None and not tick.get("ready") and tick.get("why_th"):
                out.append(TICK_TH % tick["why_th"])     # (partly out of the box: out first)
        link = state.get("screen_link")
        if isinstance(link, dict):
            if not link.get("connected"):
                out.append(SCREEN_TH + (SCREEN_OPEN_TH if link.get("can_open") and link.get("staff_open") else ""))
            else:
                debut = link.get("debut") or {}
                if debut and not debut.get("ok") and debut.get("why_th"):
                    out.append(DEBUT_TH % debut["why_th"])
        switches = (state.get("lights") or {}).get("switches") or []
        if any(isinstance(w, dict) and w.get("state") == "off" for w in switches):
            out.append(LIGHTS_TH)
        out.append(CARD_ONE_TH if opening is not None or tick is not None else NO_CARD_ONE_TH)
    except Exception:                                    # noqa: BLE001 -- the reset is done; the lines are help
        logger.exception("ceremony restart: the to-do lines")
        out.append(CARD_ONE_TH)
    return out

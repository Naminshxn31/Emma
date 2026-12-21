"""Card 1's whole opening in one press: the debut, the counter, the guests and back (owner 23 Nov 2026).

Owner, 23 Nov 2026: "การ์ดแรก ให้หุ่นเปิดตัวตามที่ซ้อมไว้แล้วก็พูดทักทายกับท่านางงาม จากนั้นไปหน้าเคาน์เตอร์แล้วจับมือมิกิ
แล้วหันหลัง ไปจับมือกับแขกสักสามจุดใกล้ๆตรงนั้น แล้วก็กลับมา ไม่ต้องให้หุ่นขยับหัวนะ แล้วก็กลับมาหน้าเคาน์เตอร์เพื่อคุยกับ
คุณมิกิ" -- ONE press of card 1 does all of it; staff stop it only when something is wrong. The talk with Khun Miki
after it is the ceremony's (the Emma Ceremony app), not this.

What one press does (a scene's `tour` in the event file, EVENT_TOUR on -- robot.env):
1. the scene itself (event_host.start_scene): since 23 Nov (owner: "หุ่นอยู่ในกล่อง ... เดินออกมาก่อน จึงค่อยยกมือ") the
   debut walks out of the box with the arms down, and only out and still raises the pageant and says the recorded
   line (the scene's `walk_out_of_box`); not out = no wave and no tour;
2. once that walk ARRIVED and its line and wave are over: a walk to the counter (`counter`: card 2's
   beside_host) and the handshake there (Khun Miki) -- by the tour's `via` points when it names some (owner 24 Nov: "จุดที่
   ออกตัวไปจุดแรกให้ตั้งฉากนะ ไปยืนแนวนั้นแล้วก็ค่อยหันขวา": straight on out of the box to the line of Khun Miki's spot,
   stop, turn right, straight up that line);
3. for every guest spot in `guests` (marked beforehand: a robot pose facing where that guest stands), one after
   another: a walk there, the handshake;
4. a walk back to the counter (its spot faces the counter: Khun Miki) -- or to the tour's `end` spot when it names one
   that is marked (owner 24 Nov: "สุดท้ายก็เดินมาข้างคุณมิกิที่เคาร์เตอร์", a place of its own). No handshake.
Nothing is said at a handshake, except a spot the tour gives a recorded line (`lines`; owner 24 Nov: "จับมือแล้วหุ่นก็พูดว่า
hello ka khun miki"): it plays as the hand goes out, and the next walk waits for her voice. Each handshake
is waited out -- the app's own `done` for it, after its slow lowering and group 99 -- before the next walk, whose
own arm rest (event_walk._arm_rested) is asked as for every walk. A leg whose first point lies behind her (more
than TURN_FIRST_DEG off her heading: the counter -> the first guest, the last guest -> the counter) starts with a
watched slow turn on the spot (board_walk `turn` + `w_spin`, card 3's rule of 22 Nov: the lidar sees nothing
behind her, and the board's own MoveTo would turn her round at its own speed).

A guest spot not recorded = no round of the marked spots (never a walk to a spot nobody measured, never a round with a
gap in it): instead ONE guest card 3's way, when the tour names its `walk_up` spot (owner 23 Nov: "ส่วนจุดแขกตอนนี้ให้
หุ่นหันหลังแล้วเดินไปตรงๆก็เจอคนแล้วทักทายได้ไหม") -- guest_front's own steps: turned round slowly at the counter, straight
ahead slowly up to whoever stands there (board_walk `forward` + `meet_m`), the hand only to someone met (board_walk's
`@@ met`; nobody within its metres = no hand), then back to the counter facing it. No `walk_up`: she stays at the
counter after Khun Miki's hand. A counter not recorded = the debut alone. The staff page says which before the
press (`planned`, event_host.snapshot).

It ends -- for good: nothing carries it on by itself, a restart included -- at the first of: a person's stop
(the red button, a voice "หยุด", the desk's: event_walk.stops()), another press (a scene, a spot, home, the dock:
event_host STATE["seq"]), a walk it did not start, the robot face
gone (event_walk.FACE_GRACE_S), the app's stop latch (B), the Emma Ceremony app, EVENT_TOUR turned off, a leg
refused or not arriving (its own dead man's switches end it first), a handshake refused / failed / stopped / never
answered, a server restart (tour.json: the page says where it was cut). Not the staff page going quiet (owner 27 Nov:
walks finish with no Wi-Fi -- a pressed card walks on, event_walk.Run.pressed). The card says which step it was on and
what is left; staff finish by hand with the "สั่งเอง ทีละอย่าง" card (a walk to a spot, the handshake).

While it runs -- from the press to its end -- her head is still (owner: "ไม่ต้องให้หุ่นขยับหัวนะ"): head_follow
sends no look at all (its face loop, its look down, its lidar look, its walk scan and a face approach's hint all
go through it), the camera's greetings wait (their handshake is group 6, which turns the head too), her talking
arm keeps off (speech_gestures), and a voice's gesture or handshake is refused busy -- the tour's own handshake is
staff's press (robot_body.staff_request). The pageant's own head sway on the debut is the app's (Pageant.java).

Two owners, one card (owner 23 Nov: "ช่วงพิธีอยู่แอปพิธีทั้งหมด"): the Event page's card 1 (`pressed` / `debut_ended`, owned
by event_host's press), and the ceremony's opening step (`begin_ceremony`, owned by app/event_order.py's press of an
`opening` step in the Emma Ceremony app -- with the room screen's debut first (its build, black, the hit; the owner
took the countdown out on 23 Nov evening) and the walk out of the box on its
hit; see the section below). The same steps after the debut, the same holds, the same ends.
Never run on the robot yet.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import re
import time
from pathlib import Path

from app import event_walk, turnlog
from app.config import settings

logger = logging.getLogger("condo_voice.event_tour")

#: A leg whose first point lies more than this off her heading starts with a watched slow turn to face it: the
#: point is behind her, outside the lidar's arc (-101..+108 deg, scripts/floor_sim.py), and the board's MoveTo would
#: turn her round itself. Not 90: a guest beside the last one is ~90 deg off, and pose noise flipped that leg between
#: the board's turn and ours run to run in the simulator.
TURN_FIRST_DEG = 100.0
#: That turn's rate (rad/s): card 3's (guest_front, 22 Nov), inside board_walk's TURN_W_SPIN_MIN..MAX.
TURN_W_SPIN = 0.3
#: A first point nearer than this: no turn of ours -- the board's own last turn to the spot's heading.
TURN_MIN_M = 0.30
#: Card 1's guests by name (owner 25 Nov ~10:50, the scan booth: "ให้ไปทักโดยพูดชื่อเขา ... ถ้าไม่เวิร์คก็ทักปกติ"): from
#: her arrival at a guest, how long the camera may take to name that guest (facewatch.named_since: a booth guest, every
#: naming rule, >= 2 frames, nobody else). Not named in that time = the handshake in silence, as ever.
NAME_LOOK_S = 3.0
#: What a guest's name may be before it goes into the model's instruction (it was typed at the booth): letters (any
#: script, with their marks), spaces and . ' - only, this long at most.
NAME_MAX_CHARS = 40
#: A tour spot nearer than this to where she stands is a turn on the spot to its heading, no glide (owner 25 Nov
#: ~10:30: the guests in an arc round one spot, "ไปจุดตรงกลางแล้วหมุน"): a glide to a point a few cm away turns to face
#: THAT point first -- any heading -- and then to the spot's. Its rate: quicker than the watched turn behind her
#: (TURN_W_SPIN), inside board_walk's TURN_W_SPIN_MIN..MAX; the turn checks the arms' room first (turn_sweep_gap).
TURN_ONLY_M = 0.15
#: ...its rate (rad/s), as the step asks it of board_walk's look turn (owner 26 Nov: "เพิ่มความไวด้วยมันช้าไปหน่อย"; it went
#: at board_walk.GLIDE_W_SPIN, 0.5, until then). 0.6 is NEW on this robot: the guests stand in FRONT of these turns, where
#: the lidar looks every tick (the turn holds while someone stands in the arms' way).
#: ONLY the round's guest legs ask it (`tour_leg_steps`, a `planned` walk step marked `guest`; review 26 Nov): every other
#: walk to a spot she already stands at -- the meet at Khun Miki's, the staff's spot list, the roam -- turns on the spot
#: at board_walk's own GLIDE_W_SPIN (no `w_spin` on the step), as it did before 26 Nov: nothing says who stands round
#: her there.
TURN_ONLY_W_SPIN = 0.6
#: The same for a leg of the round (`glide`): what the glide itself counts as "there" (board_walk GLIDE_SHORT_OK_M) --
#: guest 2 stands in her way up to the middle spot and holds her 0.12-0.32 m short of it (review 25 Nov ~11:20).
TURN_ONLY_ROUND_M = 0.35
#: A walk that ENDS IN THE HANDSHAKE at a spot with `head_on_m` (the event file's beside_host: Khun Miki's counter) comes
#: the last of the way straight in (owner 23 Nov, after card 1 ran on the robot: "ตอนเดินปรับเป็นเดินให้ไกลกว่าโต๊ะเคาน์เตอร์
#: แล้วค่อยเดินเข้ามาจับมือกับคุณมิกิ" -- that run went from the dock's approach point north along the counter's front
#: and turned to the table on the spot, (-8.57, -4.26) -1 deg): first to a point `head_on_m` back from where the spot
#: leaves her, along its heading and already facing it, then the spot's own last point straight ahead -- people see
#: her walk up to him head-on. Computed from the spot's end, so a pose recorded at the robot keeps it. Never past this.
HEAD_ON_MAX_M = 2.0
#: A turn of ours larger than this is two turns of half, the same way round (23 Nov, the simulator): at ~180 deg
#: the shorter way flips with a tenth of a degree of pose noise, and board_walk's turn (robot_lanes.turn_command)
#: stops each time the error changes sign ("past it: stop first") -- the reception -> the multimedia door from her
#: recorded pose (exactly 180 deg) dithered for 10 s and ran out of its 20 s in 5 of 20 runs. Each half is ~90 deg:
#: one way only, and each its own 20 s.
TURN_SPLIT_DEG = 150.0
#: A tour's `via`: at most this many points, each [x, y, heading]: she stops there, turns to the heading, then goes on.
VIA_MAX = 3
#: ... and the first of them within this of the way she stands when the walk sets out, or it is left out.
VIA_AHEAD_DEG = 25.0
#: A tour's `glide` (owner 24 Nov, after the first whole round: "การเดินเข้าไปแต่ละจุดช้า เหมือนต้องวัดหรืออะไร ทำให้เนียบเลย"):
#: its walks after the debut are board_walk's `glide` steps -- our own straight lines and turns -- at this speed (m/s)
#: instead of the board's MoveTo and its hunting arrivals. Kept within these (0.50 -> 0.60 on 26 Nov, with board_walk's
#: GLIDE_SPEED_MAX: "เพิ่มความไวด้วยมันช้าไปหน่อย").
GLIDE_MIN, GLIDE_MAX = 0.15, 0.60
#: The round's last walk: stopped this near its point by something ahead is there (board_walk GLIDE_SHORT_MAX_M).
END_SHORT_OK_M = 0.6
#: The turn toward the guests before the wave (scene `wave_face`): its cruise rate, rad/s (card 3's turns beside people).
WAVE_TURN_W = 0.3
#: The music's way down (the hall page's duck, ~0.4 s) before her line starts.
DUCK_LEAD_S = 0.4


async def _corner_ahead(sc: dict):
    """(x, y, face, speed) of the tour's corner when the debut waves there (`wave_at_via`, owner 25 Nov ~03:10) and it lies
    ahead of where she stands in the box (read before the walk out: that heading is also the first leg's `via_heading`)
    -- or None: no `wave_at_via`, no tour (EVENT_TOUR off, no counter), no corner, not ahead (the box moved), no pose."""
    face = sc.get("wave_face")
    if not sc.get("wave_at_via") or not settings.event_tour or not isinstance(face, (int, float)) or isinstance(face, bool):
        return None                                      # (no pose read for a scene with no corner to ask about)
    from app import event_host

    spots = (event_host.load() or {}).get("spots") or {}
    at = await _where()
    note: dict = {}
    corner = corner_of(sc, spots, at, note)
    if corner is not None:
        STATE["via_heading"] = at[2]
        if note:
            # how far the owner's corner lay off the line she walks out on, and whether it was moved onto it
            turnlog.record("event_tour", phase="corner_line", aside_m=note["aside_m"], moved=note["moved"])
            logger.info("event tour: the corner lies %.3f m off the box's line (heading %.1f) -- %s", note["aside_m"],
                        float(at[2]), "moved onto it" if note["moved"] else "kept where the owner put it")
    return corner


#: The owner's corner (the tour's `via`, 24 Nov: "เดินตรงต่อตามแนวออกจากกล่อง ... จนตรงแนวของจุดจับมือคุณมิกิ") was worked out
#: from the dock at 167 deg (23 Nov); the box is put down again every night (163 / 172 / 174 deg since), and the walk out
#: rolls on into the corner's glide only with the corner within board_walk's GLIDE_ALIGN_DEG (6 deg) of her heading at
#: the box's mouth (`roll_anchor`) -- 6-10 deg off, she stopped at the mouth and turned on the spot (the simulator, crowd
#: review 26 Nov). So a corner within this of the line she walks out on (from where she stands in the box, along her
#: heading) is moved square onto that line: that far at most, logged with how far (`corner_line`). Further = the owner's
#: point as it is -- a box put down that far off is a corner to look at, not to move. 0.20 since 26 Nov ~03:00 (the
#: ceremony rehearsal in floor_sim, 10 seeds): the 173.9 deg box of 00:57 put the corner 0.168 m off the line -- at 0.15
#: not moved, no roll (20.8 s out + corner); at 0.20 moved to (-9.388, -6.517), rolls 10/10 (18.4 s), the nearest solid
#: 1.74 m from it, the arms at her turns there >= 1.17 m, the pageant arm >= 1.52 m (16 Nov furniture + the counter).
CORNER_ONTO_LINE_M = 0.20


def corner_onto_line(corner, at) -> tuple[float, float, float | None, bool]:
    """(x, y, aside m, moved): `corner` (x, y, ...) square onto the line from `at` (x, y, heading deg) along its heading
    when it lies ahead and within CORNER_ONTO_LINE_M of it -- else as it is. `aside`: how far off the line it lay
    (None: no heading to have a line)."""
    cx, cy = float(corner[0]), float(corner[1])
    if at is None or at[2] is None:
        return cx, cy, None, False
    h = math.radians(float(at[2]))
    ux, uy = math.cos(h), math.sin(h)
    dx, dy = cx - float(at[0]), cy - float(at[1])
    along, aside = dx * ux + dy * uy, -dx * uy + dy * ux
    if along <= 0.0 or abs(aside) > CORNER_ONTO_LINE_M:
        return cx, cy, abs(aside), False
    return float(at[0]) + along * ux, float(at[1]) + along * uy, abs(aside), True


def corner_of(sc: dict, spots: dict, at, note: dict | None = None) -> tuple | None:
    """`_corner_ahead` from `at` = (x, y, heading deg) where she stands in the box, pure: (x, y, face, speed) or None.
    scripts/floor_sim.py `ceremony` builds the walk out with it (26 Nov: the rehearsal walks what the server sends).
    The corner is moved onto her line when it lies that near it (`corner_onto_line`); `note` (a dict) gets `aside_m` and
    `moved` then."""
    face = sc.get("wave_face")
    if not sc.get("wave_at_via") or not settings.event_tour or not isinstance(face, (int, float)) or isinstance(face, bool):
        return None
    from app import event_host

    tour = parse(sc.get("tour"), spots) or {}
    via = tour.get("via") if tour.get("counter") else None
    if not via or at is None or not via_ahead(via, at):
        return None
    x, y, aside, moved = corner_onto_line(via[0], at)
    if note is not None and aside is not None:
        note.update(aside_m=round(aside, 3), moved=moved)
    return x, y, float(face), float(tour.get("glide") or event_host.DEFAULT_SPEED)


def walk_out_steps(steps: list[dict], corner: tuple | None) -> list[dict]:
    """The ceremony's walk out of the box (`_ceremony_run`): `steps` (event_host.debut_walk's) and, with a `corner`
    (`corner_of`), the glide on to it with the turn to the guests at its end -- ONE walker (owner 25 Nov ~04:25). Pure:
    scripts/floor_sim.py `ceremony` walks the same."""
    out = list(steps)
    if corner is not None:
        out.append({"glide": [[corner[0], corner[1]]], "face": corner[2], "speed": corner[3],
                    "label": "ไปมุมแล้วหันหาแขก", "after_box": True})
    return out
#: The catwalk music is off this long before Khun Miki's hand goes up (owner 24 Nov: "ตอนยกมือก็ดับเพลงก่อน").
HAND_AFTER_MUSIC_S = 0.8
#: Her recorded line first, the arm this long after it (owner 27 Nov after the rehearsal: "มือทำก่อนเสียง" -- with the line
#: started on the app's "started", Khun Miki's hand was seen out before "Hello, Khun Miki!": the vendor's hand moves at once,
#: her voice comes through the face page's audio). Khun Miki's handshake here, card 3's invitation (event_host._meet_gesture).
#: A guess to tune at the next rehearsal: more = the hand later. Counted from her FIRST WORD out (`hand_after_line`; review
#: 27 Nov: it used to count from the line's task being made -- the recording read and hashed, her voice and the
#: announcement lock waited for -- so a slow start had the hand out before the voice again). 0 = no wait at all.
HAND_AFTER_LINE_S = 0.8
#: ...that first word waited for this long at most: a line held up (her reply still on, the lock) does not hold the hand
#: for ever -- the hand goes, the line comes when it can.
LINE_START_CAP_S = 3.0
#: The app refuses any gesture this long after the last one ENDED (BodyController `lastEnd`, BodyGestures.COOLDOWN_MS 3000,
#: from the end of its rest-return = its done / stopped / failed status). With the wave on the walk (29 Nov) the wave's
#: hand comes down right at Khun Miki: "Hello, Khun Miki!" went out, the handshake was refused `cooldown` 1-3 times and
#: the hand came 2-3 s after the line (16:19, 16:43; owner: "เหมือนจะพูดก่อนแขนจะยกมาจับมือ"). A line before a hand waits
#: out what is left of it FIRST, so the hand still comes HAND_AFTER_LINE_S after her first word (`arm_cooldown_left`).
APP_COOLDOWN_S = 3.0
#: ...plus this: the status reaches the server a little after the app stamped its end (the link, the loop).
APP_COOLDOWN_MARGIN_S = 0.3


def arm_cooldown_left() -> float:
    """Seconds left of the app's gesture cooldown, from the last arm status the server got (robot_body.STATE): its end
    (done / stopped / failed) + APP_COOLDOWN_S + APP_COOLDOWN_MARGIN_S - now. 0 when the last status is no end (a pageant
    taken as down without its "done" -- the handshake's own retry is what is left then) or long past."""
    from app import robot_body

    st = robot_body.STATE
    if st.get("state") not in ("done", "stopped", "failed") or not st.get("at"):
        return 0.0
    return max(0.0, float(st["at"]) + APP_COOLDOWN_S + APP_COOLDOWN_MARGIN_S - time.time())


async def hand_after_line(first, why_not) -> str | None:
    """Before the hand that follows her line: `first()` -- True once her first word is out (event_cues.play_line answers
    then: "once her first word is out, or why not"), False when the line will not come, None while not known -- waited
    for (LINE_START_CAP_S at most), then HAND_AFTER_LINE_S more from that word; no line = no wait. `why_not()` is asked
    all along: a why = stop, returned. None = the hand may go."""
    if HAND_AFTER_LINE_S <= 0:
        return None
    cap = time.monotonic() + LINE_START_CAP_S
    while first() is None and time.monotonic() < cap:
        why = why_not()
        if why is not None:
            return why
        await asyncio.sleep(0.05)
    if first():
        lead_till = time.monotonic() + HAND_AFTER_LINE_S
        while time.monotonic() < lead_till:
            why = why_not()
            if why is not None:
                return why
            await asyncio.sleep(0.05)
    return None


def first_word(task: "asyncio.Task | None"):
    """`hand_after_line`'s `first` for a task that answers once her first word is out (a bool: said or not)."""
    if task is None:
        return False
    if not task.done():
        return None
    if task.cancelled() or task.exception() is not None:
        return False
    return bool(task.result())
#: A handshake the app says is over within this of its start ended by the app's own #AGF. Its blind timer (no answer
#: from the arm) would say `done` no earlier than ~29 s (BodyController: 5 s hold + 3 s lowering + 1 s + 15 s, 24 Nov's
#: handshakes took 20): that one does not stand for the arm at rest.
HANDSHAKE_SURE_S = 24.0
#: From the press the head, the greetings and the talking arm are held this long at most before the debut's walk
#: has ended (its 45 s patience, the line, the wave): the runner refreshes it from there, HOLD_S at a time -- a
#: tour whose task died lets go by itself.
DEBUT_HOLD_S = 240.0
#: Longer than any one await of the run between two ticks: a leg's start (the call 8 s, the arm's rest 16 s, the
#: walker's gate 6 s) or a handshake's request (the call 8 s, its retries 6 s and the ack).
HOLD_S = 60.0
#: After the debut's walk: its line and its hand (and her voice) are waited for this long at most -- then the first
#: leg's own arm rest brings any hand down (event_walk._arm_rested -> event_pageant.end).
DEBUT_DONE_WAIT_S = 60.0
#: The handshake: the app's "started" within HANDSHAKE_START_S of the accepted request, its terminal row within
#: HANDSHAKE_DONE_S (group 6 ~13 s -- its own fallback 30 s --, the hold 5 s, the slow lowering 3 s, group 99 up to
#: 15 s: BodyGestures / BodyController).
HANDSHAKE_START_S = 8.0
HANDSHAKE_DONE_S = 60.0
#: A leg whose wheels have not moved at all (WHEELS_MOVED_M / WHEELS_MOVED_DEG of the board's pose) this long after
#: its walker set out ends the tour (review 23 Nov): the board does not report the robot's E-stop -- pressed during a
#: handshake and let go within the leg's 45 s patience, she used to drive on to the next guest by herself. Someone
#: standing right in front of her start looks the same: the card ends, staff go on by hand.
WHEELS_STILL_END_S = 15.0
# (review 23 Nov: 8 s ended the card when a guest stood in front of her at a crowded counter as a leg began. The board
# cannot tell that guest from the robot's E-stop -- both are a MoveTo "held", wheels still -- so the rule cannot wait
# for "not held"; 15 s lets a guest step aside, and still catches an E-stop left in. One released within it drives on:
# the card tells staff to press the red stop after an E-stop.)
WHEELS_MOVED_M = 0.03
WHEELS_MOVED_DEG = 3.0
# (crowd review 26 Nov: on the day the lobby is full -- a guest in front of her as a leg began after a handshake ended
# the card in 15 s.) The clock above STOPS while board_walk says the LIDAR holds her (`held` by "lidar": someone it sees
# in her strip, or in a turn's sweep) and runs on the moment that clears. Only the lidar's: the board's own stand
# (PATH_OCCUPIED), a stall with the strip clear, a MoveTo's stand -- those are what an E-stop looks like, and count. Still
# true and known: an E-stop let go WHILE a guest stands in her way drives on once they step aside -- staff press the red
# stop before they let the E-stop go (the runbook).
# With the phone gone (no Wi-Fi: a card walks on since 27 Nov) there is no red stop: B or the robot screen's stop (the
# app's 60 s latch) before the E-stop is let go.
#: A tour leg that ended because the lidar held her through the walk's whole patience (board_walk's `blocked` by
#: "lidar": someone stood in her way 45 s -- crowd review 26 Nov: that ended card 1 `leg_cut`, the music off) is walked
#: again from where she stands this many times first (`_blocked_again`). Never after a person's stop, the page, the face,
#: B / the robot's screen, the latch, Q / the laser's fit, still wheels (an E-stop), or a hold the lidar did not see.
LEG_AGAIN_TRIES = 1
LEG_AGAIN = "again"
#: A GUEST leg (after Khun Miki's hand) whose walker board_walk stopped because the BOARD'S POSE slid -- "off its own line
#: by the ..." / "the board's pose jumped ..." (`_POSE_SLID`) -- and nothing of the card's or a person's ended it: the
#: guests left are skipped and the card walks on to its LAST walk's spot (card 2's, `card2_point`) as its normal end does
#: (owner 30 Nov ~08:10 after the way back to guest 1 stopped by itself at 1.04 of 1.53 m: "ตั้งไว้ว่าถ้าเกิดเหตุการณ์แบบนี้
#: ให้ไปที่จุดการ์ด 2 เลย"). Never after a person's stop, B / the robot's screen, the latch, a stall (an E-stop looks like
#: one), a bumper, the lidar's hold (LEG_AGAIN) or the map's gates (GATE_AGAIN): those are what they were. The walk to card
#: 2 is a leg like any other -- its own start gates (Q, the lidar's fit) -- and it is never rescued itself (no loop).
LEG_TO_END = "to_end"
_POSE_SLID = re.compile(r": (off its own line by the |the board's pose jumped )")
TO_END_TH = "หุ่นหยุดเองกลางทาง (ตำแหน่งบอร์ดไหล) — ข้ามแขกที่เหลือ ไปจุดการ์ด 2 เลย"
TO_END_SKIP_TH = "ข้าม — "
#: A leg refused by the map's gates as it begins (board_walk `run` / `gate_on_map`: Q under its bar, the lidar not lying
#: on the map -- review 26 Nov #8, owner "D": guests standing round her after a handshake cover the walls the map knows;
#: the only real frames, 16 Nov's empty lobby, read the guest spots' fit at a median 0.35 against the bar of 0.20): tried
#: again every GATE_AGAIN_GAP_S for GATE_AGAIN_S from the first refusal -- people move -- then the card ends as before.
GATE_AGAIN_S = 15.0
GATE_AGAIN_GAP_S = 3.0
GATE_AGAIN = "gate_again"
#: board_walk's Stop lines of those gates (its `run` and `gate_on_map`), at the start of the reason it ends with
_GATE_STOP = re.compile(r"^(localization quality \d+ < \d+|the lidar does not lie on this map)")
#: A handshake's recorded line: her voice is waited out this long at most after the hand is down, then the next walk.
LINE_OVER_S = 15.0
#: How often the board's pose is read for that during a leg.
POSE_EVERY_S = 0.5
TICK_S = 0.2
GREETER_KEY = "event_tour"

#: Why it ended, for the phone. A key of event_walk.REASONS_TH is said in its words.
WHY_TH = {
    "done": "ครบทุกขั้น — หุ่นยืนที่จุดสุดท้ายของรอบ",
    "done_counter": "จับมือคุณมิกิแล้ว ยืนรอที่หน้าเคาน์เตอร์ (ไม่ไปหาแขก: จุดแขกยังบันทึกไม่ครบ)",
    "not_run": "ไม่ได้ไปต่อ",
    "walking_off": "การเดินปิดอยู่ — เปิดตัวตรงที่หุ่นยืน ไม่ไปเคาน์เตอร์/แขก",
    "debut_refused": "เดินเปิดตัวไม่ได้ จึงไม่ไปต่อ",
    "debut_cut": "เดินเปิดตัวไม่ถึง (ออกจากกล่องไม่ได้?) — ไม่โบก ไม่ไปต่อ",
    "no_counter": "ยังไม่ได้บันทึกจุดหน้าเคาน์เตอร์ — เปิดตัวอย่างเดียว",
    "replaced": "มีการกดคำสั่งอื่น (ฉาก จุด กลับแท่น) หรือมีการเดินอื่นแทน",
    "ceremony_app": "หุ่นเปิดแอป Emma Ceremony",
    "switched_off": "สวิตช์การ์ดต่อเนื่อง (EVENT_TOUR) ถูกปิด",
    "no_pose": "อ่านตำแหน่งหุ่นไม่ได้ — ไม่รู้ว่าต้องหมุนก่อนเดินหรือไม่ จึงไม่เดิน",
    "no_spot": "จุดถัดไปไม่มีตำแหน่งแล้ว (ไฟล์จุดเปลี่ยน)",
    "leg_refused": "หุ่นไม่ออกเดินขั้นถัดไป",
    "leg_cut": "เดินไม่ถึงจุด",
    "wave_turn_cut": "ไปมุม/หันหาแขกก่อนโบกไม่สำเร็จ",
    "no_call": "หน้าหุ่นเปิดสายไม่ขึ้น — ท่าจับมือต้องใช้สาย",
    "handshake_refused": "หุ่นไม่รับท่าจับมือ",
    "handshake_failed": "ท่าจับมือไม่สำเร็จ",
    "handshake_stopped": "ท่าจับมือถูกหยุด",
    "handshake_silent": "หุ่นไม่บอกว่าเริ่มท่าจับมือ — ไม่รู้ว่าแขนยื่นออกไปไหม",
    "handshake_no_end": "หุ่นไม่บอกว่าจับมือเสร็จ — ไม่เดินต่อจนกว่าจะรู้ว่าแขนกลับท่าพัก",
    "error": "ผิดพลาดในเซิร์ฟเวอร์",
    "hand_down": "ทีมงานกดเอามือลง — ไม่จับมือและไม่เดินต่อ",
    "wheels_still": ("ล้อไม่ขยับเลย 15 วิตั้งแต่เริ่มเดินท่อนนี้ (ไม่นับเวลาที่เลเซอร์เห็นคนขวาง) — ปุ่มหยุดฉุกเฉิน (E-stop) บนตัวหุ่น"
                     "อาจกดค้าง หรือมีของที่เลเซอร์มองไม่เห็นขวางอยู่ (บอร์ดแยกสองอย่างนี้ไม่ได้) หุ่นไม่ไปต่อเอง"),
    "restarted": "เครื่องหุ่นรีบูตหรือเซิร์ฟเวอร์เริ่มใหม่ระหว่างการ์ด",
    # the ceremony's opening (owner 23 Nov: "ช่วงพิธีอยู่แอปพิธีทั้งหมด", `begin_ceremony`)
    "reveal_refused": "จอห้องไม่เริ่มเปิดตัว — หุ่นไม่ออกจากกล่อง",
    "reveal_cut": "จอเปิดตัวถูกหยุดก่อนเสียงกระแทก — หุ่นไม่ออกจากกล่อง ไม่โบก ไม่ไปต่อ",
    "ceremony_app_off": "แอป Emma Ceremony ไม่ได้อยู่บนหุ่นแล้ว (สายหลุด/เปลี่ยนแอป)",
    "order_reset": "กดเริ่มลำดับพิธีใหม่",
    "tour_off": "เปิดตัวแล้ว — การ์ดต่อเนื่องปิดอยู่ (EVENT_TOUR) จึงไม่ไปเคาน์เตอร์/แขก",
    # the debut tour's `hand_after_out` (owner 30 Nov evening, via chat 3c: the debut by gamepad + staff's boxes after the
    # walk out): out of the box and still, the arm given back, the walk's music left on -- the card stops there by design
    "hand_after_out": "ออกจากกล่องแล้ว — ต่อด้วยจอย + กล่องทัก (เพลงเดินเปิดอยู่ การ์ดไม่เดินต่อเอง)",
    # the debut tour's `end_at_counter` (owner 30 Nov 23:24 via chat 86: the guests by joystick): the round as planned
    # (1 Dec ~07:35 owner: "...จะขับจอยไปทักแขกก่อนแล้วพอถึงจุดที่การ์ด 2 จะกดพูด" -- card 2 no longer starts by itself here)
    "done_at_counter": "ถึงคุณมิกิแล้ว — ขับจอยไปทักแขก แล้วกดการ์ด 2 ที่จุดการ์ด 2 (เอ็มม่าพูด Allow me… ก่อน)",
    # review 23 Nov: a walk out that ended short of its forward_m is not out (board_walk's "near enough" is not)
    "debut_short": "เดินออกจากกล่องไม่ครบ — ไม่โบก ไม่พูดประโยค ไม่ไปต่อ (แขนยังล็อก)",
    "not_armed": "หุ่นออกจากกล่องไปแล้ว / ไม่แน่ใจว่าออกไปแล้ว — กดเปิดตัวซ้ำไม่ได้ (จะเดินไปอีกเต็มระยะจากตรงที่ยืน)",
    "not_still": ("ออกจากกล่องแล้วแต่ไม่เห็นล้อหยุดนิ่ง — แขนยังล็อก ไม่ไปต่อเอง · ดูหุ่นแล้วกด 'หุ่นออกจากกล่องแล้ว — "
                  "ปลดล็อกแขน' แล้วทำต่อด้วยมือ"),
}
#: The ends that are the card going as planned (the phone's green): the whole round, or all a recorded file
#: allowed (the counter only, the debut only).
GOOD = ("done", "done_counter", "no_counter", "tour_off", "hand_after_out", "done_at_counter")
#: The debut tour's `end_at_counter` end (`_tour`): the whole round as planned -- card 2 starts after it as after "done"
#: (`_ceremony_run`), and the music is left as Khun Miki's handshake left it (its hit), no second sting (`_end`).
DONE_AT_COUNTER = "done_at_counter"
#: The phone's step for it (ceremony_view), after the counter's handshake.
END_AT_COUNTER_TH = "จบที่คุณมิกิ — การ์ด 2 ไม่เริ่มเอง: ขับจอยไปทักแขก แล้วกดการ์ด 2 (เอ็มม่าพูด Allow me… ก่อน)"
#: The debut tour's `hand_after_out` end (`_hand_over`): the one end that leaves the walk's music on (`_end`).
HAND_AFTER_OUT = "hand_after_out"
#: What a step is called on the phone.
PHASE_TH = {"debut": "กำลังเปิดตัว", "after_debut": "รอเปิดตัวจบ (ประโยคและมือลง)", "walking": "กำลังเดิน",
            "settling": "รอหุ่นนิ่งก่อนยื่นมือ", "handshake": "ยื่นมือจับมือ รอแขนกลับท่าพัก",
            "reveal": "จอเปิดตัว (ดนตรีขึ้น → จอมืด → เสียงกระแทก) — หุ่นรอในกล่อง (แขนพัก)", "walk_out": "เดินออกจากกล่อง (แขนลง)",
            "waving": "ยกมือโบก + พูดประโยคเปิดตัว", "curtain": "ปิดม่าน — รอม่านปิดก่อนไฟดับ",
            "hand": "รอหุ่นนิ่ง แล้วส่งต่อให้จอย + กล่องทัก"}
#: The ceremony's opening phases: before its tour (EVENT_TOUR is the tour's switch, not the debut's).
OPENING = ("curtain", "reveal", "walk_out", "waving", "hand")

#: `seq`: the press it belongs to (event_host's, or the ceremony's own: CEREMONY_SEQ_BASE up); `owner`: "event" (card
#: 1 of the Event page) | "ceremony" (the ceremony's opening step: `order` = that press of app/event_order.py -- its
#: gen, its step's key and mark, its stops); `plan`: its steps after the scene's own walk (`planned`); `at`: the step
#: under way (None: still the scene's own); `phase`: debut | reveal | walk_out | waving | after_debut | walking |
#: settling | handshake; `ended`: why it ended (WHY_TH / event_walk.REASONS_TH key) or None; `until`: the hold's end
#: (`active`); `leg`: its walk now; `reveal`: the screen's run (app/ceremony_reveal.py); `opening`: the ceremony's
#: first three steps for the phone ({key, state, note_th}).
STATE: dict = {"seq": None, "scene": None, "plan": [], "at": None, "phase": None, "ended": None, "detail_th": None,
               "since": None, "ended_at": None, "until": 0.0, "stops_seen": None, "task": None, "leg": None,
               "face_lost_at": None, "held_said": 0.0, "missing": [], "counter_ok": False, "owner": "event",
               "order": None, "reveal": None, "opening": [], "call_lost_at": None, "call_lost_in_leg": False, "impact": None,
               "box_press": False, "box_run": None, "via_heading": None, "at_corner": False, "corner_walk": False,
               "hand_after_out": False}


def reset() -> None:
    task = STATE.get("task")
    if task is not None and not task.done():
        with contextlib.suppress(RuntimeError):          # its loop closed with an earlier test
            task.cancel()
    line = _CURTAIN_LINE.get("task")
    if line is not None and not line.done():
        with contextlib.suppress(RuntimeError):          # (card 1's curtain line: its loop may be gone too)
            line.cancel()
    _CURTAIN_LINE["task"] = None
    _stop_waving()
    _let_go()
    STATE.update(seq=None, scene=None, plan=[], at=None, phase=None, ended=None, detail_th=None, since=None,
                 ended_at=None, until=0.0, stops_seen=None, task=None, leg=None, face_lost_at=None, held_said=0.0,
                 missing=[], counter_ok=False, owner="event", order=None, reveal=None, opening=[], hand_done=[], skipped=[], to_end=None, met=None,
                 hand_run=None, call_lost_at=None, call_lost_in_leg=False, impact=None, box_press=False, box_run=None, via_heading=None, at_corner=False, corner_walk=False, turned_out=False, wave_walk=None, waving=None,
                 hand_after_out=False, hand_from=None, end_at_counter=False)
    _CONTEXT.update(at=None, key=None, value=None)


# ---- the plan (pure: the staff page and scripts/floor_sim.py read it too) -------------------------------------

def parse(raw, spots: dict) -> dict | None:
    """A scene's `tour` from the event file -> {"counter": id, "guests": [ids], "staff_th": str} or None (logged).
    The counter and every guest a spot to stand at: in `spots`, not the dock, not one that walks on from another
    (`from_spot`), the guests distinct and not the counter."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        logger.warning("a scene's tour is not an object: %r -- no tour", raw)
        return None
    counter, guests = raw.get("counter"), raw.get("guests")

    def standable(sid) -> bool:
        sp = spots.get(sid) if isinstance(sid, str) else None
        return bool(sp) and not sp.get("dock") and "from_spot" not in sp

    if (not standable(counter) or not isinstance(guests, list) or not 1 <= len(guests) <= 6
            or not all(standable(g) for g in guests) or len(set(guests)) != len(guests) or counter in guests):
        logger.warning("a scene's tour names a counter or guests that are not spots to stand at: %r -- no tour", raw)
        return None
    staff = raw.get("staff_th")
    walk_up = raw.get("walk_up")
    if walk_up is not None and not walks_up_from(spots.get(walk_up) if isinstance(walk_up, str) else None, counter):
        logger.warning("a scene's tour: walk_up %r is not a spot that walks up to a guest from its counter -- the card "
                       "stays at the counter when a guest spot is not recorded", walk_up)
        walk_up = None
    out = {"counter": counter, "guests": list(guests), "staff_th": staff if isinstance(staff, str) else "",
           "walk_up": walk_up}
    if raw.get("hand_after_out") is True:
        out["hand_after_out"] = True                     # (`hand_after_out`: the debut ends after the walk out; absent = as ever)
    if raw.get("end_at_counter") is True:
        out["end_at_counter"] = True                     # (`end_at_counter`: the round ends at Khun Miki; absent = as ever)
    end = raw.get("end")
    if end is not None:
        if standable(end) and end not in guests:
            out["end"] = end
        else:
            logger.warning("a scene's tour: end %r is not a spot to stand at -- it ends at the counter", end)
    via = _via(raw.get("via"))
    if via:
        out["via"] = via
    lines = _lines(raw.get("lines"), {counter, *guests, *([walk_up] if walk_up else [])})
    if lines:
        out["lines"] = lines
    glide = raw.get("glide")
    if glide is not None:
        if isinstance(glide, (int, float)) and not isinstance(glide, bool) and math.isfinite(glide):
            out["glide"] = min(GLIDE_MAX, max(GLIDE_MIN, float(glide)))
        else:
            logger.warning("a scene's tour: glide %r is not a speed -- the board's own walks", glide)
    return out


def _via(raw) -> list:
    """The tour's `via` on the way from the debut to the counter: [[x, y, heading deg], ...] in board coordinates. Anything
    else = none (logged): the walk to the counter as it was."""
    if raw is None:
        return []

    def num(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

    if (not isinstance(raw, list) or not 1 <= len(raw) <= VIA_MAX
            or not all(isinstance(p, list) and len(p) == 3 and all(num(v) for v in p) for p in raw)):
        logger.warning("a scene's tour: via %r is not 1-%d points [x, y, heading] -- none", raw, VIA_MAX)
        return []
    return [[float(v) for v in p] for p in raw]


def _lines(raw, at: set) -> dict:
    """The tour's `lines`: {handshake spot: a recorded line pinned by its sha256 (event_host `_recorded_entry`)}. One that
    is not that, or is for no handshake of this tour, is left out (logged): that handshake is silent, as all were."""
    from app import event_host

    out = {}
    for sid, rec in (raw.items() if isinstance(raw, dict) else ()):
        entry = event_host._recorded_entry({"id": "tour " + str(sid), "recorded": rec}) if sid in at else None
        if entry is None:
            logger.warning("a scene's tour: the line at %r is not a recorded line of one of its handshakes -- nothing is "
                           "said there", sid)
        else:
            out[sid] = entry
    return out


def walks_up_from(spot: dict | None, counter) -> bool:
    """`spot` is card 3's kind (owner 22 Nov, guest_front): it walks on from `counter` (`from_spot`), turned round, and
    straight up to whoever stands there (a `forward` with `meet_m`) -- the tour's `walk_up` (WALK_UP_TH)."""
    return (isinstance(spot, dict) and spot.get("from_spot") == counter and not spot.get("dock")
            and any(isinstance(s, dict) and "forward" in s and s.get("meet_m") is not None
                    for s in spot.get("steps") or []))


def _hand(place: dict, lines: dict) -> dict:
    """A handshake step at `place`, with the recorded line the tour gives it (none = silent, as before 24 Nov)."""
    step = {"kind": "handshake", "spot": place["id"], "name_th": place["name_th"]}
    if lines.get(place["id"]):
        step["line"] = lines[place["id"]]
    return step


def planned(tour: dict | None, spots: dict) -> dict | None:
    """What one press does after the scene's own walk, from what is recorded NOW: {"counter": {id, name_th,
    walkable}, "guests": [...], "missing": [names of guest spots with no position], "counter_ok", "guests_ok",
    "walk_up": {id, name_th, walkable} | None, "walk_up_ok": a guest spot missing, so one guest card 3's way,
    "steps": [{"kind": "walk"|"handshake", "spot", "name_th", "back", "head_on", "walk_up", "if_met"}]}. The phone
    shows it before the press and `pressed` runs exactly these steps."""
    if not tour:
        return None
    from app import event_host

    def one(sid):
        sp = spots.get(sid) or {}
        # a tour spot is where she stands to give her hand: its heading too (review 23 Nov -- a pose with no heading
        # leaves her facing the way she came, the hand offered to nobody): no heading = not recorded
        return {"id": sid, "name_th": sp.get("name_th") or sid,
                "walkable": event_host.spot_steps(sp or None) is not None and spot_pose(sp) is not None,
                "pose": spot_pose(sp)}

    counter = one(tour["counter"])
    guests = [one(g) for g in tour["guests"]]
    missing = [g["name_th"] for g in guests if not g["walkable"]]
    walk_up = one(tour["walk_up"]) if tour.get("walk_up") else None
    walk_up_ok = bool(counter["walkable"] and missing and walk_up and walk_up["walkable"])
    # where the round ends: its own `end` spot once it is marked (owner 24 Nov), the counter until then
    end = one(tour["end"]) if tour.get("end") else None
    if end is None or not end["walkable"]:
        end = counter
    lines = tour.get("lines") or {}
    steps: list[dict] = []
    # `head_on`: a walk that ends in its handshake -- head-on where its spot asks for it (HEAD_ON_MAX_M: the counter's,
    # owner 23 Nov); the walk back to the counter after the guests has no handshake and comes from their side as it was
    via = tour.get("via") or []
    gl = {"glide": tour["glide"]} if tour.get("glide") else {}
    if counter["walkable"]:
        # `via` (owner 24 Nov): the way to the counter's hand is the corner, not the head-on point -- of THIS walk; the
        # by-hand button's own walk has no corner and keeps its head-on point (review 24 Nov: it had neither)
        steps += [dict({"kind": "walk", "spot": counter["id"], "name_th": counter["name_th"], "back": False,
                        "head_on": True}, **({"via": via} if via else {}), **gl),
                  _hand(counter, lines)]
        if tour.get("end_at_counter") is True:
            # owner 30 Nov 23:24 (via chat 86): "card 1's walk goes only up to Khun Miki -- the guest-greeting part comes
            # out (they'll drive to the guests by joystick)": the round ends at his handshake (and his line), no guest, no
            # walk to its end spot; card 2 starts there by itself (`_ceremony_run`). False / absent = the round as before.
            # (Not `guests: []`: parse() refuses an empty list -- no tour at all.)
            pass
        elif not missing:
            for g in guests:
                # `guest`: a leg of the guests' arc -- its turn on the spot at TURN_ONLY_W_SPIN (tour_leg_steps)
                steps += [{"kind": "walk", "spot": g["id"], "name_th": g["name_th"], "back": False, "head_on": True,
                           "guest": True, **gl},
                          _hand(g, lines)]
            # its end has no hand after it: held near it (a wall, a stand) is there (review 24 Nov: 45 s and a stop at the
            # very end of the round, the marked spot 0.6 m off the wall)
            steps.append({"kind": "walk", "spot": end["id"], "name_th": end["name_th"], "back": True, **gl})
        elif walk_up_ok:
            # a guest spot not recorded: ONE guest card 3's way (owner 23 Nov: "ส่วนจุดแขกตอนนี้ให้หุ่นหันหลังแล้วเดินไป
            # ตรงๆก็เจอคนแล้วทักทายได้ไหม") -- `walk_up` (guest_front): turned round slowly, straight ahead up to whoever
            # stands there; the hand only to someone met (`if_met`); then back to the counter facing it, no hand
            steps += [{"kind": "walk", "spot": walk_up["id"], "name_th": walk_up["name_th"], "back": False,
                       "walk_up": True},
                      {**_hand(walk_up, lines), "walk_up": True, "if_met": True},
                      {"kind": "walk", "spot": end["id"], "name_th": end["name_th"], "back": True}]
    # where she will turn on the spot, slowly and watched, by the recorded poses (review 23 Nov: the card said "she
    # turns round at the counter and at the last guest" -- true of one assumed layout only). From the debut's end to
    # the counter is not known before the press (a metre ahead of wherever the dock is).
    turns = []
    walks = [s for s in steps if s["kind"] == "walk"]
    places = {p["id"]: p for p in [counter, *guests, *([walk_up] if walk_up else []), end]}
    for a, b in zip(walks, walks[1:]):
        here, there = places[a["spot"]], places[b["spot"]]
        legs = (leg_steps(spots.get(b["spot"]), tuple(here["pose"]), None, head_on=bool(b.get("head_on")),
                          via=b.get("via"), spots=spots, came_from=a["spot"])
                if here["pose"] else None)
        for s in legs or []:
            if s.get("do") == "turn":
                row = {"at_th": there["name_th"] if s.get("end") else here["name_th"], "to_th": there["name_th"],
                       "end": bool(s.get("end"))}
                if not turns or turns[-1] != row:        # a turn in two halves (TURN_SPLIT_DEG) is one on the card
                    turns.append(row)
    at_counter = tour.get("end_at_counter") is True
    return {"counter": counter, "guests": guests, "missing": [] if at_counter else missing,
            "counter_ok": counter["walkable"], "end_at_counter": at_counter,
            "guests_ok": counter["walkable"] and (at_counter or not missing), "steps": steps,
            "staff_th": tour.get("staff_th") or "",
            "turns": turns, "walk_up": walk_up, "walk_up_ok": walk_up_ok and not at_counter,
            # the phone's words for it (the Event page's card and the ceremony's step say the same: WALK_UP_*)
            "walk_up_th": WALK_UP_STEP_TH if walk_up_ok and not at_counter else None,
            "missing_th": WALK_UP_MISSING_TH % (", ".join(missing), counter["name_th"])
            if walk_up_ok and not at_counter else None}


def spot_pose(spot: dict | None) -> tuple | None:
    """(x, y, heading deg) where a spot leaves her standing: its recorded/file pose, or its steps' last point and the
    last heading they give -- None without a heading (or without a place)."""
    if not spot:
        return None
    pose = spot.get("pose")
    if pose is not None:
        return (float(pose[0]), float(pose[1]), float(pose[2])) if pose[2] is not None else None
    x = y = face = None
    for s in spot.get("steps") or []:
        if s.get("to"):
            x, y = float(s["to"][0]), float(s["to"][1])
            face = float(s["face"]) if s.get("face") is not None else face
        elif s.get("do") == "turn" and s.get("face") is not None:
            face = float(s["face"])
    return None if x is None or face is None else (x, y, face)


def _wrap_deg(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def _turn(face: float, label: str, *, end: bool = False) -> dict:
    """A watched slow turn (board_walk `turn`); `end` = to the point's own heading after it (the card says which)."""
    out = {"do": "turn", "face": round(float(face), 1), "w_spin": TURN_W_SPIN, "label": label}
    if end:
        out["end"] = True
    return out


def _turns(heading: float, face: float, label: str, *, end: bool = False, step: dict | None = None) -> list[dict]:
    """The watched turn(s) from `heading` to `face`: one, or two halves the same way round past TURN_SPLIT_DEG.
    `step`: a turn the spot's own steps give (card 3's, 22 Nov) -- kept as it is but for its heading."""
    delta = _wrap_deg(float(face) - float(heading))

    def one(to: float) -> dict:
        return dict(step, face=round(float(to), 1)) if step is not None else _turn(to, label, end=end)

    if abs(delta) <= TURN_SPLIT_DEG:
        return [dict(step) if step is not None else _turn(face, label, end=end)]
    return [one(_wrap_deg(float(heading) + delta / 2.0)), one(float(face))]


def head_on_point(spot: dict | None) -> tuple | None:
    """(x, y, heading deg) where a walk that ends in the handshake at `spot` turns to come straight in (HEAD_ON_MAX_M):
    `head_on_m` back from the spot's last point along its heading, facing the same way. None = the spot asks for none
    (no `head_on_m` in (0, HEAD_ON_MAX_M]), or its walk does not end with a point and a heading to come in along."""
    from app import event_host

    d = (spot or {}).get("head_on_m")
    if isinstance(d, bool) or not isinstance(d, (int, float)) or not 0.0 < float(d) <= HEAD_ON_MAX_M:
        return None
    steps = event_host.spot_steps(spot)
    last = steps[-1] if steps else {}
    if not last.get("to") or last.get("face") is None:
        return None
    x, y, face = float(last["to"][0]), float(last["to"][1]), float(last["face"])
    return (round(x - float(d) * math.cos(math.radians(face)), 3), round(y - float(d) * math.sin(math.radians(face)), 3),
            face)


def head_on_steps(spot: dict | None, steps: list[dict] | None, here=None) -> list[dict] | None:
    """`steps` (event_host.spot_steps(spot)) with the head-on point (`head_on_point`) put before the spot's last point:
    there she faces the spot's heading, and the last point is straight ahead. Unchanged when the spot has none, or
    `here` (x, y, ...) already stands nearer the spot than `head_on_m` -- she would walk away from it to come back."""
    start = head_on_point(spot) if steps else None
    if start is None:
        return steps
    final = steps[-1]
    if here is not None and math.hypot(float(here[0]) - float(final["to"][0]),
                                       float(here[1]) - float(final["to"][1])) < float(spot["head_on_m"]):
        return steps
    from app import event_host

    step = {"to": [start[0], start[1]], "face": start[2], "speed": float(final.get("speed") or event_host.DEFAULT_SPEED),
            "label": "จุดตั้งต้นเดินตรงเข้า%s (ห่างออกมา %.1f ม.)" % (spot.get("name_th") or "", float(spot["head_on_m"]))}
    return steps[:-1] + [step] + steps[-1:]


def via_ahead(via: list, here) -> bool:
    """The first `via` point lies ahead of the way she stands (VIA_AHEAD_DEG): it is an absolute point worked out for where
    the box stood, so a box put down elsewhere on the day, or a walk out that ended short, must not send her off sideways
    (review 24 Nov)."""
    if here[2] is None:
        return True
    dx, dy = via[0][0] - float(here[0]), via[0][1] - float(here[1])
    if math.hypot(dx, dy) < TURN_MIN_M:
        return True
    return abs(_wrap_deg(math.degrees(math.atan2(dy, dx)) - float(here[2]))) <= VIA_AHEAD_DEG


def via_steps(steps: list[dict], via: list, name_th: str) -> list[dict]:
    """`steps` with the tour's `via` points first: at each she stops facing its heading (so the turn there is hers to see,
    not a curve the board cuts), at the spot's own speed."""
    from app import event_host

    first = next((i for i, s in enumerate(steps) if s.get("to")), None)
    if not via or first is None:
        return steps
    speed = float(steps[first].get("speed") or event_host.DEFAULT_SPEED)
    out = [{"to": [p[0], p[1]], "face": p[2], "speed": speed, "label": "เข้าแนวของ%s แล้วหัน" % name_th} for p in via]
    return steps[:first] + out + steps[first:]


def glide_steps(steps: list[dict], speed: float, name: str, end: bool = False) -> list[dict]:
    """A walk's steps as one `glide` (board_walk): the points in straight lines, the heading at the end turned to; the
    turns before a point are the glide's own. `end`: the round ends there, no hand after it (END_SHORT_OK_M), and no
    settle (board_walk `settle: false`): rehearsal 28 Nov 01:25:47 at the multimedia room door the board, standing, put her
    0.14 m from the wheels and the settle re-aimed and crept on 6 s before the last turn (27 Nov: 0.22, 0.27 m) -- the
    owner: "มีจังหวะสะดุดที่หน้าห้องมีเดียที่การ์ด 2 จะพูด". Nobody's hand is there: stopped once by the wheels is there. A walk
    with anything else in it (a dock, a walk ahead, a fallback) stays as it is."""
    pts: list[list[float]] = []
    face, before = None, []
    for s in steps:
        if s.get("glide") and s.get("lane") and not pts:
            # the dock's way out as our own glide (event_host.leave_the_dock, walking audit 29 Nov): its point first in
            # the one glide, as before it was a `to` -- the same walk
            pts.extend([float(p[0]), float(p[1])] for p in s["glide"])
            continue
        if s.get("to") and not s.get("fallback"):
            pts.append([float(s["to"][0]), float(s["to"][1])])
            face = s.get("face")
        elif s.get("do") == "turn" and s.get("face") is not None:
            if pts:
                face = s["face"]
        elif s.get("do") == "undock" and not pts:
            before.append(s)
        else:
            return steps
    if not pts:
        return steps
    return [*before, {"glide": pts, "speed": speed, "label": name,
                      **({"face": float(face)} if face is not None else {}),
                      **({"short_ok": END_SHORT_OK_M, "settle": False} if end else {})}]


def turn_first(steps: list[dict] | None) -> list[dict] | None:
    """`steps` with board_walk's `turn_first` on the walk's leading turns on the spot and on its leading glide: their turn
    is made BEFORE the map's start gates, so the gates are asked facing the way she goes (board_walk TURN_FIRST_MIN_M;
    walking audit 29 Nov: at the guests' spot facing them the lidar lay on the board's map 0.11 on the robot and every
    walk from there was refused -- turned to the way out the simulator reads ~0.45). Marked only when a step that goes by
    the map comes after them (a glide, a MoveTo, the dock): a walk of turns alone has no map gates. Card 1's legs
    (`tour_leg_steps`), card 3's meet (event_host.meet_leg) and every go_spot walk ask it; a scene's and the roam's do
    not. Pure: scripts/floor_sim.py walks the same."""
    if not steps:
        return steps
    out = [dict(s) for s in steps]
    lead: list[dict] = []
    for s in out:
        if s.get("do") == "undock":
            continue
        if s.get("do") == "turn" and s.get("face") is not None:
            lead.append(s)
            continue
        if s.get("glide") and not s.get("after_box"):
            lead.append(s)
        elif not (s.get("to") or s.get("do") == "dock"):
            lead = []                                    # a walk ahead, a back_to, a creep first: as it was
        break
    else:
        lead = []                                        # turns alone
    for s in lead:
        s["turn_first"] = True
    return out


def _turn_only(steps: list[dict], at, name: str, within: float = TURN_ONLY_M,
               w_spin: float | None = None) -> list[dict] | None:
    """The spot's steps as one turn on the spot, when they are a single point under her feet (< TURN_ONLY_M) with a
    heading; None = walk them as ever. `w_spin`: the turn's own rate (the round's guests: TURN_ONLY_W_SPIN); None = the
    step asks none -- board_walk's GLIDE_W_SPIN."""
    # spot_steps puts an undock in front of every walk; a point under her feet is no dock (the dock's spot walks its
    # `dock` steps), and a walk of turns alone is not stopped at the map gates (board_walk.needs_map) -- an undock in it
    # would be: the guests round her fill the lidar's arc there (the simulator, 25 Nov: fit 0.17 < 0.20)
    before = [s for s in steps if s.get("do") == "undock"]
    pts = [s for s in steps if s.get("to")]
    if len(pts) != 1 or len(before) + 1 != len(steps) or pts[0].get("face") is None:
        return None
    tx, ty = float(pts[0]["to"][0]), float(pts[0]["to"][1])
    if math.hypot(tx - at[0], ty - at[1]) >= within:
        return None
    # `look`: board_walk's look_turn -- the arms' room watched every tick, held while someone stands in it
    return [{"do": "turn", "face": float(pts[0]["face"]), "look": True,
             **({"w_spin": float(w_spin)} if w_spin is not None else {}), "label": "หันหา%s" % name}]


#: Standing this near a spot that has a `leave_via` (its pose) = she is at it, and a walk from there leaves by it first.
LEAVE_NEAR_M = 0.5


def leave_step(spots: dict | None, here, to: dict | None) -> dict | None:
    """The glide out of where she stands, when that is a spot with a `leave_via` (owner 26 Nov, card 3: the globe's spot
    -- the board's own MoveTo home from there gives up in the simulator, through card 1's guests or not, and the only
    way out north of the guests' places is card 3's own way in, backwards): a glide over its points at its speed. None =
    not standing at such a spot, or walking to that same spot."""
    if not spots or here is None:
        return None
    for sid, sp in spots.items():
        pts = (sp or {}).get("leave_via")
        pose = spot_pose(sp)
        if not pts or pose is None or (to is not None and to.get("id") == sid):
            continue
        if math.hypot(float(here[0]) - pose[0], float(here[1]) - pose[1]) > LEAVE_NEAR_M:
            continue
        speed = next((float(s["speed"]) for s in sp.get("steps") or [] if s.get("glide") and s.get("speed")), GLIDE_MIN)
        return {"glide": [[float(p[0]), float(p[1])] for p in pts], "speed": min(GLIDE_MAX, max(GLIDE_MIN, speed)),
                "label": "ออกจาก%s" % (sp.get("name_th") or sid)}
    return None


def spot_steps_ok(spot: dict | None) -> bool:
    from app import event_host

    return event_host.spot_steps(spot) is not None


#: A spot walked to by a straight line of our own (the event file's `straight`; owner 29-30 Nov 2026, card 1 out of the
#: box to Khun Miki at the globe: "ความจิงไม่หมุนก็ตรงได้ยาวๆ หมุนซ้ายแล้วตรงได้เลย", "เดินตรงก็ได้แล้ว ทำไมชอบหมุน", then
#: "หันอีกนิด แล้วก็เข้าไปอีก เดี๋ยวยืนเป็นมิกิให้" and "รอบนี้โอเค"). The map's glide turned left near the globe -- the board's
#: pose jumped 0.36-0.41 m mid-glide there, twice -- and the wheels alone veer ~4.5 deg left (the barrier poles measured
#: both; standing still the board's pose was right). So: where she stands as the POLES say (app/pole_fix, `_leg`), ONE
#: turn to face the gate's middle (`through`: between the floor bump's pole and the right-hand pole), straight on
#: holding its own line (board_walk `hold_line`: the line meter -- the board's pose with its jumps taken out, as on the
#: robot) to `past_m` beyond it, the turn in toward Khun Miki
#: (`turn_in_deg`, + = left), and in by the wheels until someone stands ahead (`meet_m`, at most `in_max_m`). The faces are
#: the board's headings (the turn steps read its pose): the poles' heading error is added back (`off`). No map step, no
#: hazard detour (the line keeps 0.70 m from the bump's centre: contacts were at 0.35-0.40), no corner. Walked on the robot
#: in this shape 6+ rounds with no contact (scratchpad cycle6, 29-30 Nov). Not from the dock: a turn in the box is the
#: box's walls -- out of it first (the debut's walk out, then its `wave_face` turn faces the gate).
STRAIGHT_SPEED = 0.40          # board_walk FORWARD_HOLD_LINE_SPEED_MAX (the event file's `speed` under it)
STRAIGHT_LEG_M = 10.0          # board_walk FORWARD_HOLD_LINE_MAX_M: one `hold_line` forward at most this -- ONE line
#: (owner 30 Nov ~02:05 after the first whole run: "หุ่นเดินช้ามากเหมือนลังเล" / "ตามที่ตั้งแต่ขอให้มันเดินตรงยาว"; in 3 m
#: pieces she stopped at each, and each held the heading it set out on -- 60 -> 57 -> 54 -> 53 deg, 0.25 m right of the
#: gate's middle at 00:38)
STRAIGHT_W_SPIN = 0.3
STRAIGHT_IN_SPEED = 0.2
#: Standing this near the gate's middle along her line (or past it) = aim at the line's end instead (a leg tried again
#: from where someone held her: `_leg`'s LEG_AGAIN).
STRAIGHT_NEAR_THROUGH_M = 0.5
#: Walked to only from ON its line (review 30 Nov: by hand from Khun Miki's counter or the entrance the line passed the
#: bump 0.56-0.68 m and a pole 0.56 m off, nothing of the map or the hazards asked): within this of the line from `from`
#: through `through`, short of its end by more than STRAIGHT_THERE_M (at or past it = there: pressed again by hand she
#: turned round to the end behind her and walked in toward the bump's pole). Card 1's legs set out on it: the box's out
#: point after the turn, or where someone held her on it (LEG_AGAIN).
STRAIGHT_ON_LINE_M = 0.6
STRAIGHT_THERE_M = 0.3
#: Leaving a `straight` spot (the next leg's start within this of its line's end): back out through its gate by the wheels
#: first, this far beyond the gate's middle (the spot's `back_past_m`) -- then the leg as ever, in the open lobby.
STRAIGHT_LEAVE_M = 1.2
STRAIGHT_BACK_PAST_M = 1.2
#: ...and a spot within this of where that leaves her is walked to by the wheels too (a turn, a straight, its heading):
#: the whole walk off the map, so the map's start gates are not asked facing the globe and Khun Miki (Q / the lidar's
#: fit there are unknown; the guests' arc is 1.5 m on). Further = the leg as ever from beyond the gate (a glide).
STRAIGHT_WHEELS_ON_M = 2.5
#: Every forward of these lines stops past this aside (board_walk `aside_stop_m`, clamped there to FORWARD_ASIDE_STOP_MAX_M),
#: not the 0.15 m of the walk out of the box (owner 30 Nov ~08:04 "หุ่นหยุดเดินเองรีบแก้เลย": the way back to guest 1 stopped
#: at 1.04 of 1.53 m "off its own line by the pose: 0.17 m aside" -- the board's pose sliding in the north lobby, -6° in one
#: second while she drove straight). The open lobby, people cleared from her way (owner 30 Nov 00:4x); the lidar's strip
#: ahead still holds her for anyone there, and the wrong map (POSE_LOST_M 0.40) still stops.
STRAIGHT_ASIDE_STOP_M = 0.35


def _xy(v) -> tuple[float, float] | None:
    try:
        x, y = float(v[0]), float(v[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    return (x, y) if math.isfinite(x) and math.isfinite(y) else None


#: ...and not from nearer the dock than this along its line (the box is 0.9 m deep: a turn with her centre in it is
#: its walls; event_host.at_the_dock's lane reaches 1.2 m, and the box's out point is 1.3 -- a walk out a little short
#: must not end the card).
STRAIGHT_BOX_M = 1.0


def _in_box(start, dock: dict) -> bool:
    try:
        dx, dy, deg = (float(v) for v in dock["pose"])
    except (KeyError, IndexError, TypeError, ValueError):
        return False
    ux, uy = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    out = (float(start[0]) - dx) * ux + (float(start[1]) - dy) * uy
    aside = (float(start[0]) - dx) * -uy + (float(start[1]) - dy) * ux
    return abs(aside) <= 0.5 and -0.3 <= out < STRAIGHT_BOX_M


def straight_end(cfg: dict) -> tuple[float, float] | None:
    """The straight's end: `past_m` beyond `through` along the line from `from` (the box's out point) through it."""
    a, b = _xy((cfg or {}).get("from")), _xy((cfg or {}).get("through"))
    try:
        past = float((cfg or {}).get("past_m") or 0.0)
    except (TypeError, ValueError):
        return None
    if a is None or b is None or past < 0.0:
        return None
    d = math.hypot(b[0] - a[0], b[1] - a[1])
    if d < 0.5:
        return None
    return b[0] + past * (b[0] - a[0]) / d, b[1] + past * (b[1] - a[1]) / d


def straight_steps(spot: dict | None, here=None, fix=None, dock: dict | None = None) -> list[dict] | None:
    """board_walk steps of a `straight` spot from `here` = (x, y, heading deg) as the board reads it, `fix` = the same
    pose as the poles say it (x, y, heading deg) or None (the board's then); no `here` = from its `from` point (the plan
    on the phone, event_host.spot_steps). None = not such a spot, its numbers wrong, or she stands at the dock. Pure."""
    cfg = (spot or {}).get("straight")
    if not isinstance(cfg, dict):
        return None
    through, end = _xy(cfg.get("through")), straight_end(cfg)
    if through is None or end is None:
        return None
    name = (spot or {}).get("name_th") or "จุดถัดไป"
    if here is None:
        start = _xy(cfg.get("from"))
        board_h = None
    else:
        start, board_h = (float(here[0]), float(here[1])), (None if here[2] is None else float(here[2]))
        if dock and _in_box(start, dock):
            return None
    if start is None:
        return None
    true = (float(fix[0]), float(fix[1])) if fix is not None else start
    off = _wrap_deg(board_h - float(fix[2])) if fix is not None and board_h is not None else 0.0
    ux, uy = end[0] - through[0], end[1] - through[1]
    n = math.hypot(ux, uy) or 1.0
    along = ((true[0] - through[0]) * ux + (true[1] - through[1]) * uy) / n
    aside = abs(-(true[0] - through[0]) * uy + (true[1] - through[1]) * ux) / n
    if aside > STRAIGHT_ON_LINE_M or along > n - STRAIGHT_THERE_M:
        return None                                      # off its line, or there already
    try:
        past = float(cfg.get("past_m") or 0.0)
        speed = min(STRAIGHT_SPEED, float(cfg.get("speed") or STRAIGHT_SPEED))
        w_spin = float(cfg.get("w_spin") or STRAIGHT_W_SPIN)
        turn_in = float(cfg.get("turn_in_deg") or 0.0)
        in_max = float(cfg.get("in_max_m") or 0.0)
        in_speed = min(STRAIGHT_SPEED, float(cfg.get("in_speed") or STRAIGHT_IN_SPEED))
        meet = cfg.get("meet_m")
        meet = None if meet is None else float(meet)
    except (TypeError, ValueError):
        return None
    if along > -STRAIGHT_NEAR_THROUGH_M:
        aim, dist, beyond = end, math.hypot(end[0] - true[0], end[1] - true[1]), 0.0
    else:
        aim, beyond = through, past
        dist = math.hypot(through[0] - true[0], through[1] - true[1]) + past
    want = math.degrees(math.atan2(aim[1] - true[1], aim[0] - true[0]))
    face = _wrap_deg(want + off)
    steps = [{"do": "turn", "face": round(face, 1), "w_spin": w_spin, "label": "หันเข้าแนว%s" % name}]
    # ONE line through the gate to `past_m` beyond it; its last `past_m` (past the gate, by the globe) ends at whoever
    # stands `meet_m` ahead (the simulator 30 Nov: Khun Miki near her line held her 0.27 m short of its end for the
    # walk's whole patience, and the card ended there) -- NOT before the gate (`meet_after_m`; review 30 Nov: a
    # photographer crossing in front of her there would have had Khun Miki's hand and line given in the gate)
    left, done = dist, 0.0
    while left > 0.05:
        m = round(min(STRAIGHT_LEG_M, left), 2)
        # `line_deg` (30 Nov evening, the second show onto the floor bump): the line held is the plan's bearing from where
        # she sets out, not whatever heading the turn above left her at (it stops within 2 deg; 1-2 deg = 0.15-0.30 m
        # aside at the bump) -- board_walk FORWARD_LINE_DEG_MAX
        step = {"forward": m, "speed": speed, "hold_line": True, "line_deg": round(face, 1), "short_ok": True,
                "aside_stop_m": STRAIGHT_ASIDE_STOP_M, "label": "เดินตรงไป%s" % name}
        if meet is not None and done + m > dist - beyond - 0.01:
            step["meet_m"] = meet
            step["meet_after_m"] = round(max(0.0, dist - beyond - done), 2)
        steps.append(step)
        done += m
        left -= m
    if abs(turn_in) >= 0.5:
        steps.append({"do": "turn", "face": round(_wrap_deg(face + turn_in), 1), "w_spin": w_spin,
                      "label": "หันเข้าหา%s" % name})
    if in_max > 0.05:
        step = {"forward": round(min(1.0, in_max), 2), "speed": in_speed, "hold_line": True, "short_ok": True,
                "aside_stop_m": STRAIGHT_ASIDE_STOP_M, "label": "เดินเข้าไปหา%s" % name}
        if meet is not None:
            step["meet_m"] = meet
        steps.append(step)
    return steps


#: The way out through a straight spot's gate is hers only on the globe side of it: her place along the line (from
#: `from` through `through`) at least this far short of `through` at most (metres). Review 30 Nov ~02:30 (chat aa):
#: held in the gate while backing out, a retried leg would face `through` -- behind her -- and drive past it toward
#: Khun Miki again.
GATE_SIDE_SLACK_M = 0.3


def beyond_gate(cfg: dict | None, here) -> bool:
    """Is `here` on the far (globe) side of the straight's gate -- along the line from `from` through `through`, no more
    than GATE_SIDE_SLACK_M short of `through`? False when the line or `here` is unreadable. Pure."""
    a, b = _xy((cfg or {}).get("from")), _xy((cfg or {}).get("through"))
    if a is None or b is None or here is None:
        return False
    d = math.hypot(b[0] - a[0], b[1] - a[1])
    if d < 0.5:
        return False
    along = ((float(here[0]) - b[0]) * (b[0] - a[0]) + (float(here[1]) - b[1]) * (b[1] - a[1])) / d
    return along >= -GATE_SIDE_SLACK_M


def straight_from(spots: dict | None, here, target_id=None) -> tuple[str, dict] | None:
    """(id, spot) of the `straight` spot she stands at -- within STRAIGHT_LEAVE_M of its line's end -- when the walk is
    to another spot; else None."""
    if not spots or here is None:
        return None
    for sp in spots.values():
        # standing at a spot with its own way out (`leave_via`: beside_globe, 0.71 m from the line's end -- review 30
        # Nov): that spot's way (leave_step), not the straight's
        pose = spot_pose(sp) if isinstance(sp, dict) and sp.get("leave_via") else None
        if pose is not None and math.hypot(float(here[0]) - pose[0], float(here[1]) - pose[1]) <= LEAVE_NEAR_M:
            return None
    for sid, sp in spots.items():
        if sid == target_id or not isinstance(sp, dict) or not isinstance(sp.get("straight"), dict):
            continue
        end = straight_end(sp["straight"])
        if (end is not None and math.hypot(float(here[0]) - end[0], float(here[1]) - end[1]) <= STRAIGHT_LEAVE_M
                and beyond_gate(sp["straight"], here)):
            return sid, sp
    return None


def straight_leave(spot: dict, here, fix=None, to: dict | None = None) -> tuple[list[dict], tuple[float, float, float]] | None:
    """Out of a `straight` spot the way she came (30 Nov: the map's glide by the globe is where the board's pose jumped):
    ONE turn to face the gate's middle (`through`) from where she stands -- as the poles say (`fix`) when they did --,
    straight on by the wheels holding their line to `back_past_m` beyond it; `to` (the spot walked to) within
    STRAIGHT_WHEELS_ON_M of there: on to it by the wheels as well (a turn, a straight, its own heading) and the steps end
    there. (steps, where the board will read her at their end -- None when they end at `to`) -- or None. Pure."""
    cfg = spot.get("straight") or {}
    through = _xy(cfg.get("through"))
    if through is None or here is None or here[2] is None:
        return None
    try:
        past = float(cfg.get("back_past_m") or STRAIGHT_BACK_PAST_M)
        speed = min(STRAIGHT_SPEED, float(cfg.get("speed") or STRAIGHT_SPEED))
        w_spin = float(cfg.get("w_spin") or STRAIGHT_W_SPIN)
    except (TypeError, ValueError):
        return None
    bx, by, bh = float(here[0]), float(here[1]), float(here[2])
    true = (float(fix[0]), float(fix[1])) if fix is not None else (bx, by)
    off = _wrap_deg(bh - float(fix[2])) if fix is not None else 0.0
    dist = math.hypot(through[0] - true[0], through[1] - true[1])
    if dist < 0.3:
        return None
    want = math.degrees(math.atan2(through[1] - true[1], through[0] - true[0]))
    face = _wrap_deg(want + off)
    name = spot.get("name_th") or "จุดนี้"
    steps = [{"do": "turn", "face": round(face, 1), "w_spin": w_spin, "label": "หันกลับเข้าช่องจาก%s" % name}]
    left = dist + past
    while left > 0.05:
        m = round(min(STRAIGHT_LEG_M, left), 2)
        steps.append({"forward": m, "speed": speed, "hold_line": True, "short_ok": True,
                      "aside_stop_m": STRAIGHT_ASIDE_STOP_M, "label": "เดินตรงออกจาก%s" % name})
        left -= m
    go = dist + past
    h = math.radians(face)
    w = math.radians(want)
    end_true = (true[0] + go * math.cos(w), true[1] + go * math.sin(w))
    pose = spot_pose(to) if to else None
    if pose is not None and math.hypot(pose[0] - end_true[0], pose[1] - end_true[1]) <= STRAIGHT_WHEELS_ON_M:
        d2 = math.hypot(pose[0] - end_true[0], pose[1] - end_true[1])
        tname = to.get("name_th") or "จุดถัดไป"
        if d2 > 0.1:
            want2 = math.degrees(math.atan2(pose[1] - end_true[1], pose[0] - end_true[0]))
            steps.append({"do": "turn", "face": round(_wrap_deg(want2 + off), 1), "w_spin": w_spin,
                          "label": "หันไป%s" % tname})
            left = d2
            while left > 0.05:
                m = round(min(STRAIGHT_LEG_M, left), 2)
                steps.append({"forward": m, "speed": speed, "hold_line": True, "short_ok": True,
                              "aside_stop_m": STRAIGHT_ASIDE_STOP_M, "label": "เดินตรงไป%s" % tname})
                left -= m
        steps.append({"do": "turn", "face": round(_wrap_deg(pose[2] + off), 1), "w_spin": w_spin,
                      "label": "หันหา%s" % tname})
        return steps, None
    return steps, (bx + go * math.cos(h), by + go * math.sin(h), face)


def leg_steps(spot: dict | None, here, dock: dict | None, *, head_on: bool = False,
              via: list | None = None, glide: float | None = None, end: bool = False,
              via_heading: float | None = None, spots: dict | None = None,
              turn_w_spin: float | None = None, fix=None, came_from: str | None = None) -> list[dict] | None:
    """board_walk steps to `spot` from `here` = (x, y, heading in degrees | None): the spot's own steps
    (event_host.spot_steps) as the event walks them from there (event_host.route_from: out of the dock by its
    corridor, round a floor hazard), with every turn of more than TURN_FIRST_DEG made slowly and watched by us
    (`watched_turns`) instead of by the board. None = the spot cannot be walked to. Every walk to a spot uses it
    (event_host.walk_steps: the scenes, the card's "ไป<จุด>", the ceremony order's walks, the roam, this tour).
    `head_on`: the walk ends in the handshake there -- straight in from the spot's head-on point (`head_on_steps`,
    owner 23 Nov), when it has one. Pure but for the event file's hazards: scripts/floor_sim.py walks the same.
    `spots` (the event file's): standing at a spot with a `leave_via`, the walk glides out by it first (`leave_step`),
    and the rest is planned from where that leaves her. `turn_w_spin`: the rate of a turn on the spot when the spot is
    under her feet (`_turn_only`) -- the round's guest legs only (TURN_ONLY_W_SPIN); None = board_walk's own.
    A `straight` spot (card 1's Khun Miki at the globe, 30 Nov): its own line from where she stands (`straight_steps`,
    `fix` = the poles' pose of `here`) and nothing else of the above."""
    from app import event_host

    if spot and spot.get("straight"):
        # from where she stands only (review 30 Nov: no pose = the fixed plan from `from`, 9 m ahead blind or a turn in
        # the box) -- spot_steps' plan is the phone's
        return straight_steps(spot, here, fix, dock) if here is not None and here[2] is not None else None
    leaving = None
    came = (spots or {}).get(came_from) if came_from else None
    if isinstance(came, dict) and isinstance(came.get("straight"), dict) and here is not None:
        # the walk before this one was to that straight spot (card 1's plan): out of it by its gate, whatever other
        # spot she stands near (30 Nov 00:39: 0.34 m from card 3's beside_globe, its `leave_via` won)
        end = straight_end(came["straight"])
        if (end is not None and math.hypot(float(here[0]) - end[0], float(here[1]) - end[1]) <= 1.5 * STRAIGHT_LEAVE_M
                and beyond_gate(came["straight"], here)):
            leaving = (came_from, came)
    if leaving is None:
        leaving = straight_from(spots, here, next((k for k, v in (spots or {}).items() if v is spot), None))
    if leaving is not None and here[2] is not None:
        # out of Khun Miki's spot at the globe the way she came in (30 Nov), then this leg from beyond the gate
        back = straight_leave(leaving[1], here, fix, spot)
        if back is not None and back[1] is None:
            return back[0]                               # on to `spot` by the wheels: the whole walk off the map
        if back is not None:
            rest = leg_steps(spot, back[1], dock, head_on=head_on, glide=glide, end=end, turn_w_spin=turn_w_spin)
            return None if rest is None else back[0] + [s for s in rest if s.get("do") != "undock"]
    out = leave_step(spots, here, spot) if here is not None and here[2] is not None else None
    if out is not None and spot_steps_ok(spot):
        x, y, h = _glide_end(out, float(here[0]), float(here[1]), float(here[2]))
        rest = leg_steps(spot, (x, y, h), dock, head_on=head_on, via=via, glide=glide, end=end, turn_w_spin=turn_w_spin)
        return None if rest is None else [out] + rest
    steps = event_host.spot_steps(spot)
    # `via_heading`: the way she walked out of the box, when she has turned since to wave (scene `wave_face`) -- the
    # corner lies ahead of THAT (review 25 Nov 02:3x: judged by the 100 deg wave heading, the owner's corner to Khun
    # Miki at ~169 deg was dropped as "not ahead" and she glided across instead)
    look = here if via_heading is None or here is None else (here[0], here[1], via_heading)
    if via and here is not None and not via_ahead(via, look):
        logger.warning("event tour: the corner %s is not ahead of (%.2f, %.2f) %s -- the box was moved, or the walk out was "
                       "short: the walk as without it", via[0], float(here[0]), float(here[1]), here[2])
        via = None
    if head_on and not via:
        steps = head_on_steps(spot, steps, here)
    if steps is not None and via:
        steps = via_steps(steps, via, (spot or {}).get("name_th") or "จุดถัดไป")
    if steps is None or here is None:
        return steps
    x, y, heading = float(here[0]), float(here[1]), here[2]
    if heading is not None and not via:
        # a spot under her feet: a turn there that looks while it turns (the round's own legs, and the staff's walk
        # by hand to a guest of the arc -- not a MoveTo to a point she stands on, behind the map gates)
        on = _turn_only(steps, (x, y), (spot or {}).get("name_th") or "จุดถัดไป",
                        TURN_ONLY_ROUND_M if glide else TURN_ONLY_M, turn_w_spin)
        if on is not None:
            return on
    steps = event_host.route_from(steps, (x, y), dock)
    if heading is None:
        return steps
    if glide:
        return glide_steps(steps, glide, (spot or {}).get("name_th") or "จุดถัดไป", end)
    return watched_turns(steps, (x, y, float(heading)), (spot or {}).get("name_th") or "จุดถัดไป", dock)


def watched_turns(steps: list[dict], here, name: str = "จุดถัดไป", dock: dict | None = None) -> list[dict]:
    """The steps with the board's own big turns taken away (review 23 Nov): the lidar sees nothing behind her, and
    the board turns at its own speed, unwatched -- at the START of a MoveTo whose point lies behind her, and at its
    END when the point's heading is far from the way she arrives (board_walk passes it as MoveTo's yaw, and turns to
    it itself after a miss). Before such a MoveTo: a watched slow turn to face its point (card 3's, 22 Nov); such
    an end: the MoveTo without its heading, then a watched slow turn to it. A point nearer than TURN_MIN_M: she
    hardly drives -- a big heading change there is turned to first, then the short MoveTo."""
    x, y, heading = float(here[0]), float(here[1]), float(here[2])
    out: list[dict] = []
    for s in steps:
        if s.get("do") == "turn" and s.get("face") is not None:
            out += _turns(heading, float(s["face"]), "", step=s)  # a spot's own turn: in halves past TURN_SPLIT_DEG
            heading = float(s["face"])
            continue
        if s.get("do") == "dock":
            # board_walk's dock step sets out with a MoveTo to the dock's way in (dock_way_in): from the end spot (24 Nov)
            # that lies ~170 deg behind her, 1.1 m from Khun Miki -- the board's own turn, unwatched (review 24 Nov)
            from app import event_host

            way = event_host.dock_way_in(dock) if dock else None
            if way is not None and math.hypot(way[0] - x, way[1] - y) >= TURN_MIN_M:
                bearing = math.degrees(math.atan2(way[1] - y, way[0] - x))
                if abs(_wrap_deg(bearing - heading)) > TURN_FIRST_DEG:
                    out += _turns(heading, bearing, "หมุนช้าๆ หันไปทางแท่น")
                    heading = bearing
            out.append(s)
            continue
        if s.get("glide"):
            # our own straight lines (board_walk `glide`): where they leave her is where a turn after them starts
            # (owner 26 Nov ~00:30, card 3: the globe's glide, then a turn of ~160 deg out to the lobby). Before, the
            # heading stayed the walk's START -- from Khun Miki (0 deg) that turn was halved the long way round
            # (-81.5, -163: 184 deg clockwise) where the robot's own measured turn went 176 deg counter-clockwise
            out.append(s)
            x, y, heading = _glide_end(s, x, y, heading)
            continue
        if not s.get("to"):
            out.append(s)                                # undock / a walk ahead keep her heading
            continue
        step = dict(s)
        tx, ty = float(step["to"][0]), float(step["to"][1])
        face = float(step["face"]) if step.get("face") is not None else None
        if math.hypot(tx - x, ty - y) < TURN_MIN_M:
            if face is not None and abs(_wrap_deg(face - heading)) > TURN_FIRST_DEG:
                out += _turns(heading, face, "หมุนช้าๆ หันตาม%s" % name)
                heading = face
            out.append(step)
            heading = face if face is not None else heading
        else:
            bearing = math.degrees(math.atan2(ty - y, tx - x))
            if abs(_wrap_deg(bearing - heading)) > TURN_FIRST_DEG:
                out += _turns(heading, bearing, "หมุนช้าๆ หันไปทาง%s" % name)
            if face is not None and abs(_wrap_deg(face - bearing)) > TURN_FIRST_DEG:
                step.pop("face")
                out.append(step)
                out += _turns(bearing, face, "หมุนช้าๆ หันตาม%s" % name, end=True)
                heading = face
            else:
                out.append(step)
                heading = face if face is not None else bearing
        x, y = tx, ty
    return out


def _glide_end(step: dict, x: float, y: float, heading):
    """(x, y, heading deg) where a `glide` step leaves her: its last point, facing its `face` -- or, with none, along its
    last line (board_walk turns to each line before it drives it, and keeps it to the end). A last line shorter than
    TURN_MIN_M says nothing about her heading: the one before is kept."""
    pts = [(float(p[0]), float(p[1])) for p in step.get("glide") or []]
    if not pts:
        return x, y, heading
    ex, ey = pts[-1]
    px, py = pts[-2] if len(pts) >= 2 else (float(x), float(y))
    if step.get("face") is not None:
        return ex, ey, float(step["face"])
    if math.hypot(ex - px, ey - py) >= TURN_MIN_M:
        return ex, ey, math.degrees(math.atan2(ey - py, ex - px))
    return ex, ey, heading


def rear_turns(steps: list[dict], here) -> list[str]:
    """Where `steps` from `here` (x, y, heading deg) would have the BOARD turn her more than TURN_FIRST_DEG: at the
    start of a MoveTo (its point behind her) or at its end (its heading against the way she arrives) -- after our
    own turns. [] = none. The simulator's gate on every event walk."""
    x, y, heading = float(here[0]), float(here[1]), here[2]
    out = []
    for s in steps:
        if s.get("do") == "turn" and s.get("face") is not None:
            heading = float(s["face"])
        elif s.get("glide"):
            x, y, heading = _glide_end(s, x, y, heading)   # our own lines and turns: no turn of the board's in them
        elif s.get("to"):
            tx, ty = float(s["to"][0]), float(s["to"][1])
            face = float(s["face"]) if s.get("face") is not None else None
            if math.hypot(tx - x, ty - y) < TURN_MIN_M:
                arrive = heading
            else:
                arrive = math.degrees(math.atan2(ty - y, tx - x))
                if heading is not None and abs(_wrap_deg(arrive - float(heading))) > TURN_FIRST_DEG:
                    out.append("a MoveTo to (%.2f, %.2f) %.0f deg off her heading with no watched turn first"
                               % (tx, ty, abs(_wrap_deg(arrive - float(heading)))))
            if face is not None and arrive is not None and abs(_wrap_deg(face - float(arrive))) > TURN_FIRST_DEG:
                out.append("a MoveTo to (%.2f, %.2f) ends with the board's turn of %.0f deg to its heading"
                           % (tx, ty, abs(_wrap_deg(face - float(arrive)))))
            heading = face if face is not None else arrive
            x, y = tx, ty
    return out


# ---- the state the rest of the server asks ----------------------------------------------------------------------

def active() -> bool:
    """A tour is under way: from card 1's press to its end, within its hold (a dead task lets go by itself)."""
    return STATE["phase"] is not None and STATE["ended"] is None and time.monotonic() < float(STATE["until"])


def running(scene_id: str | None = None) -> bool:
    """A tour is under way (of `scene_id` when given): its card is not pressed again over it (review 23 Nov: a
    second press ended it and walked a fresh metre ahead from wherever she stood -- facing a guest 65 cm away, or the
    counter whose top the lidar does not see). Stop it first."""
    return active() and (scene_id is None or STATE["scene"] == scene_id)


RUNNING_TH = "การ์ดนี้กำลังทำต่อเนื่องอยู่ — กดหยุดสีแดงก่อน แล้วค่อยกดใหม่ (ไม่งั้นหุ่นจะเดินตรงไปข้างหน้าอีก 1 ม. จากตรงที่ยืน)"


def holds_head() -> bool:
    """head_follow's question: no look at all now (owner 23 Nov: "ไม่ต้องให้หุ่นขยับหัวนะ") -- the card, and a walk of
    the card's that a "by hand" button sent (`hand_run`): 23 Nov on the robot the card ended at the counter leg, its
    walk was pressed by hand, and the walk scan nodded the head (tilt 18) on the way."""
    return active() or _hand_walking()


class _HandPress:
    """`hand_run` while a "by hand" walk press is starting its walk (no run id yet): one object per press, so a
    second press's pending is never cleared by the first press ending (second review 23 Nov)."""


def _hand_walking() -> bool:
    run_id = STATE.get("hand_run")
    if run_id is None:
        return False
    if isinstance(run_id, _HandPress):
        return event_walk.walking()
    run = event_walk.current()
    return run is not None and getattr(run, "id", None) == run_id and event_walk.walking()


def holds_arm() -> bool:
    """For a gesture that is not the tour's own: her talking arm, a voice's gesture or handshake."""
    return active()


def _hold(seconds: float) -> None:
    STATE["until"] = time.monotonic() + seconds
    try:
        from app import greeter

        greeter.hold(GREETER_KEY, seconds)
    except Exception:                                    # noqa: BLE001 -- a greeting held is not worth a failure
        logger.exception("event tour: the camera's greetings could not be held")


def _let_go() -> None:
    STATE["until"] = 0.0
    try:
        from app import greeter

        greeter.release(GREETER_KEY)
    except Exception:                                    # noqa: BLE001
        pass


# ---- the press ------------------------------------------------------------------------------------------------

def pressed(sc: dict, seq: int, stops_seen: int) -> None:
    """event_host.start_scene, BEFORE the scene's walk is asked for (a walker that arrives at once must find its
    tour). Any press ends a tour under way ("replaced"); a scene with a tour (EVENT_TOUR on) plans its own from
    what is recorded now and holds the head from here."""
    if active():
        _end(STATE["seq"], "replaced")
    task = STATE.get("task")
    if task is not None and not task.done():
        task.cancel()
    if not (settings.event_tour and sc.get("tour")):
        return
    from app import event_host

    plan = planned(sc["tour"], (event_host.load() or {}).get("spots") or {})
    STATE.update(seq=seq, scene=sc["id"], plan=plan["steps"] if plan else [], at=None, phase="debut", ended=None,
                 detail_th=None, since=time.time(), ended_at=None, stops_seen=stops_seen, task=None, leg=None,
                 face_lost_at=None, missing=(plan or {}).get("missing") or [],
                 counter_ok=bool((plan or {}).get("counter_ok")), owner="event", order=None, reveal=None, opening=[],
                 end_at_counter=bool((plan or {}).get("end_at_counter")),
                 hand_done=[], skipped=[], to_end=None, met=None, hand_run=None, call_lost_at=None, call_lost_in_leg=False, impact=None, box_press=bool(sc.get("walk_out_of_box")),
                 box_run=None, via_heading=None, at_corner=False, corner_walk=False, turned_out=False, wave_walk=None, waving=None,
                 hand_after_out=False, hand_from=None)
    _hold(DEBUT_HOLD_S)
    turnlog.record("event_tour", phase="pressed", scene=sc["id"], steps=len(STATE["plan"]),
                   missing=len(STATE["missing"]), counter=STATE["counter_ok"])
    _note()


def walk_answer(seq: int, walk: dict | None) -> None:
    """The scene's own walk was asked for: refused or none = the scene is acted where she stands, no tour."""
    if STATE["seq"] != seq or STATE["phase"] != "debut" or STATE["ended"] is not None:
        return
    if walk is None or not walk.get("ok"):
        if event_walk.stops() != STATE["stops_seen"]:
            why = event_walk.STATE.get("last_stop") or "staff"    # a person's stop while the arm rested
        else:
            why = "walking_off" if (walk or {}).get("error") == "disabled" else "debut_refused"
        _end(seq, why, detail_th=(walk or {}).get("error_th"))


def debut_ended(seq: int, run) -> None:
    """The scene's own walk ended (event_host._callbacks, after its line and its wave): arrived = the tour goes
    on (a task of its own), anything else = it ends here."""
    if STATE["seq"] != seq or STATE["phase"] != "debut" or STATE["ended"] is not None:
        return
    from app import event_host

    if event_host.STATE["seq"] != seq:
        _end(seq, "replaced")                            # staff pressed something else meanwhile
        return
    if event_walk.stops() != STATE["stops_seen"]:
        _end(seq, event_walk.STATE.get("last_stop") or "staff")
        return
    if getattr(run, "state", None) != "arrived":
        if getattr(run, "reason", None) == "replaced":
            _end(seq, "replaced")                        # another walk took over (a spot, home)
            return
        detail = None
        with contextlib.suppress(Exception):
            view = run.view()
            # the wheels never turned (Run.still) on a stop board_walk calls "in the way" or names no kind of: the walk
            # card's E-stop line (23 Nov on the robot: the E-stop was in, the card read "มีคนหรือของขวางทาง" and the
            # walk card the E-stop). A stop of a known kind (the page went quiet, the face gone, lost) keeps its own
            # words -- second review: the E-stop line over "the control page went quiet" misleads the other way
            still_th = view.get("still_th") if view.get("kind") in (None, "blocked", "stall") else None
            detail = still_th or view.get("reason_th")
        _end(seq, "debut_cut", detail_th=detail)
        return
    if getattr(run, "out_of_box", None) is False:
        # out of the box, but not all of it (event_host._callbacks `_out_of_box`): not out -- no tour
        walked = event_walk.walked_m(run)
        _end(seq, "debut_short", detail_th=None if walked is None else "เดินได้ %.2f ม." % walked)
        return
    if getattr(run, "box_still", None) is False:
        _end(seq, "not_still")                           # out, the wheels not seen still: the arm stays locked
        return
    STATE["phase"] = "after_debut"                       # the debut itself is done (the phone's first step)
    if not STATE["counter_ok"]:
        _end(seq, "no_counter")
        return
    _hold(DEBUT_HOLD_S)
    _note()
    STATE["task"] = asyncio.get_running_loop().create_task(_run(seq))


def stop(why: str = "staff") -> bool:
    """A person's stop (event_host.stop, AFTER its walk stop -- the leg's own reason stays the person's): ended
    now, nothing more of it. True = one was under way."""
    if not active():
        return False
    _end(STATE["seq"], why)
    return True


# ---- the run ----------------------------------------------------------------------------------------------------

def _why_not(seq: int, *, leg=None) -> str | None:
    """None = go on. `leg`: our own walk now -- its dead man's switches (the page, the face, B) are its own, and
    its end says why; here only what the walk does not know."""
    from app import event_host

    if STATE["seq"] != seq or STATE["ended"] is not None:
        return "replaced"
    if STATE["owner"] == "ceremony":
        # the ceremony's opening step owns it (`begin_ceremony`): its app on the robot, its press the order's
        # own -- not reset, no stop since, its step's mark still that press's
        why = _ceremony_lost(leg_on=leg is not None and leg.state in ("starting", "walking"))
        if why is not None:
            return why
    else:
        if event_host.STATE["seq"] != seq:
            return "replaced"
        if event_host.ceremony_now():
            return "ceremony_app"
    if event_walk.stops() != STATE["stops_seen"]:
        return event_walk.STATE.get("last_stop") or "staff"
    if not settings.event_tour and STATE["phase"] not in OPENING:
        return "switched_off"
    run = event_walk.current()
    if event_walk.walking() and run is not leg:
        return "replaced"                                # a walk this tour did not start (another press's, a walk-up)
    if leg is not None:
        return None
    # the staff page's silence no longer ends a card between its legs (owner 27 Nov: "เรื่องเดินอยากให้มันเดินให้เสร็จ
    # แม้กรณีไม่มีไวไฟหรือหลุด"): a card is a person's press -- event_walk.Run.pressed; its stops with the phone gone are
    # B / the robot screen (the latch below), the E-stop (`wheels_still`) and the robot face going away
    if event_walk._app_latched():
        return "app_stop"
    if event_walk._faces():
        STATE["face_lost_at"] = None
    else:
        lost = STATE["face_lost_at"] = STATE["face_lost_at"] or time.monotonic()
        if time.monotonic() - lost > event_walk.FACE_GRACE_S:
            return "face_gone"
    return None


def _tick(seq: int, *, leg=None) -> str | None:
    why = _why_not(seq, leg=leg)
    if why is None:
        _hold(HOLD_S)
    return why


async def _run(seq: int) -> None:
    try:
        if not await _debut_over(seq):
            return
        await _tour(seq)
    except asyncio.CancelledError:
        if STATE["seq"] == seq and STATE["ended"] is None:
            _end(seq, "replaced")
        raise
    except Exception:                                    # noqa: BLE001 -- a run that dies says so, and lets go
        logger.exception("event tour: the run failed")
        await _end_and_stop_leg(seq, "error")


async def _tour(seq: int) -> None:
    """The steps after the debut (`planned`): each walk and handshake in turn, to the end or the first that stops."""
    plan = list(STATE["plan"])
    i = -1
    while i + 1 < len(plan):
        i += 1
        step = plan[i]
        why = _tick(seq)
        if why is not None:
            await _end_and_stop_leg(seq, why)
            return
        STATE["at"] = i
        if step["kind"] == "handshake" and step.get("if_met") and not STATE.get("met"):
            # the walk up to an unmarked guest met nobody within its metres (owner 23 Nov): no hand into the air --
            # on to the counter (board_walk's `@@ met`, event_walk Run.met; an old board_walk says none: no hand)
            STATE.setdefault("skipped", []).append(i)
            turnlog.record("event_tour", phase="no_guest_met", spot=step["spot"])
            _note()
            continue
        ok = await (_leg(seq, i, step) if step["kind"] == "walk" else _handshake(seq, i, step))
        if ok == LEG_TO_END:
            # the guests left skipped: on to the last walk (card 2's spot) from where she stands, and the card's end
            # after it as ever (LEG_TO_END)
            last = _last_walk(plan)
            STATE["to_end"] = {"from": i, "to": last}
            turnlog.record("event_tour", phase="to_end", at=i, to=plan[last].get("spot"))
            _note()
            i = last - 1
            continue
        if not ok:
            return
    _end(seq, DONE_AT_COUNTER if STATE.get("end_at_counter") else
         "done" if any(s.get("back") for s in STATE["plan"]) else "done_counter",
         detail_th=TO_END_TH if STATE.get("to_end") else NOBODY_MET_TH if STATE.get("skipped") else None)


def _last_walk(plan: list[dict]) -> int | None:
    """The index of the plan's last walk (card 1's end: card 2's spot), or None."""
    walks = [k for k, s in enumerate(plan) if s.get("kind") == "walk"]
    return walks[-1] if walks else None


def _to_end_ok(plan: list[dict], i: int) -> bool:
    """May leg `i` of `plan` be cut over to the last walk (LEG_TO_END)? A guest leg: after a handshake (Khun Miki's), not
    the last walk itself."""
    last = _last_walk(plan)
    return (last is not None and i < last and plan[i].get("kind") == "walk"
            and any(s.get("kind") == "handshake" for s in plan[:i]))


async def _debut_over(seq: int) -> bool:
    """The debut's line and its hand are over, and her voice: DEBUT_DONE_WAIT_S at most (then the first leg's arm
    rest brings a hand down). False = it ended meanwhile."""
    from app import event_host, event_pageant, robot_body

    deadline = time.monotonic() + DEBUT_DONE_WAIT_S
    while True:
        why = _tick(seq)
        if why is not None:
            await _end_and_stop_leg(seq, why)
            return False
        p = event_host.STATE.get("perform") or {}
        # (the ceremony's opening waited for its own line: `_wave_and_line`)
        line = (STATE["owner"] == "event" and p.get("seq") == seq
                and p.get("phase") in ("walking", "raising", "saying", "settling"))
        arm = (robot_body.STATE.get("state") == "started"
               and time.time() - float(robot_body.STATE.get("at") or 0.0) < HANDSHAKE_DONE_S
               # the wave's own pageant sent down ARM_SETTLED_AFTER_S ago is down although its row says "started" until
               # the app's late "done" (26 Nov, the costume: 22:49:28 end -> 22:49:47 done; without this the card sat
               # here until that done, the counter leg's rest on top -- `_waved_rest` takes it as the rest now)
               and not (robot_body.STATE.get("last_action") == "pageant" and event_pageant.settled_down()))
        if not (line or event_pageant.active(seq) or arm or _her_voice_on()):
            return True
        if time.monotonic() > deadline:
            turnlog.record("event_tour", phase="debut_wait", over=False, line=line, arm=arm)
            return True
        await asyncio.sleep(TICK_S)


async def _say_line(seq: int, i: int, step: dict) -> bool:
    """A handshake's recorded line, as the debut's is said (event_cues.play_line: the red stop cuts it). Not played
    (not this take, no call, another line) = the handshake goes on in silence, logged: never read by the model instead --
    in the ceremony nobody reads it, and the owner heard this take."""
    from app import event_cues, event_host

    rec = step["line"]
    said, error = False, None
    try:
        pcm, error = await asyncio.to_thread(event_host.recorded_pcm, {"recorded": rec})
        if pcm is not None and _why_not(seq) is None:
            music("duck")                                # the first hand's hit (its 2.6 s sting) under her hello: silence
            result = await event_cues.play_line("tour_" + step["spot"], rec["text"], pcm, lang=rec.get("lang") or "en",
                                                scene_th=step.get("name_th"),
                                                still=lambda: _why_not(seq) is None and STATE["at"] == i)
            said, error = bool(result.get("ok")), result.get("error")
    except Exception:                                    # noqa: BLE001 -- a line never ends the tour
        logger.exception("event tour: the line at %s", step.get("spot"))
        error = "error"
    turnlog.record("event_tour", phase="line", spot=step["spot"], said=said, error=None if said else error)
    return said


def _hello(name: str) -> str | None:
    """'Hello, Khun <name>!' for a guest's name from the booth, or None when the name is not one to say."""
    import unicodedata

    from app import guests

    # "ต้น -2" = the booth's second "ต้น" (owner 28 Nov: every scan kept): said "ต้น" -- its digit used to send the
    # named hello to the no-name one (review 28 Nov).
    name = guests.spoken_name(" ".join(str(name or "").split()))
    if not name or len(name) > NAME_MAX_CHARS:
        return None
    if not all(unicodedata.category(ch)[0] in "LM" or ch in " .'-" for ch in name):
        return None
    if name.lower().startswith("khun ") or name.startswith("คุณ"):
        return "Hello, %s!" % name
    return "Hello, Khun %s!" % name


#: A guest's handshake with no name seen in NAME_LOOK_S: she greets all the same (owner 27 Nov after the rehearsal:
#: "จับมือแขกต่อให้ยังไม่เห็นชื่อก็ต้องพูดทักทายด้วยไหม" -- both guests were shaken in silence, `not_seen`). Her words, read as
#: the named hello is (event_script.READ_RULE_EN). None = the handshake in silence, as before.
NO_NAME_HELLO: str | None = "Hello! It's so nice to meet you!"


async def _name_line(seq: int, i: int, step: dict, since: float) -> bool:
    """A guest's handshake in the ceremony: the camera names the booth guest in front (facewatch.named_since, from
    her arrival) within NAME_LOOK_S = the music ducks and the live model says hello with the name (said_private: her
    words with the name stay out of the log); no name by then = NO_NAME_HELLO the same way (`why` not_seen, `said`
    whether it was). Never ends the tour."""
    from app import event_script, events, facewatch

    said, why = False, "not_seen"
    try:
        deadline = since + NAME_LOOK_S
        text = None
        while True:
            if _why_not(seq) is not None or STATE["at"] != i:
                why = "moved_on"
                break
            name = facewatch.named_since(since)
            if name:
                text = _hello(name)
                why = None if text else "bad_name"
                text = text or NO_NAME_HELLO             # a name not to say: the hello without it
                break
            if time.monotonic() >= deadline:
                text = NO_NAME_HELLO                     # (why stays "not_seen": the row says the name was not there)
                break
            await asyncio.sleep(0.2)
        if text:
            music("duck")
            said = bool(await events.announce(event_script.READ_RULE_EN % text, source="event_tour_name",
                                              still_relevant=lambda: _why_not(seq) is None and STATE["at"] == i,
                                              said_private=True, held_language=False))
            if why not in ("not_seen", "bad_name"):
                why = None if said else "not_sent"
    except Exception:                                    # noqa: BLE001 -- a hello never ends the tour
        logger.exception("event tour: the name at %s", step.get("spot"))
        why = "error"
    turnlog.record("event_tour", phase="name", spot=step["spot"], said=said, why=why)
    return said


#: Each light switch's answer may take this long (the robot's Wi-Fi); only card 1's press waits for it, and only up to
#: LIGHTS_FIRST_CAP_S.
LIGHTS_TIMEOUT_S = 3.0
#: Card 1's press holds the debut's music this long at most for the lights' answer (`lights_first`; owner 25 Nov ~21:50,
#: after rehearsing card 1: "จะมีตอนแรกที่เพลงมาก่อนที่ไฟจะดับอีก" -- the music was heard before the room went dark: the
#: switches were sent beside the screen's start, and the screen is quicker). A switch that answers at all answers its
#: Set and its read-back in a fraction of a second on the LAN (NOT measured on the robot's Wi-Fi: the `pressed` row's
#: `lights_wait_s` is that measure); one that does not would hold the hall silent after the press for up to its two
#: LIGHTS_TIMEOUT_S. Past this cap the music goes anyway -- the switch keeps trying behind it, its row says what it did.
#: 1.5 -> 3.5 (owner 25 Nov ~23:35 "ตอนเปิดเพลงไฟยังไม่ดับเลย ให้ไฟดับก่อนเพลงก็ค่อยมา"): at 23:30:02, 30 s after a server
#: restart, all three switches failed (URLError at the 3 s timeout) and the music went at 1.53 s into a lit room; 22:42-22:53
#: the same switches answered 3/3. Long enough now for a Set tried twice (LIGHTS_SET_TRIES), still a cap.
LIGHTS_FIRST_CAP_S = 3.5
#: The Set's timeout per try, and the pause between: a switch that answers at all answers in ~0.1 s (from the robot, 25
#: Nov 23:33: 75-117 ms); the first contact after a start is what failed (23:42:43, the keep-warm's first look: .62 took
#: 2433 ms). urllib's timeout is per socket step, not per request: a try can outlast it -- the second one may land after
#: the cap (the music is not held longer for it). What fixes a first contact is `lights_keep_warm`; the retry is a spare.
LIGHTS_SET_TRIES = (1.5, 1.5)
LIGHTS_RETRY_GAP_S = 0.2
#: The ceremony call keeps the switches in touch (`lights_keep_warm`): a read-only Switch.GetStatus this often, so the
#: first contact is never card 1's press -- and a row when one stops (or starts again) answering, for the staff's check.
LIGHTS_WARM_S = 30.0


def lights_plan(raw: str | None = None) -> dict[str, list[tuple[bool, list[tuple[str, int]]]]]:
    """CEREMONY_LIGHTS as {moment: [(on, [(ip, channel)]), ...]} -- "moment:on|off:ip/ch,ip/ch;..." (owner 25 Nov ~18:40:
    off at card 1's press, the counter on at Khun Miki and for card 2, the lights all round on for card 3). A moment may
    come twice, once "on" and once "off" (owner ~20:19: the wave = light 1 on, light 3 off). A part that does not read
    is left out."""
    raw = settings.ceremony_lights if raw is None else raw
    plan: dict[str, list[tuple[bool, list[tuple[str, int]]]]] = {}
    for part in (raw or "").split(";"):
        bits = part.strip().split(":", 2)
        if len(bits) != 3 or bits[1].strip().lower() not in ("on", "off"):
            continue
        moment = bits[0].strip()
        targets = lights_targets(bits[2])
        if moment and targets:
            plan.setdefault(moment, []).append((bits[1].strip().lower() == "on", targets))
    return plan


def lights_moment(name: str) -> bool:
    """The lights of one moment of the ceremony (`lights_plan`), sent in the background: never awaited, never a reason
    for anything to stop. False = nothing set for it (the PC, the sales room) or no loop to send from."""
    return bool(_send_lights(name))


def _send_lights(name: str) -> list:
    """`lights_moment`'s sending: one background task per entry of the moment (kept by event_host._tasks -- they outlive
    whoever sent them), [] when nothing is set for it or there is no loop."""
    entries = lights_plan().get(name)
    if not entries:
        return []
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return []
    from app import event_host

    tasks = []
    for on, targets in entries:
        task = loop.create_task(_lights(name, on, targets))
        event_host._tasks.add(task)
        task.add_done_callback(event_host._tasks.discard)
        tasks.append(task)
    return tasks


async def lights_first(name: str, cap: float | None = None) -> tuple[float | None, bool | None]:
    """The lights of one moment sent as `lights_moment` sends them, then waited for: until every switch of it has
    answered (off, on, "sent", "failed" -- an answer either way) or `cap` seconds (LIGHTS_FIRST_CAP_S), whichever comes
    first. Past the cap nothing is cancelled: the sending goes on in the background and its row comes as ever. Never
    raises for a switch. (None, None) = nothing set for it, returned without a wait (not even a yield to the loop);
    else (seconds waited, every switch answered within the cap)."""
    tasks = _send_lights(name)
    if not tasks:
        return None, None
    began = time.monotonic()
    # asyncio.wait, not wait_for: the cap must never cancel a switch half way (its Set may be on the wire)
    _, pending = await asyncio.wait(tasks, timeout=LIGHTS_FIRST_CAP_S if cap is None else cap)
    return round(time.monotonic() - began, 2), not pending


async def lights_now(name: str, cap: float | None = None) -> dict:
    """One moment's lights sent and waited for, with what the switches read back (owner 26 Nov ~01:15 "อยากให้เชื่อมตอนคุย
    ไม่เห็นปิดเปิดไฟได้": scene 8's "กำลังปิดไฟล็อบบี้" / "กำลังเปิดไฟล็อบบี้" cues switch the lobby for real -- moments
    `lobby_off` / `lobby_on` of CEREMONY_LIGHTS). `state`: "done" = every switch of it read back as asked (the only one
    a confirm may be ticked on), "partial" = some did, "failed" = none did (or none answered within `cap`, default
    LIGHTS_FIRST_CAP_S -- past it nothing is cancelled, the sending goes on and its row comes as ever), "none" = nothing
    set for it (the PC, the sales room). A "sent" switch (took the order, state not read) is not "done". Never raises."""
    entries = lights_plan().get(name)
    if not entries:
        return {"state": "none", "moment": name, "done": 0, "of": 0, "switches": []}
    try:
        tasks = _send_lights(name)
        if not tasks:
            return {"state": "none", "moment": name, "done": 0, "of": 0, "switches": []}
        _, pending = await asyncio.wait(tasks, timeout=LIGHTS_FIRST_CAP_S if cap is None else cap)
    except Exception:                                    # noqa: BLE001 -- the lights never end anything
        logger.exception("event tour: lights_now(%s)", name)
        return {"state": "failed", "moment": name, "done": 0, "of": 0, "switches": []}
    switches: list[dict] = []
    done = of = 0
    for (on, targets), task in zip(entries, tasks):
        want = "on" if on else "off"
        of += len(targets)
        if task in pending or task.cancelled() or task.exception() is not None:
            switches += [{"ip": ip, "ch": ch, "want": want, "state": "no_answer"} for ip, ch in targets]
            continue
        for r in task.result() or []:
            switches.append({"ip": r.get("ip"), "ch": r.get("ch"), "want": want, "state": r.get("state")})
            done += r.get("state") == want
    state = "done" if of and done == of else ("partial" if done else "failed")
    return {"state": state, "moment": name, "done": done, "of": of, "switches": switches}


#: Her lights lines read the switches first (owner 26 Nov ~09:00: "หุ่นต้องรู้ไหมว่าไฟเปิดหรือปิดอยู่ อย่างไฟเปิดอยู่ มิกิบอกให้
#: เปิด หุ่นก็ต้องตอบประมาณว่า ไฟเปิดแล้ว" -- event_order._lights_already): the read holds her answer this long at most. A
#: switch answers in ~0.1 s from the robot (25 Nov 23:33: 75-117 ms) and the keep-warm keeps a slow first contact away
#: from her line; past the cap = not known, and the line goes as it always did (switching).
LIGHTS_READ_CAP_S = 1.0


def _read_switch(ip: str, channel: int) -> str | None:
    """Read-only: Switch.GetStatus of one channel -- "on" / "off" as the switch says, None when it did not answer with a
    Shelly switch's status (`_probe`'s rule: a JSON object with a boolean `output`). Never sets anything, never raises."""
    import json
    import urllib.request

    try:
        with urllib.request.urlopen("http://%s/rpc/Switch.GetStatus?id=%d" % (ip, channel),
                                    timeout=LIGHTS_READ_CAP_S) as r:
            doc = json.loads(r.read().decode("utf-8"))
    except Exception:                                    # noqa: BLE001
        return None
    out = doc.get("output") if isinstance(doc, dict) else None
    return ("on" if out else "off") if isinstance(out, bool) else None


async def lights_read(name: str, cap: float | None = None) -> dict:
    """What the switches of one moment say NOW, read-only (Switch.GetStatus, nothing set). `state`: "already" = every
    switch of it read back and each is as the moment asks (its lights are already off / on), "not" = at least one read
    otherwise, "unknown" = some did not answer within `cap` (default LIGHTS_READ_CAP_S) and none read otherwise, "none" =
    nothing set for it (the PC, the sales room). A read still out after the cap goes on in its thread and is dropped.
    Never raises."""
    entries = lights_plan().get(name)
    if not entries:
        return {"state": "none", "moment": name, "read": 0, "of": 0, "switches": []}
    wanted = [("on" if on else "off", ip, ch) for on, targets in entries for ip, ch in targets]
    try:
        tasks = [asyncio.ensure_future(asyncio.to_thread(_read_switch, ip, ch)) for _, ip, ch in wanted]
        await asyncio.wait(tasks, timeout=LIGHTS_READ_CAP_S if cap is None else cap)
    except Exception:                                    # noqa: BLE001 -- the lights never end anything
        logger.exception("event tour: lights_read(%s)", name)
        return {"state": "unknown", "moment": name, "read": 0, "of": len(wanted), "switches": []}
    switches, same, other = [], 0, 0
    for (want, ip, ch), task in zip(wanted, tasks):
        got = task.result() if task.done() and not task.cancelled() and task.exception() is None else None
        switches.append({"ip": ip, "ch": ch, "want": want, "state": got or "no_answer"})
        same += got == want
        other += got is not None and got != want
    state = "not" if other else ("already" if same == len(wanted) else "unknown")
    return {"state": state, "moment": name, "read": same + other, "of": len(wanted), "switches": switches}


# ---- the lights' state on the staff pages (owner 26 Nov ~10:50) -------------------------------------------------------
# "ไฟล็อบบี้ชั้น 1 ดับ ไม่เห็นบอกสถานะเลย" + "สถานะการเชื่อมจอด้วย ไม่งั้นเราจะรู้ได้ยังไง": with the robot upstairs, card 1's
# press would switch the lobby's lights off downstairs (the switches are on the robot's Wi-Fi) and the pages said nothing
# of them. Every switch of CEREMONY_LIGHTS is read back (Switch.GetStatus -- read-only, never a Set) in the background,
# at most every LIGHTS_STATUS_S while a page polls, and every Set's own read-back counts as a reading: the poll itself
# never waits for a switch.

#: How old a reading may get before a page's poll asks the switches again (read-only, in the background).
LIGHTS_STATUS_S = 5.0
#: (ip, channel) -> (state "on" / "off" / None = did not answer, time.time() of the reading)
_LIGHTS_SEEN: dict[tuple[str, int], tuple[str | None, float]] = {}
_LIGHTS_STATUS: dict = {"task": None, "read_at": None}


def _lights_seen(ip, ch, state: str | None, at: float | None = None) -> None:
    """A reading of one switch, stamped `at` (when it was asked; default now). Never over a NEWER reading (review 26 Nov:
    a background GetStatus asked just before card 1's Set, written after it, said "on" for 5 s over the Set's "off")."""
    try:
        key = (str(ip), int(ch))
    except (TypeError, ValueError):
        return
    at = time.time() if at is None else float(at)
    old = _LIGHTS_SEEN.get(key)
    if old is not None and old[1] > at:
        return
    _LIGHTS_SEEN[key] = (state if state in ("on", "off") else None, at)


#: When the lights were last SWITCHED (or found already so by event_order._lights_already), by what was asked: {"on" |
#: "off": time.time()}. Read by her act-claim check (app/ceremony_recital.py, review 28 Nov): "the lights are on" after
#: card 2's `lights_moment("card2")` or the already-on swap is true, though no lights LINE played.
_LIGHTS_SWITCHED: dict[str, float] = {}


def note_lights(want: str, at: float | None = None) -> None:
    if want in ("on", "off"):
        _LIGHTS_SWITCHED[want] = time.time() if at is None else float(at)


def lights_switched(want: str) -> float | None:
    """time.time() of the last switching (or already-so reading) of the lights to `want`; None = not since start."""
    return _LIGHTS_SWITCHED.get(want)


def reset_lights_status() -> None:
    """Forget every reading (tests; a restart starts with none)."""
    _LIGHTS_SEEN.clear()
    _LIGHTS_SWITCHED.clear()
    task = _LIGHTS_STATUS.get("task")
    if task is not None and not task.done():
        task.cancel()
    _LIGHTS_STATUS.update(task=None, read_at=None)


def lights_switches() -> list[tuple[str, int]]:
    """Every switch of CEREMONY_LIGHTS once, in the order the setting first names it."""
    out: list[tuple[str, int]] = []
    for entries in lights_plan().values():
        for _on, targets in entries:
            for t in targets:
                if t not in out:
                    out.append(t)
    return out


def lights_names(raw: str | None = None) -> dict[tuple[str, int], str]:
    """CEREMONY_LIGHTS_NAMES as {(ip, channel): name} -- "ip/ch=ชื่อ,ip/ch=ชื่อ"; a part that does not read is left out, a
    name is cut to 40 characters (it is shown, never sent anywhere)."""
    raw = settings.ceremony_lights_names if raw is None else raw
    out: dict[tuple[str, int], str] = {}
    for part in (raw or "").split(","):
        where, eq, name = part.partition("=")
        name = name.strip()[:40]
        if not eq or not name:
            continue
        target = lights_targets(where)
        if len(target) == 1:
            out[target[0]] = name
    return out


async def _refresh_lights(switches: list[tuple[str, int]]) -> None:
    asked = time.time()
    try:
        got = await asyncio.gather(*(asyncio.to_thread(_read_switch, ip, ch) for ip, ch in switches))
        for (ip, ch), state in zip(switches, got):
            _lights_seen(ip, ch, state, at=asked)        # the time it was ASKED: a Set's read-back since is newer
    except Exception:                                    # noqa: BLE001 -- a page's line, never anything else
        logger.exception("event tour: reading the lights for the staff pages")
    finally:
        _LIGHTS_STATUS["read_at"] = time.time()


def lights_status() -> dict | None:
    """The `lights` of /event/state and /ceremony/state: {"switches": [{"name_th", "ip", "ch", "state": "on" | "off" |
    "no_answer" | "unknown" (not read yet), "age_s"}], "answering", "of", "read_at"}; None = no CEREMONY_LIGHTS (the PC,
    the sales room: no key). What was last read -- a read older than LIGHTS_STATUS_S is started in the background, never
    waited for here. Never raises."""
    try:
        switches = lights_switches()
        if not switches:
            return None
        now = time.time()
        task, read_at = _LIGHTS_STATUS.get("task"), _LIGHTS_STATUS.get("read_at")
        if (task is None or task.done()) and (read_at is None or now - read_at >= LIGHTS_STATUS_S):
            try:
                _LIGHTS_STATUS["task"] = asyncio.get_running_loop().create_task(_refresh_lights(switches))
            except RuntimeError:                         # no loop (a script): what was read, as it is
                pass
        names = lights_names()
        rows = []
        for k, (ip, ch) in enumerate(switches):
            state, at = _LIGHTS_SEEN.get((ip, ch), (None, None))
            rows.append({"name_th": names.get((ip, ch)) or "ไฟ %d" % (k + 1), "ip": ip, "ch": ch,
                         "state": state if state else ("no_answer" if at is not None else "unknown"),
                         "age_s": None if at is None else round(max(0.0, now - at), 1)})
        return {"switches": rows, "answering": sum(1 for r in rows if r["state"] in ("on", "off")), "of": len(rows),
                "read_at": read_at}
    except Exception:                                    # noqa: BLE001 -- the page's poll comes first
        logger.exception("event tour: the lights' state")
        return None


def lights_targets(raw: str) -> list[tuple[str, int]]:
    """"ip/ch,ip/ch" as [(ip, channel)]: private IPv4 ("192.168.", "10.", "172.16-31.") and a channel 0-3 only --
    anything else is left out (the setting builds a URL the robot fetches)."""
    import ipaddress

    out: list[tuple[str, int]] = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part or "/" not in part:
            continue
        ip, _, ch = part.partition("/")
        try:
            addr = ipaddress.IPv4Address(ip.strip())
            channel = int(ch.strip())
        except ValueError:
            continue
        if addr.is_private and not addr.is_loopback and 0 <= channel <= 3 and (str(addr), channel) not in out:
            out.append((str(addr), channel))
    return out


def _switch(ip: str, channel: int, on: bool) -> dict:
    """Shelly Gen4 local RPC: Switch.Set, then Switch.GetStatus read back -- "off" = the switch says so, "sent" = it took
    the order but its state was not read, "failed" = nothing reached it."""
    import json
    import urllib.request

    base = "http://%s/rpc/" % ip
    err = first = None
    tries = 0
    for n, timeout in enumerate(LIGHTS_SET_TRIES):
        if n:
            time.sleep(LIGHTS_RETRY_GAP_S)
        tries += 1
        try:
            with urllib.request.urlopen("%sSwitch.Set?id=%d&on=%s" % (base, channel, "true" if on else "false"),
                                        timeout=timeout) as r:
                r.read()
            err = None
            break
        except Exception as e:                           # noqa: BLE001 -- tried once more (25 Nov 23:30: first contact)
            err = e
            first = first or e
    if err is not None:
        return {"ip": ip, "ch": channel, "state": "failed", "why": type(err).__name__, "reason": _reason(err),
                "tries": tries}
    # a Set saved by its second try says so (review 25 Nov: otherwise "done 3/3" reads like a clean first try, and the log
    # cannot tell the keep-warm working from the retry quietly rescuing it)
    rescued = {"tries": tries, "first_reason": _reason(first)} if first is not None else {}
    try:
        with urllib.request.urlopen("%sSwitch.GetStatus?id=%d" % (base, channel), timeout=LIGHTS_TIMEOUT_S) as r:
            doc = json.loads(r.read().decode("utf-8"))
        out = doc.get("output") if isinstance(doc, dict) else None
        if not isinstance(out, bool):
            # not a switch's status (a 200 from something else at that address): taken, not read -- never "off" by default
            # (lights review 26 Nov; _read_switch / _probe keep the same rule)
            return {"ip": ip, "ch": channel, "state": "sent", "why": "no_output", **rescued}
        return {"ip": ip, "ch": channel, "state": "on" if out else "off", **rescued}
    except Exception as e:                               # noqa: BLE001
        return {"ip": ip, "ch": channel, "state": "sent", "why": type(e).__name__, **rescued}


def _reason(e: BaseException) -> str:
    """What the error says ("timed out", "[Errno 113] No route to host"...) -- the class name alone (URLError) told
    nothing on 25 Nov 23:30. Switch addresses only, never more than 80 characters."""
    return str(getattr(e, "reason", None) or e)[:80]


def _probe(ip: str) -> dict:
    """Read-only: Switch.GetStatus of channel 0 -- whether the SWITCH answers. Never sets anything. Its answer must be a
    Shelly switch's status, a JSON object with its `output` (as `_switch` reads it back): any HTTP 200 was "answers"
    before (review 26 Nov round 6) -- a router's page, a captive portal or another device at that DHCP address read GO
    on the morning card, and the card-1 Set then went nowhere. Not that = not ok, "not a Shelly switch"."""
    import json
    import urllib.request

    began = time.monotonic()
    try:
        with urllib.request.urlopen("http://%s/rpc/Switch.GetStatus?id=0" % ip, timeout=LIGHTS_TIMEOUT_S) as r:
            body = r.read()
    except Exception as e:                               # noqa: BLE001
        return {"ip": ip, "ok": False, "why": type(e).__name__, "reason": _reason(e)}
    ms = round((time.monotonic() - began) * 1000)
    try:
        doc = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, AttributeError):
        doc = None
    if not isinstance(doc, dict) or "output" not in doc:
        return {"ip": ip, "ok": False, "why": "NotShelly", "reason": "not a Shelly switch", "ms": ms}
    return {"ip": ip, "ok": True, "ms": ms}


async def lights_keep_warm(still: "Callable[[], bool]") -> None:
    """While `still()` (the ceremony call this was started for): every switch of CEREMONY_LIGHTS asked GetStatus at once
    and every LIGHTS_WARM_S. Owner 25 Nov ~23:35 "ให้ไฟดับก่อนเพลง": the card-1 press 30 s after a restart was the switches'
    first contact, and it failed. One row at the first look, then a row only when a switch's answer changes. Nothing
    set for the lights = returns at once. Never raises, never sets a switch."""
    ips = sorted({ip for entries in lights_plan().values() for _, targets in entries for ip, _ in targets})
    if not ips:
        return
    last: dict[str, bool] = {}
    try:
        while still():
            results = await asyncio.gather(*(asyncio.to_thread(_probe, ip) for ip in ips))
            now = {r["ip"]: r["ok"] for r in results}
            if now != last:
                turnlog.record("event_tour", phase="lights_check", results=list(results),
                               answering=sum(1 for ok in now.values() if ok), of=len(ips))
                last = now
            slept = 0.0
            while slept < LIGHTS_WARM_S and still():
                await asyncio.sleep(1.0)
                slept += 1.0
    except Exception:                                    # noqa: BLE001 -- the lights never end anything
        logger.exception("event tour: keeping the lights in touch")


async def _lights(moment: str, on: bool, targets: list[tuple[str, int]]) -> list[dict]:
    """Every switch of one moment at once; one `event_tour` row says what each did."""
    try:
        results = await asyncio.gather(*(asyncio.to_thread(_switch, ip, ch, on) for ip, ch in targets))
    except Exception:                                    # noqa: BLE001 -- the lights never end the card
        logger.exception("event tour: the lights (%s)", moment)
        return []
    for r in results:
        # a switch's own read-back after its Set is a reading of it (the staff pages' `lights`); "sent" / "failed" are not
        if r.get("state") in ("on", "off"):
            _lights_seen(r.get("ip"), r.get("ch"), r["state"])
    want = "on" if on else "off"
    if any(r.get("state") in (want, "sent") for r in results):
        note_lights(want)                                # (a switching that got somewhere: her act-claim check)
    turnlog.record("event_tour", phase="lights", moment=moment, want=want, results=[dict(r) for r in results],
                   done=sum(1 for r in results if r["state"] == want), of=len(results))
    return list(results)


async def _release_box_when_still() -> bool:
    """Out of the box all of it, then stopped on the way to the corner: seen still = the latch goes ("out"); not seen
    still = it stays "not_still", as after the walk out itself (staff look, and clear it by hand)."""
    from app import event_box, event_host

    try:
        if await event_host._wheels_still(lambda: True) is not False:
            event_box.outcome("out")
            return True
    except Exception:                                    # noqa: BLE001 -- the latch stays, as when not seen still
        logger.exception("event tour: the box after the stop on the way to the corner")
    return False


async def _line_over(seq: int, saying: "asyncio.Task | None") -> bool:
    """After the hand is down: the step's line is out and her voice is over (LINE_OVER_S at most) before the next walk.
    False = the tour ended meanwhile."""
    deadline = time.monotonic() + LINE_OVER_S
    while saying is not None:
        why = _tick(seq)
        if why is not None:
            saying.cancel()
            await _end_and_stop_leg(seq, why)
            return False
        if time.monotonic() > deadline or (saying.done() and not _her_voice_on()):
            break
        await asyncio.sleep(TICK_S)
    return True


def music(op: str, **kw) -> bool:
    """The catwalk music on the room's screen (app/face_mirror.catwalk; owner 24 Nov: "เพลง catwalk ... เปิดจนกว่าหุ่นจะเดิน
    ครบหมดนะ"). True = the screen's part took it (its switch, the ceremony's call, something to act on). Never a reason for
    anything to fail."""
    if not getattr(settings, "catwalk_music", False):
        return False
    try:
        from app import face_mirror

        return bool(face_mirror.catwalk(op, **kw))
    except Exception:                                    # noqa: BLE001 -- music never ends the tour
        logger.exception("event tour: the music (%s)", op)
        return False


def _her_voice_on() -> bool:
    from app import session as session_module

    session = session_module._active
    until = float(getattr(session, "_play_until", 0.0) or 0.0) if session is not None else 0.0
    return until > time.monotonic()


def _chassis() -> bool:
    try:
        from app import robot_chassis

        return bool(robot_chassis.configured())
    except Exception:                                    # noqa: BLE001
        return False


async def _where():
    """(x, y, heading deg) from the board, or None (no chassis here, or it did not answer)."""
    if not _chassis():
        return None
    try:
        from app import robot_chassis

        pose = await asyncio.wait_for(robot_chassis.pose(), 3.0)
        return float(pose["x"]), float(pose["y"]), math.degrees(float(pose["yaw"]))
    except Exception:                                    # noqa: BLE001
        logger.exception("event tour: no pose for the next leg")
        return None


async def _leg(seq: int, i: int, step: dict) -> bool:
    from app import event_host

    doc = event_host.load() or {}
    spot = (doc.get("spots") or {}).get(step["spot"])
    dock = event_host.dock_doc(doc)
    here = await _where()
    if here is None and _chassis():
        # the turn round needs the heading: the board's MoveTo would turn her round blind otherwise
        _end(seq, "no_pose", where=i)
        return False
    # the counter's walk ends in Khun Miki's handshake: straight in from its head-on point (owner 23 Nov); the walk back
    # after the guests does not (a plan noted before 23 Nov has no `head_on`: as it was)
    via_heading, STATE["via_heading"] = STATE.get("via_heading"), None    # the first leg after the wave only
    at_corner, STATE["at_corner"] = bool(STATE.get("at_corner")), False
    fix = await _pole_fix(spot, here, doc.get("spots") or {})
    came_from = next((s["spot"] for s in reversed((STATE.get("plan") or [])[:i]) if s.get("kind") == "walk"), None)
    steps = tour_leg_steps(spot, here, dock, step, at_corner=at_corner, via_heading=via_heading, fix=fix,
                           spots=doc.get("spots") or {}, came_from=came_from)
    if not steps:
        _end(seq, "no_spot", where=i)
        return False
    STATE["phase"] = "walking"
    music("walk", track="guests" if any(s["kind"] == "handshake" for s in STATE["plan"][:i]) else "walk")
    music("unduck")
    hand = STATE.pop("hand_rested", None)
    rested_at, rested_by = (hand, "handshake") if hand else _waved_rest(seq, i)
    name_th = (spot or {}).get("name_th") or step["spot"]
    # the opening's wave on this walk (`_wave_and_line` left it for the first leg, CEREMONY_WAVE_WALKING): asked on every
    # try of the leg until one got the hand up or the line out (`begun`) -- a try refused at its gates never waved
    wave = STATE.get("wave_walk") if i == 0 else None
    again, gate_until = 0, None
    while True:
        set_out = time.time()
        gate_ok = gate_until is None or time.monotonic() < gate_until
        on_way = (lambda run, wave=wave: _wave_on_the_way(seq, wave, run)) if wave and not wave["begun"] else None
        went = await _walk(seq, step["spot"], name_th, steps, dock, where=i, back=bool(step.get("back")),
                           rested_at=rested_at, rested_by=rested_by, retry=again < LEG_AGAIN_TRIES, gate_retry=gate_ok,
                           while_walking=on_way, to_end=_to_end_ok(list(STATE.get("plan") or []), i))
        if went == LEG_TO_END:
            return LEG_TO_END
        if went == GATE_AGAIN:
            # the map's gates refused the leg as it began (`_gate_again`): a gap, the card's own ends watched, then the
            # leg again from where she stands -- until GATE_AGAIN_S from the first refusal (then `gate_ok` is False and
            # the walk's refusal ends the card as before)
            if gate_until is None:
                gate_until = time.monotonic() + GATE_AGAIN_S
            gap_end = time.monotonic() + GATE_AGAIN_GAP_S
            while time.monotonic() < gap_end:
                why = _tick(seq)
                if why is not None:
                    await _end_and_stop_leg(seq, why)
                    return False
                await asyncio.sleep(TICK_S)
        elif went != LEG_AGAIN:
            return bool(went)
        else:
            again += 1
        # someone stood in her way through the walk's whole patience (`_blocked_again`): once more, from where she
        # stands now -- the leg as `planned` from here (no box heading: she has walked since). A gate's refusal
        # (GATE_AGAIN): she never set out -- the leg as first planned, its corner way and all (review 26 Nov)
        here = await _where()
        if here is None and _chassis():
            _end(seq, "no_pose", where=i)
            return False
        fix = await _pole_fix(spot, here, doc.get("spots") or {})
        steps = tour_leg_steps(spot, here, dock, step, at_corner=at_corner,
                               via_heading=via_heading if went == GATE_AGAIN else None, fix=fix,
                               spots=doc.get("spots") or {}, came_from=came_from)
        if not steps:
            _end(seq, "no_spot", where=i)
            return False
        from app import robot_body

        if robot_body.STATE.get("last_action") == "rest":
            rested_at, rested_by = set_out, "rest"       # that try's own rest, nothing since (event_walk._rest_holds)
    return False


#: The poles' fix kept only this near the board's own pose (metres, degrees): standing still the board was right to
#: 0.05 m / 0.3 deg at the box's out point (30 Nov) -- further off is a wrong match (a leg, a guest's bag), not her.
POLE_FIX_MAX_M = 0.5
POLE_FIX_MAX_DEG = 8.0


async def _pole_fix(spot: dict | None, here, spots: dict | None = None) -> tuple[float, float, float] | None:
    """Where she stands as the barrier poles say (app/pole_fix), for a `straight` spot's leg -- to it, or out of it
    (`spots`: the event file's, `straight_from`): (x, y, heading deg) -- or
    None: not such a spot, no pose, the poles not seen / not agreeing / too far from the board (the board's pose then,
    logged `pole_fix`)."""
    cfg = (spot or {}).get("straight")
    # (not for the way OUT of the straight spot: facing Khun Miki the poles are behind her, outside the lidar's 218 deg --
    # review 30 Nov: too_few every time, seconds standing after his hand; that way goes by the board's pose)
    poles = cfg.get("poles") if isinstance(cfg, dict) else None
    if here is None or here[2] is None or not isinstance(poles, dict) or not poles:
        return None
    from app import pole_fix

    known = {k: p for k, p in ((k, _xy(v)) for k, v in poles.items()) if p is not None}
    got = await pole_fix.fix(known)
    if not got or got.get("pose") is None:
        turnlog.record("event_tour", phase="pole_fix", ok=False, why=(got or {}).get("why") or "no_read",
                       found=(got or {}).get("found"))
        logger.warning("event tour: the poles did not fix her pose (%s) -- the board's pose", (got or {}).get("why"))
        return None
    x, y, yaw = got["pose"]
    bx, by, byaw = got["board"]
    off_m, turn = math.hypot(x - bx, y - by), _wrap_deg(math.degrees(yaw - byaw))
    ok = off_m <= POLE_FIX_MAX_M and abs(turn) <= POLE_FIX_MAX_DEG
    turnlog.record("event_tour", phase="pole_fix", ok=ok, seen=got.get("seen"), left_out=got.get("left_out"),
                   off_m=round(off_m, 3), turn_deg=round(turn, 1), residual_m=round(float(got["residual_m"]), 3),
                   tries=got.get("tries"))
    if not ok:
        logger.warning("event tour: the poles say %.2f m / %.1f deg off the board -- a wrong match: the board's pose",
                       off_m, turn)
        return None
    # the fix was read against its own board pose; `here` is the board's too, moments before, standing: the poles'
    # pose of `here` = here moved by the same difference
    hx, hy, hh = float(here[0]), float(here[1]), float(here[2])
    return hx + (x - bx), hy + (y - by), _wrap_deg(hh + turn)


def tour_leg_steps(spot: dict | None, here, dock: dict | None, step: dict, *, at_corner: bool = False,
                   via_heading: float | None = None, fix=None, spots: dict | None = None,
                   came_from: str | None = None) -> list[dict] | None:
    """`_leg`'s steps for a `planned` walk step from `here` (x, y, heading deg | None), pure: scripts/floor_sim.py
    `ceremony` walks the same. `at_corner`: waved at the corner (`wave_at_via`) -- she stands on it, facing the guests --
    straight up to Khun Miki from there, no corner again (a point under her feet: a turn to nowhere) and no head-on point
    (that is the way without the corner). `via_heading`: the way she walked out of the box (the first leg after it).
    A guest's leg (`guest`, `planned`) turns on the spot at TURN_ONLY_W_SPIN; every other leg at board_walk's own rate."""
    # its first turn before the map's gates (`turn_first`, walking audit 29 Nov: the round's end leg from the guests)
    return turn_first(leg_steps(spot, here, dock, head_on=bool(step.get("head_on")) and not at_corner,
                                via=None if at_corner else step.get("via"), glide=step.get("glide"),
                                end=bool(step.get("back")), via_heading=via_heading,
                                turn_w_spin=TURN_ONLY_W_SPIN if step.get("guest") else None, fix=fix,
                                spots=spots, came_from=came_from))


def _waved_rest(seq: int, i: int) -> tuple[float | None, str]:
    """The arm's rest for leg `i` when no handshake just put it down: a leg with no hand before it in the plan (the
    counter leg up to Khun Miki, right after the wave) names this press's own pageant run, by its `since` -- the app
    ends that pageant with group 99 before its "done", so the leg's own rest was a second group 99 behind the app's 3 s
    cooldown (25-26 Nov: line_done -> wheels 12-13 s in all 8 runs, ~5 s of it that). event_walk._pageant_rest_holds
    takes it only for that run's done (or its end ARM_SETTLED_AFTER_S old) with nothing since -- else the leg rests the
    arm as before. Any other leg: (None, "rest")."""
    if any(s.get("kind") == "handshake" for s in (STATE.get("plan") or [])[:i]):
        return None, "rest"
    from app import event_pageant

    run = event_pageant.STATE
    since = float(run.get("since") or 0.0)
    if run.get("seq") != seq or since <= 0:
        return None, "rest"                              # no pageant of this press (refused, the fallback wave, none)
    return since, "pageant"


async def _walk(seq: int, spot_id: str, name_th: str, steps: list[dict], dock, *, where: int | None,
                back: bool = False, rested_at: float | None = None, wheels: bool = True, cut: str = "leg_cut",
                box_of: float | None = None, rested_by: str = "rest", soft: bool = False, corner: bool = False,
                retry: bool = False, gate_retry: bool = False, while_walking=None, to_end: bool = False) -> bool | str:
    """One walk of the card, watched to its end: a tour leg (`where` = its step), or the ceremony's walk out of the box
    (`where` None, `rested_at` = the arm rested in the countdown, `wheels` False: held at the box door is its own
    patience, not an E-stop, `cut` = its end short, `box_of` = its forward_m: OUT only with all of it walked, by the
    board's poses -- not out = how far it went kept by the latch, app/event_box.py). Card 1 of the Event page asks for
    room and says it did not get there, as every scene's walk; the ceremony's (cue-only) says nothing. `retry` (a tour
    leg, `_leg`): a walker the lidar held through its patience and nothing else (`_blocked_again`) = LEG_AGAIN, not the
    card's end."""
    from app import event_host

    await _call_back(seq)                                # the ceremony's: no walk sets out while its call re-dials
    why = _tick(seq)
    if why is not None:
        await _end_and_stop_leg(seq, why)
        return False
    done = asyncio.Event()
    out: dict = {}
    speaks = STATE["owner"] == "event"

    async def ended(run) -> None:
        out.update(state=run.state, reason=run.reason, started=run.saw_started, met=getattr(run, "met", None),
                   blocked_by=getattr(run, "blocked_by", None), steps=len(getattr(run, "steps", None) or []))
        with contextlib.suppress(Exception):
            out["reason_th"] = run.view().get("reason_th")
        if box_of is not None:
            # the walker's real end (its closing `@@ forward_line`, or none): however it ended -- arrived, cut by a
            # tick here, a person's stop -- where she stands is the box's to know (app/event_box.py: no walker
            # started = the arm back; set out = used for good, how far kept or "not known"), whoever listens now
            from app import event_box

            out["box"] = event_box.walk_ended(run, box_of, tol_m=event_host.WALKED_OUT_TOL_M, first_step=corner)
            out["walked"] = event_walk.walked_m(run)
            out["out_of_box"] = out["box"] == "full"
            if corner and out["out_of_box"] and run.state != "arrived":
                # the walk out done, then stopped on the way to the corner -- by anything, a person's stop too: out of
                # the box, the latch must not outlive it (final review 25 Nov 05:5x). From HERE, the walker's own end:
                # the card's tick may see a person's stop first and leave its wait (25 Nov ~12:00: the release after
                # the wait was then never reached). Detached: it outlives the card; the card's way on waits for it
                task = asyncio.get_running_loop().create_task(_release_box_when_still())
                event_host._tasks.add(task)
                task.add_done_callback(event_host._tasks.discard)
                out["release"] = task
        if run.state == "arrived" and run.spot != event_host.FORWARD_SPOT:
            event_host._count_arrival(run.spot)
        done.set()

    async def told(run, what: str) -> None:
        # someone in the way: she asks for room, as every scene's walk does (event_host._callbacks)
        if not speaks or what != "held" or STATE["seq"] != seq or STATE["ended"] is not None:
            return
        now = time.monotonic()
        if now - STATE["held_said"] < event_host.HELD_SAY_EVERY_S:
            return
        STATE["held_said"] = now
        await event_host._say(event_host.held_text(), "event_held",
                              lambda: STATE["leg"] is run and event_walk.current() is run and bool(run.held_at))

    _note()
    walk = await event_walk.start(spot_id, name_th, steps, dock=dock, on_end=ended, on_event=told,
                                  stops_seen=STATE["stops_seen"], beat=False, rested_at=rested_at, rested_by=rested_by)
    if not walk.get("ok"):
        if gate_retry and walk.get("error") == "gate" and _gate_again(seq, _refused_out(walk)):
            # the map's gates refused it inside event_walk.start's GATE_WAIT_S -- where the robot's refusal lands (review
            # 26 Nov: the `ended` path below never sees it, the walker never said started): tried again (`_leg`)
            turnlog.record("event_tour", phase="leg_gate_again", spot=spot_id,
                           reason=(_refused_out(walk).get("reason") or "")[:120])
            return GATE_AGAIN
        if soft and _why_not(seq) is None and walk.get("error") != "stop_latched":
            # `soft` (the turn before the wave): refused before a wheel turned -- Q / the laser's fit just out of the box
            # (a turn-only route is a map route), the arm, the call -- she waves where she stands (review 25 Nov 02:3x:
            # this branch ended the whole opening). A latch from a person's stop (B, the robot's screen) still ends it.
            turnlog.record("event_tour", phase="soft_walk_refused", error=walk.get("error"))
            return False
        # refused before it set out (the arm not at rest, the latch, Q, a stop during the arm's rest ...)
        _end(seq, _why_not(seq) or ("leg_refused" if where is not None else "debut_refused"),
             detail_th=walk.get("error_th"), where=where)
        return False
    run = event_walk.current()
    if run is None or run.id != (walk.get("run") or {}).get("id", run.id):
        run = None
    STATE["leg"] = run
    if run is not None:
        run.by = "card1"                                 # the phones' next move: card 1's rows, never its step again
    if while_walking is not None and run is not None:
        # the opening's wave on the walk up to Khun Miki (`_wave_on_the_way`): its own task, alongside this watch -- the
        # first handshake waits it out (`_wave_walk_over`); a card's end brings its hand down (`_end` -> `_hand_down`)
        STATE["waving"] = asyncio.get_running_loop().create_task(while_walking(run))
    if box_of is not None:
        STATE["box_run"] = (run.id if run is not None else "?")   # a walker of this press: its own end says the arm
        late = time.monotonic() - float(STATE.get("impact") or time.monotonic())
        if STATE.get("reveal") and late > LATE_NOTE_S:
            # measured once the walker is out (6c, review 23 Nov): the walk's own rest of the arm -- redone inside
            # `event_walk.start` when the build's did not hold -- is in it
            _add_note("walk_out", LATE_TH % late)
            turnlog.record("event_tour", phase="late_walk_out", late_s=round(late, 2))
    turnlog.record("event_tour", phase="leg", spot=spot_id, back=back,
                   turned=any(s.get("do") == "turn" for s in steps))
    first, read_at, moved = None, 0.0, not wheels
    paused, held_from = 0.0, None                        # the lidar's holds since `first`: not on the clock
    while not done.is_set():
        why = _tick(seq, leg=run)
        if why is None and not moved and run is not None and run.saw_started and run.state == "walking":
            # the wheels since this walker set out (WHEELS_STILL_END_S): no movement at all = an E-stop left in -- the
            # time the LIDAR holds her (someone it sees in her way, board_walk's `held` by "lidar") not counted, and the
            # clock on again the moment that clears (crowd review 26 Nov; see WHEELS_MOVED_DEG)
            now = time.monotonic()
            lidar = run.held_at is not None and getattr(run, "held_by", None) == "lidar"
            if lidar and held_from is None:
                held_from = now
            elif not lidar and held_from is not None:
                paused += now - held_from if first is not None else 0.0
                held_from = None
            if now >= read_at:
                read_at = now + POSE_EVERY_S
                pose = await _where()
                if pose is not None:
                    if first is None:
                        first, paused = (pose, now), 0.0
                        held_from = now if held_from is not None else None
                    elif (math.hypot(pose[0] - first[0][0], pose[1] - first[0][1]) >= WHEELS_MOVED_M
                          or abs(_wrap_deg(pose[2] - first[0][2])) >= WHEELS_MOVED_DEG):
                        moved = True
                    elif now - first[1] - paused - (now - held_from if held_from is not None else 0.0) \
                            >= WHEELS_STILL_END_S:
                        why = "wheels_still"
        if why is not None:
            await _end_and_stop_leg(seq, why, leg=run)
            return False
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(done.wait(), TICK_S)
    STATE["leg"] = None
    _leg_over_call_lost()
    if out.get("state") != "arrived" and _reached_low_q(seq, out):
        # she got there (board_walk checks Q only after the step's point and its heading: `_reached_low_q`) -- arrived,
        # and the next leg's own start gate asks Q again before any wheel turns
        turnlog.record("event_tour", phase="leg_low_q_end", spot=spot_id, reason=(out.get("reason") or "")[:120])
        out["state"] = "arrived"
    if out.get("state") == "arrived" and box_of is not None and not out.get("out_of_box"):
        # arrived short of its forward_m: board_walk's "near enough" (something ahead in its last 0.2 m) is not out --
        # nor an arrival with no closing line to measure it by (a pose jump: not known)
        walked = out.get("walked")
        _end(seq, "debut_short", detail_th="ไม่รู้ระยะ" if walked is None else "เดินได้ %.2f จาก %.2f ม." % (walked, box_of))
        return False
    if out.get("release") is not None:
        # the latch's release (started at the walker's end, `ended`): over before anything else -- the wave needs the arm
        with contextlib.suppress(Exception):
            await out["release"]
    STATE["walk_arrived"] = out.get("state") == "arrived"
    if out.get("state") != "arrived" and corner and out.get("out_of_box") and _held_short(seq, out):
        # out of the box, all of it, then held on the way to the corner by something the lidar saw (or the map's gates
        # at the box's mouth): she waves where she stands -- the walk out is what the card needed. A person's stop, B /
        # the robot's screen, a stall (an E-stop) or a bumper ends the card below (`_held_short`, walking review 29 Nov)
        turnlog.record("event_tour", phase="corner_short", reason=out.get("reason"))
        return True
    if out.get("state") != "arrived" and soft and _held_short(seq, out):
        # `soft` (the turn before the wave): no room for the turn, someone in its way, the map's gates -- she waves where
        # she stands. A person's stop, B, a stall ("20 s and still off": an E-stop) or a bumper ends the card below
        turnlog.record("event_tour", phase="soft_walk_short", reason=out.get("reason"))
        return False
    if gate_retry and out.get("state") != "arrived" and _gate_again(seq, out):
        # the map's gates refused the leg as it began (Q, the lidar's fit -- guests round her): `_leg` tries it again
        # (GATE_AGAIN_S), not the card's end yet
        turnlog.record("event_tour", phase="leg_gate_again", spot=spot_id, reason=(out.get("reason") or "")[:120])
        return GATE_AGAIN
    if retry and out.get("state") != "arrived" and _blocked_again(seq, out):
        # someone stood in her way through the walk's whole patience, and nothing else ended it: the leg once more
        # (`_leg`, LEG_AGAIN_TRIES) -- not "did not get there", not the card's end
        turnlog.record("event_tour", phase="leg_again", spot=spot_id, reason=(out.get("reason") or "")[:120])
        return LEG_AGAIN
    if to_end and out.get("state") != "arrived" and _slid_to_end(seq, out):
        # a guest leg stopped by the board's pose sliding (LEG_TO_END): on to card 2's spot, not the card's end
        turnlog.record("event_tour", phase="leg_to_end", spot=spot_id, reason=(out.get("reason") or "")[:160])
        return LEG_TO_END
    if out.get("state") != "arrived":
        reason = out.get("reason")
        if speaks and out.get("started") and reason not in event_host.QUIET_STOPS:
            # the walk she set out on ended short: as every scene's walk (event_host._callbacks)
            event_host._spawn(event_host._say(event_host.trouble_text(name_th or ""),
                                              "event_walk_trouble", lambda: event_host.STATE["seq"] == seq))
        # a stop event_walk names (a person's, another press, the page, the face, B) is said as that; board_walk's
        # own (someone in the way, the board gave up, Q) as "did not get there" with the walk's Thai for it
        known = isinstance(reason, str) and reason in event_walk.REASONS_TH
        _end(seq, reason if known else cut, detail_th=None if known else out.get("reason_th"), where=where)
        return False
    STATE["met"] = bool(out.get("met"))                  # whom this walk walked up to: an `if_met` hand's question
    return True


def _refused_out(walk: dict) -> dict:
    """A walk event_walk.start refused as "gate" (its walker stopped before `started`), as `_gate_again` reads an ended
    one: the run's state and its Stop line (event_walk.current() is that run -- start put it there)."""
    run = event_walk.current()
    view = walk.get("run") or {}
    if run is not None and (not view.get("id") or getattr(run, "id", None) == view.get("id")):
        return {"state": run.state, "reason": run.reason}
    return {"state": view.get("state"), "reason": view.get("reason")}


def _gate_again(seq: int, out: dict) -> bool:
    """A tour leg's walker ended by the map's gates (`_GATE_STOP`: board_walk's Q / lidar-fit Stop) and nothing else of
    the card's: it is tried again (`_leg`, GATE_AGAIN_S). Not after the card's own ends (a person's stop, the latch, the
    page, the face): those are `_why_not`'s, and a stop event_walk names is not a gate's line."""
    if out.get("state") not in ("stopped", "failed"):
        return False
    reason = out.get("reason")
    if not isinstance(reason, str) or not _GATE_STOP.match(reason):
        return False
    return _why_not(seq) is None


#: The ends of the corner walk / the wave's turn that are something the LIDAR saw in her way (besides a `blocked` by
#: "lidar" and the map's gates, `_held_short`): the lidar strip's own hold through the patience ("something 0.40 m ahead
#: for 45 s" -- a glide's and a walk ahead's; "on the right, where the arm is" -- the walk ahead's arm side), a turn's
#: "no room to turn" (board_walk `_spot_turn`), and a glide's stop short of its point ("step N: ended X m from the point"
#: -- in a glide only its lidar strip holding her within GLIDE_NEAR_OK_M ends there; the MoveTo's "(the board gave up on
#: it)" does not match). Never the board's own holds ("held by a board event"), a stall, a bumper, "taken away".
_LIDAR_SHORT = re.compile(r"something [0-9.]+ m ahead for |on the right, where the arm is for |no room to turn "
                          r"|: ended [0-9.]+ m from the point$")
#: board_walk's last check of a glide / a MoveTo, made AFTER the step reached its point (within 0.6 m) and turned to its
#: heading: "step N: localization quality Q" (Q under 40 there -- `_glide`, `leg`).
_LOW_Q_END = re.compile(r"^step (\d+): localization quality \d+$")


def _held_short(seq: int, out: dict) -> bool:
    """The corner walk or the wave's turn ended short for something the lidar saw (its `blocked` by "lidar", a turn with
    no room, a glide held short of its point) or for the map's gates (`_GATE_STOP`) -- and nothing of the card's ended
    it: she waves where she stands. Walking review 29 Nov: it used to be any board_walk line event_walk does not name, so
    B / the robot's screen ("taken away", before the app's latch reached the server), a stall ("asked to go and not
    moving ... an E-stop pressed?", a turn's "20 s and still off") and a bumper went on to the screen's debut, the pageant
    arm and the line. Those end the card now, as `_blocked_again` keeps them from walking a leg again."""
    if out.get("state") not in ("stopped", "failed"):
        return False
    reason = out.get("reason")
    if not isinstance(reason, str) or reason in event_walk.REASONS_TH or event_walk.kind_of(reason) == "person":
        return False
    seen = (out.get("blocked_by") == "lidar" or bool(_GATE_STOP.match(reason)) or bool(_LIDAR_SHORT.search(reason)))
    return seen and _why_not(seq) is None


def _reached_low_q(seq: int, out: dict) -> bool:
    """A card leg's walker ended on board_walk's Q check of its LAST step (`_LOW_Q_END`): that check comes after the step
    reached its point and its heading, so she stands at the spot. Walking review 29 Nov: that ended the card ("leg_cut",
    no retry -- the line is not a start gate's), the guest she reached got no hand.
    Why "arrived" and not a retry through `_GATE_STOP`: a retry re-plans the leg as if she never set out (the box's heading,
    `_leg`'s GATE_AGAIN) and drives again; arrived keeps her where she got to, and the next leg's own start gate
    (min_quality, GATE_AGAIN_S) asks Q again before a wheel turns. board_walk is not changed. Not for an earlier step (she
    is not at the spot), a walker that never set out, a stop of the card's own."""
    if out.get("state") not in ("stopped", "failed") or not out.get("started"):
        return False
    reason = out.get("reason")
    m = _LOW_Q_END.match(reason) if isinstance(reason, str) else None
    return m is not None and int(m.group(1)) == int(out.get("steps") or 0) and _why_not(seq) is None


def _blocked_again(seq: int, out: dict) -> bool:
    """A tour leg's walker ended ONLY because the lidar held her through its patience (board_walk's `blocked` by "lidar",
    event_walk Run.blocked_by -- someone standing in her way): it is walked once more (LEG_AGAIN_TRIES, crowd review 26
    Nov). Not after event_walk's own stops (a person's, the page, the face, B / the robot's screen, another press), the
    latch, the card's own end; not a hold the lidar did not see (the board's, a stall: an E-stop looks the same); not
    Q / the laser's fit (no `blocked` line), not a walker that never set out."""
    if out.get("blocked_by") != "lidar" or not out.get("started") or out.get("state") not in ("stopped", "failed"):
        return False
    reason = out.get("reason")
    if isinstance(reason, str) and (reason in event_walk.REASONS_TH or event_walk.kind_of(reason) == "person"):
        return False
    return _why_not(seq) is None


def _slid_to_end(seq: int, out: dict) -> bool:
    """A tour leg's walker that set out and ended ONLY because board_walk saw the board's pose slide (`_POSE_SLID`) --
    no stop event_walk names (a person's, the page, the face, B / the robot's screen, another press), not the card's own
    end (`_why_not`): LEG_TO_END."""
    if out.get("state") not in ("stopped", "failed") or not out.get("started"):
        return False
    reason = out.get("reason")
    if not isinstance(reason, str) or reason in event_walk.REASONS_TH or event_walk.kind_of(reason) == "person":
        return False
    return bool(_POSE_SLID.search(reason)) and _why_not(seq) is None


async def _handshake(seq: int, i: int, step: dict) -> bool:
    """Staff's handshake (robot_body.staff_request: every arm gate but the heard guard), waited out: the app's own
    terminal row for it after the request (robot_body.STATE). Nothing said, unless the step has a recorded `line` (owner
    24 Nov, Khun Miki's): it plays once the app says the hand is going out, and is over before the next walk."""
    from app import event_host, robot_body
    from app import robot_contracts as rc

    STATE["phase"] = "settling"
    STATE.pop("hand_rested", None)
    _note()
    arrived = time.monotonic()                           # a guest's name: frames from here on (_name_line)
    first = not any(s["kind"] == "handshake" for s in STATE["plan"][:i])
    if first and not await _wave_walk_over(seq):
        return False                                     # the wave on the walk (owner 29 Nov): over and down first
    if first and STATE.get("owner") == "ceremony":
        lights_moment("miki")                            # owner 25 Nov ~18:40: at Khun Miki, the counter's light on
    if first and music("hit"):
        # Khun Miki's: the music is off before the hand goes up, and she says her line into the quiet (owner 24 Nov)
        quiet_till = time.monotonic() + HAND_AFTER_MUSIC_S
        while time.monotonic() < quiet_till:
            why = _tick(seq)
            if why is not None:
                await _end_and_stop_leg(seq, why)
                return False
            await asyncio.sleep(0.1)
    deadline = time.monotonic() + event_host.STILL_WAIT_S
    while event_host._robot_settling() and time.monotonic() < deadline:
        why = _tick(seq)
        if why is not None:
            await _end_and_stop_leg(seq, why)
            return False
        await asyncio.sleep(0.25)
    if robot_body._staff_session() is None:
        up = await event_walk.call_for(lambda: _why_not(seq) is None, reason="event_tour")
        if not up:
            why = _why_not(seq)
            _end(seq, why or "no_call", where=i)
            return False
    why = _tick(seq)
    if why is not None:
        await _end_and_stop_leg(seq, why)
        return False
    STATE["phase"] = "handshake"
    _note()
    saying: asyncio.Task | None = None
    if step.get("line"):
        # the app's cooldown after the last gesture first (APP_COOLDOWN_S, owner 29 Nov): her line must not go out while
        # the hand cannot follow it
        left = arm_cooldown_left()
        if left > 0:
            turnlog.record("event_tour", phase="line_waits_arm", spot=step["spot"], s=round(left, 1))
            till = time.monotonic() + left
            while time.monotonic() < till:
                why = _tick(seq)
                if why is not None:
                    await _end_and_stop_leg(seq, why)
                    return False
                await asyncio.sleep(0.05)
        # her line FIRST, the hand HAND_AFTER_LINE_S after its first word (owner 27 Nov: "มือทำก่อนเสียง") -- `_say_line`
        # answers once that word is out (event_cues.play_line), or that it will not come
        saying = asyncio.get_running_loop().create_task(_say_line(seq, i, step))
        why = await hand_after_line(lambda: first_word(saying), lambda: _tick(seq))
        if why is not None:
            saying.cancel()
            await _end_and_stop_leg(seq, why)
            return False
    asked = time.time()
    result = await event_host._gesture("handshake")
    turnlog.record("event_tour", phase="handshake", spot=step["spot"], ok=bool(result.get("ok")),
                   error=None if result.get("ok") else result.get("error"))
    if not result.get("ok"):
        _end(seq, _why_not(seq) or "handshake_refused", detail_th=result.get("error_th"), where=i)
        return False
    t0 = time.monotonic()
    started = False
    begun: float | None = None
    while True:
        why = _tick(seq)
        if why is not None:
            await _end_and_stop_leg(seq, why)
            return False
        st = robot_body.STATE
        if st.get("last_action") == "handshake" and float(st.get("at") or 0.0) >= asked:
            state = st.get("state")
            if state == "started" and begun is None:
                begun = float(st.get("at") or 0.0)
            if step.get("line") and saying is None and state in ("started", "done"):
                saying = asyncio.get_running_loop().create_task(_say_line(seq, i, step))
            elif (not step.get("line") and saying is None and state == "started" and not first
                  and STATE.get("owner") == "ceremony"):
                # a guest (Khun Miki's is the first hand, with its recorded line): by name when the camera knows them
                saying = asyncio.get_running_loop().create_task(_name_line(seq, i, step, arrived))
            if state == "done":
                at = float(st.get("at") or 0.0)
                if begun is not None and 0.0 < at - begun < HANDSHAKE_SURE_S:
                    STATE["hand_rested"] = at            # the next walk's arm rest: the app has just put it there
                return await _line_over(seq, saying)
            if state in ("failed", "stopped"):
                _end(seq, "handshake_" + state, detail_th=rc.body_reason_th(st.get("reason")) if st.get("reason") else None,
                     where=i)
                return False
            started = True
        waited = time.monotonic() - t0
        if not started and waited > HANDSHAKE_START_S:
            _end(seq, "handshake_silent", where=i)
            return False
        if waited > HANDSHAKE_DONE_S:
            _end(seq, "handshake_no_end", where=i)
            return False
        await asyncio.sleep(TICK_S)


async def _end_and_stop_leg(seq: int, why: str, *, leg=None) -> None:
    """Ended, and its own walk stopped if one is still on (a person's stop has stopped it already: its reason
    stays the person's -- event_walk._stop_run keeps the first)."""
    leg = leg if leg is not None else (STATE.get("leg") if STATE["seq"] == seq else None)
    _end(seq, why)
    if leg is not None and leg.state in ("starting", "walking"):
        with contextlib.suppress(Exception):
            await event_walk._stop_run(leg, "cancelled")


def _end(seq: int, why: str, *, detail_th: str | None = None, where: int | None = None) -> None:
    if STATE["seq"] != seq or STATE["ended"] is not None:
        return
    if where is not None:
        STATE["at"] = where
    STATE.update(ended=why, detail_th=detail_th, ended_at=time.time(), leg=None)
    _stop_waving()                                       # the wave on the walk ends with the card (its hand: `_hand_down`)
    if why == DONE_AT_COUNTER:
        # Khun Miki's handshake took the walk's music down with its hit (`_handshake`): no second sting as card 2 starts --
        # only a music somehow still on is put off
        walk_music_left_off(why)
    elif why != HAND_AFTER_OUT:
        music("hit" if why in GOOD else "off")
    # (the debut tour's `hand_after_out`: the walk's music plays on under the gamepad's drive -- owner via 3c 30 Nov,
    # "จะเริ่มหลังเสียงกระแทกและ เพลง catwalk เริ่ม". Nothing of the tour owns it after this end: the red stop and
    # "เริ่มต้นใหม่" turn it off (`walk_music_left_off`), 3c's boxes duck / unduck / hit it)
    for row in STATE.get("opening") or []:
        if row["state"] == "now":
            row["state"] = "cut"                         # the ceremony's opening step it stopped at
    if STATE.get("box_press") and STATE.get("box_run") is None and STATE["owner"] == "ceremony":
        # the opening ended before any walker of its walk out (the build cut, the screen refused, the walk refused at
        # its own gate): positively never moved -- the arm comes back (app/event_box.py)
        from app import event_box

        event_box.never_moved()
    if STATE["owner"] == "ceremony" and why not in GOOD:
        # every way the ceremony's opening ends short takes the screen's debut down too (owner 23 Nov, the red stop
        # during the countdown = no walk out): ceremony_reveal hears the server's own screen stops, not a socket
        # gone on the screen's side. Idempotent there; a run already over is no harm.
        _abort_reveal(why)
        # ...and its hand down, whatever ended it (review 23 Nov: only the red stop did -- an order reset, the call
        # gone, the page quiet left it waving to the app's 45 s cap)
        _hand_down(seq, why)
    _let_go()
    turnlog.record("event_tour", phase="end", why=why, at=STATE["at"], steps=len(STATE["plan"]))
    logger.info("event tour: ended (%s) at step %s of %d", why, STATE["at"], len(STATE["plan"]))
    _note()


# ---- the ceremony's opening: card 1 as the Emma Ceremony app's first step (owner 23 Nov) --------------------------
# Owner 23 Nov 2026: "ช่วงพิธีอยู่แอปพิธีทั้งหมด" -- on stage nothing switches apps: card 1's whole sequence is ONE step of
# the ceremony's running order (`{"do": "opening", "scene": "debut"}`, app/event_order.py), pressed in the Emma Ceremony
# app; the Event page's card 1 stays as it is for outside the ceremony. In order ("ดับไฟก่อน ปิดม่านจากนั้นก็เอาซาวน์
# นับถอยหลัง 10 9 8 ขึ้นจอด้วยโดยเมื่อถึง 0 ก็ให้ทุกอย่างมืด แล้วก็มีซาวน์ แล้วหุ่นก็เปิดตัว"):
#   1. the room screen's debut (app/ceremony_reveal.py: the build, black, the hit -- the owner took the countdown out on
#      23 Nov evening: black ~5.5 s, the hit ~7.0 s from the press, read from the screen's own answer, never assumed) --
#      meanwhile, in the box, her arm is rested (the walk's own rest, asked early: the wheels go on the hit,
#      `event_walk.start(rested_at=...)`; a rest slower than the build = the walk out late, said on its step);
#   2. on the hit -- only if the screen's run was not taken down before it -- the walk out of the box, arms down (the
#      scene's walk: event_host.debut_walk; the stage team opens the door on the hit, the walk's hold waits for it);
#   3. out and still: the standing pageant, the recorded line through event_cues.play_line after its lead, the hand down
#      after the line (`_wave_and_line`);
#   4. the tour: the counter's handshake, the guests', back to the counter (`_tour`, as card 1).
# The ceremony's rules hold: she says nothing but that recorded line (cue-only: no "excuse me", no "I did not get
# there" -- her mic is deaf but while she moves, app/ceremony.py), her head is held as on card 1, the step owns it
# through the order's own press (its gen, its mark, its stops: `_ceremony_lost`). Every way it ends short takes the
# screen's debut down (`_end` -> `_abort_reveal`). Nothing here has run on the robot.

#: The ceremony's presses are numbered from here: never one of event_host's (`seq` also names the pageant's run).
CEREMONY_SEQ_BASE = 1_000_000
#: The ceremony app's call gone this long (no other call up) is a re-dial, waited for (`_ceremony_lost`).
CALL_GRACE_S = 10.0
#: A step that needs the call (the pageant, the line) waits this long for it to be back.
CALL_WAIT_S = CALL_GRACE_S
_CEREMONY = {"n": 0}
#: The opening's first three steps on the phone.
OPENING_TH = {"curtain": "ปิดม่าน แล้วรอจนม่านปิด",
              "reveal": "จอเปิดตัว: ดนตรีขึ้น → จอมืด → เสียงกระแทก (หุ่นรอในกล่อง แขนพัก)",
              "no_reveal": "ไม่มีจอเปิดตัว — เริ่มทันที",
              "walk_out": "เดินออกจากกล่อง (แขนลง)",
              "walk_out_quiet": "เดินออกจากกล่อง แล้วหมุนช้าๆ หันเข้าแนวลูกโลก (แขนลง) — ทีมงานปิดกล่องตามหลัง",
              "reveal_corner": "หน้ากล่อง หันหาลูกโลก: จอเปิดตัว ดนตรีขึ้น → จอมืด → เสียงกระแทก (หุ่นยืนรอ)",
              "wave": "หยุดนิ่งแล้วยกมือโบก + พูดประโยคเปิดตัว จบแล้วเอามือลง",
              # the debut tour's `hand_after_out` (`_hand_over`): the walk out without the turn, then the hand-over
              "walk_out_straight": "เดินตรงออกจากกล่อง (แขนลง) — ทีมงานปิดกล่องตามหลัง",
              "reveal_straight": "หน้ากล่อง: จอเปิดตัว ดนตรีขึ้น → จอมืด → เสียงกระแทก (หุ่นยืนรอ)",
              "hand": "หยุดนิ่งแล้วต่อด้วยจอย + กล่องทัก (เพลงเดินเปิดอยู่)"}


def hand_after_out(sc: dict | None) -> bool:
    """The debut tour's `hand_after_out` (owner 30 Nov evening via chat 3c: "ยกเว้นตอนออกตัวตอนตรงให้ทำเหมือนเดิม จะเริ่ม
    หลังเสียงกระแทกและ เพลง catwalk เริ่ม" -- the debut driven by gamepad + staff's boxes after the walk out): True only
    for a literal true in the scene's `tour`. Absent / false = card 1 as before, byte for byte. Pure."""
    tour = (sc or {}).get("tour")
    return isinstance(tour, dict) and tour.get("hand_after_out") is True
RUNNING_CEREMONY_TH = "การ์ดเปิดตัวกำลังทำต่อเนื่องอยู่ — กดหยุดสีแดงก่อน แล้วค่อยกดใหม่"
#: The screen cannot count down (no room screen, not in the ceremony's show mode): the step is not ready, and the page
#: offers starting without it on purpose (two taps) -- never quietly.
WITHOUT_SCREEN_TH = "กด 'เริ่มโดยไม่มีจอเปิดตัว' (แตะสองครั้ง) ถ้าจะเปิดตัวโดยไม่มีจอ"
#: The walk out this much after the hit is said on its step: the arm's rest asked in the build (~7 s since the countdown
#: went, 23 Nov) took longer, or failed and the walk rests the arm itself -- never shown as "on the hit".
LATE_NOTE_S = 0.5
LATE_TH = "ออกจากกล่องช้ากว่าเสียงกระแทก %.1f วิ (รอแขนพักเสร็จ)"
REST_AGAIN_TH = "การพักแขนระหว่างจอเปิดตัวไม่สำเร็จ — พักแขนอีกครั้งหลังเสียงกระแทก หุ่นออกช้ากว่าจังหวะ"
NO_SCREEN_CODES = ("no_screen", "not_ceremony")        # (only small screens is a warning: `small_screen_only`)
#: The recorded line's word (event_host.recorded_pcm): in the ceremony nobody reads it instead (cue-only).
LINE_WHY_TH = {"off": "เสียงอัดปิดอยู่บนเครื่องนี้ (EVENT_RECORDED_LINES)",
               "missing": "ไม่มีไฟล์เสียงอัดบนเครื่องนี้ (ยังไม่ deploy)",
               "not_the_take": "ไฟล์เสียงอัดไม่ใช่เทคที่ปักไว้",
               "format": "ไฟล์เสียงอัดผิดรูปแบบ",
               None: "ฉากนี้ไม่มีเสียงอัด"}
LINE_NOT_SAID_TH = "ประโยคเปิดตัวจะไม่ถูกพูด: %s (ในพิธี Emma ไม่พูดเอง)"
#: The readiness reads two files (the recorded line, the reveal's assets) in a thread, kept this long.
CONTEXT_TTL_S = 3.0
_CONTEXT: dict = {"at": None, "key": None, "value": None}


def _leg_over_call_lost() -> None:
    """A leg that walked on with the ceremony's call gone (`_why_not`, owner 27 Nov): the re-dial's grace (CALL_GRACE_S)
    starts again now -- the leg was the call's time to come back; counted from the loss, a leg over 10 s long ended the
    card the moment it arrived. Another app's call up still ends it at the next tick (`_ceremony_lost`)."""
    if STATE.get("call_lost_in_leg"):
        STATE["call_lost_in_leg"] = False
        if STATE.get("call_lost_at") is not None:
            STATE["call_lost_at"] = time.monotonic()
            turnlog.record("event_tour", phase="call_lost_leg_done")


def _ceremony_lost(*, leg_on: bool = False) -> str | None:
    """The ceremony's opening is no longer its press's: its app off the robot, the order reset, a stop of the order
    since (the red stop, a cut, a person's stop: event_order._stop_gen), its step pressed or skipped over it.

    `leg_on`: a leg of the card's own walks now (owner 27 Nov: "เดินให้เสร็จแม้กรณีไม่มีไวไฟหรือหลุด") -- its call gone
    past the re-dial's grace with NO other call up (the face reloading, the network) does not cut it: the leg walks on to
    its end (`call_lost_in_leg`) and the grace is counted again from there (`_leg_over_call_lost`). Another app's call up
    still ends it at once, and the order's own checks below still apply mid-leg (review 27 Nov)."""
    try:
        from app import ceremony, event_order
    except Exception:                                    # noqa: BLE001 -- not knowing is not ours
        return "error"
    order = STATE.get("order") or {}
    if not ceremony.on():
        # a call dropped and dialling again (review 23 Nov: one network hiccup ended the opening mid-walk): no call at
        # all for CALL_GRACE_S is a re-dial, waited for -- the walk under way keeps its own switches (the page, the
        # robot face's link, B, every stop). Another app's call up, or longer, ends it.
        from app import session as session_module

        if session_module._active is not None:
            return "ceremony_app_off"
        lost = STATE["call_lost_at"] = STATE.get("call_lost_at") or time.monotonic()
        if time.monotonic() - lost > CALL_GRACE_S:
            if not leg_on:
                return "ceremony_app_off"
            if not STATE.get("call_lost_in_leg"):
                turnlog.record("event_tour", phase="call_lost_leg_on", lost_s=round(time.monotonic() - lost, 1))
            STATE["call_lost_in_leg"] = True
    else:
        STATE["call_lost_at"] = None
    if event_order.STATE.get("gen") != order.get("gen"):
        return "order_reset"
    if order.get("stops") is not None and event_order._stop_gen() != order["stops"]:
        return event_walk.STATE.get("last_stop") or "staff"
    if event_order.STATE["marks"].get(order.get("key")) is not order.get("mark"):
        return "replaced"
    return None


#: The ends that take the screen's debut down even AFTER its hit: a person stopped it (the red stop, a voice "หยุด",
#: the desk, B on the robot), staff pressed something else or restarted the order, the ceremony's call is gone (the
#: page leaves show mode anyway), the server restarted. Every other end after the hit is the ROBOT's (a pose jump on the
#: walk out, a walk short, a handshake refused, ...) and the room's screen plays on to its held logo -- owner 23 Nov on
#: the robot: the walk out stopped on a pose jump 6 s after the hit, the wave was cut mid-screen and the logo came up,
#: "มันดูไม่สมูทเลย ปรับเลย". Before the hit every end still takes it down (no walk out without the screen's hit).
SCREEN_DOWN_AFTER_HIT = frozenset(event_walk.PERSON_STOPS | {"app_stop", "replaced", "order_reset", "ceremony_app_off",
                                                            "restarted"})


def _abort_reveal(why: str) -> None:
    """The screen's debut down, when this opening had one and it may still be on (`_end`) -- after its hit only for
    a person's / staff's end (SCREEN_DOWN_AFTER_HIT)."""
    if not STATE.get("reveal"):
        return
    try:
        from app import ceremony_reveal

        now = ceremony_reveal.where()
        if now is not None and now.get("phase") == "impact" and why not in SCREEN_DOWN_AFTER_HIT:
            turnlog.record("event_tour", phase="reveal_kept", why=why, ends_in=now.get("ends_in"))
            return
        if STATE.get("phase") in OPENING or ceremony_reveal.running():
            ceremony_reveal.abort(why)
    except Exception:                                    # noqa: BLE001 -- the stop of the rest goes on
        logger.exception("event tour: the screen's debut could not be taken down")


def _hand_down(seq, why: str) -> None:
    """The opening's pageant down, when it is this press's (any end but the round's own)."""
    try:
        from app import event_pageant

        if event_pageant.active(seq):
            _spawn(event_pageant.end("tour_" + str(why)[:16]))
    except Exception:                                    # noqa: BLE001 -- the stop of the rest goes on
        logger.exception("event tour: the opening's hand could not be brought down")


def _spawn(coro) -> None:
    try:
        asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        coro.close()                                     # no loop (a script, a test's sync end): nothing to bring down


def _add_note(key: str, note: str) -> None:
    """A note on one of the opening's rows, kept beside any it has."""
    for row in STATE.get("opening") or []:
        if row["key"] == key:
            row["note_th"] = " · ".join(n for n in (row.get("note_th"), note) if n)


async def _call_back(seq: int) -> None:
    """Until the ceremony app's call is up again (a re-dial): `_ceremony_lost` ends the press once its grace is over
    (CALL_GRACE_S), so this waits that long at most. Nothing new starts without it -- a walk (`_walk`), the pageant
    and the line (`_wave_and_line`); what is under way when it drops goes on by its own switches."""
    if STATE.get("owner") != "ceremony":
        return
    from app import ceremony

    deadline = time.monotonic() + CALL_WAIT_S + 1.0
    while not ceremony.on() and time.monotonic() < deadline and _why_not(seq) is None:
        await asyncio.sleep(TICK_S)
    # its VOICE is waited for where the walk needs it: event_walk.call_for (a call socket mid-dial, 27 Nov)


def _opening(key: str, state: str, note_th: str | None = None) -> None:
    for row in STATE.get("opening") or []:
        if row["key"] == key:
            row["state"] = state
            if note_th is not None:
                row["note_th"] = note_th


def _context_now(scene_id: str | None) -> dict:
    """In a thread: the recorded line's word and the screen's readiness (files read, hashed)."""
    from app import ceremony_reveal, event_host

    sc = event_host.scene(scene_id) if scene_id else None
    line = None
    if sc is not None:
        pcm, why = event_host.recorded_pcm(sc)
        line = "ok" if pcm is not None else why
    try:
        reveal = ceremony_reveal.ready()
        warn = list(ceremony_reveal.warnings() or [])     # every warning, not ready()'s first (23 Nov)
    except Exception:                                    # noqa: BLE001 -- a screen we cannot ask is no screen
        logger.exception("event tour: the screen's debut readiness")
        reveal, warn = (False, "no_screen"), []
    return {"line": line, "reveal": reveal, "warnings": warn}


async def ceremony_context(scene_id: str | None) -> dict:
    """What `ceremony_view` reads that costs a file read (app/event_order.py `_context`, once per poll)."""
    now = time.monotonic()
    if _CONTEXT["value"] is None or _CONTEXT["key"] != scene_id or now - _CONTEXT["at"] >= CONTEXT_TTL_S:
        value = await asyncio.to_thread(_context_now, scene_id)
        _CONTEXT.update(at=now, key=scene_id, value=value)
    return _CONTEXT["value"]


def _place_why(*, map_check: bool = True) -> list[str]:
    """Card 1's reasons of place and of the walk (owner 26 Nov "A"): the walk's own refusals now
    (event_walk.start_refusal -- not "disabled", said above), then the board's map (card1_ready: Q, the lidar's fit;
    "checking" before its first reading). [] = pressable as far as these go. CARD1_MAP_CHECK off = [] (as before).
    `map_check` False = the walk's refusals only (card 1 the gamepad's way, `_map_why`)."""
    out: list[str] = []
    if not getattr(settings, "card1_map_check", False):
        return out
    refusal = event_walk.start_refusal()
    if refusal is not None and refusal != "disabled":
        out.append(event_walk.REASONS_TH.get(refusal, refusal))
    text = _map_why() if map_check else None
    if text:
        out.append(text)
    return out


def _map_why() -> str | None:
    """card1_ready's words alone (Q, the lidar's fit, the dock pose; "checking" before its first reading) -- None = it
    passes, or CARD1_MAP_CHECK is off. Card 1 the gamepad's way (`hand_after_out`) does not take it (1 Dec ~15:20, owner
    via chat 17: "กดการ์ด 1 แบบใช้จอยให้มันเดินตรงออกเลยได้ไหม ที่เหลือบังคับจอยเอง"): that press walks only the straight walk
    out of the box -- forward_m from the pose at its start, no map, no line_deg, no corner (`_walk_out`) -- and the map
    check guards the legs after it (the straight line to the globe by the board's heading, the map's spots). After the
    ceremony's crowd the pose sat 1.2 m / -34 deg off the dock while she stood on it, and "ตั้งตำแหน่งที่แท่น" could not fix it."""
    if not getattr(settings, "card1_map_check", False):
        return None
    from app import card1_ready

    return card1_ready.why_th(card1_ready.status())


def ceremony_view(scene_id: str | None, ctx: dict | None, *, without_screen: bool = False,
                  hand_press: bool = False) -> dict:
    """The opening step on the ceremony page, before and after the press: {"ready", "why_th", "warn_th": [...],
    "no_screen": no hall screen to play the debut (the page's "เริ่มโดยไม่มีจอเปิดตัว"), "steps_th": what one press
    does, "turns", "missing", "map_th": card1_ready's words alone (the gamepad's tile is pressable when they are its
    only reason -- `_map_why`), "tour": `view()` of this step's last press (None before)}. `hand_press`: the press of
    card 1 the gamepad's way -- card1_ready's words are not among its reasons."""
    from app import ceremony_reveal, event_host

    sc = event_host.scene(scene_id) if scene_id else None
    ctx = ctx or {}
    why: list[str] = []
    warn: list[str] = []
    no_screen = False
    if sc is None or not sc.get("walk_out_of_box"):
        why.append("ไม่พบฉากเปิดตัว '%s' ในไฟล์งาน" % scene_id)
    if not settings.event_walk_enabled:
        why.append(event_walk.REASONS_TH["disabled"] + " — การเปิดตัวคือเดินออกจากกล่อง")
    if sc is not None and not sc.get("forward_m") and event_host.spot_steps(
            ((event_host.load() or {}).get("spots") or {}).get(sc.get("spot"))) is None:
        why.append(event_walk.REASONS_TH["no_steps"])
    if active():
        why.append(RUNNING_CEREMONY_TH)
    from app import event_box

    if not active() and not event_box.armed():
        # single use (second review 23 Nov): only the order's in-box tick arms the walk out -- out, partly out or not
        # known, a press would walk another whole forward_m (resetting the order does not arm it)
        why.append(event_box.NOT_ARMED_CEREMONY_TH)
    # where she stands and whether the walk would set out at all (owner 26 Nov ~11:50 "A ... ถ้าไม่ใช่ก็ไม่สามารถกดได้เลย
    # ... ให้ระบบเช็ค จนกว่ามันจะสามารถกดได้"): `place_th` -- the cards page holds card 1's tile on it even before the in-box
    # tick (whose readiness the tile reads until then); measured again in the background on every poll (card1_ready)
    # 1 Dec ~16:05 (owner, 10 min before the show: "กดไม่ได้รีบแก้เลย"): the board's map check is NOT the tiles' gate any
    # more -- pages loaded before the gamepad's way existed held both tiles on it. The press keeps it for the automatic
    # card (`_ceremony_press` -> card1_ready.press_check, refused with its words); the gamepad's way skips it.
    place = [] if active() else _place_why(map_check=False)
    map_th = None if active() else _map_why()
    if map_th and not hand_press:
        warn.append("การ์ด 1 อัตโนมัติ: " + map_th)        # said on the tile; the automatic press refuses on it
    why += place
    ok, code = ctx.get("reveal") or (False, "no_screen")
    if code in NO_SCREEN_CODES:
        no_screen = True
        if without_screen:
            warn.append("ไม่มีจอเปิดตัว (%s)" % ceremony_reveal.why_th(code))   # staff chose it, two taps
        else:
            why.append(ceremony_reveal.why_th(code) + " — " + WITHOUT_SCREEN_TH)
    elif code:
        # it runs: silent, or the logo without the wave -- and ready()'s (True, code) warnings (only small screens, no
        # screen playing the sound aloud, two of them, the mix not listened to): said, never a refusal
        warn.append(ceremony_reveal.why_th(code))
    if code not in NO_SCREEN_CODES:
        for w in ctx.get("warnings") or []:
            if w != code:
                warn.append(ceremony_reveal.why_th(w))   # all of them, each once
    line = ctx.get("line")
    if sc is not None and line != "ok":
        warn.append(LINE_NOT_SAID_TH % LINE_WHY_TH.get(line, str(line)))
    # the debut tour's `hand_after_out`: the walk out, the hit, then the gamepad -- no tour to plan or to warn about
    hand = hand_after_out(sc)
    plan = planned(sc.get("tour"), (event_host.load() or {}).get("spots") or {}) if (
        sc is not None and settings.event_tour and sc.get("tour") and not hand) else None
    wave_th = WAVE_WALKING_TH if getattr(settings, "ceremony_wave_walking", False) else OPENING_TH["wave"]
    corner_first = getattr(settings, "card1_reveal_at_corner", False) and not without_screen
    if hand:
        steps_th = ([OPENING_TH["walk_out_straight"], OPENING_TH["reveal_straight"], OPENING_TH["hand"]] if corner_first
                    else [OPENING_TH["reveal"], OPENING_TH["walk_out"], OPENING_TH["hand"]])
    else:
        steps_th = ([OPENING_TH["walk_out_quiet"], OPENING_TH["reveal_corner"], wave_th] if corner_first else
                    [OPENING_TH["reveal"], OPENING_TH["walk_out"], wave_th])
    if hand:
        pass
    elif plan is None:
        if sc is not None:
            warn.append(WHY_TH["tour_off"] if sc.get("tour") else "ฉากนี้ไม่มีการ์ดต่อเนื่อง — เปิดตัวอย่างเดียว")
    elif not plan["counter_ok"]:
        warn.append("ยังไม่ได้บันทึกจุด%s — เปิดตัวอย่างเดียว ไม่ไปต่อ" % plan["counter"]["name_th"])
    else:
        steps_th.append("ไป%s ยื่นมือจับมือ%s" % (plan["counter"]["name_th"],
                                              " พร้อมคำทัก" if any(s.get("line") for s in plan["steps"]) else " (ไม่พูด)"))
        if plan.get("end_at_counter"):
            steps_th.append(END_AT_COUNTER_TH)
        elif plan["guests_ok"]:
            steps_th.append("ไปจับมือแขก %d จุด (%s)" % (len(plan["guests"]),
                                                       " → ".join(g["name_th"] for g in plan["guests"])))
            steps_th.append(_end_th(plan))
        elif plan["walk_up_ok"]:
            steps_th.append(WALK_UP_STEP_TH)
            steps_th.append(_end_th(plan))
            warn.append(WALK_UP_MISSING_TH % (", ".join(plan["missing"]), plan["counter"]["name_th"]))
        else:
            steps_th.append("ยืนรอที่%s (ไม่ไปหาแขก)" % plan["counter"]["name_th"])
            warn.append("ยังไม่ได้บันทึกจุด: %s — จับมือที่%s แล้วยืนรอตรงนั้น ไม่ไปหาแขกเลย"
                        % (", ".join(plan["missing"]), plan["counter"]["name_th"]))
    mine = STATE["owner"] == "ceremony" and STATE["seq"] is not None and STATE["scene"] == scene_id
    # pressable on purpose without the screen: the screen is its only reason (the page's own two-tap button)
    others = [w for w in why if not w.endswith(WITHOUT_SCREEN_TH)]
    return {"ready": not why, "why_th": " · ".join(why) or None, "warn_th": warn, "no_screen": no_screen,
            "ready_without_screen": no_screen and not others, "place_th": " · ".join(place) or None,
            "map_th": map_th,
            "steps_th": steps_th, "turns": (plan or {}).get("turns") or [], "missing": (plan or {}).get("missing") or [],
            "end_at_counter": bool((plan or {}).get("end_at_counter")),
            "tour": view() if mine else None}


def _end_th(plan: dict) -> str:
    """Where the round ends, for the page: back at the counter facing it (as before), or the tour's own end spot."""
    back = next((s for s in plan["steps"] if s.get("back")), None)
    if back is None or back["spot"] == plan["counter"]["id"]:
        return "กลับ%s หันเข้าเคาน์เตอร์" % plan["counter"]["name_th"]
    return "ไป%s" % back["name_th"]


def ceremony_running() -> bool:
    """The ceremony's opening is under way: every other press of the order but a tick waits for it (event_order)."""
    return active() and STATE["owner"] == "ceremony"


def ceremony_result(seq) -> tuple[bool, str | None] | None:
    """For the order's mark of that press: None = still going; (True, a note or None) = it went as planned (the
    whole round, or all the recorded spots allowed); (False, why) = it ended short."""
    if STATE["seq"] != seq or STATE["owner"] != "ceremony":
        return False, WHY_TH["replaced"]
    ended = STATE["ended"]
    if ended is None:
        if not active():
            return False, WHY_TH["error"]                # a run nothing holds any more
        return None
    note = _why_th(ended)
    if STATE.get("detail_th"):
        note = "%s (%s)" % (note, STATE["detail_th"])
    if ended in GOOD:
        return True, None if ended in ("done", DONE_AT_COUNTER) else note
    return False, note


def owns_walk(run) -> bool:
    """app/ceremony.py `_ceremony_walk`: a walk under way while the ceremony's opening runs is its own (it ends on any
    walk it did not start), and so is one its card's "by hand" sent (`hand_walk`) -- a call that re-dials mid-walk
    must not stop it."""
    if run is None:
        return False
    return ceremony_running() or (STATE.get("owner") == "ceremony" and getattr(run, "id", None) == STATE.get("hand_run"))


def hand_walk(run_id) -> None:
    """A walk the ceremony page's "by hand" button of this card started (app/event_order.py `opening_hand`)."""
    STATE["hand_run"] = run_id
    run = event_walk.current()
    if run is not None and getattr(run, "id", None) == run_id:
        run.by = "card1"                                 # its stop's next move is card 1's rows (event_walk Run.by)


def hand_pressed(k: int) -> None:
    """A step left of the card was pressed by hand and its path took it: the page shows it taken (kept: tour.json)."""
    STATE.setdefault("hand_done", []).append(int(k))
    _note()


# ---- card 1's curtain (owner 26 Nov ~16:35 "การ์ด 1 ต้องปิดม่าน รอให้ปิดเสร็จก็ดับไฟแล้วค่อยเริ่มต่อจากนั้นเลย") ----------
#: Card 1 pressed again this soon after its curtain could not be sent = without it (staff closed it by hand).
CURTAIN_SKIP_S = 600.0
_CURTAIN: dict = {"failed_at": None}
CURTAIN_FAILED_TH = ("ปิดม่านไม่ได้ (%s) — การ์ด 1 ยังไม่เริ่ม หุ่นยังอยู่ในกล่อง · ปิดม่านเอง แล้วแตะการ์ด 1 อีกครั้ง "
                     "(กดซ้ำภายใน 10 นาที = เริ่มโดยไม่สั่งม่าน)")
CURTAIN_SKIPPED_TH = "ข้ามม่าน (ทีมงานปิดเองหลังสั่งไม่ได้)"


def _curtain_targets() -> list[tuple[str, str]]:
    """CARD1_CURTAIN "device:action,device:action" (the lobby has two curtains, each its own RF code -- owner 26 Nov)."""
    out = []
    for part in (settings.card1_curtain or "").split(","):
        dev, _, act = part.partition(":")
        if dev.strip():
            out.append((dev.strip(), act.strip() or "close"))
    return out


async def _curtain_send() -> dict | None:
    """Card 1's curtain, sent: None = no curtain (CARD1_CURTAIN_CLOSE_S 0, or skipped once after a failure);
    {"ok": True, "wait_s", "note_th"} = it went out (or may have: "unknown" -- the room is looked at, the time waited);
    {"ok": False, ...} = nothing went out: the press refused, nothing of card 1 used."""
    wait_s = float(getattr(settings, "card1_curtain_close_s", 0.0) or 0.0)
    targets = _curtain_targets()
    if wait_s <= 0 or not targets:
        return None
    failed = _CURTAIN.get("failed_at")
    if failed is not None and time.monotonic() - failed < CURTAIN_SKIP_S:
        _CURTAIN["failed_at"] = None
        turnlog.record("event_tour", phase="curtain", skipped=True)
        return {"ok": True, "wait_s": 0.0, "note_th": CURTAIN_SKIPPED_TH}
    import dataclasses

    from app import venue_devices

    cfg = dataclasses.replace(venue_devices.Config.from_settings(), enabled=True)   # these commands (not VENUE_DEVICES)
    unsure, failed = [], []
    for device_id, action in targets:
        out = await venue_devices.run(device_id, action, by="card1", cfg=cfg)
        hardware = out.get("hardware")
        turnlog.record("event_tour", phase="curtain", device=device_id, action=action, hardware=hardware,
                       ok=bool(out.get("ok")), error=out.get("error"), wait_s=wait_s)
        name = out.get("name_th") or device_id
        if hardware not in ("sent", "ok", "unknown", "mock"):
            failed.append("%s: %s" % (name, out.get("error_th") or out.get("error") or hardware))
        elif hardware == "unknown":
            unsure.append(name)
    if failed:
        # one curtain that sent nothing = the room is not dark behind it: card 1 waits for staff (the other may have closed)
        _CURTAIN["failed_at"] = time.monotonic()
        return {"ok": False, "error": "curtain_failed", "error_th": CURTAIN_FAILED_TH % " · ".join(failed)}
    _CURTAIN["failed_at"] = None
    note = "ส่งคำสั่งปิดม่านแล้ว — รอ %d วิ" % round(wait_s)
    if unsure:
        note += " (%s: กล่องไม่ยืนยัน — ดูม่านด้วยตา)" % ", ".join(unsure)
    return {"ok": True, "wait_s": wait_s, "note_th": note}


#: Both lobby curtains, as the cards page's buttons and scene 8's cue send them (owner 26 Nov ~17:51).
CURTAINS = ("lobby_curtain_left", "lobby_curtain_right")
#: The last command to the curtains (RF is one-way: the curtain never says where it is) -- the page shows it.
_CURTAINS_LAST: dict = {}


def curtains_ready() -> bool:
    """Both curtains can be sent open and close from this machine (devices file, codes, hub) -- else no buttons."""
    try:
        import dataclasses

        from app import venue_devices

        cfg = dataclasses.replace(venue_devices.Config.from_settings(), enabled=True)
        return all(venue_devices.why_not(d, a, cfg) is None for d in CURTAINS for a in ("open", "close"))
    except Exception:                                    # noqa: BLE001
        return False


async def curtains_now(want: str, by: str = "staff") -> dict:
    """Both lobby curtains `open` / `close`, one after the other, through the venue's Broadlink (its own Config: VENUE_DEVICES
    stays off). {"ok": every one went out ("sent"/"unknown" -- RF says nothing back), "want", "done", "of", "curtains":
    [{"name_th", "hardware", "error_th"}]}. Never raises."""
    import dataclasses

    from app import venue_devices

    if want not in ("open", "close"):
        return {"ok": False, "want": want, "done": 0, "of": 0, "curtains": [], "error": "bad_want"}
    cfg = dataclasses.replace(venue_devices.Config.from_settings(), enabled=True)
    rows = []
    for device_id in CURTAINS:
        try:
            out = await venue_devices.run(device_id, want, by=by, cfg=cfg)
        except Exception:                                # noqa: BLE001
            logger.exception("event tour: curtain %s %s", device_id, want)
            out = {"hardware": "unknown", "error": "error", "name_th": device_id}
        rows.append({"name_th": out.get("name_th") or device_id, "hardware": out.get("hardware"),
                     "error_th": out.get("error_th")})
    done = sum(1 for r in rows if r["hardware"] in ("sent", "ok", "unknown", "mock"))
    ok = done == len(rows)
    _CURTAINS_LAST.update(want=want, at=time.time(), ok=ok, by=by)
    turnlog.record("event_tour", phase="curtains", want=want, by=by, done=done, of=len(rows),
                   hardware=[r["hardware"] for r in rows])
    return {"ok": ok, "want": want, "done": done, "of": len(rows), "curtains": rows}


def curtains_status() -> dict | None:
    """For the cards page: None = no curtain buttons here; else the last command (want, how long ago, ok, by)."""
    if not curtains_ready():
        return None
    last = None
    if _CURTAINS_LAST.get("at"):
        last = {"want": _CURTAINS_LAST.get("want"), "ok": bool(_CURTAINS_LAST.get("ok")), "by": _CURTAINS_LAST.get("by"),
                "ago_s": int(max(0.0, time.time() - float(_CURTAINS_LAST["at"])))}
    return {"last": last}


async def _curtain_wait(seq: int, wait_s: float) -> str | None:
    """The curtain's closing time, waited: None = closed (by the clock), else why card 1 ended meanwhile."""
    if wait_s <= 0:
        _opening("curtain", "done")
        return None
    STATE["phase"] = "curtain"
    _note()
    until = time.monotonic() + wait_s
    while True:
        # (a stop already ended it: its own word -- "staff", never "replaced"; as the check after the lights)
        why = STATE["ended"] if STATE["seq"] == seq and STATE["ended"] is not None else _why_not(seq)
        if why is not None:
            _opening("curtain", "cut")
            return why
        left = until - time.monotonic()
        if left <= 0:
            break
        await asyncio.sleep(min(0.25, left))
    _opening("curtain", "done")
    STATE["phase"] = "reveal"
    _note()
    return None


# ---- her line as card 1 closes the curtains (owner 30 Nov 2026 ~16:15, the event's second show starting: "ม่าน ...
# เพิ่มบทเข้าไป ... ตอนปิดม่าน") -------------------------------------------------------------------------------------------
# The words are a script file of their own beside the ceremony's (`curtain_line_path`: CEREMONY_FILE's ".json" ->
# ".card1.json", data/ceremony/floor1_ceremony.card1.json) in the ceremony's format, with its two signatures
# (app/event_script.py: the words `--by`, the recording `--listened` -- scripts/approve_event_script.py --file ...). Not a
# cue of the ceremony's own file: there it would be on the staff page's cue list, the morning check ("taken out"), the
# prompter and every count of the script -- this line is card 1's, never a step of the order.
# Said only from the take a person listened to, by card 1's own road for a recorded line (event_cues.play_line, the
# debut's): words signed and the take not listened to = NOT said -- never read live by the model, as no line of card 1
# is (`_wave_on_the_way`). A draft, or no file = nothing at all: card 1 exactly as before, not even a row.
# Never awaited by the press: the curtain's command is out before it starts and its wait is the curtain's own; a line
# that could not be over CURTAIN_LINE_SLACK_S before that wait ends is not started (the lights and the music never come
# over her voice). Nothing sent to the curtains (CARD1_CURTAIN_CLOSE_S 0; the press after a failure, `wait_s` 0) = no line.
CURTAIN_LINE_ID = "c1_curtain_close"
CURTAIN_LINE_SUFFIX = ".card1.json"
#: Her line ends at least this long before the curtain's wait does (her first word comes a moment after the go).
CURTAIN_LINE_SLACK_S = 1.0
#: The line's task (never the press's): `reset` lets it go.
_CURTAIN_LINE: dict = {"task": None}
CURTAIN_LINE_SAID_TH = "Emma พูดบทปิดม่านแล้ว"
CURTAIN_LINE_NOT_TH = "บทปิดม่านไม่ได้พูด: %s"
CURTAIN_LINE_WHY_TH = {
    "problems": "บทผิดกฎเนื้อหา — แก้บทแล้วเซ็นใหม่",
    "not_listened": "เสียงอัดยังไม่ได้ฟังอนุมัติ (--listened) — การ์ด 1 ไม่ให้ Gemini อ่านแทน",
    "no_take": "ไม่มีเสียงอัดของบทนี้ (render_event_script.py)",
    "voice_error": "อ่านไฟล์เสียงอัดไม่ได้",
    "no_time": "เวลารอม่านไม่พอให้พูดจบก่อนไฟดับ",
    "card_ended": "การ์ด 1 หยุดก่อนเริ่มพูด",
    "superseded": "รอเสียงก่อนหน้าจนเวลารอม่านไม่พอ",
}


def curtain_line_path() -> Path | None:
    """data/ceremony/floor1_ceremony.card1.json beside CEREMONY_FILE; None = no ceremony here (conftest)."""
    from app import event_script

    script = event_script.path()
    return None if script is None else script.with_suffix(CURTAIN_LINE_SUFFIX)


def _curtain_line_cue() -> tuple[dict | None, str | None]:
    """In a thread. (the line as it is said, None): its words signed and clean. (None, None): no line at all -- no file,
    no such cue, a draft (nothing written, as before). (None, why): signed, and it still cannot be said."""
    from app import event_script

    target = curtain_line_path()
    if target is None or not target.is_file():
        return None, None
    doc = event_script.load(target)
    c = event_script.cue(CURTAIN_LINE_ID, doc) if doc is not None else None
    if c is None or not event_script.approved(c):
        return None, None
    served = event_script.servable(doc).get(CURTAIN_LINE_ID)
    if served is None or not served.get("th"):
        return None, "problems"
    return event_script.spoken(served, doc), None


def _curtain_line_start(seq: int, curtain: dict) -> None:
    """Card 1 sent the curtain closed (`_curtain_send`): her line beside its wait -- started, never awaited. Never
    raises: the curtain is out already, and nothing of her line may stop the card."""
    try:
        wait_s = float(curtain.get("wait_s") or 0.0)
        if wait_s <= 0:
            return                                       # nothing went out to the curtains: nothing to speak of
        old = _CURTAIN_LINE.get("task")
        if old is not None and not old.done():
            old.cancel()
        _CURTAIN_LINE["task"] = asyncio.get_running_loop().create_task(_curtain_line(seq, time.monotonic() + wait_s))
    except Exception:                                    # noqa: BLE001
        logger.exception("event tour: the curtain's line could not start")


async def _curtain_line(seq: int, ends: float) -> None:
    """Her signed, listened-to line while the curtains close -- over before `ends` (the curtain's wait) or not at all."""
    from app import event_cues

    try:
        line, why = await asyncio.to_thread(_curtain_line_cue)
        if line is None:
            if why is not None:
                _curtain_line_said(seq, False, why)
            return
        # the take pinned by `--listened` (approved_voice_sha256), re-hashed as read, at VOICE_PACE -- the cue player's own
        pcm, voice_why = await event_cues._recording(line)
        if not pcm:
            _curtain_line_said(seq, False, "no_take" if voice_why is None else
                               "not_listened" if voice_why == "voice_not_approved" else "voice_error")
            return
        seconds = len(pcm) / 2 / 24000

        def still() -> bool:
            return (STATE["seq"] == seq and STATE["ended"] is None and STATE.get("phase") == "curtain"
                    and ends - time.monotonic() >= seconds + CURTAIN_LINE_SLACK_S)

        if not still():
            _curtain_line_said(seq, False, "no_time" if STATE["seq"] == seq and STATE["ended"] is None else "card_ended",
                               seconds)
            return
        result = await event_cues.play_line(CURTAIN_LINE_ID, line["th"], pcm, lang=line.get("lang") or "en",
                                            scene_th=line.get("scene_th"), still=still)
        said = bool(result.get("ok"))
        _curtain_line_said(seq, said, None if said else str(result.get("error") or "error"), seconds)
    except asyncio.CancelledError:
        raise
    except Exception:                                    # noqa: BLE001 -- her line, never the curtain or the card
        logger.exception("event tour: the curtain's line")


def _curtain_line_said(seq: int, said: bool, why: str | None, seconds: float | None = None) -> None:
    """Its row (ids and reasons only), and the phone's curtain row says it -- this press's only."""
    turnlog.record("event_tour", phase="curtain_line", said=said, why=why,
                   seconds=round(seconds, 2) if seconds is not None else None)
    if STATE["seq"] != seq:
        return
    from app import event_cues

    text = CURTAIN_LINE_SAID_TH if said else CURTAIN_LINE_NOT_TH % (
        CURTAIN_LINE_WHY_TH.get(why or "") or event_cues.ERRORS_TH.get(why or "") or str(why))
    for row in STATE.get("opening") or []:
        if row.get("key") == "curtain":
            row["note_th"] = "%s · %s" % (row["note_th"], text) if row.get("note_th") else text
            _note()
            return


async def begin_ceremony(scene_id: str | None, *, order: dict, without_screen: bool = False,
                         hand_after_out: bool | None = None) -> dict:
    """The ceremony's opening step pressed (app/event_order.py `_dispatch`; `order` = that press: {"gen", "key",
    "mark", "stops"}). {"ok": True, "seq", "reveal": bool, "impact_in_s"} = under way -- the screen's countdown
    sent, or (`without_screen`, staff's deliberate choice) the walk out of the box about to go; else
    {"ok": False, "error", "error_th"} and nothing started. The screen not able to count down is refused unless
    `without_screen`: never a debut that quietly skips its countdown. With the screen, the lobby's lights go off
    first and the screen's start waits for their answer (`lights_first`, LIGHTS_FIRST_CAP_S at most): the press
    answers that much later, and `impact_in_s` counts from the screen's start, as ever. `hand_after_out`: this press's
    choice (owner 30 Nov evening: "ทั้งสอง การ์ด1 แบบเดิม และจอย" -- two tiles on the cards page): True = out of the box
    and the gamepad on (`_hand_over`), False = the whole automatic card, None = the event file's `tour.hand_after_out`."""
    from app import event_host

    sc = event_host.scene(scene_id) if scene_id else None
    if sc is None or not sc.get("walk_out_of_box"):
        return {"ok": False, "error": "bad_step", "error_th": "ไม่พบฉากเปิดตัว '%s' ในไฟล์งาน" % scene_id}
    if active():
        return {"ok": False, "error": "tour_running", "error_th": RUNNING_CEREMONY_TH}
    if not settings.event_walk_enabled:
        return {"ok": False, "error": "disabled", "error_th": event_walk.REASONS_TH["disabled"]}
    from app import event_box

    if not event_box.armed():
        # single use: only staff's word that she is in the box (the order's in-box tick) arms it (app/event_box.py)
        return {"ok": False, "error": "not_armed", "error_th": event_box.NOT_ARMED_CEREMONY_TH}
    # From here to the press's answer the press is under way (`pressing`, nothing awaited since the arm was read):
    # staff's "หุ่นออกจากกล่องแล้ว" (event_host.box_clear) and "หุ่นอยู่ในกล่องแล้ว" wait for it -- review 27 Nov #2,
    # probed: box_clear landed while card1_ready.press_check awaited the lidar (1-6 s), disarmed the box, and the press
    # went on with its walk out no longer refused. Before STATE's update active() says nothing of this press.
    _PRESSING["n"] += 1
    try:
        return await _ceremony_press(sc, order, without_screen, hand_after_out)
    finally:
        _PRESSING["n"] -= 1


#: Card 1 / the ceremony's opening presses under way (`begin_ceremony`, from its arm read to its answer).
_PRESSING = {"n": 0}


def pressing() -> bool:
    """A press of card 1 / the ceremony's opening is under way: its checks, the curtain, the lights, the screen's start
    -- before STATE says so (`active`). event_host.box_clear / box_arm_refusal refuse meanwhile (review 27 Nov #2)."""
    return _PRESSING["n"] > 0


async def _ceremony_press(sc: dict, order: dict, without_screen: bool, chosen: bool | None = None) -> dict:
    """`begin_ceremony` from the arm on: the screen, the walk's own refusal and the board's map (card1_ready), then the
    press itself -- the arm used right after the last of those awaits, its answer read (review 27 Nov #2) -- the
    curtain, the lights, the screen's start."""
    from app import card1_ready, ceremony_reveal, event_box, event_host

    if not without_screen:
        ok, code = ceremony_reveal.ready()
        if code in NO_SCREEN_CODES:
            return {"ok": False, "error": "no_screen",
                    "error_th": ceremony_reveal.why_th(code) + " — " + WITHOUT_SCREEN_TH}
    # before anything of the room (owner 26 Nov "A"): the walk would set out (review #6), and she is on the board's map
    # (card1_ready: Q, the lidar's fit -- the wrong floor was caught only at the box's mouth, the lights off already)
    refusal = event_walk.start_refusal() if getattr(settings, "card1_map_check", False) else None
    if refusal is not None:
        return {"ok": False, "error": refusal, "error_th": event_walk.REASONS_TH.get(refusal, refusal)}
    # card 1 the gamepad's way (1 Dec ~15:20, owner via chat 17): its one walk is the straight walk out of the box from
    # the pose at its start -- no map, no line_deg, no corner -- so the board's map check (card1_ready) is not its gate
    # (`_map_why`); the walk's own refusal above and the box's arm below stay
    hand_way = hand_after_out(sc) if chosen is None else chosen is True
    place = None if hand_way else await card1_ready.press_check()
    if place is not None and not place.get("ok"):
        turnlog.record("event_tour", phase="refused", scene=sc["id"], why="card1_" + str(place.get("why")),
                       q=place.get("q"), fit=place.get("fit"), far=place.get("far"), dock_off=place.get("dock_off"))
        return {"ok": False, "error": "card1_" + str(place.get("why")), "error_th": card1_ready.why_th(place)}
    # Nothing awaited from here to the press (review 27 Nov #2): the walk's own refusal asked again -- the lidar's
    # reading above takes up to 6 s, and a walk, a lidar search or the app's latch may have come meanwhile -- and the
    # arm used NOW, its answer read: another press, or staff's word, may have used or cleared it during those awaits
    # (the answer was ignored, and the walk out went on unarmed). Before the curtain: a refused press touches nothing.
    refusal = event_walk.start_refusal() if getattr(settings, "card1_map_check", False) else None
    if refusal is not None:
        return {"ok": False, "error": refusal, "error_th": event_walk.REASONS_TH.get(refusal, refusal)}
    if not event_box.press("ceremony_opening", sc.get("forward_m")):
        turnlog.record("event_tour", phase="refused", scene=sc["id"], why="not_armed")
        return {"ok": False, "error": "not_armed", "error_th": event_box.NOT_ARMED_CEREMONY_TH}
    try:
        curtain = await _curtain_send()
    except BaseException:
        event_box.never_moved()                          # nothing of card 1 went: the arm back
        raise
    if curtain is not None and not curtain.get("ok"):
        event_box.never_moved()                          # the curtain sent nothing: nothing of card 1 used, the arm back
        return curtain
    # owner 27 Nov: out of the box to the corner first, the screen's debut there (CARD1_REVEAL_AT_CORNER, `_out_then_reveal`)
    at_corner = bool(getattr(settings, "card1_reveal_at_corner", False)) and not without_screen
    task = STATE.get("task")
    if task is not None and not task.done():
        task.cancel()
    _CEREMONY["n"] += 1
    seq = CEREMONY_SEQ_BASE + _CEREMONY["n"]
    # the debut tour's `hand_after_out` (owner 30 Nov evening via 3c): no tour after the walk out -- the gamepad's
    # ... and the press's own choice over it (`chosen`, owner 30 Nov evening: both, picked at the press)
    hand = hand_after_out(sc) if chosen is None else chosen is True
    plan = planned(sc.get("tour"), (event_host.load() or {}).get("spots") or {}) if (
        settings.event_tour and sc.get("tour") and not hand) else None
    stops = order.get("stops")
    STATE.update(owner="ceremony", order=order, seq=seq, scene=sc["id"], plan=(plan or {}).get("steps") or [], at=None,
                 phase="reveal", ended=None, detail_th=None, since=time.time(), ended_at=None,
                 stops_seen=stops[2] if isinstance(stops, tuple) and len(stops) == 3 else event_walk.stops(),
                 task=None, leg=None, face_lost_at=None, missing=(plan or {}).get("missing") or [],
                 counter_ok=bool((plan or {}).get("counter_ok")), reveal=None, tour_on=plan is not None,
                 end_at_counter=bool((plan or {}).get("end_at_counter")),
                 hand_done=[], skipped=[], to_end=None, met=None, hand_run=None, call_lost_at=None, call_lost_in_leg=False, impact=None, box_press=True, box_run=None, via_heading=None, at_corner=False, corner_walk=False, turned_out=False, wave_walk=None, waving=None,
                 reveal_at_corner=at_corner, hand_after_out=hand, hand_from="file" if chosen is None else "press",
                 opening=([{"key": "curtain", "state": "now", "note_th": curtain.get("note_th")}] if curtain else [])
                         + ([{"key": "walk_out_quiet", "state": "todo" if curtain else "now", "note_th": None},
                             {"key": "reveal_corner", "state": "todo", "note_th": None}] if at_corner else
                            [{"key": "no_reveal" if without_screen else "reveal", "state": "todo" if curtain else "now",
                              "note_th": None},
                             {"key": "walk_out", "state": "todo", "note_th": None}])
                         + [{"key": "hand" if hand else "wave", "state": "todo", "note_th": None}])
    _hold(DEBUT_HOLD_S)
    # (the arm was used above, before the curtain -- on disk: a restart finds it "not known"; the latch held since the
    # tick)
    if curtain:
        # her line as the curtains close (owner 30 Nov, `_curtain_line_start`): started beside the wait, never awaited --
        # a draft / no file = nothing at all
        _curtain_line_start(seq, curtain)
        # the curtain closing (RF says nothing back: its measured time), the lights after it -- a stop meanwhile ends here
        why = await _curtain_wait(seq, float(curtain["wait_s"]))
        if why is not None:
            _end(seq, why)
            return {"ok": False, "error": why, "error_th": _why_th(why)}
        # the debut's own hold counts from here, as if pressed now (condo-voice-75: a 20-40 s curtain must not eat the
        # time the clocks started by the press gave the reveal and the walk out)
        _hold(DEBUT_HOLD_S)
        _opening("walk_out_quiet" if at_corner else "reveal" if not without_screen else "no_reveal", "now")
    lights_s, lights_all = None, None
    if without_screen:
        # the lobby's lights off with the press (owner 25 Nov ~18:30): no music to come before them here, and her arm's
        # rest before the walk out takes longer than any switch -- sent at once, never waited for
        lights_moment("card1")
    else:
        # the lobby's lights off FIRST, then the debut's music (owner 25 Nov ~21:50 after rehearsing card 1: "จะมีตอนแรก
        # ที่เพลงมาก่อนที่ไฟจะดับอีก" -- sent beside the screen's start, the music was heard before the room went dark).
        # Waited for until every switch answered, LIGHTS_FIRST_CAP_S at most: a switch that does not answer holds the
        # ceremony no longer than that, and is never a reason for the card to stop (its row says what it did). Every
        # time of the run is counted from the screen's start BELOW -- the page's "hit in ~N s" (impact_in_s), the hit the
        # walk out waits for (STATE["impact"]) and the late walk out measured from it -- so they all move with this wait;
        # nothing counts from the press.
        lights_s, lights_all = await lights_first("card1")
        if lights_s is not None:
            # a stop while the switches answered (the red stop, the order reset, the call gone ...): what the run's first
            # tick would have seen -- now before any music, rather than a debut started and taken down at once
            try:
                why = STATE["ended"] if STATE["seq"] == seq and STATE["ended"] is not None else _why_not(seq)
            except Exception:                            # noqa: BLE001 -- second review: never left stuck in "reveal"
                logger.exception("event tour: the check after the lights")
                why = "error"
            if why is not None:
                # (no `pressed` row, as for a refused screen: its `end` row says why, the lights' own row what they did)
                _end(seq, why)
                return {"ok": False, "error": why, "error_th": _why_th(why)}
    impact_in = 0.0
    if not without_screen and not at_corner:
        r = await ceremony_reveal.start()
        if not r.get("ok"):
            text = ceremony_reveal.why_th(r.get("why"))
            _end(seq, "reveal_refused", detail_th=text)
            return {"ok": False, "error": "reveal_refused", "error_th": "%s: %s" % (WHY_TH["reveal_refused"], text)}
        STATE["reveal"] = r.get("run") or None
        impact_in = float(r.get("impact_in_s") or 0.0)
        # its hit as the screen gave it (8e, review 23 Nov): `impact_at()` gone None or cancelled before then = no walk
        STATE["impact"] = time.monotonic() + impact_in
        said = [r["why"]] if r.get("why") else []
        said += [w for w in r.get("warnings") or [] if w not in said]
        if said:
            # silent, the logo without the wave, and every warning the screen gave (23 Nov: all, not the first)
            _opening("reveal", "now", " · ".join(ceremony_reveal.why_th(w) for w in said))
    # lights_wait_s: the press held for the lights before the music (None = not waited: none set, or no screen);
    # lights_answered False = the cap ran out first (the rehearsal's measure of LIGHTS_FIRST_CAP_S)
    turnlog.record("event_tour", phase="pressed", scene=sc["id"], owner="ceremony", steps=len(STATE["plan"]),
                   missing=len(STATE["missing"]), counter=STATE["counter_ok"], screen=not without_screen,
                   lights_wait_s=lights_s, lights_answered=lights_all, reveal_at_corner=at_corner,
                   mode="hand" if hand else "auto", mode_from="file" if chosen is None else "press")
    _note()
    STATE["task"] = asyncio.get_running_loop().create_task(_ceremony_run(seq, sc))
    return {"ok": True, "seq": seq, "reveal": STATE["reveal"] is not None, "impact_in_s": round(impact_in, 2),
            "reveal_at_corner": at_corner}


async def _rest_ahead() -> float | None:
    """The walk's own arm rest, asked during the countdown: the time it was asked when the app said done."""
    if not settings.event_walk_arm_rest:
        return None
    asked = time.time()
    try:
        return asked if await event_walk.rest_arm() else None
    except Exception:                                    # noqa: BLE001 -- the walk asks again itself
        logger.exception("event tour: the arm's rest before the walk out")
        return None


#: What took the screen's debut down that is a connection lost, not a person stopping it (face_mirror._stopped's whys:
#: "call_ended" = the ceremony's call over -- a Wi-Fi blink, the face page reloading). The red stop ("red_stop", and
#: card 1's own `abort(why)`), another start ("replaced"), a slide over it ("slide"), another app's call
#: ("left_show_mode") are not: at the corner they still end card 1.
LOST_NOT_STOPPED = frozenset({"call_ended"})
REVEAL_LOST_TH = "สายพิธีหลุดระหว่างจอเปิดตัวที่หน้ากล่อง — หุ่นออกมาแล้ว โบกมือและพูดต่อเลย (รอสายกลับไม่เกิน 10 วิ)"


def _reveal_down_why(run: str | None) -> str | None:
    """Why the screen's run `run` was taken down, as ceremony_reveal recorded it (its `_down_current`); None = not known
    (not taken down, no such run, or the module's record unreadable)."""
    try:
        from app import ceremony_reveal

        r = ceremony_reveal._state["runs"].get(run) if run else None
        return r.get("why") if isinstance(r, dict) else None
    except Exception:                                    # noqa: BLE001 -- not known = as before (the card ends)
        return None


async def _until_hit(seq: int, rest: asyncio.Task, *, walk_music: bool = True) -> bool:
    """The screen's countdown, to its hit (app/ceremony_reveal.py) -- and the arm's rest asked meanwhile, to its end.
    False = it ended (a stop, the run taken down before its hit: no walk out). `walk_music` False: the debut played at
    the corner (`_out_then_reveal`) -- no catwalk music on its hit (owner 27 Nov: "จะไม่มีเสียงเดิน catwalk ตอนแรก")."""
    from app import ceremony_reveal

    run = STATE.get("reveal")
    hit = run is None
    while True:
        why = _tick(seq)
        if why is not None:
            rest.cancel()
            await _end_and_stop_leg(seq, why)
            return False
        if not hit:
            at = ceremony_reveal.impact_at()
            due = STATE.get("impact") or 0.0
            if ceremony_reveal.cancelled_before_impact(run) or (at is None and time.monotonic() < due):
                if not walk_music and _reveal_down_why(run) in LOST_NOT_STOPPED:
                    # at the corner she is OUT already (CARD1_REVEAL_AT_CORNER): the ceremony's call dropped under the
                    # countdown (Wi-Fi, the face reloading -- face_mirror's "call_ended") is no reason to leave her
                    # standing there -- review 27 Nov; the owner's rule: "เรื่องเดินอยากให้มันเดินให้เสร็จ แม้กรณีไม่มีไวไฟ
                    # หรือหลุด". As a screen refusing here: the wave and the line (they wait for the call: `_call_back`)
                    # and the walk to Khun Miki go on, its row says why. A person's stop still ends it: asked first.
                    why = _tick(seq)
                    if why is not None:
                        await _end_and_stop_leg(seq, why)
                        return False
                    _opening("reveal_corner", "cut", REVEAL_LOST_TH)
                    turnlog.record("event_tour", phase="reveal_at_corner_lost", why=_reveal_down_why(run))
                    return True
                # taken down before its hit -- the screen's own stop, the red stop, or the server no longer having
                # the run at all (a screen socket gone, review 23 Nov): the room never saw it, she stays in the box
                rest.cancel()
                _end(seq, "reveal_cut")
                return False
            hit = time.monotonic() >= (at if at is not None else due)
            if hit:
                if walk_music:
                    music("walk")                        # on the opening's own hit; its ring dies away under it
                _opening("reveal" if walk_music else "reveal_corner", "done")
        if hit and rest.done():
            return True
        left = (STATE.get("impact") or 0.0) - time.monotonic()
        await asyncio.sleep(TICK_S if hit else max(0.01, min(TICK_S, left)))


async def _ceremony_run(seq: int, sc: dict) -> None:
    rest = asyncio.get_running_loop().create_task(_rest_ahead())
    # where the corner lies, read in the box during the countdown -- not after the hit (review 04:5x: up to the pose's 3 s
    # between the hit and the walk out)
    ahead = asyncio.get_running_loop().create_task(_corner_ahead(sc))
    try:
        if STATE.get("reveal_at_corner"):
            if not await _out_then_reveal(seq, sc, rest, ahead):
                return
        else:
            if not await _until_hit(seq, rest):
                ahead.cancel()
                return
            if any(row["key"] == "no_reveal" for row in STATE.get("opening") or []):
                _opening("no_reveal", "done")
            if not await _walk_out(seq, sc, rest.result(), ahead):
                return
        if STATE.get("hand_after_out"):
            await _hand_over(seq)                        # out, the hit: the gamepad's from here (no wave, no tour)
            return
        if not await _wave_and_line(seq, sc):
            return
        if not STATE.get("tour_on"):
            _end(seq, "tour_off")
            return
        if not STATE["counter_ok"]:
            _end(seq, "no_counter")
            return
        STATE["phase"] = "after_debut"
        _note()
        if not await _debut_over(seq):
            return
        await _tour(seq)
        # (1 Dec ~07:35, owner: "ทำไมทักมิกิเสร็จ ถึงพูด allow me เลย เพราะจะขับจอยไปทักแขกก่อนแล้วพอถึงจุดที่การ์ด 2 จะกดพูด":
        # ended at Khun Miki = NOT by itself -- staff drive to the guests, then press card 2, and that press plays the
        # opener: event_order.press)
        if STATE["seq"] == seq and STATE.get("ended") == "done":
            # owner 25 Nov 00:09: "ไปถึงตำแหน่งหุ่นจะการ์ดสองเองเลย" -- the whole round ended at card 2's spot: card 2 (the talk with
            # Khun Miki) starts by itself, through the order's own press and gates (another session's code; none = nothing)
            asyncio.get_running_loop().create_task(_card_two(seq))
    except asyncio.CancelledError:
        if STATE["seq"] == seq and STATE["ended"] is None:
            _end(seq, "replaced")
        raise
    except Exception:                                    # noqa: BLE001 -- a run that dies says so, and lets go
        logger.exception("event tour: the ceremony's opening failed")
        await _end_and_stop_leg(seq, "error")
    finally:
        if not rest.done():
            rest.cancel()


async def _walk_out(seq: int, sc: dict, rested_at: float | None, ahead: asyncio.Task, *,
                    key: str = "walk_out") -> bool:
    """Out of the box (event_host.debut_walk), straight on to the corner when there is one (`ahead`), its turn to the
    guests at its end -- one walker. False = the card ended (its row says why)."""
    from app import event_host

    STATE["phase"] = "walk_out"
    _opening(key, "now")
    if rested_at is None and settings.event_walk_arm_rest:
        _add_note(key, REST_AGAIN_TH)                    # the walk rests the arm itself (`_walk`)
    walk = await event_host.debut_walk(sc)
    if walk.get("ok") is False:
        ahead.cancel()
        _end(seq, "debut_refused", detail_th=walk.get("error_th"))
        return False
    try:
        corner = await ahead
    except Exception:                                    # noqa: BLE001 -- no corner = the walk out alone, as ever
        logger.exception("event tour: the corner")
        corner = None
    # owner 25 Nov ~04:25: "เดินออกจากกล่อง → ไปมุม รวมกันเลยไม่ได้หรอ จะได้ไม่ต้องรอแล้วเสียเวลา" -- one walker: out of
    # the box, straight on to the corner, the turn to the guests at its end (the glide's own turn)
    if STATE.get("hand_after_out"):
        corner = None                                    # the gamepad turns her: the walk out alone, straight
    steps = walk_out_steps(walk["steps"], corner)
    if corner is not None:
        STATE["corner_walk"] = True
    face = sc.get("wave_face")
    turn_out = (corner is None and isinstance(face, (int, float)) and not isinstance(face, bool)
                and not STATE.get("hand_after_out"))   # (`hand_after_out`: no turn to the globe either)
    if turn_out:
        # no corner (30 Nov, card 1 straight to Khun Miki at the globe; owner ~02:05 "ตอนกระแทกหุ่นไม่หันมาทางลูกโลก"): the
        # scene's slow watched turn at the walk out's end -- she faces the globe for the screen's debut and its hit
        steps = steps + [{"do": "turn", "face": float(face), "w_spin": WAVE_TURN_W, "label": "หันเข้าแนวลูกโลก",
                          "after_box": True}]
    # `corner` in `_walk` = "the walk out is this walker's FIRST step, more comes after it" -- the turn to the globe too
    # (30 Nov, chat aa): out of the box by the forward's own closing line, and the turn refused / held short just out of
    # the box (the map's gate at the mouth, no room) is a wave where she stands, not the card's end with the box latched
    if not await _walk(seq, walk["spot"], walk["name_th"], steps, walk["dock"], where=None,
                       rested_at=rested_at, wheels=False, cut="debut_cut",
                       box_of=float(sc.get("forward_m") or 0.0), corner=corner is not None or turn_out):
        return False
    if corner is not None:
        STATE["at_corner"] = bool(STATE.get("walk_arrived"))
        turnlog.record("event_tour", phase="wave_spot", corner=True, turned=STATE["at_corner"], one_walk=True)
    elif turn_out:
        STATE["turned_out"] = bool(STATE.get("walk_arrived"))
        turnlog.record("event_tour", phase="wave_spot", corner=False, turned=STATE["turned_out"], one_walk=True)
    _opening(key, "done")
    return True


async def _rest_done(seq: int, rest: asyncio.Task):
    """The arm's rest asked at the press, waited for with the card's own checks: its time (or None: the walk rests the
    arm itself), False = the card ended meanwhile."""
    while not rest.done():
        why = _tick(seq)
        if why is not None:
            rest.cancel()
            await _end_and_stop_leg(seq, why)
            return False
        await asyncio.sleep(TICK_S)
    try:
        return rest.result()
    except (asyncio.CancelledError, Exception):          # noqa: BLE001 -- the walk asks again itself
        return None


async def _out_then_reveal(seq: int, sc: dict, rest: asyncio.Task, ahead: asyncio.Task) -> bool:
    """Owner 27 Nov (CARD1_REVEAL_AT_CORNER): "ปิดม่าน ปิดไฟ แล้วหุ่นตรงมาจนถึงจุดโค้ง ค่อยขึ้นเพลงกับภาพ เพราะต้องให้คน
    ปิดกล่องก่อน แล้วคนก็ต้องรอหุ่นเดินออกมาก่อน พอถึงจุดโค้งก็ตามซีนเดิมอาจจะต้องรอเสียงเปิดกลับคลิปเปิดก่อน แล้วจะไม่มีเสียงเดิน
    catwalk ตอนแรก" + "จุดเดิมทำเลย". The curtain and the lights are done (`begin_ceremony`): out of the box to the corner in
    silence, THEN the screen's debut there (its music, its black, its hit) and on its hit the wave and the line as ever
    (`_wave_and_line`), no catwalk music on the hit -- the music comes with the walk to Khun Miki (`_leg`).
    The screen refusing at the corner does not stop the card (she is out, the room waits): the wave and the line go on
    without it, its row says why -- and so does the ceremony's call dropping under the countdown (review 27 Nov: it took
    the debut down as "call_ended" and ended card 1 with her out; `_until_hit`, LOST_NOT_STOPPED). Taken down before its
    hit by a person's stop or another press (their own ends) = the card ends."""
    from app import ceremony_reveal

    rested_at = await _rest_done(seq, rest)
    if rested_at is False:
        ahead.cancel()
        return False
    # the catwalk music with the walk out (owner 27 Nov rehearsal: "ตอนเปิดที่หุ่นเดินออกมาอยากให้เพลง catwalk เปิดด้วย เพราะถึง
    # จุดก็เหมือนเดิมเลย"), down at the corner before the screen's debut -- its own music is the corner's
    music("walk", track="walk")
    if not await _walk_out(seq, sc, rested_at, ahead, key="walk_out_quiet"):
        return False
    music("off")
    why = _tick(seq)
    if why is not None:
        await _end_and_stop_leg(seq, why)
        return False
    STATE["phase"] = "reveal"
    _opening("reveal_corner", "now")
    _note()
    # the screen's debut is the ceremony call's (ceremony_reveal refuses "not the ceremony's call"): a re-dial is waited
    # out first, CALL_WAIT_S at most -- not a debut skipped because the call blinked as she arrived
    await _call_back(seq)
    why = _tick(seq)
    if why is not None:
        await _end_and_stop_leg(seq, why)
        return False
    try:
        r = await ceremony_reveal.start()
    except Exception as exc:                             # noqa: BLE001 -- the screen never stops the card here
        logger.exception("event tour: the debut at the corner")
        r = {"ok": False, "why": type(exc).__name__}
    if not r.get("ok"):
        text = ceremony_reveal.why_th(r.get("why"))
        _opening("reveal_corner", "cut", "จอเปิดตัวไม่เริ่ม: %s — โบกมือและพูดต่อเลย" % text)
        turnlog.record("event_tour", phase="reveal_at_corner", ok=False, why=r.get("why"))
        return True
    STATE["reveal"] = r.get("run") or None
    impact_in = float(r.get("impact_in_s") or 0.0)
    STATE["impact"] = time.monotonic() + impact_in
    said = [r["why"]] if r.get("why") else []
    said += [w for w in r.get("warnings") or [] if w not in said]
    if said:
        _opening("reveal_corner", "now", " · ".join(ceremony_reveal.why_th(w) for w in said))
    turnlog.record("event_tour", phase="reveal_at_corner", ok=True, impact_in_s=round(impact_in, 2))
    done = asyncio.get_running_loop().create_future()
    done.set_result(None)
    return await _until_hit(seq, done, walk_music=False)


async def _hand_over(seq: int) -> None:
    """The debut tour's `hand_after_out` (owner 30 Nov evening via chat 3c: "ยกเว้นตอนออกตัวตอนตรงให้ทำเหมือนเดิม จะเริ่ม
    หลังเสียงกระแทกและ เพลง catwalk เริ่ม" -- from here the owner drives her by gamepad and staff's boxes say each line with
    its gesture): out of the box all of it (`_walk`'s rule, as ever: short = "debut_short") and the hit heard; once the
    wheels stand still the box's latch goes (event_box.outcome("out"), as `_wave_and_line`), the walk's music is ON (the
    walk out's, or -- the screen's debut at the box's mouth, CARD1_REVEAL_AT_CORNER, the music off for it -- started here
    as the walk up to Khun Miki starts it today, `_leg`), and the card ENDS (`HAND_AFTER_OUT`, one of GOOD: no screen
    taken down, no hand down, and `_end` leaves the music on). No wave, no line, no tour, no card 2. Not seen still =
    "not_still" as ever (the latch stays, the music off)."""
    from app import event_box, event_host

    STATE["phase"] = "hand"
    _opening("hand", "now")
    _note()

    def still() -> bool:
        return _why_not(seq) is None

    settled = await event_host._wheels_still(still)
    why = _tick(seq)
    if why is not None:
        await _end_and_stop_leg(seq, why)
        return
    if settled is False:
        _opening("hand", "cut", event_host.NOT_STILL_TH)
        _end(seq, "not_still")
        return
    event_box.outcome("out")                             # out of the box, all of it, and still: the arm is hers again
    if STATE.get("reveal_at_corner"):
        music("walk", track="walk")                      # after the hit at the box's mouth: on, for the gamepad's walk
    _opening("hand", "done")
    turnlog.record("event_tour", phase="hand_after_out", reveal_at_corner=bool(STATE.get("reveal_at_corner")))
    _end(seq, HAND_AFTER_OUT)


def walk_music_left_off(why: str) -> bool:
    """The walk's music still on with no card to end it (the debut tour's `hand_after_out` leaves it on under the
    gamepad's drive; 3c's boxes only duck / unduck / hit it): the red stop (event_host.stop) and "เริ่มต้นใหม่"
    (app/ceremony_restart.py) turn it off here. True = an `off` went out; nothing on (or the music off on this machine)
    = nothing sent. Never raises."""
    try:
        from app import face_mirror

        if face_mirror._state.get("catwalk") is None:
            return False
        sent = music("off")
        turnlog.record("event_tour", phase="walk_music_off", why=why, sent=sent)
        return sent
    except Exception:                                    # noqa: BLE001 -- a stop's side line, never more
        logger.exception("event tour: the walk's music not turned off (%s)", why)
        return False


async def _card_two(seq: int) -> None:
    """Card 2 after a whole card 1 (`_ceremony_run`): app/event_order.follow_after_opening, when it is there. Never a
    reason for card 1 to have failed: logged, and staff press card 2 by hand."""
    try:
        from app import event_order

        start = getattr(event_order, "follow_after_opening", None)
        if start is None:
            return
        result = start()
        if asyncio.iscoroutine(result):
            result = await result
        turnlog.record("event_tour", phase="card_two", seq=seq,
                       ok=bool(result.get("ok")) if isinstance(result, dict) else bool(result))
    except Exception:                                    # noqa: BLE001 -- card 1 is over either way
        logger.exception("event tour: card 2 after card 1")


async def _wave_and_line(seq: int, sc: dict) -> bool:
    """Out of the box: once the wheels stand still, the standing pageant, the recorded line after its lead
    (event_pageant.hand_up), the hand down after the line (`end_after_line`, standing: one turn each way). Not seen
    still = the line with no arm (event_host's box rule). The pageant refused (an app without it): the scene's
    `gesture` once her first word is out, as card 1's fallback. The line that cannot play is NOT said by her
    instead (the ceremony is cue-only): the step says so."""
    from app import event_cues, event_host, event_pageant

    STATE["phase"] = "waving"
    _opening("wave", "now")
    _note()

    def still() -> bool:
        return _why_not(seq) is None

    settled = await event_host._wheels_still(still)
    why = _tick(seq)
    if why is not None:
        await _end_and_stop_leg(seq, why)
        return False
    from app import event_box

    notes: list[str] = []
    if settled is not False:
        event_box.outcome("out")                         # out of the box, all of it, and still: the arm is hers again
    else:
        notes.append(event_host.NOT_STILL_TH)            # the latch stays: no arm until staff look and clear it
    face = sc.get("wave_face")
    if STATE.get("corner_walk") and STATE.get("at_corner"):
        face = None                                      # the walk out went on to the corner and turned there itself
    elif STATE.get("turned_out"):
        face = None                                      # the walk out turned to it at its end (30 Nov: before the hit)
    elif STATE.get("corner_walk"):
        notes.append("ไม่ได้ไปมุมก่อนโบก")              # held short of it: the slow turn to the guests where she stands
    if settled is not False and isinstance(face, (int, float)) and not isinstance(face, bool):
        # owner 25 Nov 01:5x: "ถ้าโบกทักทายเปลี่ยนเป็นตอนหุ่นเดินตรงมาแล้วหันขวาไปทางแขกก่อนค่อยยกมือทักทาย" -- out of the box,
        # a slow watched turn to face the guests (the scene's `wave_face`), then the wave. A turn that does not happen
        # leaves her where she stands and the wave goes on: never a reason to end the opening.
        doc = event_host.load() or {}
        out_at = await _where()
        STATE["via_heading"] = out_at[2] if out_at is not None else None
        # `map`: this turn keeps the map gates (a low Q / fit refuses it softly: the wave where she stands, as ever);
        # board_walk lets a turn alone skip them since the guests' arc (25 Nov)
        steps = [{"do": "turn", "face": float(face), "w_spin": WAVE_TURN_W, "label": "หันหาแขก", "map": True}]
        # owner 25 Nov ~03:10: "จุดจะให้หุ่นโยกมือทักทายท่านางงามคือให้หุ่นเดินมาที่มุมก่อนจะเลี้ยวหาคุณมิกิ" -- with the scene's
        # `wave_at_via`, on straight to the tour's corner first (it lies ahead of the walk out: the same line the first
        # leg used to take), then the turn there. Not ahead (the box moved) = the turn where she stands, as before.
        tour = parse(sc.get("tour"), doc.get("spots") or {}) if (
            sc.get("wave_at_via") and settings.event_tour and not STATE.get("corner_walk")) else None
        via = (tour or {}).get("via") if (tour or {}).get("counter") else None   # no tour after it: no corner either
        corner = via[0] if via and out_at is not None and via_ahead(via, out_at) else None
        if corner is not None:
            speed = float((tour or {}).get("glide") or event_host.DEFAULT_SPEED)
            steps = [{"glide": [[float(corner[0]), float(corner[1])]], "speed": speed,
                      "label": "ไปมุมก่อนเลี้ยวหาคุณมิกิ"}] + steps
        # `wheels=False`: someone in her way at its start is the walker's own patience (soft: she waves where she
        # stands), not 15 s of still wheels ending the whole opening (review 25 Nov 03:3x)
        turned = await _walk(seq, event_host.FORWARD_SPOT, "ไปมุมแล้วหันหาแขก" if corner is not None else "หันหาแขก",
                             steps, event_host.dock_doc(doc), where=None, cut="wave_turn_cut", soft=True, wheels=False)
        STATE["at_corner"] = bool(turned and corner is not None)
        turnlog.record("event_tour", phase="wave_spot", corner=corner is not None, turned=bool(turned))
        if not turned:
            if STATE["ended"] is not None:
                return False
            notes.append("ไม่ได้ไปมุม/หันหาแขกก่อนโบก" if corner is not None else "ไม่ได้หันหาแขกก่อนโบก")
        if await event_host._wheels_still(still) is False:
            # not seen still after the corner walk / the turn: no arm up (the walk out's rule) -- review 25 Nov 03:3x
            settled = False
            notes.append(event_host.NOT_STILL_TH)
    arm = settled is not False and bool(sc.get("pageant"))
    if arm and _wave_walks(sc):
        # owner 29 Nov (CEREMONY_WAVE_WALKING): the hand comes up and the line is said on the walk up to Khun Miki
        # (`_wave_on_the_way`, the counter leg's own) -- not standing here. Its row stays "now" until that is over
        STATE["wave_walk"] = {"scene": sc["id"], "notes": notes, "begun": False}
        if notes:
            _opening("wave", "now", " · ".join(notes))
        turnlog.record("event_tour", phase="wave", walking=True, still=True)
        return True
    # the pageant and the line go over the call: back from a re-dial first, CALL_WAIT_S at most
    await _call_back(seq)
    pcm, line_why = await asyncio.to_thread(event_host.recorded_pcm, sc)
    if STATE.get("owner") == "ceremony":
        lights_moment("wave")                            # owner 25 Nov ~20:19: her greeting with the pageant pose, 1 on, 3 off
    hand = None
    if arm:
        hand = await event_pageant.start(seq, still=still)
        if event_pageant.active(seq) and not event_pageant.ending():
            await event_pageant.hand_up(seq, still)
        elif not hand.get("ok"):
            notes.append("ไม่ได้ยกมือท่านางงาม: %s" % (hand.get("error_th") or hand.get("error")))
    why = _tick(seq)
    if why is not None:
        await _end_and_stop_leg(seq, why)
        return False
    # the music down for her line once the hand is UP (owner 25 Nov ~04:25: "จังหวะโบกมือเหมือนจะปิดเสียงไวไป หุ่นยังไม่ทัน
    # ยกแขนเลย" -- it used to go silent at the pageant's start, its 4.5 s lead before the hand was up)
    if pcm is not None and music("duck"):            # no line to say: the music plays on (review 04:5x)
        await asyncio.sleep(DUCK_LEAD_S)
    said = False
    if pcm is not None:
        rec = sc["recorded"]
        result = await event_cues.play_line("scene_" + sc["id"], rec["text"], pcm, lang=rec.get("lang") or "en",
                                            scene_th=sc["title_th"], still=still)
        said = bool(result.get("ok"))
        if not said:
            notes.append("ประโยคเปิดตัวไม่ได้พูด: %s" % (event_cues.ERRORS_TH.get(result.get("error") or "")
                                                       or result.get("error") or "ผิดพลาด"))
    else:
        notes.append("ประโยคเปิดตัวไม่ได้พูด: %s" % LINE_WHY_TH.get(line_why, str(line_why)))
    turnlog.record("event_tour", phase="wave", pageant=bool(hand and hand.get("ok")), said=said,
                   still=settled is not False)
    if event_pageant.active(seq):
        await event_pageant.end_after_line(seq, standing=True)
    elif arm and said and sc.get("gesture") and hand is not None and not hand.get("ok") and still():
        # the pageant refused (an app without it, its own gate): the greeting wave, card 1's fallback
        fallback = await event_host._gesture(sc["gesture"])
        if not fallback.get("ok"):
            notes.append("ไม่ได้โบกมือทักทาย: %s" % (fallback.get("error_th") or fallback.get("error")))
    why = _tick(seq)
    if why is not None:
        _opening("wave", "cut", " · ".join(notes) or None)
        await _end_and_stop_leg(seq, why)
        return False
    _opening("wave", "done", " · ".join(notes) or None)
    if settled is False:
        # out, the wheels not seen still: the arm stays locked -- the tour's handshakes would each be refused; staff
        # look, clear the latch, and do the rest by hand
        _end(seq, "not_still")
        return False
    return True


# ---- the opening's wave on the walk up to Khun Miki (owner 29 Nov) ---------------------------------------------------
# Owner 29 Nov 2026, card 1's times on the phone (standing wave 21.7 s + ~5 s before the wheels): "ให้เดินไปหามิกิด้วยพร้อม
# โบก พอไปถึงเอาลงเร็วๆ แล้วหันหน้าจับมือเลย". CEREMONY_WAVE_WALKING on: out of the box and still at the corner (the box's
# latch let go there, as ever), the counter leg sets out at once and the hand comes up on it -- event_pageant.on_walk,
# the debut's own walk exception (robot_face_link._pageant_walk: this walk only, `want_run`); the recorded line after
# its lead, the music under it; the hand down once her voice is over (`end_after_line`, not standing) -- on the way,
# so its slow lowering (Pageant.LOWER_MS 3 s, not faster: 6 Nov's rule and the head's blind centring) is mostly over
# by the counter. The first handshake waits the wave out and asks the APP that nothing is up (`_wave_walk_over`,
# review: never `active()`). scripts/floor_sim.py `ceremony` walks the counter leg with the arm out all the way.
#: The first handshake waits the walk's wave (the line and its hand) this long at most past its arrival.
WAVE_WALK_DONE_S = 25.0
#: On a `straight` leg (card 1 to Khun Miki at the globe) the wave goes on along the line and comes down this far (m) from
#: its end, by the board's pose read every WAVE_DOWN_POLL_S (owner 30 Nov ~02:25 "ตอนเดินก็ให้หุ่นโบกไปมาด้วย"): ~5.7 s at
#: 0.35 m/s, the slow lowering (Pageant.LOWER_MS 3 s) over before the turn in to him -- the arm is out to her right, he
#: stands at her right. The pageant's own cap (Pageant.java, 45 s) is longer than the line (~30 s).
WAVE_DOWN_LEFT_M = 2.0
WAVE_DOWN_POLL_S = 0.5
WAVE_WALKING_TH = "ยกมือโบกระหว่างเดินไปหาคุณมิกิ + พูดประโยคเปิดตัว เอามือลงก่อนถึง แล้วจับมือคุณมิกิ"


def _wave_walks(sc: dict) -> bool:
    """The opening's wave goes on the walk up to Khun Miki: the switch, the ceremony's own card 1, a pageant scene, and a
    tour whose first step is the walk to the counter (no tour = nothing to walk on with: the standing wave as ever)."""
    plan = STATE.get("plan") or []
    return (bool(getattr(settings, "ceremony_wave_walking", False)) and STATE.get("owner") == "ceremony"
            and bool(sc.get("pageant")) and bool(STATE.get("tour_on")) and bool(STATE.get("counter_ok"))
            and bool(plan) and plan[0].get("kind") == "walk")


async def _wave_on_the_way(seq: int, wave: dict, run) -> None:
    """The opening's pageant and line on the counter leg's walker `run` (`_walk`'s `while_walking`). Nothing when the
    walk never got going (refused at its gates: the leg's next try waves, `begun` still False). The pageant refused = the
    line without it (no greeting wave instead: no arm gesture rides a walk). The line that cannot play is NOT said by her
    instead (cue-only), its row says so."""
    from app import event_cues, event_host, event_pageant

    notes = list(wave.get("notes") or [])

    def still() -> bool:
        # the leg under way is this card's own (`_why_not` calls any other walk "replaced"); once it ended, every check
        return _why_not(seq, leg=run if run.state in ("starting", "walking") else None) is None

    sc = event_host.scene(wave.get("scene")) or {}
    said, hand = False, None
    music_up: asyncio.Task | None = None
    try:
        wave["asking"] = True                            # `_stop_waving` leaves the start alone (its own `still` ends it)
        try:
            hand = await event_pageant.on_walk(seq, run, lambda: still() and run.state == "walking")
        finally:
            wave["asking"] = False
        if not hand.get("ok") and hand.get("error") == "walk_ended":
            return                                       # never got going: the next try of the leg waves
        wave["begun"] = True
        if STATE.get("owner") == "ceremony":
            lights_moment("wave")                        # her greeting with the pageant pose (owner 25 Nov ~20:19)
        if hand.get("ok"):
            await event_pageant.hand_up(seq, still)
        else:
            notes.append("ไม่ได้ยกมือท่านางงาม: %s" % (hand.get("error_th") or hand.get("error")))
        if not still():
            return
        pcm, line_why = await asyncio.to_thread(event_host.recorded_pcm, sc)
        if pcm is None:
            notes.append("ประโยคเปิดตัวไม่ได้พูด: %s" % LINE_WHY_TH.get(line_why, str(line_why)))
        else:
            if music("duck"):
                await asyncio.sleep(DUCK_LEAD_S)
            rec = sc["recorded"]
            result = await event_cues.play_line("scene_" + sc["id"], rec["text"], pcm, lang=rec.get("lang") or "en",
                                                scene_th=sc.get("title_th"), still=still)
            said = bool(result.get("ok"))
            if not said:
                notes.append("ประโยคเปิดตัวไม่ได้พูด: %s" % (event_cues.ERRORS_TH.get(result.get("error") or "")
                                                           or result.get("error") or "ผิดพลาด"))
        turnlog.record("event_tour", phase="wave", walking=True, pageant=bool(hand and hand.get("ok")), said=said)
        if said and still() and run.state == "walking":
            # the music up when her voice is over, not when the hand comes down (MUSIC_UP_TAIL_S)
            music_up = asyncio.create_task(_music_up_after_voice(lambda: still() and run.state == "walking"))
        if still() and event_pageant.active(seq):
            end_at = _wave_down_at(run)
            if end_at is None:
                # down once her voice is over -- still walking, mostly: the counter is reached with the arm (nearly) down
                await event_pageant.end_after_line(seq, standing=False)
            else:
                # a straight leg (30 Nov): waving on along the line, down WAVE_DOWN_LEFT_M before its end
                while still() and run.state == "walking" and event_pageant.active(seq):
                    here = await _where()
                    if here is not None and math.hypot(here[0] - end_at[0], here[1] - end_at[1]) <= WAVE_DOWN_LEFT_M:
                        break
                    await asyncio.sleep(WAVE_DOWN_POLL_S)
                if event_pageant.active(seq):
                    turnlog.record("event_tour", phase="wave_down", walking=run.state == "walking")
                    await event_pageant.end("line_done")
        if still() and run.state == "walking":
            music("unduck")                              # the catwalk music up again for the rest of the walk
    except asyncio.CancelledError:
        raise
    except Exception:                                    # noqa: BLE001 -- the card's end brings the hand down
        logger.exception("event tour: the wave on the walk")
        notes.append("โบกระหว่างเดินผิดพลาด")
    finally:
        if music_up is not None and not music_up.done():
            music_up.cancel()                            # (the walk ended, or the card did: its own end says the music)
        if wave.get("begun"):
            _opening("wave", "done" if still() else "cut", " · ".join(notes) or None)


#: The catwalk music comes back up this long after her voice is over, on the walk -- not when the hand comes down (owner
#: 30 Nov ~08:03 after card 1 on the robot: "ตรงจังหวะหุ่นพูดเสร็จเพลงหายไป คือให้เปิดเพลงตอนพูดจบเลย"). Since the straight
#: leg waves on to WAVE_DOWN_LEFT_M before Khun Miki (30 Nov, chat 75), the unduck waited for the hand: that run's line
#: ended 08:01:38 and the music came back at 08:01:53 -- 15 s of a quiet hall.
MUSIC_UP_TAIL_S = 0.3
MUSIC_UP_POLL_S = 0.1
MUSIC_UP_WAIT_S = 30.0


async def _music_up_after_voice(walking) -> bool:
    """The catwalk music up (`music("unduck")`) once her voice has been heard and then over for MUSIC_UP_TAIL_S -- the
    session's `_play_until`, as event_pageant.end_after_line reads it -- while `walking()` holds. A voice never heard
    (no audio reached the robot) = nothing here: the wave's own unduck after the hand, as before. True = sent."""
    from app import session as session_module

    deadline = time.monotonic() + MUSIC_UP_WAIT_S
    heard, quiet_since = False, None
    while time.monotonic() < deadline and walking():
        s = session_module._active
        until = float(getattr(s, "_play_until", 0.0) or 0.0) if s is not None else 0.0
        now = time.monotonic()
        if until > now:
            heard, quiet_since = True, None
        elif heard:
            if quiet_since is None:
                quiet_since = now
            elif now - quiet_since >= MUSIC_UP_TAIL_S:
                sent = music("unduck")
                turnlog.record("event_tour", phase="music_up", after="line", sent=bool(sent))
                return bool(sent)
        await asyncio.sleep(MUSIC_UP_POLL_S)
    return False


def _wave_down_at(run) -> tuple[float, float] | None:
    """The end of the walk's `straight` line (its spot's), where the wave comes down WAVE_DOWN_LEFT_M before -- or None."""
    try:
        from app import event_host

        spot = ((event_host.load() or {}).get("spots") or {}).get(getattr(run, "spot", None)) or {}
        cfg = spot.get("straight")
        return straight_end(cfg) if isinstance(cfg, dict) else None
    except Exception:                                    # noqa: BLE001 -- the wave as before
        logger.exception("event tour: the wave's end on the line")
        return None


def _stop_waving() -> None:
    """The wave on the walk's task ended in one place (review 29 Nov): the first handshake's wait over or out of time, the
    card's end, a reset. Its hand is not this one's to bring down -- `_hand_down` (a card's end) and the handshake's own
    `end(wait=True)` are; its `finally` says on its row how far it got."""
    task, STATE["waving"] = STATE.get("waving"), None
    if task is not None and not task.done():
        if (STATE.get("wave_walk") or {}).get("asking"):
            # NOT while the pageant's start is out to the app: cut there, an accepted start would leave the hand up with
            # no run on the server to bring it down (event_pageant.start's STATE not stamped). Left alone, start sees its
            # `still` false at the answer and ends it itself ("moot"); the rest of the task stops on the same `still`
            return
        with contextlib.suppress(RuntimeError):          # its loop closed with an earlier test
            task.cancel()


async def _wave_walk_over(seq: int) -> bool:
    """Before the first handshake: the wave on the walk is over (its line out and its hand sent down, WAVE_WALK_DONE_S at
    most) and the APP says no pageant is up -- event_pageant.end(wait=True): asked until its ack's est_ms is null (or the
    run settled, ARM_SETTLED_AFTER_S) -- so the handshake is not refused `busy` under a lowering. False = the card ended."""
    task = STATE.get("waving")
    if task is None:
        return True
    from app import event_pageant

    deadline = time.monotonic() + WAVE_WALK_DONE_S
    while not task.done():
        why = _tick(seq)
        if why is not None:
            await _end_and_stop_leg(seq, why)
            return False
        if time.monotonic() > deadline:
            turnlog.record("event_tour", phase="wave_walk_wait", over=False)
            break
        await asyncio.sleep(TICK_S)
    _stop_waving()                                       # over, or out of time: ended here, not left running
    down = await event_pageant.end("handshake", wait=True)
    turnlog.record("event_tour", phase="wave_walk_down", confirmed=bool(down))
    why = _tick(seq)
    if why is not None:
        await _end_and_stop_leg(seq, why)
        return False
    return True


async def event_hand(k: int, *, stops_seen: int) -> dict:
    """Card 1's step k by hand from the Event page (its `view()["hand"]`; the ceremony's twin is event_order
    `opening_hand`): out of the box, what the card did not get to -- the wave and the line, a walk to its spot, a
    handshake. Never while a card runs or she walks (a walk by hand is the walk's own: busy). Two taps on the page."""
    from app import event_host, robot_body

    v = view() or {}
    hand = None
    for h in v.get("hand") or [] if v.get("owner") == "event" else []:
        if h["k"] == k:
            hand = h
    if hand is None or hand.get("done"):
        return {"ok": False, "error": "no_hand", "error_th": "ไม่มีขั้นนี้ให้ทำเองแล้ว"}
    if active():
        return {"ok": False, "error": "tour_running", "error_th": RUNNING_TH}
    if event_walk._app_latched():
        return {"ok": False, "error": "stop_latched", "error_th": event_walk.REASONS_TH["stop_latched"]}
    try:
        if hand["kind"] == "walk":
            # the card's walk: the head stays still on it (holds_head) -- from the press, not from go_spot's answer
            # (the walk is under way ~3 s before it: 20:26:16 its first head row, 20:26:19 the answer)
            token = _HandPress()                         # this press's own: a second press's never clears it
            STATE["hand_run"] = token
            try:
                result = await event_host.go_spot(hand["spot"], stops_seen=stops_seen, head_on=bool(hand.get("head_on")))
            finally:
                if STATE.get("hand_run") is token:
                    STATE["hand_run"] = None
            ok_walk = isinstance(result, dict) and result.get("ok")
            run_id = (((result or {}).get("walk") or {}).get("run") or {}).get("id") if ok_walk else None
            if run_id is not None and STATE.get("hand_run") is None:
                hand_walk(run_id)                        # a later press holding its own pending walk keeps it
        elif event_walk.walking():
            result = {"ok": False, "error": "moving", "error_th": MOVING_TH}
        elif hand["kind"] == "wave":
            result = await wave_by_hand(still=lambda: event_walk.stops() == stops_seen and not event_host.ceremony_now())
        else:
            result = await robot_body.staff_request("handshake")
    except Exception:                                    # noqa: BLE001 -- the phone gets an answer
        logger.exception("event tour: card 1's step %s by hand", k)
        result = {"ok": False, "error": "error", "error_th": WHY_TH["error"]}
    ok = bool(isinstance(result, dict) and result.get("ok"))
    if ok:
        hand_pressed(k)
    turnlog.record("event_tour", phase="by_hand", k=k, kind=hand["kind"], ok=ok)
    out = {"ok": ok, "k": k, "result": result}
    if not ok:
        out.update(error=(result or {}).get("error") or "error", error_th=(result or {}).get("error_th") or WHY_TH["error"])
    return out


async def wave_by_hand(*, still) -> dict:
    """The opening's wave and its line by hand (its card's `HAND_WAVE`, app/event_order.py `opening_hand`): she is out
    of the box -- the latch let go -- and the card did not get to them. The standing pageant, the recorded line after
    its lead, the hand down after it, as `_wave_and_line`; the line is never said by her instead (cue-only). {"ok"} =
    the pageant accepted or the line under way; the rest goes on by itself, `still` asked before each part."""
    from app import event_box, event_cues, event_host, event_pageant
    from app import robot_contracts as rc

    sc = event_host.scene(STATE.get("scene")) if STATE.get("scene") else None
    if sc is None:
        return {"ok": False, "error": "no_hand", "error_th": "ไม่มีขั้นเปิดตัวให้ทำต่อ"}
    if event_box.held():
        return {"ok": False, "error": event_box.REASON, "error_th": rc.body_reason_th(event_box.REASON)}
    if event_walk.walking():
        # a walk by hand still under way (6b, review 23 Nov): the recorded line would play while she walks
        return {"ok": False, "error": "moving", "error_th": MOVING_TH}
    pcm, line_why = await asyncio.to_thread(event_host.recorded_pcm, sc)
    _CEREMONY["n"] += 1
    seq = CEREMONY_SEQ_BASE + _CEREMONY["n"]           # the pageant's own run, never the card's ended press
    hand = await event_pageant.start(seq, still=still) if sc.get("pageant") else None
    if pcm is None and not (hand and hand.get("ok")):
        why = (hand or {}).get("error_th") or LINE_NOT_SAID_TH % LINE_WHY_TH.get(line_why, str(line_why))
        return {"ok": False, "error": (hand or {}).get("error") or "no_line", "error_th": why}
    notes: list[str] = []
    if hand is not None and not hand.get("ok"):
        notes.append("ไม่ได้ยกมือท่านางงาม: %s" % (hand.get("error_th") or hand.get("error")))
    if pcm is None:
        notes.append("ประโยคเปิดตัวไม่ได้พูด: %s" % LINE_WHY_TH.get(line_why, str(line_why)))
    _opening("wave", "now", " · ".join(notes) or None)
    _note()

    async def rest() -> None:
        try:
            if event_pageant.active(seq) and not event_pageant.ending():
                await event_pageant.hand_up(seq, still)
            said = False
            if pcm is not None and still():
                rec = sc["recorded"]
                result = await event_cues.play_line("scene_" + sc["id"], rec["text"], pcm, lang=rec.get("lang") or "en",
                                                    scene_th=sc["title_th"], still=still)
                said = bool(result.get("ok"))
                if not said:
                    notes.append("ประโยคเปิดตัวไม่ได้พูด: %s" % (event_cues.ERRORS_TH.get(result.get("error") or "")
                                                               or result.get("error") or "ผิดพลาด"))
            turnlog.record("event_tour", phase="wave_by_hand", pageant=bool(hand and hand.get("ok")), said=said)
        finally:
            if event_pageant.active(seq):
                await event_pageant.end_after_line(seq, standing=True)
            _opening("wave", "done" if still() else "cut", " · ".join(notes) or None)
            _note()

    _spawn(rest())
    return {"ok": True, "pageant": bool(hand and hand.get("ok")), "line": pcm is not None}


# ---- the phone, and a restart ------------------------------------------------------------------------------------

#: The ceremony's opening cut before the walk out: the robot never left the box.
OPENING_AGAIN_TH = "กดขั้นเปิดตัวอีกครั้ง (เริ่มใหม่ตั้งแต่จอเปิดตัว — หุ่นยังอยู่ในกล่อง)"
#: She set out of the box and stopped short (app/event_box.py): the page's box panel has both ways on.
BOX_PANEL_TH = ("กด 'เดินออกให้ครบ' (เดินเฉพาะระยะที่เหลือ) หรือพาหุ่นออกเองแล้วกด 'หุ่นออกจากกล่องแล้ว — ปลดล็อกแขน' "
                "ในกล่องสถานะหุ่นด้านบน — ห้ามกดขั้นเปิดตัวซ้ำ")
#: The opening's own steps by hand on its card (`hand` items; the plan's own are 0 up).
HAND_WAVE = 41
MOVING_TH = "หุ่นกำลังเดินอยู่ — รอให้ถึงก่อน แล้วค่อยกดโบก + พูด"
#: Card 1 of the Event page ended with her still in the box, the arm given back (no walker set out).
CARD_AGAIN_TH = "กดเริ่มเดินเปิดตัวอีกครั้ง (หุ่นยังอยู่ในกล่อง ยังไม่ได้ออกเดิน)"
WAVE_BY_HAND_TH = "ยกมือโบก + พูดประโยคเปิดตัว (หุ่นต้องออกจากกล่องแล้ว)"


def by_hand_th(step: dict) -> str:
    """A step left of the card, as staff do it by hand."""
    if step.get("walk_up"):
        return WALK_UP_TH if step["kind"] == "walk" else "ยื่นมือจับมือ (แขกที่เดินไปเจอ)"
    return "ไป" + step["name_th"] if step["kind"] == "walk" else "ยื่นมือจับมือ (%s)" % step["name_th"]


#: The walk up to an unmarked guest on the card (`walk_up`, card 3's spot), and its hand -- only to someone met.
WALK_UP_TH = "หันหลังให้เคาน์เตอร์ เดินตรงไปหาแขก"
WALK_UP_HAND_TH = "ยื่นมือจับมือแขกที่เดินไปเจอ (ไม่เจอใคร = ไม่ยื่นมือ)"
NOBODY_MET_TH = "เดินไปไม่เจอแขกข้างหน้า — ไม่ได้ยื่นมือ แล้วกลับหน้าเคาน์เตอร์"
WALK_UP_STEP_TH = ("หันหลังให้เคาน์เตอร์ช้าๆ เดินตรงไปหาแขก 1 คน (แบบการ์ด 3) — เจอแขกตรงหน้า = ยื่นมือจับมือ "
                   "ไม่เจอใคร = ไม่ยื่นมือ")
#: The phone's warning when a guest spot is missing and the card walks up to one guest instead (%s: the missing spots,
#: the counter's name). Where the guest stands: inside card 3's walk (its 1.2 m, met ~0.65 m in front of her), and
#: clear of her turn at the counter's head-on point (HEAD_ON_MAX_M; the simulator: a guest 1.9 m out is 0.07 m from it).
WALK_UP_MISSING_TH = ("ยังไม่ได้บันทึกจุด: %s — จับมือที่%s แล้วหันหลังเดินตรงไปหาแขก 1 คนแบบการ์ด 3 (ไม่ไป 3 จุด): "
                      "ให้แขกยืนรอตรงหน้าเคาน์เตอร์ ห่างออกมาราว 2 ม. ค่อนไปทางมือขวาของหุ่น และดูข้างหลังหุ่นให้ว่างครึ่งเมตร"
                      " (หุ่นหมุนตัวมองไม่เห็นข้างหลัง)")


def _step_th(step: dict) -> str:
    if step.get("walk_up"):
        return WALK_UP_TH if step["kind"] == "walk" else WALK_UP_HAND_TH
    if step["kind"] == "handshake":
        return "ยื่นมือจับมือ (%s)" % step["name_th"]
    return ("กลับ" if step.get("back") else "ไป") + step["name_th"]


def _why_th(why: str | None) -> str | None:
    if why is None:
        return None
    return WHY_TH.get(why) or event_walk.REASONS_TH.get(why) or why


def view() -> dict | None:
    """For the staff phones: the steps of the last card-1 press, each done / now / todo / cut, why it ended and
    what is left to do by hand. None = no tour pressed."""
    if STATE["seq"] is None and STATE.get("ended") is None:
        return None
    plan = STATE["plan"] or []
    at = STATE["at"]
    ended = STATE["ended"]
    ceremony = STATE.get("owner") == "ceremony"
    # the ceremony's opening: the whole round, or all the recorded spots allowed (GOOD) -- card 1's view as before
    good = ended in (GOOD if ceremony else ("done", "done_counter", DONE_AT_COUNTER))
    if ceremony:
        # its first three steps, each as it went (`_opening`): the countdown, the walk out, the wave and the line
        texts = OPENING_TH if not STATE.get("hand_after_out") else dict(
            OPENING_TH, walk_out_quiet=OPENING_TH["walk_out_straight"], reveal_corner=OPENING_TH["reveal_straight"])
        steps = [{"text_th": texts.get(row["key"], row["key"]), "state": row["state"],
                  **({"note_th": row["note_th"]} if row.get("note_th") else {})} for row in STATE.get("opening") or []]
    else:
        if STATE["phase"] != "debut":
            debut = "done"
        elif ended is None:
            debut = "now"
        elif ended in ("walking_off", "debut_refused"):
            debut = "done"                               # acted where she stands (event_host.scene_text)
        else:
            debut = "cut"
        steps = [{"text_th": "เปิดตัว", "state": debut}]
    for k, step in enumerate(plan):
        if good or (at is not None and k < at):
            state = "done"
        elif at is not None and k == at:
            state = "cut" if ended else "now"
        else:
            state = "todo"
        skipped = k in (STATE.get("skipped") or [])
        jump = STATE.get("to_end") or {}
        if isinstance(jump.get("from"), int) and isinstance(jump.get("to"), int) and jump["from"] <= k < jump["to"]:
            # the guest leg that stopped by itself and the guests after it (LEG_TO_END): skipped, not done
            steps.append({"text_th": TO_END_SKIP_TH + _step_th(step), "state": "cut"})
            continue
        steps.append({"text_th": NOBODY_MET_TH if skipped and state == "done" else _step_th(step), "state": state})
    left = [] if good else [s for k, s in enumerate(plan) if at is None or k >= at]
    by_hand = []
    for s in left:
        by_hand.append(by_hand_th(s) if s.get("walk_up") else "ไป" + s["name_th"] if s["kind"] == "walk"
                       else "ยื่นมือจับมือ")
    now = None if ended else (PHASE_TH.get(STATE["phase"]) or STATE["phase"])
    if now and at is not None and at < len(plan):
        now += " — " + _step_th(plan[at])
    hand: list[dict] = []
    from app import event_box

    box = event_box.view()
    if ended and not good and box["in"] and not box["armed"]:
        # she set out of the box and did not get out, or nobody knows -- neither in nor out (reviews 23 Nov): nothing of
        # the card's by hand until she is out, and never the opening (or card 1) again: another whole forward_m
        left, by_hand = [], [box.get("text_th") or WHY_TH["debut_short"], BOX_PANEL_TH]
    elif ended and not good and box["in"] and box["armed"]:
        # no walker set out: still in the box, the arm given back -- the whole press again
        left, by_hand = [], [OPENING_AGAIN_TH if ceremony else CARD_AGAIN_TH]
    elif ended and not good:
        # out of the box, by the walk out or by staff (the latch cleared, no arm): the rest by hand, two taps each --
        # on both pages (the Event page's `/event/tour-hand`, the ceremony's `opening_hand`)
        # One button each for what the card did not get to -- its wave and line first, when it did not get to them
        # (card 1's: still at its debut) -- this app's own on each page: the ceremony's are refused outside it, the
        # Event page's during it.
        rows = {row["key"]: row["state"] for row in STATE.get("opening") or []}
        first = 0 if at is None else at
        done = set(STATE.get("hand_done") or [])
        if rows.get("wave") != "done" and (ceremony or STATE.get("phase") == "debut"):
            hand.append({"k": HAND_WAVE, "kind": "wave", "spot": None, "text_th": WAVE_BY_HAND_TH,
                         "done": HAND_WAVE in done})
        hand += [{"k": k, "kind": s["kind"], "spot": s["spot"], "text_th": by_hand_th(s), "done": k in done,
                  "head_on": bool(s.get("head_on"))}       # the card's walk to a handshake, by hand: the same way in
                 for k, s in enumerate(plan) if k >= first]
        by_hand = [h["text_th"] for h in hand]
    return {"scene": STATE["scene"], "ended": ended, "ok": good, "why_th": _why_th(ended), "detail_th": STATE["detail_th"],
            "now_th": now, "steps": steps, "missing": list(STATE.get("missing") or []), "owner": STATE.get("owner"),
            # which card 1 ran (owner 30 Nov evening: both, picked at the press) and who chose it (the press / the file)
            "hand_after_out": bool(STATE.get("hand_after_out")), "hand_from": STATE.get("hand_from"),
            "by_hand_th": by_hand if ended and not good else [], "hand": hand,
            "ago_s": max(0, int(time.time() - float(STATE.get("ended_at") or STATE.get("since") or time.time())))}


def _path():
    return event_walk.RUN_DIR / "tour.json"


def _note() -> None:
    """What the phone shows survives the server (Android's resets, 4 Nov): read back by `recover` as cut."""
    try:
        event_walk.RUN_DIR.mkdir(parents=True, exist_ok=True)
        _path().write_text(json.dumps({k: STATE.get(k) for k in ("seq", "scene", "plan", "at", "phase", "ended",
                                                                 "detail_th", "since", "ended_at", "missing", "owner",
                                                                 "opening", "hand_done", "skipped")}
                                       | ({"hand_after_out": True} if STATE.get("hand_after_out") else {}),
                                      ensure_ascii=False), encoding="utf-8")
    except (OSError, TypeError, ValueError):
        logger.exception("event tour: could not note its state")


def recover() -> None:
    """At the server's start: a tour that was under way was cut by the restart -- said, never carried on."""
    try:
        doc = json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        logger.exception("event tour: unreadable note")
        return
    if not isinstance(doc, dict):
        return
    owner = "ceremony" if doc.get("owner") == "ceremony" else "event"
    opening = [dict(row, state="cut" if row.get("state") == "now" else row.get("state"))
               for row in doc.get("opening") or [] if isinstance(row, dict) and row.get("key")]
    STATE.update(seq=doc.get("seq"), scene=doc.get("scene"), plan=list(doc.get("plan") or []), at=doc.get("at"),
                 phase=doc.get("phase"), ended=doc.get("ended") or "restarted", detail_th=doc.get("detail_th"),
                 since=doc.get("since"), ended_at=doc.get("ended_at") or time.time(),
                 missing=list(doc.get("missing") or []), until=0.0, task=None, leg=None, owner=owner, order=None,
                 reveal=None, opening=opening, box_press=False, box_run=None,
                 hand_done=[int(k) for k in doc.get("hand_done") or [] if isinstance(k, int) and not isinstance(k, bool)],
                 skipped=[int(k) for k in doc.get("skipped") or [] if isinstance(k, int) and not isinstance(k, bool)],
                 met=None, hand_after_out=doc.get("hand_after_out") is True)
    if not doc.get("ended"):
        turnlog.record("event_tour", phase="end", why="restarted", at=STATE["at"], steps=len(STATE["plan"]))
        _note()

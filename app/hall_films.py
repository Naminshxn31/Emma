"""The event's films kept on the hall laptop itself (owner 27 Nov 2026: "เก็บวิดีโอไว้ในโน้ตบุ๊กจอใหญ่").

Measured at the 27 Nov rehearsal: the hall page (the robot's /mirror, full screen on the hall laptop) fetched the 150 MB
tech film from the robot every time the big screen was opened, card 2 started or the page reloaded -- 783 MB in one hour
over the robot's 2.4 GHz Wi-Fi; pings went to 3.5 s, Gemini calls failed, the lights and the big screen read
"unreachable", card 2's preload took 6 min 46 s. Now the laptop keeps its own copy and the page plays that:

* **The laptop's agent holds the films** (its `hall_films` actions, ROOM_AGENT_HALL_FILMS there): a folder filled by the
  room package's --hall-film or by a file staff copied in -- the owner's plan -- or, HALL_FILMS_PULL here, by the laptop
  fetching a film it lacks from this robot (a one-time ticket for that film's address; resumed when broken, checked
  against the hash before it is kept). Each is known by its content's sha256: the same pin the robot's own table makes
  of the film (event_clips `_sha`), so a different cut is a different hash and is never played for it.
* **The page is told where the laptop's copy is** (a `local` beside each film's robot address in the films' list,
  face_mirror.clip_prepare) for the films the laptop said it holds. It tries that first; the agent answers it only to
  the laptop itself -- a page on another PC, or the laptop with its agent down, is refused and fetches the robot's copy
  exactly as before. A missing or wrong copy is never a black screen.
* **The pull is a convenience, not a show-time path** (review 27 Nov: it doubled the Wi-Fi load it was meant to cut):
  one film at a time; never STARTED while the ceremony's call is up, card 2 follows the host, a step of the order runs or
  a film plays (`_show_busy`); while the laptop fetches a film the list says `hold` and the page waits instead of
  downloading the same bytes -- until the fetch ends (held = its copy; failed = the robot's), stalls (STALL_S without a
  byte: the hold is given up), or the page's own limit. A fetch that failed is asked once more after RETRY_AFTER_S, from
  where it stopped, again only outside the show.
* **This side asks two things and nothing else** (`ACTIONS`): what is held, and (pull) fetch one. The laptop is the room-
  screens table's entry named HALL_FILMS_SCREEN (its address and key: data/room-screens.json, never robot.env). An agent
  of an older build, or one that has not enabled the actions, answers "unknown action" / "not enabled here": nothing is
  local and nothing else changes.

Off (HALL_FILMS_SCREEN empty, the default) = nothing is asked of any laptop and the films' list is what it was.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from urllib.parse import urlparse

from app import turnlog
from app.config import settings

logger = logging.getLogger("condo_voice.hall_films")

#: The whole surface from here to the hall laptop's agent.
ACTIONS = ("hall_films", "hall_film_fetch")
REQUEST_TIMEOUT_S = 5.0
#: The films' list waits this long, once per server start, for the laptop's first answer (a laptop that is off must not
#: hold up a film); later lists go out with the last answer, and the laptop is asked again behind them.
FIRST_WAIT_S = 2.0
#: A list sent later than this after the last ask asks again (in the background).
REFRESH_EVERY_S = 30.0
#: While the laptop fetches a film: asked this often (the page told again when what it should do changed).
PULL_POLL_S = 5.0
#: How long one fetch is watched, and how long a pull waits for the show to be over before it starts, at most.
PULL_WATCH_S = 45 * 60.0
#: No byte more for this long = stalled: the page is let go to the robot's copy (the laptop gives up by itself after its
#: own read timeout, ~30 s, and says failed).
STALL_S = 90.0
#: A fetch that failed is asked once more after this (from its `.part`), outside the show.
RETRY_AFTER_S = 120.0
_SHA = re.compile(r"[0-9a-f]{64}")
_FETCH_STATES = ("fetching", "done", "failed")

#: `held`: the films (sha256) the laptop said it holds -- kept through an unanswered ask (its page decides then: a copy
#: that cannot be reached falls back by itself); `fetching`: sha -> {state, have, total, error} as the laptop said;
#: `progress`: sha -> [bytes, when they last grew]; `gave_up`: fetches no longer waited for (stalled / too long);
#: `reach`: "ok" / "unreachable" / "refused" of the last ask, `error` its word.
STATE: dict = {"held": set(), "fetching": {}, "progress": {}, "gave_up": set(), "asked_at": None, "reach": None,
               "error": None, "task": None, "pull": None}


def reset() -> None:
    for key in ("task", "pull"):
        task = STATE.get(key)
        if task is not None and not task.done():
            try:
                task.cancel()
            except RuntimeError:                         # its loop has closed (a test before this one)
                pass
    STATE.update(held=set(), fetching={}, progress={}, gave_up=set(), asked_at=None, reach=None, error=None,
                 task=None, pull=None)


def screen() -> dict | None:
    """The room-screens table's entry of the hall laptop, or None (off / not in the table)."""
    name = (settings.hall_films_screen or "").strip()
    if not name:
        return None
    from app import room_screens

    return next((s for s in room_screens.screens() if s["name"] == name), None)


def configured() -> bool:
    return screen() is not None


def _base(entry: dict) -> str | None:
    """The laptop's own address of its films, as the page on it asks for them: the address this robot reaches its agent
    on (a private address -- the page's origin is the robot's private one: no Local Network Access prompt). An agent
    reached on loopback (a tunnel) gives no address the page could use."""
    p = urlparse(entry["agent"])
    try:
        port = p.port or (443 if p.scheme == "https" else 80)
    except ValueError:
        return None
    host = p.hostname or ""
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host) or host == "localhost" or host.startswith("127."):
        return None
    return "%s://%s:%d/hall-film/" % (p.scheme, host, port)


def holds(sha: str | None) -> bool:
    return bool(sha) and sha in STATE["held"] and configured()


def local_url(sha: str) -> str | None:
    """The laptop's copy of that film for the page, None when it did not say it holds it."""
    entry = screen()
    if entry is None or sha not in STATE["held"]:
        return None
    base = _base(entry)
    return base + sha if base else None


def backdrop_url() -> str | None:
    """Where the hall page asks the laptop for the event's backdrop (its agent's /hall-backdrop, owner 28 Nov ~19:15: the
    screen at rest loops it instead of the show's logo). Only the address: the laptop answers 404 when it has none and
    the page keeps the logo. None = no laptop in the table / no address the page could use."""
    entry = screen()
    base = _base(entry) if entry is not None else None
    return base[: -len("hall-film/")] + "hall-backdrop" if base and base.endswith("/hall-film/") else None


def music_url() -> str | None:
    """Where the hall page asks the laptop for the music under the logo (its agent's /hall-music, owner 30 Nov ~21:15) --
    the same address rule as the backdrop's. The laptop answers 404 when it has no file: the page plays nothing."""
    entry = screen()
    base = _base(entry) if entry is not None else None
    return base[: -len("hall-film/")] + "hall-music" if base and base.endswith("/hall-film/") else None


def waiting(sha: str, now: float | None = None) -> bool:
    """The laptop is fetching this film and it is still coming: the page waits for it instead of downloading the same
    bytes from here (the list's `hold`)."""
    if sha in STATE["held"] or sha in STATE["gave_up"] or not configured():
        return False
    if (STATE["fetching"].get(sha) or {}).get("state") != "fetching":
        return False
    grew = (STATE["progress"].get(sha) or [None, None])[1]
    clock = time.monotonic() if now is None else now
    return grew is None or clock - grew < STALL_S


def _told() -> tuple:
    """What the page is told about the laptop: the films it holds and the ones it is waiting for."""
    now = time.monotonic()
    return frozenset(STATE["held"]), frozenset(s for s in STATE["fetching"] if waiting(s, now))


async def _ask(action: str, args: dict | None = None) -> dict:
    """One action of the hall laptop's agent. Never raises: {"ok": False, "error": "unreachable"} when it cannot."""
    if action not in ACTIONS:                            # the whole surface, said twice
        raise ValueError(action)
    entry = screen()
    if entry is None:
        return {"ok": False, "error": "no_screen"}
    import httpx

    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S) as client:
            response = await client.post(entry["agent"] + "/do", json={"action": action, "args": args or {}},
                                         headers={"x-room-token": entry["token"]})
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if response.status_code != 200:
            return {"ok": False, "error": body.get("error") or "http %d" % response.status_code}
        return body
    except Exception as exc:                             # noqa: BLE001 -- off, asleep, the firewall
        return {"ok": False, "error": "unreachable", "detail": type(exc).__name__}


def _count(raw) -> int | None:
    return raw if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else None


def _note_progress(going: dict) -> None:
    now = time.monotonic()
    for sha, f in going.items():
        have = f.get("have") or 0
        last = STATE["progress"].get(sha)
        if last is None or have > last[0]:
            STATE["progress"][sha] = [have, now]


async def refresh() -> bool:
    """Ask the laptop what it holds. True = what the page should be told changed (the list goes to it again)."""
    before = _told()
    r = await _ask("hall_films")
    STATE["asked_at"] = time.monotonic()
    if r.get("ok"):
        films = r.get("films") if isinstance(r.get("films"), list) else []
        held = {f["sha"] for f in films
                if isinstance(f, dict) and isinstance(f.get("sha"), str) and _SHA.fullmatch(f["sha"])}
        if r.get("scanning") is True:
            # the laptop's agent has not looked at all of its store since it started (it hashes a film a few seconds
            # after it first sees it): what it said it held before still holds -- review 27 Nov: its "none" before the
            # first look made this side forget the laptop's copies, and the page downloaded 150 MB over the Wi-Fi.
            # (An agent of an older build never says `scanning`: its answer is taken as it is.)
            held |= STATE["held"]
        STATE["held"] = held
        going = {}
        for f in r.get("fetching") if isinstance(r.get("fetching"), list) else []:
            if isinstance(f, dict) and isinstance(f.get("sha"), str) and _SHA.fullmatch(f["sha"]) \
                    and f.get("state") in _FETCH_STATES:
                going[f["sha"]] = {"state": f["state"], "have": _count(f.get("have")), "total": _count(f.get("total")),
                                   "error": str(f["error"])[:40] if f.get("error") else None}
        _note_progress({s: f for s, f in going.items() if f["state"] == "fetching"})
        STATE.update(fetching=going, reach="ok", error=None)
    elif r.get("error") == "unreachable":
        STATE.update(reach="unreachable", error="unreachable")
    else:
        # an agent of an older build ("unknown action"), the actions not enabled there, no store: nothing is local
        STATE.update(held=set(), fetching={}, reach="refused", error=str(r.get("error") or "refused")[:60])
    changed = _told() != before
    if changed or STATE["reach"] != "ok":
        turnlog.record("hall_films", op="status", reach=STATE["reach"], error=STATE["error"], held=len(STATE["held"]))
    return changed


async def _resend() -> None:
    from app import event_clips

    await event_clips.resend()


async def _refresh_and_say() -> None:
    try:
        if await refresh():
            await _resend()
    except asyncio.CancelledError:
        raise
    except Exception:                                    # noqa: BLE001 -- the robot's copy still plays
        logger.exception("hall films: asking the laptop")


def _refresh_task() -> asyncio.Task:
    loop = asyncio.get_running_loop()
    task = STATE.get("task")
    if task is None or task.done() or task.get_loop() is not loop:
        task = STATE["task"] = loop.create_task(_refresh_and_say())
    return task


async def known() -> None:
    """Before the films' list goes to the page: the laptop asked once since this server started, waited for at most
    FIRST_WAIT_S. Later lists go out at once with what it said last (`follow` asks again behind them)."""
    if STATE["asked_at"] is not None or not configured():
        return
    task = _refresh_task()
    await asyncio.wait({task}, timeout=FIRST_WAIT_S)     # (not cancelled when late: its answer re-sends the list)


def follow(rows: list[dict]) -> None:
    """After the films' list went out: the laptop asked again in the background when its last answer is older than
    REFRESH_EVERY_S, and -- HALL_FILMS_PULL -- the films of the list it lacks fetched by it, one at a time, outside the
    show (`_pull_round`, one round at a time)."""
    if not configured():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    asked = STATE["asked_at"]
    if asked is None or time.monotonic() - asked >= REFRESH_EVERY_S:
        _refresh_task()
    if not settings.hall_films_pull:
        return
    task = STATE.get("pull")
    if task is not None and not task.done() and task.get_loop() is loop:
        return
    shas = [r["sha"] for r in rows if isinstance(r.get("sha"), str) and _SHA.fullmatch(r["sha"])]
    STATE["pull"] = loop.create_task(_pull_round(shas))


def _show_busy() -> bool:
    """The show is on: the ceremony's call up, card 2 following the host, a step of the order running, a film on the big
    screen. No pull starts then -- it would share the robot's Wi-Fi with the ceremony. Unsure = busy."""
    try:
        from app import ceremony_follow, event_clips, event_order, face_mirror

        if face_mirror.show_mode() or event_clips.active():
            return True
        if ceremony_follow.STATE.get("on") or ceremony_follow.active():
            return True
        return any(m.get("state") == "running" for m in (event_order.STATE.get("marks") or {}).values())
    except Exception:                                    # noqa: BLE001
        logger.exception("hall films: is the show on")
        return True


async def _calm(limit_s: float) -> bool:
    """Wait until the show is not on (at most `limit_s`). False = it still is."""
    started = time.monotonic()
    while _show_busy():
        if time.monotonic() - started >= limit_s:
            return False
        await asyncio.sleep(PULL_POLL_S)
    return True


def _fetching(sha: str) -> bool:
    return (STATE["fetching"].get(sha) or {}).get("state") == "fetching"


async def _pull_round(shas: list[str]) -> None:
    """The films of the list the laptop lacks, ONE at a time: each asked only outside the show, watched until the laptop
    holds it, it failed (asked once more after RETRY_AFTER_S, from where it stopped), or it stalled."""
    try:
        task = STATE.get("task")
        if task is not None and not task.done():
            await asyncio.wait({task}, timeout=REQUEST_TIMEOUT_S + 1)
        for sha in shas:
            for attempt in (0, 1):
                if sha in STATE["held"] or sha in STATE["gave_up"] or STATE["reach"] != "ok":
                    break
                if not _fetching(sha):
                    if attempt:
                        await asyncio.sleep(RETRY_AFTER_S)
                    if not await _calm(PULL_WATCH_S):
                        return                           # the show went on all along: next time
                    said = await _pull(sha)
                    if said != "fetching":
                        break                            # held now, or refused
                if await _watch(sha) != "failed":
                    break                                # held, stalled or watched too long
    except asyncio.CancelledError:
        raise
    except Exception:                                    # noqa: BLE001 -- the robot's copy still plays
        logger.exception("hall films: the laptop's fetch")


async def _watch(sha: str) -> str:
    """One fetch, asked about every PULL_POLL_S: "held" / "failed" / "stalled" / "too_long" (the last two let the page go)."""
    started = time.monotonic()
    while True:
        await asyncio.sleep(PULL_POLL_S)
        await _refresh_task()
        if sha in STATE["held"]:
            return "held"
        if STATE["reach"] != "ok" or not _fetching(sha):
            return "failed"
        if not waiting(sha) or time.monotonic() - started >= PULL_WATCH_S:
            why = "stalled" if not waiting(sha) else "too_long"
            STATE["gave_up"].add(sha)
            turnlog.record("hall_films", op="gave_up", why=why)
            await _resend()                              # the page to the robot's copy (its hold given up)
            return why


async def _pull(sha: str) -> str | None:
    """Ask the laptop to fetch this film from here: this robot's address of it with a one-time ticket. -> "fetching" /
    "held" (it had it -- the page told at once) / None (refused, unreachable, nothing to fetch)."""
    from app import event_clips, mirror_server, room_screens

    entry = screen()
    if entry is None or not settings.mirror_port or not settings.mirror_token:
        return None
    found = await asyncio.to_thread(event_clips.path_for, sha)
    if found is None:
        return None
    path, _media = found
    try:
        me = room_screens._robot_ip_toward(urlparse(entry["agent"]).hostname or "")
    except OSError:
        return None
    url = "http://%s:%d/event-clip/%s?ticket=%s" % (me, settings.mirror_port, sha, mirror_server.issue_clip_ticket(sha))
    r = await _ask("hall_film_fetch", {"sha": sha, "url": url, "type": path.suffix.lower().lstrip(".")})
    ok = bool(r.get("ok"))
    turnlog.record("hall_films", op="fetch", ok=ok, error=None if ok else str(r.get("error") or "")[:60],
                   held=bool(r.get("held")))
    if not ok:
        return None
    if r.get("held"):
        # (copied in by hand since its last answer: the page is told now, not at the next list -- review 27 Nov)
        if sha not in STATE["held"]:
            STATE["held"].add(sha)
            await _resend()
        return "held"
    before = _told()
    STATE["fetching"][sha] = {"state": "fetching", "have": _count(r.get("have")), "total": _count(r.get("total")),
                              "error": None}
    STATE["progress"][sha] = [_count(r.get("have")) or 0, time.monotonic()]
    if _told() != before:
        await _resend()                                  # the page holds its own download of it from now
    return "fetching"


def view() -> dict | None:
    """For the staff page, without a network call. None = off."""
    if not configured():
        return None
    return {"held": len(STATE["held"]), "reach": STATE["reach"], "error": STATE["error"],
            "fetching": {sha[:12]: dict(f) for sha, f in STATE["fetching"].items()}}

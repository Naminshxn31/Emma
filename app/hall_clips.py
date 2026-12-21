"""The big screen's clips at rest (owner 1 Dec 2026 ~09:55: "อยากเพิ่มจอใหญ่ให้สามารถวิดีโอได้เหมือนกัน จะเป็นวิดีโอสตรอรี่ โลโก้
และก็อีกคลิป โดยเพิ่มช่องกดเป็นหลายอันกับวน แต่เพลงก็ใช้เพลงเดิมไปต้องเอาเสียงคลิปมานะ" -> Embassy World Story, แนวนอน Final,
Embassy Life animetion; "ก็ทั้งกดเปิดคลิปนั้น กับวนทั้งหมด").

The clips are the OWNER's files on the hall laptop; its agent lists them (`hall_clips`: labels and ids, never a path) and
serves them to its own page (/hall-clip/<id>). This module asks that list (its own fixed `_ask`, like app/hall_films.py)
and says WHICH, to the hall screens (`mirror_rest_clip`):

    default  the screen as before this existed (the event's backdrop at rest, else the logo)
    logo     the logo's held frame, no clip
    clip     one clip, looped
    all      every clip in the laptop's order, one after the other, round and round

The page (client/assets/ceremony-show.js restClip) plays it MUTED in the backdrop's place -- only while the show rests,
as the backdrop always did: a line, a slide or the debut take the stage as before, and the logo's music plays on
(app/hall_music.py). In memory: a server restart = default."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time

logger = logging.getLogger("condo_voice.hall_clips")

#: The whole surface this module may ask the laptop.
ACTIONS = ("hall_clips",)
REQUEST_TIMEOUT_S = 5.0
#: The list asked again when the cards page polls and it is older than this.
REFRESH_EVERY_S = 30.0
MODES = ("default", "logo", "clip", "all")
_ID = re.compile(r"[0-9a-f]{12}")

_state: dict = {"mode": "default", "clip": None, "clips": [], "asked_at": None, "reach": None, "task": None}


def _entry() -> dict | None:
    from app import hall_films

    try:
        return hall_films.screen()
    except Exception:                                   # noqa: BLE001
        logger.exception("hall clips: the laptop's entry")
        return None


def _base() -> str | None:
    """The laptop's address the page asks its clips at ("http://<laptop>:<port>/"), as app/hall_films.py's films."""
    from app import hall_films

    entry = _entry()
    base = hall_films._base(entry) if entry is not None else None
    return base[: -len("hall-film/")] if base and base.endswith("/hall-film/") else None


async def _ask(action: str, args: dict | None = None) -> dict:
    """One action of the hall laptop's agent. Never raises: {"ok": False, "error": ...} when it cannot."""
    if action not in ACTIONS:                            # the whole surface, said twice
        raise ValueError(action)
    entry = _entry()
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
    except Exception as exc:                             # noqa: BLE001 -- off, asleep, another Wi-Fi
        return {"ok": False, "error": "unreachable", "detail": type(exc).__name__}


async def refresh() -> list[dict]:
    """The laptop's list now ([{"id", "label", "found"}], only ids it can serve). An unanswered ask keeps the last list."""
    _state["asked_at"] = time.monotonic()
    said = await _ask("hall_clips")
    if not said.get("ok") or not isinstance(said.get("clips"), list):
        _state["reach"] = str(said.get("error") or "error")[:40]
        return _state["clips"]
    clips = []
    for c in said["clips"][:12]:
        if isinstance(c, dict) and isinstance(c.get("id"), str) and _ID.fullmatch(c["id"]) and isinstance(c.get("label"), str):
            clips.append({"id": c["id"], "label": c["label"][:60], "found": bool(c.get("found"))})
    _state.update(clips=clips, reach="ok")
    return clips


def refresh_soon() -> None:
    """Ask again in the background when the list is older than REFRESH_EVERY_S (the cards page's poll). Never raises."""
    try:
        at, task = _state["asked_at"], _state["task"]
        if _entry() is None or (task is not None and not task.done()):
            return
        if at is not None and time.monotonic() - at < REFRESH_EVERY_S:
            return
        _state["asked_at"] = time.monotonic()
        _state["task"] = asyncio.get_running_loop().create_task(refresh())
    except RuntimeError:                                 # (no loop: a test, a script)
        pass
    except Exception:                                    # noqa: BLE001
        logger.exception("hall clips: refresh")


def _message() -> dict:
    """The screens' word for the choice now: the addresses are the laptop's own, built here from ids it listed."""
    base = _base()
    mode = _state["mode"]
    out: dict = {"type": "mirror_rest_clip", "mode": mode}
    if mode in ("clip", "all") and base:
        ids = [_state["clip"]] if mode == "clip" else [c["id"] for c in _state["clips"] if c["found"]]
        out["list"] = [base + "hall-clip/" + i for i in ids if i]
    if mode in ("clip", "all") and not out.get("list"):
        out = {"type": "mirror_rest_clip", "mode": "default"}     # (nothing to play: as before)
    return out


def choose(mode: str, clip: str | None = None) -> dict:
    """The cards page's press. {"ok", ...state()} or {"ok": False, "error"}: an unknown mode, a clip the laptop did not list
    (or cannot find), "all" with none to play, no laptop. Told to every hall screen at once."""
    if mode not in MODES:
        return {"ok": False, "error": "bad_mode"}
    if mode in ("clip", "all") and _base() is None:
        return {"ok": False, "error": "no_laptop"}
    if mode == "clip":
        if not any(c["id"] == clip and c["found"] for c in _state["clips"]):
            return {"ok": False, "error": "unknown_clip"}
    if mode == "all" and not any(c["found"] for c in _state["clips"]):
        return {"ok": False, "error": "no_clips"}
    _state.update(mode=mode, clip=clip if mode == "clip" else None)
    from app import face_mirror

    if face_mirror._clients:
        face_mirror._put(json.dumps(_message(), ensure_ascii=False))
    logger.info("hall clips: %s%s", mode, " " + str(clip) if clip else "")
    try:
        from app import turnlog

        turnlog.record("hall_clips", mode=mode, clip=clip)
    except Exception:                                    # noqa: BLE001
        pass
    return {"ok": True, **state()}


def join() -> list[str]:
    """For a screen that joins: the choice -- the default too while there is a laptop: a hall page is not restarted with this
    server and reconnects still playing the clip it was told before (review 1 Dec, as app/hall_music.py's `restart`)."""
    if _state["mode"] == "default" and _base() is None:
        return []
    return [json.dumps(_message(), ensure_ascii=False)]


def state() -> dict:
    """For the cards page: {"can", "clips": [{"id", "label", "found"}], "mode", "clip", "reach"}."""
    # (`can` = an address the page can play from: a laptop reached through a tunnel has none -- review 1 Dec)
    return {"can": _base() is not None, "clips": list(_state["clips"]), "mode": _state["mode"], "clip": _state["clip"],
            "reach": _state["reach"]}


def reset() -> None:
    """Tests (face_mirror.reset)."""
    task = _state.get("task")
    if task is not None and not task.done():
        try:
            task.cancel()
        except RuntimeError:
            pass
    _state.update(mode="default", clip=None, clips=[], asked_at=None, reach=None, task=None)

"""The floor-1 lobby's lights by voice, for every day (owner 3 Dec 2026, the robot stationed at the lobby's front:
"แล้วก็สั่งเปิดปิดไฟด้วยนะ"; asked who may, chose "ทุกคนสั่งได้ทั้งเปิดและปิด").

The switches are the Shelly 2PM Gen4 relays the launch ceremony drove (app/event_tour.py `_switch`, 25-26 Nov):
one Switch.Set per channel, then Switch.GetStatus read back. This module is only the daily door to them:

* **LOBBY_LIGHTS** names them: ``id|ip/ch[,ip/ch]|ชื่อไทย|English name;...``. The model picks an id (or "all"),
  never an address -- the `show_unit(room)` rule: the server builds the URL the robot fetches, from a private IPv4
  and a channel 0-3 only (`event_tour.lights_targets`). Empty = no tool (the PC, the sales room as it was).
* **Heard, not guessed** (app/heard.py): the guest's own fresh words must ask for it -- "เปิดไฟ"/"ปิดไฟ"/"ดับไฟ", or a
  word for the lights with a word for on/off ("turn the lights off", "开灯") -- and must not be a "don't", a "who"/
  "why" or a "later" (the ceremony's review, 26 Nov: "Emma, you will turn off the lights later." played the lights
  cue and darkened the lobby). Otherwise she asks once, and a yes within ASK_WINDOW_S does it. One sentence
  switches once (`heard.consume`, shared with the body and the walks).
* **Done is what the switch reads back** ("ส่งแล้วไม่ใช่ทำแล้ว"): "on"/"off" from GetStatus; "sent" = it took the
  order and its state was not read; "failed" = nothing reached it. The tool's instruction says which, and never
  lets her say a light changed that did not.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

from app import turnlog
from app.config import settings

logger = logging.getLogger("condo_voice.lobby_lights")

#: Thai runs "เปิดไฟ" / "ปิดไฟ" / "ดับไฟ" together as one word (measured with retrieval.tokenize): these alone ask.
ON_COMPOUND = ("เปิดไฟ",)
OFF_COMPOUND = ("ปิดไฟ", "ดับไฟ")
#: Chinese has no segmenter here: the two-character words, as text -- 开 and 关 alone sit inside 离开 / 关于
#: (review 3 Dec), and has_words cannot see a bigram.
ON_CJK = ("开灯",)
OFF_CJK = ("关灯", "关掉灯", "关上灯")
#: Otherwise a word for the lights AND a word for the way ("turn the lights on").
LIGHT_WORDS = ("ไฟ", "ไฟหน้า", "แสง", "light", "lights", "lamp", "lamps")
ON_WORDS = ("เปิด", "on")
OFF_WORDS = ("ปิด", "ดับ", "off")
#: Never a request, whatever else is in it (review 3 Dec: a blacklist of "don't / who / why / later" let these
#: through -- "ปิดไฟกี่โมง", "ไฟเปิดอยู่ไหม", "Are the lights on?", "สมาร์ทโฮมเปิดปิดไฟได้ไหม", "Can I turn the lights on
#: in my unit with my phone?", "เดี๋ยวน้องเอ็มม่าจะปิดไฟให้นะครับ", "you'll turn the lights off after the speech",
#: and her own question "จะให้ปิดไฟไหม" heard back): a don't, a question about the lights rather than a request, a
#: when / an if / a will, the buyer's own room or app, something already done. A request that trips one is asked
#: about once, and a yes does it -- a wrong refusal costs a question, a wrong switch darkens the lobby.
NOT_WORDS = ("อย่า", "ไม่ต้อง", "ยังไม่", "ไม่เอา", "ใคร", "ทำไม", "ทีหลัง", "กี่", "โมง", "เมื่อไหร่", "ตอนไหน",
             "ถ้า", "จะ", "อยู่", "แล้ว", "หรือ", "เหรอ", "หรอ", "ตลอด", "เมื่อกี้", "หรือยัง", "อัตโนมัติ", "ห้อง", "สมาร์ท", "โฮม", "แอป", "มือถือ",
             "don't", "dont", "do not", "not", "never", "later", "who", "why", "when", "what time", "time", "if",
             "will", "ll", "would you like", "do you want", "want me", "automatically", "automatic", "unit", "room",
             "phone", "app", "smart", "turned", "are", "is", "was", "were", "did", "does", "after", "before", "right")
#: The same in Thai as TEXT, not as words: the tokenizer learns the deck's phrases once its index loads, and inside a
#: learned or compound word these never match -- "สมาร์ทโฮมเปิดปิดไฟได้ไหม" switched the lobby off in a test run that
#: had loaded the deck (4 Dec; on the robot it always is), and ห้องนอน / ห้องน้ำ are words of their own. Each is long
#: enough to sit in nothing else a request says.
NOT_INSIDE_TH = ("ห้อง", "สมาร์ท", "อัตโนมัติ", "มือถือ", "กี่โมง", "เมื่อไหร่", "เมื่อไร", "ตอนไหน", "เปิดปิด", "ปิดเปิด",
                 "เมื่อกี้", "หรือยัง", "ทีหลัง", "ทำไม", "ไม่ต้อง")
NOT_CJK = ("别", "不", "如果", "什么时候", "几点", "会", "自动", "房间", "手机")
#: A yes to her question "ให้ปิดไฟไหมคะ" -- only within ASK_WINDOW_S of it, on the same call, for the same way. Not the
#: polite particles alone, nor "please" (review 3 Dec: "ไม่ครับ" and "No, please leave them on" read as yes).
YES_WORDS = ("ใช่", "ได้", "ได้เลย", "เอา", "เอาเลย", "โอเค", "จ้า", "ok", "okay", "yes", "yeah", "yep", "sure",
             "go ahead", "好", "对", "是")
#: ...and never with one of these in it.
NO_WORDS = ("ไม่", "ยัง", "เดี๋ยวก่อน", "ไม่เป็นไร", "no", "nope", "not", "wait", "don't", "dont", "leave")
ASK_WINDOW_S = 60.0
_asked: dict = {"at": None, "on": None, "owner": None}


def table(raw: str | None = None) -> dict[str, dict]:
    """LOBBY_LIGHTS as {id: {"targets": [(ip, ch)], "th": str, "en": str}} in the setting's order. A part that does not
    read is left out (an id is a-z 0-9 _ only, "all" is taken)."""
    from app.event_tour import lights_targets

    raw = settings.lobby_lights if raw is None else raw
    out: dict[str, dict] = {}
    for part in (raw or "").split(";"):
        bits = [b.strip() for b in part.split("|")]
        if len(bits) < 2 or not re.fullmatch(r"[a-z0-9_]{1,24}", bits[0]) or bits[0] == "all" or bits[0] in out:
            continue
        targets = lights_targets(bits[1])
        if not targets:
            continue
        th = (bits[2] if len(bits) > 2 and bits[2] else bits[0])[:40]
        en = (bits[3] if len(bits) > 3 and bits[3] else th)[:40]
        out[bits[0]] = {"targets": targets, "th": th, "en": en}
    return out


def offered() -> bool:
    return bool(table())


def _targets(which: str) -> list[tuple[str, int]] | None:
    lights = table()
    if which in ("", "all"):
        out: list[tuple[str, int]] = []
        for entry in lights.values():
            out += [t for t in entry["targets"] if t not in out]
        return out
    entry = lights.get(which)
    return None if entry is None else list(entry["targets"])


def _not_a_request(text: str) -> bool:
    from app import heard

    squeezed = re.sub(r"\s+", "", text)              # captions come as "ปิด ไฟ" too
    return (heard.has_words(text, NOT_WORDS) or any(w in squeezed for w in NOT_INSIDE_TH)
            or any(w in text for w in NOT_CJK))


def asks_for(text: str | None, on: bool) -> bool:
    """These words ask for the lights `on` (or off)."""
    from app import heard

    if not text or _not_a_request(text):
        return False
    if heard.has_words(text, ON_COMPOUND if on else OFF_COMPOUND) or any(w in text for w in (ON_CJK if on else OFF_CJK)):
        return True
    return heard.has_words(text, LIGHT_WORDS) and heard.has_words(text, ON_WORDS if on else OFF_WORDS)


def _yes(text: str) -> bool:
    from app import heard

    return (not _not_a_request(text) and not heard.has_words(text, NO_WORDS)
            and heard.has_words(text, YES_WORDS))


def heard_ok(on: bool, now: float | None = None) -> bool:
    """The guest asked for it in their own fresh words -- or said yes to her question about it, for the same way.
    Spends the caption (one sentence, one switching)."""
    from app import heard

    # (a sound after the words with no words of its own does not void them: heard.caption_for, robot 5 Dec 11:13)
    caption = heard.caption_for(wordless_after_ok=True)
    if caption is None:
        return False
    clock = time.monotonic() if now is None else now
    asked = _asked["at"]
    ok = asks_for(caption.text, on) or (
        asked is not None and _asked["on"] == on and _asked["owner"] is heard._resolve(None)
        and clock - asked <= ASK_WINDOW_S and caption.at > asked and _yes(caption.text))
    return ok and heard.consume(None, caption)


def note_asked(on: bool, now: float | None = None) -> None:
    """Her question about the lights, on this call only (review 3 Dec: one module-wide value carried a question over
    to the next guest's call)."""
    from app import heard

    _asked.update(at=time.monotonic() if now is None else now, on=on, owner=heard._resolve(None))


def forget_asked() -> None:
    _asked.update(at=None, on=None, owner=None)


async def switch(which: str, on: bool) -> dict:
    """Every switch of `which` at once (event_tour's Set + read-back), one `lobby_lights` row.
    {"state": "done" | "partial" | "sent" | "failed", "results": [...], "done": n, "of": n}. Never raises."""
    from app import event_tour

    targets = _targets(which) or []
    want = "on" if on else "off"
    try:
        results = list(await asyncio.gather(*(asyncio.to_thread(event_tour._switch, ip, ch, on)
                                             for ip, ch in targets)))
    except Exception:  # noqa: BLE001 -- the lights never end a conversation
        logger.exception("lobby lights: %s %s", which, want)
        results = [{"ip": ip, "ch": ch, "state": "failed", "why": "error"} for ip, ch in targets]
    for r in results:
        if r.get("state") in ("on", "off"):
            event_tour._lights_seen(r.get("ip"), r.get("ch"), r["state"])
    done = sum(1 for r in results if r.get("state") == want)
    sent = sum(1 for r in results if r.get("state") == "sent")
    if targets and done == len(targets):
        state = "done"
    elif done:
        state = "partial"
    elif sent:
        state = "sent"
    else:
        state = "failed"
    if done or sent:
        event_tour.note_lights(want)
    turnlog.record("lobby_lights", which=which or "all", want=want, state=state, done=done, of=len(targets),
                   results=[{k: r.get(k) for k in ("ip", "ch", "state", "why")} for r in results])
    return {"state": state, "done": done, "of": len(targets), "results": results}


#: Every switch asked its state this often (read-only): robot 4 Dec 11:30, "เปิดไฟ" ten minutes after the last contact
#: reached none of the three (URLError), and 90 s later all of them -- the ceremony's "first contact" (25 Nov 23:42),
#: and its cure (event_tour.lights_keep_warm).
WARM_S = 30.0
_warm: dict = {"task": None}


async def keep_warm() -> None:
    """While the server runs. A row at the first look and when a device's answer changes; never sets a switch."""
    from app import event_tour

    last: dict[str, bool] = {}
    while True:
        ips = sorted({ip for entry in table().values() for ip, _ in entry["targets"]})
        try:
            got = await asyncio.gather(*(asyncio.to_thread(event_tour._probe, ip) for ip in ips))
            now = {r["ip"]: bool(r["ok"]) for r in got}
            if now != last:
                turnlog.record("lobby_lights_check", answering=sum(now.values()), of=len(now), results=list(got))
                last = now
        except Exception:  # noqa: BLE001 -- a look, never anything else
            logger.exception("lobby lights: keeping the switches in touch")
        await asyncio.sleep(WARM_S)


def start() -> None:
    """From main's startup: nothing runs without LOBBY_LIGHTS."""
    if offered() and (_warm["task"] is None or _warm["task"].done()):
        _warm["task"] = asyncio.create_task(keep_warm())


def stop() -> None:
    task, _warm["task"] = _warm["task"], None
    if task is not None:
        task.cancel()


def name_of(which: str, lang: str = "th") -> str:
    entry = table().get(which)
    if entry is None:
        return "ไฟล็อบบี้ทั้งหมด" if lang == "th" else "all the lobby lights"
    return entry["th"] if lang == "th" else entry["en"]

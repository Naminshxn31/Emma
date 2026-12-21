"""Configuration for the condo voice assistant.

Two speech-to-speech providers are supported and selected with
`VOICE_PROVIDER`:

- `gemini` (default) — Google Gemini Live API. Has a **free tier**, so this
  is the one to start with.
- `openai`  — OpenAI Realtime API. Paid, billed per minute of audio.

Both are genuine speech-to-speech (audio in, audio out, no text round-trip);
they differ mainly in audio rates and how interruption is reported, and
`app/providers/` hides those differences from the rest of the app.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

from app.data_sources import project_identity, source_path

load_dotenv()

# One gallery server serves one project. A second project needs its own
# registered sources and server process before it can be selected here.
ACTIVE_PROJECT_ID = os.getenv("PROJECT_ID", "embassy_world").strip() or "embassy_world"


def _get_list(name: str, default: list[str]) -> list[str]:
    val = os.getenv(name)
    if not val:
        return default
    return [item.strip() for item in val.split(",") if item.strip()]


def _get_token(name: str) -> str:
    """One whitespace-free value: everything from the first space on is junk.

    Neither a URL nor a key may contain whitespace, and the first live outage
    of the inventory link was a hand-paste that carried the setup note's
    annotation arrow into .env. Secrets are pasted by hand on purpose, so
    paste accidents are part of the design and get tolerated here.
    """
    parts = os.getenv(name, "").split()
    return parts[0] if parts else ""


def _get_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


#: Tool groups a MULTI_SESSION server may load — everything else drives the
#: one physical machine and cannot be shared by concurrent conversations:
#:
#:   smarthome/computer/robot/documents  the host's lights, keyboard, legs
#:                                       and printer, shared by definition
#:   slides                              one Canva window, one STATE, one
#:                                       tour position — the exact collision
#:                                       the supersede rule was built to stop
#:   reminders                           rings *this* room
#:   memory                              one persistent store; testers would
#:                                       write into each other's (and the
#:                                       owner's) memory
#:   calc                                module-level STATE merged per call —
#:                                       two concurrent testers would merge
#:                                       budgets into one sheet, and one
#:                                       person's numbers on another's screen
#:                                       is the transcript-wipe bug with money
#:
#: The survivors are stateless reads: the unit card, search, documents-as-
#: knowledge, web search. An allow-list rather than a deny-list so a new
#: group is excluded until someone decides otherwise — same direction as
#: _OPT_IN.
MULTI_SESSION_SAFE = frozenset({"units", "knowledge", "mydocs", "websearch"})

#: What a blank TOOL_GROUPS means under MULTI_SESSION. mydocs/websearch stay
#: opt-in (named in TOOL_GROUPS to appear), mirroring app.tools._OPT_IN —
#: a test asserts the two lists cannot drift apart.
MULTI_SESSION_DEFAULT = frozenset({"units", "knowledge"})

#: ROBOT_NAV_PANEL and ROBOT_NAV_VOICE values (design §2h). The first is the
#: default and the fallback for anything else.
NAV_PANEL_MODES = ("off", "pin", "open")
NAV_VOICE_MODES = ("off", "unlocked", "on")


@dataclass
class Settings:
    project_id: str = ACTIVE_PROJECT_ID
    # Which persona this server runs: "condo" (the gallery receptionist,
    # default) or "emma" (the owner's personal assistant). One repo, two
    # hats — forking was rejected on purpose, because twenty-plus fixed bugs
    # (Thai tokenisation, audio lead, mishearings) would need fixing twice.
    assistant_profile: str = os.getenv("ASSISTANT_PROFILE", "condo").strip().lower()
    #: The condo prompt's layout (10 Oct 2026 experiment, owner: "เอามาปรับใช้
    #: วัดค่าทดสอบ ว่ามันดีขึ้นไหม"). v1 = the gallery's prompt, byte for byte;
    #: v2 = the same tuned sentences regrouped the way Gemini 3 / Realtime
    #: prompting guides recommend (core rules first, labelled sections, data
    #: in a tagged block last) -- see prompts.build_condo_v2. Measured with
    #: scripts/eval_live_qa.py before it may become the default.
    prompt_layout: str = os.getenv("PROMPT_LAYOUT", "v1").strip().lower()

    # Open the voice session the moment the page loads, no button and no
    # wake word first. The owner asked for this twice, knowing the trade:
    # an open session meters quota the whole time the tab is up, which is
    # exactly what the wake word was built to avoid — their machine, their
    # call. Default off so the gallery keeps its staff-starts-it morning
    # routine.
    auto_connect: bool = _get_bool("AUTO_CONNECT", False)

    #: Minutes the finished conversation stays readable on screen after the
    #: line goes to sleep, before the page wipes it.
    #:
    #: Two opposite mistakes to avoid, which is why this is a number and not
    #: a boolean. Wiping the instant the call ends throws away the thing the
    #: owner most often wants right afterwards — what was just said, the
    #: number he asked her to repeat, the Copy button. Never wiping leaves
    #: one visitor's conversation on a screen the next visitor walks up to,
    #: which is the same mistake `data/logs/` made by keeping everything
    #: forever: a retention policy that was never actually decided.
    #:
    #: Zero disables the wipe (kiosk on a desk nobody else reaches). The
    #: countdown starts when the line sleeps, not when the call ends, so a
    #: reconnect inside the window keeps the thread on screen.
    transcript_keep_min: float = float(os.getenv("TRANSCRIPT_KEEP_MIN", "5"))

    # Where Emma's timers and reminders live. Deliberately not the condo
    # data tree's log area: this is the owner's own data, kept until done,
    # while data/logs/ is strangers' speech on a 30-day clock. The two must
    # never share a deletion policy.
    reminders_file: str = os.getenv("REMINDERS_FILE", "data/reminders.json")
    # Permanent facts about the owner, told to Emma on purpose. Same rule as
    # reminders: the owner's data, never the gallery's, never on the log's
    # 30-day clock.
    memory_file: str = os.getenv("MEMORY_FILE", "data/memory.json")
    # Folder of the owner's own files (.txt .md .pdf) that Emma may search.
    personal_docs_dir: str = os.getenv("PERSONAL_DOCS_DIR", "data/personal-docs")
    # Scope the library to one project. Comma-separated path fragments; a file
    # is searchable only if its path (relative to personal_docs_dir) contains
    # one of them. Empty = every file, the old behaviour. Set to "embassy-world"
    # so the sales host answers about Embassy World alone and cannot pull an
    # Embassy Life brochure sitting in the same corpus into a "what do we have
    # here" answer (measured 2026-09-14: it did, and invented specifics too).
    mydocs_include: str = os.getenv("MYDOCS_INCLUDE", "")
    # Gemini's native google_search grounding for the live session.
    # Measured 2026-08-22: a bare session connects fine while the same
    # session with this tool gets 1011 — grounding has its own quota and
    # the free tier has none of it. So this is a billing-tier feature:
    # flipping it on a free key turns every session into an instant 1011,
    # which the browser then redials — a robot that dies the moment it
    # answers. Turn on only after billing is enabled AND
    # scripts/probe_web_search.py prints OK for both probes.
    web_search: bool = _get_bool("WEB_SEARCH", False)
    #: A self-hosted SearXNG instance for `search_web`. When set, queries go
    #: there first and only fall back to the ddgs scraper if it fails.
    #:
    #: Why it earns a slot: ddgs is a scraper pretending to be a browser,
    #: and on 2026-08-25 it was measured failing outright on DuckDuckGo and
    #: hanging 15.5s in its Yahoo fallback. SearXNG runs on this machine,
    #: fans out to several engines, and answers JSON built for exactly this
    #: use. Still a fallback tier, not the fast path — Gemini's native
    #: grounding (WEB_SEARCH, needs billing) stays the real answer.
    searxng_url: str = _get_token("SEARXNG_URL").rstrip("/")

    # --- Microphone shaping (browser-side) ---
    # Far-field help in software: the page runs mic -> compressor -> gain
    # before anything hears it. The compressor squeezes loud-near and
    # quiet-far speech closer together, then the gain lifts the result —
    # the standard recipe for pulling distant speech up without clipping.
    # 1.0 = chain off (gallery default). 1.5-2.5 is the useful range;
    # beyond that the noise floor comes up with the voice.
    mic_boost: float = float(os.getenv("MIC_BOOST", "1.0"))
    #: Boost during a *call*, when different from the standby one. The two
    #: modes want opposite microphones: standby must hear the name from
    #: across the room (far-field: compressor + gain), but a call is one
    #: person at the desk, and the same compressor lifts everyone else's
    #: conversation to their level — Emma then answers words never aimed at
    #: her. Blank = same as MIC_BOOST, so machines that never asked for the
    #: split keep exactly one knob. 1.0 = the chain is bypassed on calls.
    call_mic_boost_raw: str = os.getenv("CALL_MIC_BOOST", "").strip()
    # Browser noise suppression eats quiet distant voices along with the
    # noise. Turn it off when chasing range in a quiet room; keep it on in
    # a noisy one. Measure by ear, not by theory.
    mic_noise_suppression: bool = _get_bool("MIC_NOISE_SUPPRESSION", True)
    #: The compressor half of MIC_BOOST's far-field recipe, separately
    #: switchable. Ratio 8 above -45dB lifts *everything* quiet — including
    #: the room's own noise floor, measured on this machine sitting right at
    #: the "speech" bar (frame RMS 0.02-0.03 in windows with nobody talking,
    #: captured 2026-08-26). A level bar that never rests and a keyword
    #: spotter listening through amplified hiss are both this. Off = plain
    #: gain: speech and noise scale together instead of noise catching up.
    mic_compressor: bool = _get_bool("MIC_COMPRESSOR", True)
    #: Browser automatic gain control. In a *quiet* room AGC hunts upward
    #: until something reaches its target level — and the only thing there
    #: is the noise floor. Same failure as the compressor, different agent.
    mic_agc: bool = _get_bool("MIC_AGC", True)
    #: Record the *call* microphone to data/call_debug/ for a listen-back,
    #: off by default. The call path otherwise writes no audio (turnlog is
    #: numbers only, by design); this is the WAKE_DEBUG equivalent for a live
    #: call, so near-field / VAD_MIN_RMS can be tuned by ear against
    #: front-vs-side recordings. Sensitive — customer speech on disk
    #: (data/call_debug is gitignored). On only while chasing a mic problem.
    call_debug: bool = _get_bool("CALL_DEBUG", False)
    #: Seconds of the most recent call audio to keep (rolling buffer, so a
    #: short controlled test call is captured whole).
    call_debug_max_s: int = int(os.getenv("CALL_DEBUG_MAX_S", "180"))

    @property
    def call_mic_boost(self) -> float:
        return float(self.call_mic_boost_raw) if self.call_mic_boost_raw else self.mic_boost

    def listens_far(self, profile: str | None) -> bool:
        """Whether a call on this profile listens far (LISTEN_FAR_PROFILES).
        A blank profile is the machine's default one, as the session reads it."""
        return (profile or self.assistant_profile).strip().lower() in self.listen_far_profiles

    def call_vad_floor(self, profile: str | None) -> float:
        """The near-field floor a call on this profile opens with."""
        return self.vad_min_rms_far if self.listens_far(profile) else self.vad_min_rms

    def call_vad_silence_ms(self, profile: str | None) -> int | None:
        """The end-of-turn silence a call on this profile opens with, or None = VAD_SILENCE_MS
        (every call but the live-first ceremony's)."""
        ms = int(self.ceremony_live_end_silence_ms or 0)
        # (+ the script shown, CEREMONY_SCRIPT_SHOW_ONLY, owner 24 Nov ~14:58: "มิกิพูดยาวๆ แบบอธิบายให้แขกฟัง แล้วกลับมาถามหุ่น"
        # -- a pause in his speech must not close his turn and start her answer, in the pressed mode too)
        if (ms > 0 and (profile or "").strip().lower() == "ceremony" and self.ceremony_follow_host
                and (not self.ceremony_follow_cues or self.ceremony_script_show_only)):
            return ms
        return None

    # --- Recognising faces at the door ---
    # Off by default, and for the usual reason: the showroom machine pulls
    # this repo and its behaviour must not change. A camera that starts
    # naming people the morning after a git pull is the loudest possible
    # version of that mistake.
    # Who renders the enrolment station's spoken lines (app/voice.py).
    # "gemini" = the robot's own voice (Kore), ten free renders a day and no
    # names; "local" = Thai MMS-VITS on this machine, unlimited and offline,
    # in its own voice. Switching = a different voice = delete
    # data/faces/voice/ first; state() warns if two voices share the cache.
    tts_provider: str = os.getenv("TTS_PROVIDER", "gemini")
    face_enabled: bool = _get_bool("FACE_ENABLED", False)
    # Which model pack recognises faces. "auraface" (Apache-2.0, commercial
    # use allowed) is the default; "buffalo_l" is the original insightface
    # pack whose weights are licensed for non-commercial research only —
    # kept loadable strictly for comparison runs. See _PACKS in faces.py.
    face_model_pack: str = os.getenv("FACE_MODEL_PACK", "auraface")
    face_gallery: str = os.getenv("FACE_GALLERY", "data/faces/gallery.npz")
    # Cosine threshold — a property of the model pack, re-measured with
    # `scripts/eval_faces.py` whenever FACE_MODEL_PACK changes.
    #
    # auraface (default pack), measured 2026-08-31, same protocol (149
    # enrolled, 156 held-out probes, 41 strangers): rank-1 152/156, genuine
    # p5 0.365, but a stranger's best match reaches 0.477 — three pairs in
    # 0.454-0.477 were reviewed by eye and could NOT be confirmed as the
    # same person, so they stand as false accepts. 0.50 greets 136/156
    # (87.2%), never wrongly, never a stranger. The licence bought this:
    # buffalo_l measured 156/156 with impostors under 0.342 (threshold 0.45
    # on that pack), but its weights are non-commercial-research-only.
    # A silence costs a greeting; a wrong name is said out loud to the
    # person it is wrong about — the default protects the second.
    # And every photograph behind these numbers is a studio portrait: the
    # entrance camera is a different instrument (check-face-range.cmd).
    face_threshold: float = float(os.getenv("FACE_THRESHOLD", "0.50"))
    # How many frames in a row must agree before anybody is greeted. One
    # frame is a bad witness — blur, a turning head, someone crossing
    # behind. Same reasoning as the VAD's `min_silence_duration`.
    face_confirm_frames: int = int(os.getenv("FACE_CONFIRM_FRAMES", "3"))
    #: For this many seconds after a face arrives, a frame that cannot
    #: tell a colleague from a stranger — blurred, turned sideways, or
    #: scoring in the band just under the naming bar — is not counted as
    #: evidence of a stranger; the arrival gets that long to show a clear
    #: frame first. Past it every frame counts as before, so a stranger is
    #: greeted at most this much later. Measured 2026-10-08: blur that
    #: drops a sharp-frame score of 0.73 to 0.46 reads as "a stranger" in
    #: two frames, and the logs show colleagues greeted anonymously and
    #: then recognised 20-90 s later. 0 = off (the old per-frame rule) —
    #: the code default, so a machine that pulls this keeps its behaviour.
    face_track_wait_s: float = float(os.getenv("FACE_TRACK_WAIT_S", "0"))
    #: How far the best match must lead the best match *of a different
    #: person* before the robot says a name. Two colleagues who resemble
    #: each other score close together, and "close second" is exactly the
    #: frame where the nearest is wrong. Measured on AuraFace (31 Aug): the
    #: right name at the desk scores >= 0.545 and the wrong-name flicker
    #: tops out at 0.141 — a 0.10 margin never fires on that data, and it
    #: is there for the day two look-alikes are enrolled.
    face_margin: float = float(os.getenv("FACE_MARGIN", "0.10"))
    #: Say a name only when that face is the only usable one in the frame.
    #: With two people walking in together the model would be told one
    #: name and address both of them by it; a greeting without a name is
    #: never wrong. Off = the nearest face is named regardless (old behaviour).
    face_name_when_alone: bool = _get_bool("FACE_NAME_WHEN_ALONE", True)
    #: Two or more usable faces in the frame that decides the greeting (the
    #: company bar above: a face at least 60% the size of the nearest) = ONE
    #: greeting to everybody, never a name (owner 2 Nov 2026: "หากมีคนยืน
    #: ล้อมรอบเยอะ หุ่นยนต์ควรสามารถทักทายรวมๆ ได้" -- docs/emma-multi-person-
    #: 2026-11-02.md). Off = the greeting is chosen exactly as before.
    face_group_greeting: bool = _get_bool("FACE_GROUP_GREETING", False)
    #: Require a consent record (data/faces/people.json) before naming
    #: anybody. Off by default because the staff portraits in staff.csv
    #: have no such record — the people in them never enrolled themselves
    #: — and flipping this on before their consent is actually collected
    #: would silently unname the whole sales team. Revoked and expired
    #: records are honoured regardless of this switch: see app/consent.py.
    face_require_consent: bool = _get_bool("FACE_REQUIRE_CONSENT", False)
    #: How long a consent given at the enrolment station lasts.
    face_consent_days: float = float(os.getenv("FACE_CONSENT_DAYS", "365"))
    # Somebody standing at the desk is one arrival, not one per frame.
    face_cooldown_s: float = float(os.getenv("FACE_COOLDOWN_S", "600"))
    # Whether a face nobody knows is also worth waking up for. On is the
    # point of a receptionist — most visitors are strangers — but it is the
    # setting that decides whether a camera aimed at a corridor opens a
    # Gemini session for every passer-by, so it is reachable without editing
    # code. The cooldown applies to strangers as one group, so the worst
    # case is one session per FACE_COOLDOWN_S, not one per person.
    face_greet_strangers: bool = _get_bool("FACE_GREET_STRANGERS", True)
    #: A line somebody already used stops being "a conversation" for the camera's
    #: greeting this long after her last words, once nobody is mid-sentence and no
    #: answer of hers is on its way (app/greeter.py `_conversation_state`). Owner,
    #: 6 Nov: "ไม่เห็นทักเลย" -- the standing line opened at boot heard two staff
    #: talking to each other 20 s later, she answered once, and every face after it
    #: (two she knew) was "during a live session": the line never went quiet for the
    #: 120 s that ends it while people stood there talking. 0 = the 30 Sep rule as it
    #: was: a used line is a conversation until it ends.
    face_greet_lapse_s: float = float(os.getenv("FACE_GREET_LAPSE_S", "0") or 0)
    #: A greeting the camera decided but did not send (she was talking, the call was muted by a tap, the
    #: line changed) is OWED, not "greeted": the person is asked about again every 12 s while they stay
    #: (5 min at most) and greeted once she is free (facewatch `Watcher.owe`), and a stranger not greeted
    #: is not "ทักแล้ว" on the screen. Owner 14 Dec: "บางทีมันยังไม่ทักเลย แต่พอเห็นมันก็ขึ้นว่าทักไปแล้ว
    #: แล้วต้องรอ" -- robot log 16 Nov-14 Dec: 43 named decisions not greeted (22 greeted), each then sat out
    #: FACE_COOLDOWN_S (600 s) as greeted. Off = the old rule (the cooldown `see()` sets at the decision
    #: stands) everywhere but the Emma Event call with EVENT_GUEST_NAMES, which always owed (29 Nov).
    face_greet_owed: bool = _get_bool("FACE_GREET_OWED", False)
    #: The camera's greeting first, then her hand: `greet_arm` (the vendor's "ยกแขนทักทาย", group 3) once her
    #: voice of the greeting has started (app/speech_gestures.py `queue_greeting_wave`), in place of the
    #: handshake (group 6) sent the moment the text was accepted -- ~2 s before she said a word (robot log 14
    #: Dec, every greeting of the morning). Owner 14 Dec: "อยากให้มันทักก่อน แล้วยกมือทักทาย". A robot that
    #: cannot play greet_arm then gets the handshake, at the same moment. Off = the handshake as before.
    face_greeting_wave: bool = _get_bool("FACE_GREETING_WAVE", False)
    #: Owner 14 Dec: "ถ้าเจอแล้วหน้าไม่สามารถอ่านได้ก็บอกให้เขาถอย" -- both cases (his answer): somebody the lidar
    #: sees standing close in front while the head camera reads no face, and a face read but scoring "probably
    #: somebody it may name" (facewatch `Sighting.unclear`). Either way she greets and asks them to step back
    #: (app/greeter.py `_step_back_due`, `greeting_for`). Robot log 1-14 Dec: with a person within 0.4 m the head
    #: camera (19 deg wide) saw a face 1 time in 18, within 0.6 m 26 %. Off = neither.
    face_step_back: bool = _get_bool("FACE_STEP_BACK", False)
    # Narrower than this and they are across the room, not at the door —
    # which is also where recognition is least reliable, so both reasons
    # point the same way.
    #
    # The default is desk range. Measured on the owner's room (29 Aug,
    # Facecam at 1280x720): standing in the doorway the face is 53-59px and
    # the right name still scores 0.45-0.58, while walking blurs it to 44px
    # with garbage scores (0.10-0.13) — so that machine runs FACE_MIN_PX=50
    # in .env to make the doorway wake the robot. Wrong-name flickers at
    # that size measured 0.08-0.13, nowhere near FACE_THRESHOLD.
    face_min_px: int = int(os.getenv("FACE_MIN_PX", "110"))
    # Which capture index the entrance camera is on. -1 searches for the
    # first one showing a *moving* picture, which is the only reliable way
    # to tell a lens from a virtual camera: on the owner's machine index 0
    # is the Elgato Virtual Camera, permanently displaying a flawless still
    # of its own logo, and index 1 is the real Facecam. Set the number here
    # once it is known so nothing has to search at startup.
    face_camera: int = int(os.getenv("FACE_CAMERA", "-1"))
    #: Where frames come from: `local` = a lens on this machine via OpenCV
    #: (FACE_CAMERA picks which); `robot` = JPEG frames the robot's kiosk
    #: page sends to /ws/camera (`?cam=1`). The robot's cameras are on the
    #: robot, an Android machine the server cannot open a device on - the
    #: page it already runs is the only thing there that can. Anything
    #: else is `local`: a typo must not silently turn the camera off.
    face_camera_source: str = (
        "robot" if os.getenv("FACE_CAMERA_SOURCE", "").strip().lower() == "robot" else "local")
    # How many CPU cores onnxruntime may use. Left to itself it takes every
    # one of them, and a 16-core showroom PC sat at 100% the moment the
    # camera came on — while also running a live voice session. Measured
    # end to end through `facewatch.Watcher.see`, at FACE_FPS=5:
    #
    #   threads   idle    someone there   time to decide (3 confirms)
    #   default   18.5%   79.3%           0.6 s
    #   4         10.1%   43.4%           0.7 s
    #   2          7.8%   18.5%           1.2 s   <- default
    #   1          6.1%    6.4%           2.1 s
    #
    # Two, because this job does not need to be fast. Somebody walking up
    # to a desk is in frame for seconds, and deciding in 1.2s instead of
    # 0.6s costs nothing anybody can perceive while it hands three quarters
    # of the machine back to the thing that does have to answer instantly.
    # Drop to 1 on a weaker machine; 0 means "let onnxruntime decide",
    # which is the setting that caused the complaint.
    face_threads: int = int(os.getenv("FACE_THREADS", "2"))
    # How often frames are actually analysed. The camera hands over 30 a
    # second and a decision needs nowhere near that: somebody walking up to
    # a desk is in frame for seconds, and `FACE_CONFIRM_FRAMES` counts
    # agreeing looks, not video frames.
    face_fps: float = float(os.getenv("FACE_FPS", "5"))
    #: Seconds between attempts to reopen the camera after it stops
    #: delivering frames (USB hiccup, cable, the enrolment station holding
    #: it). 0 = give up, the pre-2026-09-01 behaviour: greeting off until
    #: the server restarts, with nothing on the machine saying so.
    face_camera_retry_s: float = float(os.getenv("FACE_CAMERA_RETRY_S", "10"))
    #: The face scan on the call screen (`/preview` hold menu, slot 1;
    #: app/face_scan.py): staff PIN, the scanned person's own "ยินยอม", the
    #: station's five poses, a name, straight into the live gallery. Off by
    #: default for the reason every switch in this file is: the showroom
    #: pulls this repo, and a pull must not give it a LAN endpoint that files
    #: faces under typed names.
    face_scan_enabled: bool = _get_bool("FACE_SCAN_ENABLED", False)
    #: The staff PIN that opens a scan. Empty = the scan refuses to start
    #: even when switched on: WS_TOKEN is blank on a localhost machine, and
    #: then this PIN is the only thing between a passer-by and the gallery.
    face_scan_pin: str = os.getenv("FACE_SCAN_PIN", "").strip()
    #: A scan's whole lifetime from start — a hard deadline no step moves —
    #: after which it is dropped, crops and all, on the clock with no request
    #: needed; also how long the door camera's greeting stays off for it.
    #: Capped at greeter.MAX_PAUSE_S (900). It used to be an idle timeout
    #: each step refreshed, and a preview left open refreshed it forever
    #: (review, 2026-09-29): the greeter stayed deaf for the rest of the day.
    face_scan_session_s: float = float(os.getenv("FACE_SCAN_SESSION_S", "600"))
    #: "Probably somebody we know" (owner 9 Oct 2026: far away, the robot
    #: may recognise a face but not be sure). When the nearest face's best
    #: match is a consented, enrolled person in the band under the naming
    #: bar (facewatch.PROBABLE_LOW..FACE_THRESHOLD) — or far, blurred,
    #: turned, or a close second — frames that would count toward "a
    #: stranger" are held for up to this many seconds while the person
    #: comes closer; the name is still said only on the usual rules. Past
    #: it, or once they walk away, a stranger is greeted without a name as
    #: before. 0 = off: the code default, so a pull changes nothing.
    face_probable_wait_s: float = float(os.getenv("FACE_PROBABLE_WAIT_S", "0"))
    #: The smallest face (px) the hold describes. Far faces below
    #: FACE_MIN_PX are otherwise never described; with the hold on they are,
    #: only to keep a probable arrival alive (they never greet). Measured
    #: on the synthetic 1024x768 frames (scripts/eval_face_distance.py):
    #: 33 of 35 faces at 30 px are not even detected, 2 of 35 at 40 px.
    face_probable_min_px: int = int(os.getenv("FACE_PROBABLE_MIN_PX", "36"))
    #: A closer look: ask the robot's face page for a q95 crop of the
    #: tracked face at the camera's native resolution (camctl `crop`, the
    #: answer rides /ws/camera as a tagged binary). Measured on synthetic
    #: frames: a 40 px colleague's p10 score 0.459 -> 0.552 against the
    #: q70 frame. Only with FACE_CAMERA_SOURCE=robot; off = nothing asked.
    face_zoom_enabled: bool = _get_bool("FACE_ZOOM_ENABLED", False)
    #: Let the page answer from `ImageCapture.takePhoto()` (only without a
    #: flash, only when its photo is bigger than the video) instead of the
    #: video frame. Unmeasured on the robot: turn on after its log line
    #: "robot camera caps" shows a photo bigger than the video.
    face_zoom_photo: bool = _get_bool("FACE_ZOOM_PHOTO", False)
    #: The owner's "ขยับเพื่อเช็ค": turn the base in place toward a probable
    #: far face (never toward it in a straight line). Refused on the dock,
    #: while any walk runs or cannot be ruled out, with chassis motion off,
    #: without lidar room, and while a conversation is live. Uses
    #: robot_chassis.nudge (its own fences apply on top).
    face_turn_to_check: bool = _get_bool("FACE_TURN_TO_CHECK", False)
    #: Largest turn, degrees; never more than 30 whatever this says.
    face_turn_max_deg: float = float(os.getenv("FACE_TURN_MAX_DEG", "30"))
    #: The greeting gesture (group 6 = the verified handshake) only for a
    #: named greeting with one face in frame — never a stranger, never two
    #: people. Off = the gesture rides every camera greeting as before
    #: (still behind ROBOT_GREETING_GESTURE_ENABLED and every arm gate).
    face_handshake_named_only: bool = _get_bool("FACE_HANDSHAKE_NAMED_ONLY", False)

    # --- The launch event's scan booth (docs/emma-face-approach.md) ---
    #: The guests' vectors on the robot, beside the staff gallery (app/guests.py).
    #: Empty = no guests: the greeter loads what it always loaded.
    face_guests_file: str = os.getenv("FACE_GUESTS_FILE", "").strip()
    #: The robot's listener for the booth (app/guest_sync_server.py): HTTPS only,
    #: its own key. 0 = off; with no key or no certificate it does not start.
    guest_sync_port: int = int(os.getenv("GUEST_SYNC_PORT", "0") or 0)
    guest_sync_host: str = os.getenv("GUEST_SYNC_HOST", "0.0.0.0").strip() or "0.0.0.0"
    guest_sync_key: str = _get_token("GUEST_SYNC_KEY")
    #: The project computer's copy of the booth's guests (app/guest_archive.py, owner 29 Nov: "ให้ส่งมาที่เครื่องนี้ด้วย").
    #: Empty = data/faces/archive. Read only by scripts/guest_archive.py: no greeter opens it.
    guest_archive_dir: str = os.getenv("GUEST_ARCHIVE_DIR", "").strip()
    #: Walking up to a scanned guest (app/face_approach.py). Off; and even on it
    #: does nothing until EVENT_WALK_ENABLED and staff press "on" on the phone page.
    face_approach: bool = _get_bool("FACE_APPROACH", False)
    #: Everything worked out and logged ("would_walk"), nothing moved or said:
    #: the first stage of the bench plan, and needs no EVENT_WALK_ENABLED.
    face_approach_dry_run: bool = _get_bool("FACE_APPROACH_DRY_RUN", False)
    #: FACE_THRESHOLD is the door's bar for a gallery of ten. See the table in
    #: docs/emma-face-approach.md (scripts/eval_face_crowd.py) before moving these.
    face_approach_threshold: float = float(os.getenv("FACE_APPROACH_THRESHOLD", "0.60"))
    face_approach_margin: float = float(os.getenv("FACE_APPROACH_MARGIN", "0.10"))
    #: Frames of one face's own track, FACE_APPROACH_EVERY_S apart.
    face_approach_frames: int = int(os.getenv("FACE_APPROACH_FRAMES", "3"))
    face_approach_every_s: float = float(os.getenv("FACE_APPROACH_EVERY_S", "0.4"))
    face_approach_max_faces: int = int(os.getenv("FACE_APPROACH_MAX_FACES", "2"))
    #: Face width to be judged at all. 19 deg lens: 110 px = ~4.4 m.
    face_approach_min_px: int = int(os.getenv("FACE_APPROACH_MIN_PX", "110"))
    #: Robot's front to the person, metres; the code never goes under 1.0.
    face_approach_stop_m: float = float(os.getenv("FACE_APPROACH_STOP_M", "1.0"))
    #: Longest walk, metres (code ceiling 4.0) and its speed, m/s (ceiling 0.3).
    face_approach_max_m: float = float(os.getenv("FACE_APPROACH_MAX_M", "3.0"))
    face_approach_speed: float = float(os.getenv("FACE_APPROACH_SPEED", "0.25"))
    #: Board localization quality under which it does not start, and stops.
    face_approach_min_quality: int = int(os.getenv("FACE_APPROACH_MIN_QUALITY", "60"))
    #: One attempt per person this often; any two attempts this far apart; and
    #: none this soon after staff switched scene.
    face_approach_person_cooldown_s: float = float(os.getenv("FACE_APPROACH_PERSON_COOLDOWN_S", "600"))
    face_approach_gap_s: float = float(os.getenv("FACE_APPROACH_GAP_S", "45"))
    face_approach_after_scene_s: float = float(os.getenv("FACE_APPROACH_AFTER_SCENE_S", "60"))
    #: See somebody, walk up, greet (owner 5 Nov: "เวลาเห็นคนก็ให้หุ่นเดินไปทัก",
    #: docs/emma-face-approach.md section 9). On top of FACE_APPROACH and all its
    #: gates; the lidar finds the person, the door camera decides the greeting at
    #: the stop. Off = only scanned guests the camera recognised, as before.
    face_approach_anyone: bool = _get_bool("FACE_APPROACH_ANYONE", False)
    #: Robot's front to the person on that road, metres (the floor of 1.0 still
    #: holds). Further than for a named guest because of the lens: 19 deg wide and
    #: faces 0.15 m under its axis (measured on 114 real faces), 1.0 m front =
    #: a picture 0.34 m tall with half the face under it; 1.4 m front = 0.44 m.
    face_approach_person_stop_m: float = float(os.getenv("FACE_APPROACH_PERSON_STOP_M", "1.4"))
    #: Standing this long, after arriving on their own feet (lidar_people.Follower).
    face_approach_person_still_s: float = float(os.getenv("FACE_APPROACH_PERSON_STILL_S", "2.0"))
    #: How long she looks for a face at the stop before she greets without one.
    face_approach_check_s: float = float(os.getenv("FACE_APPROACH_CHECK_S", "6.0"))
    #: While that road is armed the door camera greets from here up: FACE_MIN_PX 50 (65 for a
    #: stranger: ~7.5 m through the 19 deg lens) would say hello across the lobby, and then
    #: there is a conversation and no walk. 126 = ~3.9 m named, 164 (x 1.3) = ~3 m stranger.
    #: Further than that, a face she can see is a reason to walk up.
    face_approach_door_px: int = int(os.getenv("FACE_APPROACH_DOOR_PX", "126"))
    #: The robot stationed at the floor-1 lobby's front for daily use (owner 3 Dec 2026, "ทำเลย" to walking up
    #: with nobody holding the phone page): staff switch the walk-up on once and may close the page. Its 5 s dead
    #: man's switch no longer turns the walk-up off nor stops its walks (event_walk `Run.unattended`); the robot
    #: face gone pauses it rather than turning it off; the switch survives a server restart
    #: (FACE_APPROACH_ARMED_FILE). A person's stop -- the voice, B / the robot's screen, the desk, the red stop --
    #: still turns it off until somebody presses on again, and the E-stop is the robot's own. Off = as before.
    face_approach_unattended: bool = _get_bool("FACE_APPROACH_UNATTENDED", False)
    #: Where that switch is kept across a restart (unattended only). "" = not kept.
    face_approach_armed_file: str = os.getenv("FACE_APPROACH_ARMED_FILE", "data/robot/approach_armed.json").strip()
    #: After a walk up she walks back to her post -- where she stood when staff switched it on -- once nobody has
    #: talked with her for FACE_APPROACH_RETURN_AFTER_S (owner 3 Dec: "เดินกลับจุดประจำหน้าประตู"; until then she
    #: stayed where she greeted, and drifted from the door one greeting at a time). Off = she stays, as before.
    face_approach_return: bool = _get_bool("FACE_APPROACH_RETURN", False)
    face_approach_return_after_s: float = float(os.getenv("FACE_APPROACH_RETURN_AFTER_S", "20"))
    #: The floor-1 lobby's lights by voice, for anyone (app/lobby_lights.py, owner 3 Dec 2026): "id|ip/ch[,ip/ch]|
    #: ชื่อไทย|English;..." -- the Shelly relays the ceremony drove. Empty = no `lobby_lights` tool (and the group
    #: `lights` must also be in TOOL_GROUPS).
    lobby_lights: str = os.getenv("LOBBY_LIGHTS", "").strip()
    #: The head camera says whether that is a person (app/person_vision.py; owner 5 Nov: "ให้กล้องช่วย
    #: ตรวจดูไม่ได้หรอ แบบเห็นเป็นคน ก็เข้าไปทัก"). On top of FACE_APPROACH_ANYONE: somebody who stood still
    #: all along, in the lens or glanced at, becomes somebody to walk up to, and what the lidar found
    #: is looked at before she walks. Off = the lidar's word, as before.
    person_vision: bool = _get_bool("PERSON_VISION", False)
    #: 8,189 real head-camera frames: with a face >= 80 px a box at 0.5 in 98% of them (>= 110 px: 100%),
    #: and none of 166 frames with a real chair and no face had one on it. 0.6 loses 9% of the faces.
    person_vision_score: float = float(os.getenv("PERSON_VISION_SCORE", "0.5"))
    #: One look this often (97 ms on one of the robot's cores), and this many running, in about
    #: the same place, make somebody to walk up to: a person who stays, not one going past.
    person_vision_every_s: float = float(os.getenv("PERSON_VISION_EVERY_S", "1.0"))
    person_vision_looks: int = int(os.getenv("PERSON_VISION_LOOKS", "3"))
    #: At most one glance at something the lidar found that the map does not have, this often: the
    #: head and its servo (ch8 smoked on 12 Sep; owner: "อย่าหันหัวไวเกินและถี่เกิน"). 0 = no glances.
    face_approach_look_every_s: float = float(os.getenv("FACE_APPROACH_LOOK_EVERY_S", "20"))
    #: SCRFD's input side for the door camera's frames (5 Nov, "แสกนหน้าให้ไว").
    #: 640 = as ever. Measured on 142 real frames of the 1024 px head camera, 2
    #: threads: 136 -> 35 ms at 320, the same faces but 1-3 in 143, known people's
    #: scores unchanged (0.615 -> 0.620). A portrait for the gallery stays at 640.
    face_det_size: int = int(os.getenv("FACE_DET_SIZE", "640") or 640)
    #: No sleep between the frames of a NAME being confirmed, the streak at least 0.3 s long
    #: (Watcher.deciding, NAME_SPAN_S; a stranger keeps FACE_FPS's pace), no pause before a
    #: greeting nothing plays before, and `track_s` + `face_perf` rows. Off = as before.
    face_fast_confirm: bool = _get_bool("FACE_FAST_CONFIRM", False)
    #: Pre-ring the line for a NAME on its first frame instead of its second (facewatch
    #: `someone_at`; owner 29 Nov "ค.เร็วในการทักทาย?"). With FACE_CONFIRM_FRAMES=2 the second
    #: frame is the deciding one, so a greeting on a line that was down waited the whole dial.
    #: Dials only: the name still needs every frame of its streak. Off = the floor of two, as before.
    face_ring_named_first: bool = _get_bool("FACE_RING_NAMED_FIRST", False)

    # --- Wake word ("Emma") ---
    # Off by default: the gallery robot is started by staff each morning and
    # must not grow a hot mic by surprise. The owner's machine turns it on.
    wake_enabled: bool = _get_bool("WAKE_ENABLED", False)
    # The name, as text. Encoded against the KWS model's BPE at startup, so
    # changing it is an .env edit — but test any new name out loud before
    # trusting it: short names collide with more of ordinary speech.
    wake_word: str = os.getenv("WAKE_WORD", "emma")
    wake_model_dir: str = os.getenv(
        "WAKE_MODEL_DIR",
        "data/wake/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01",
    )
    # Score shaping for the keyword path. Raise the threshold if the name
    # fires on speech that merely resembles it; raise the boost if a clear
    # call of the name is being missed. Defaults are the values measured
    # best on 2026-08-25 against Thai TTS renderings of the name (7/8
    # caught, zero false positives on the negative set) — see the table in
    # app/wake.py. Boost past ~5 measured strictly worse.
    wake_boost: float = float(os.getenv("WAKE_BOOST", "3.0"))
    wake_threshold: float = float(os.getenv("WAKE_THRESHOLD", "0.10"))
    #: Log what the standby microphone is actually sending, every couple of
    #: seconds, while waiting for the name.
    #:
    #: Written because "I said Emma and nothing happened" had no evidence
    #: behind it anywhere. The page showed "ไมค์กำลังฟังอยู่" the moment one
    #: frame left the browser — a frame of digital silence counts — and the
    #: server logged nothing at all unless the word actually fired. So a
    #: muted input device, a microphone across the room, and a name the model
    #: cannot match all looked identical, and the only way to tell them apart
    #: was to guess and change something.
    #:
    #: Off by default: it is two lines a second in a log the gallery reads
    #: for other reasons. Turn it on while chasing the microphone, off after.
    wake_debug: bool = _get_bool("WAKE_DEBUG", False)
    #: Where WAKE_DEBUG writes clips of speech that fired nothing — the
    #: owner's real voice through the real chain, which is the one input all
    #: TTS-based tuning could never test. Debug only, newest 20 kept.
    wake_debug_dir: str = os.getenv("WAKE_DEBUG_DIR", "data/wake_debug")
    #: Enrollment collection: save EVERY speech window on the standby
    #: socket (hits included) so a matcher can learn the owner's own voice —
    #: the one input no TTS proxy renders. Deliberate sessions only: turn
    #: on, say the name 10-15 times, turn off.
    wake_enroll: bool = _get_bool("WAKE_ENROLL", False)
    wake_enroll_dir: str = os.getenv("WAKE_ENROLL_DIR", "data/wake_enroll")
    #: Comma list of spellings to listen for, overriding the built-ins.
    #: Which spellings catch a real call of the name depends on the mouth,
    #: the room and the microphone, so it has to be tunable where those are
    #: — not in a commit. Blank uses the list in app/wake.py.
    wake_spellings: str = os.getenv("WAKE_SPELLINGS", "")

    # --- Tools (things the assistant can actually do) ---
    tools_enabled: bool = _get_bool("TOOLS_ENABLED", True)
    #: Blank = every group. Otherwise a comma list, e.g. "smarthome".
    tool_groups: str = os.getenv("TOOL_GROUPS", "")
    #: Shared test server: many browsers, one server, no machine. Off by
    #: default — the showroom default must stay byte-identical after a pull,
    #: which is the one thing the profile seam exists to protect. When on,
    #: concurrent sessions stop superseding each other and the tool set is
    #: forced down to groups that are safe to share (see
    #: `enabled_tool_groups`), because "everyone in the company can try it"
    #: must not mean "everyone in the company can print PDFs and press keys
    #: on the host".
    multi_session: bool = _get_bool("MULTI_SESSION", False)

    # Broadlink IR hub for the gallery lights/AC. Point these at the JSON
    # files the `emma` project already learned the codes into, or leave them
    # and everything runs in mock mode.
    ir_enabled: bool = _get_bool("IR_ENABLED", True)
    ir_codes_file: str = os.getenv("IR_CODES_FILE", "data/ir_codes.json")
    broadlink_device_file: str = os.getenv(
        "BROADLINK_DEVICE_FILE", "data/broadlink_device.json"
    )
    #: Names of the air conditioners in the room (owner, 2026-10-09: "เพิ่ม
    #: แอร์ ... samsung", "เพิ่มเป็นตัวที่สอง"). Lists the extra units and the
    #: code prefix each was learned under in IR_CODES_FILE. A unit takes part
    #: only once its power codes are learned on THIS machine, so listing it
    #: changes nothing until then; blank = the original AC only.
    ir_devices_file: str = os.getenv("IR_DEVICES_FILE", "data/ir_devices.json")

    # Slide deck shown on the robot's screen. `index.json` alongside the
    # images maps each file to titles/summaries/keywords in both languages.
    slides_dir: str = os.getenv(
        "SLIDES_DIR", str(source_path("slide_catalog", ACTIVE_PROJECT_ID).parent)
    )
    #: The unit table the sales team owns: room, size, view, price, status,
    #: plus approved_by and effective_from. Item 8 on their list, and the
    #: one that unblocks five others.
    units_file: str = os.getenv(
        "UNITS_FILE", str(source_path("local_unit_inventory", ACTIVE_PROJECT_ID))
    )
    #: Show the sample table when the real one is missing.
    #:
    #: Off by default and it must stay that way on any machine a customer can
    #: see. The sample exists so the card can be designed and shown to the
    #: sales team before their spreadsheet arrives; a showroom quoting made-up
    #: prices because nobody remembered a setting is the exact failure
    #: "ห้ามแต่งข้อมูลโครงการเองเด็ดขาด" was written to prevent. The card
    #: watermarks itself and the model is told to say so out loud, but the
    #: default is the real defence.
    units_sample: bool = _get_bool("UNITS_SAMPLE", False)
    # Live link to the sales team's own inventory system (condo-inventory:
    # Supabase/PostgreSQL, ~1,082 units, statuses flipped by the sales admin
    # UI with every change logged to a person). When set, show_unit answers
    # from here instead of any file — which retires the biggest worry item 8
    # carried: a static "available" that stopped being true yesterday.
    #
    # The key is the service-role secret: it bypasses RLS, so it stays in
    # this server's .env, is used for reads only, and is copied in by a
    # person — not by tooling. Blank = the file/sample chain as before.
    # `.split()[0]`: neither a URL nor a key may contain whitespace, and the
    # first live outage of this link was exactly that — the setup note's
    # annotation arrow ("← ค่าจาก ...") pasted into .env along with the
    # value, and show_unit reported the sales system unreachable while it
    # was fine. Values are copied by hand on purpose (secrets stay out of
    # tooling), so hand-paste accidents are part of the design and get
    # tolerated here rather than diagnosed at the first customer question.
    inventory_url: str = _get_token("INVENTORY_SUPABASE_URL").rstrip("/")
    inventory_key: str = _get_token("INVENTORY_SUPABASE_KEY")
    #: The program account the inventory side made for us (28 Nov 2026,
    #: condo-inventory role "customer": reads units and statuses, cannot
    #: change one) -- app/inventory_auth.py signs in with these (Supabase
    #: password grant + the project's publishable key), keeps the one-hour
    #: token and refreshes it. All three set = used INSTEAD of the
    #: service-role key above (which bypasses RLS and could write anything),
    #: and scripts/robot_server.py then keeps that key off the robot; any one
    #: blank = the service-key path exactly as before. The password is the one
    #: value here that may hold a space: stripped, not cut at the first one.
    inventory_email: str = _get_token("INVENTORY_SUPABASE_EMAIL")
    inventory_password: str = field(
        default=os.getenv("INVENTORY_SUPABASE_PASSWORD", "").strip(), repr=False)
    inventory_publishable_key: str = _get_token("INVENTORY_SUPABASE_PUBLISHABLE_KEY")
    #: Seconds a fetched unit stays fresh. Short on purpose: the whole point
    #: of the live link is that "ว่าง" means now, not yesterday.
    inventory_cache_s: float = float(os.getenv("INVENTORY_CACHE_S", "30"))
    #: Which project's units this gallery may show. The sales team's
    #: inventory holds three Empire projects since 2026-09-03 (Embassy
    #: World, Embassy Life, Embassy One) and all three have buildings
    #: A/B/C — the same `unit_no` exists in more than one. Measured
    #: 2026-09-11: find_units put "A-1405" on the gallery screen as one of
    #: ours; it is an Embassy Life unit. Blank falls back to ours rather
    #: than "every project" — an unset knob must not widen what a customer
    #: sees (the WS_TOKEN="" lesson).
    inventory_project: str = (os.getenv("INVENTORY_PROJECT", "").strip()
                              or "embassy-world")
    #: Whether exact prices may appear on screen / in the model's hands.
    #:
    #: Off by default at the owner's instruction: the pricelist is the sales
    #: team's negotiation material, and a robot putting exact baht on a
    #: screen a customer can photograph gives that control away. Budget
    #: questions still work — the price stays a *filter* on the server —
    #: but the number itself never leaves: it is stripped from the tool
    #: result, so neither the card nor Emma ever has it to show or say.
    units_show_price: bool = _get_bool("UNITS_SHOW_PRICE", False)
    #: Whether Emma reads `pricing_unit_promotions` at all (list_promotions,
    #: the card's promo badge, the tap-to-reveal promo figure).
    #:
    #: Off by default because the table cannot tell a test row from a real
    #: offer: on 2026-10-06 it held 20 active "NET PRICE: 2,990,000 THB"
    #: rows that the owner says are tests — "ของจริงไม่มี" — while the
    #: approved facts say there is no promotion. With this on, Emma would
    #: answer the same question two ways depending on which source she
    #: picked, and the screen would list nineteen offers that do not exist.
    #: Turn it on only once the rows in the sales system are real.
    units_promotions: bool = _get_bool("UNITS_PROMOTIONS", False)
    #: The starting prices she says come live from the sales system (app/live_prices.py; owner 30 Nov
    #: 2026 evening, after the sales team raised every unit 100,000 baht there): per quoted type the
    #: cheapest available unit, Thai = promo_price, foreign = base_price, replacing the approved
    #: "ราคาเริ่มต้น" line's value at render time -- and beside tool results / the price search for a
    #: call older than the change. Unreachable = no figure (never the file's). Off = the sales room
    #: PC's prompt byte-identical; robot.env on.
    live_start_prices: bool = _get_bool("LIVE_START_PRICES", False)
    #: Seconds one read of those prices stays fresh (a failed read: 30 s, app/live_prices.FAILED_TTL_S).
    live_start_prices_cache_s: float = float(os.getenv("LIVE_START_PRICES_CACHE_S", "300"))
    #: Where the floor-plan images live. The sales app serves them as public
    #: static files on its Vercel deployment; floor->path comes from
    #: project sales/floor-plan-assets.json (copied from condo-inventory — recopy when
    #: their plans change). Not a secret, just an address.
    inventory_plan_base: str = _get_token("INVENTORY_PLAN_BASE") or "https://condo-inventory.vercel.app"
    #: Keep the floor-plan pictures this machine has verified (app/plan_copies.py,
    #: 11 Dec): show_plan's slow part on the robot was downloading, every five
    #: minutes, bytes whose sha256 the manifest already pins. Off = download
    #: each time, as before; robot.env on. The folder is under data/robot/
    #: (gitignored, written by the robot's own server).
    plan_picture_cache: bool = _get_bool("PLAN_PICTURE_CACHE", False)
    plan_picture_dir: str = os.getenv("PLAN_PICTURE_DIR", "data/robot/plan-pictures")
    #: One JSON line per turn — see app/turnlog.py. Records what guests say,
    #: so it is a privacy decision as much as a debugging one; off with
    #: TURN_LOG=false. No audio is ever written, only text.
    #: Documents the sales team prepared for the robot to print. It never
    #: creates one — it picks from data/documents/catalogue.json.
    documents_dir: str = os.getenv("DOCUMENTS_DIR", "data/documents")
    print_enabled: bool = _get_bool("PRINT_ENABLED", True)
    printer_name: str = os.getenv("PRINTER_NAME", "")
    #: Paper does not come back, and mishearings become quantities. A real
    #: transcript contained "อะไรนะ 50".
    print_max_copies: int = int(os.getenv("PRINT_MAX_COPIES", "3"))
    #: A PDF printing helper (SumatraPDF.exe). Set this and Windows file
    #: associations stop mattering — which is what a kiosk PC needs, because
    #: an association is a setting nobody owns after the machine is reimaged.
    pdf_print_exe: str = os.getenv("PDF_PRINT_EXE", "")
    #: Which embedding backend builds the slide index: auto | gemini | local | off.
    #: `auto` prefers the API and falls back to a local model if there is no
    #: key. Switching this rebuilds the index — vectors from two models are
    #: not comparable, see retrieval.embedding_signature.
    embed_provider: str = os.getenv("EMBED_PROVIDER", "auto")
    #: Whether this machine may build a whole index (slides, report FAQ) when
    #: its cache is stale. Off on the robot (robot.env): 15 Oct, every app
    #: start there embedded the report's 299 FAQ questions and the robot
    #: hard-reset ~25 s in, mid-batch, six times. Off = a stale index is
    #: searched by words only, with one log line; queries still embed. The
    #: PC builds, `robot_server.py deploy` ships the cache.
    embed_build: bool = os.getenv("EMBED_BUILD", "true").strip().lower() not in {"false", "0", "no"}
    #: The local embedding model, as written in .env ("" = MiniLM). What USES it
    #: is app/tools/retrieval.LOCAL_MODEL (read at import, with its default) --
    #: this line is its entry in the register of settings: robot.env names
    #: Xenova/bge-m3-int8 since 9 Dec, and every robot.env key must be one
    #: config reads (tests/test_robot_server: a typo is a silent no-op).
    embed_local_model: str = os.getenv("EMBED_LOCAL_MODEL", "")
    #: Embed the texts a search will want before it wants them (11 Dec, owner:
    #: "เวลาต่อการค้นหนึ่งครั้ง ทำให้ไวและแม่นกว่านี้ได้ไหม"): the search's two
    #: vectors are made while its word search runs, instead of after it
    #: (retrieval.prefetch). The same vectors. Local model only. Off here,
    #: robot.env on.
    embed_ahead: bool = _get_bool("EMBED_AHEAD", False)
    turn_log: bool = os.getenv("TURN_LOG", "true").strip().lower() not in {"false", "0", "no"}
    turn_log_dir: str = os.getenv("TURN_LOG_DIR", "data/logs")
    #: How long the raw transcripts are kept, in days. 0 keeps them forever.
    #:
    #: These are recordings of what members of the public said in a sales
    #: gallery, written down without anyone being asked, and the robot is told
    #: to read phone numbers back to confirm them — so numbers end up in here.
    #: A debugging tool becomes an indefinite archive of strangers the moment
    #: nothing deletes it, which is what was happening.
    #:
    #: The analysis value does not need the raw text. `scripts/analyze_log.py
    #: --save` writes counts and topics to data/log-summaries/, which survive
    #: this deletion and contain nothing anybody said.
    turn_log_keep_days: int = int(os.getenv("TURN_LOG_KEEP_DAYS", "30"))

    # Optional: mirror the presentation on the *actual* Canva design instead
    # of (alongside) the exported images. Canva's view links refuse to be
    # embedded in an iframe (X-Frame-Options), so this isn't an embed — it's
    # a real, separate Chromium window driven by Playwright, the same way a
    # person would click through it. Only slides in the measured page map
    # (presentations/slides/canva_pages.json, whose deck_url must name the
    # same design as this URL) can be synced; anything else on screen just
    # doesn't move this window. Leave CANVA_URL blank to skip all of this.
    canva_url: str = os.getenv("CANVA_URL", "")
    # Names the ids a new Canva import gets (scripts/import_canva_export.py).
    # No longer a sync gate: the 2026-10-06 library is intro-NNN and the
    # measured map, not the id spelling, says which page shows which slide.
    canva_deck_prefix: str = os.getenv("CANVA_DECK_PREFIX", "ew")
    # Headless has no window to put on a screen — false is what you want for
    # an actual gallery display; true is only useful for a smoke test.
    canva_headless: bool = _get_bool("CANVA_HEADLESS", False)
    # Launch the window fullscreen with no browser chrome, for the display.
    canva_kiosk: bool = _get_bool("CANVA_KIOSK", True)

    # Which browser the mirror drives. Canva refuses to load *some* slide
    # assets in Playwright's bundled Chromium — it flags the automated build
    # and shows "Image not found" for those images, while a normal browser on
    # the very same link renders them. Driving the real installed Chrome
    # instead (plus hiding the automation signal, below) makes Canva treat it
    # like the browser that already works. Empty falls back to bundled
    # Chromium; "chrome"/"msedge" use the installed one. If the channel isn't
    # present the launch degrades to bundled rather than failing.
    canva_browser_channel: str = os.getenv("CANVA_BROWSER_CHANNEL", "chrome")

    # Open the Canva window as soon as the server starts, rather than when a
    # presentation does. Off by default: a fullscreen browser sitting over
    # the desktop from boot is in the way while you're working. Startup still
    # verifies Chromium can run (headlessly, invisibly), so a broken install
    # is reported immediately either way.
    #
    # Also the switch CANVA_WARM_DECK depends on. Walking the deck needs a
    # window and is only free while nobody is watching, so "warm at boot"
    # and "no window at boot" cannot both be true; with this off the warm-up
    # is skipped and says so in the log rather than opening a window anyway.
    canva_open_at_start: bool = _get_bool("CANVA_OPEN_AT_START", False)

    # --- Web stage: "put that on the screen" ---
    # Open pages in a Chromium window this server drives, instead of firing
    # `os.startfile` at whatever browser the desktop happens to own.
    #
    # A window rather than a panel in /display because most of the web
    # refuses to be embedded — Canva's own view links do, which is why
    # canva_display exists at all — and a blocked frame renders as a white
    # rectangle with no error anywhere. See app/tools/webstage.py.
    #
    # Off by default: the gallery's `open_in_browser` opens the staff's own
    # browser, and a receptionist that puts visitor-requested web pages on
    # the presentation screen is a different product.
    web_stage: bool = _get_bool("WEB_STAGE", False)
    web_stage_kiosk: bool = _get_bool("WEB_STAGE_KIOSK", True)
    #: "chrome"/"msedge" drive the installed browser; blank uses bundled
    #: Chromium. Real Chrome plays more video formats — bundled Chromium
    #: ships without the proprietary codecs, so some YouTube videos are
    #: audio-only or refuse outright on it.
    web_stage_channel: str = os.getenv("WEB_STAGE_CHANNEL", "chrome")

    # Walk the whole deck once when the window opens, so every page is drawn
    # before a guest is standing in front of it.
    #
    # Canva's viewer fetches pages as you reach them, and its own progress bar
    # shows how far it has got. Open the deck and jump to page 35 and you get
    # the page template — a pale empty gradient with nothing on it. That is
    # the "หน้าหาย" a guest reported, and it is not a timing bug on our side:
    # nothing had asked for that page. A tour that answers questions cannot
    # promise to only ever move one page at a time, so the deck gets walked
    # up front instead. About half a minute, once. See `warm_deck`.
    canva_warm_deck: bool = _get_bool("CANVA_WARM_DECK", True)

    # End a session after this many seconds with no guest speech. 0 = never.
    #
    # A gallery session ends when somebody walks away, which produces no
    # event: the socket stays open, the Live API connection stays billed,
    # and a fullscreen window stays on the wall. Measured against guest
    # speech only, not activity — a robot narrating 65 slides to an empty
    # room is exactly what this ends, and it is busy the whole time.
    #
    # Off by default. A demo that hangs up mid-sentence because somebody set
    # this to thirty seconds is worse than the bill it saves.
    idle_timeout_s: int = int(os.getenv("IDLE_TIMEOUT_S", "0") or 0)

    # How often to check whether somebody moved the Canva deck by hand, so
    # the robot can narrate the page they went to. One `location.hash` read
    # per interval — cheap, but it is polling, so don't drop it far below a
    # second. Set 0 to leave the deck entirely robot-driven.
    canva_poll_s: float = float(os.getenv("CANVA_POLL_S", "1.0"))

    # Beat between slides during a narrated tour, after the previous slide's
    # narration has finished playing. A presenter pauses before moving on;
    # zero makes the deck feel like it is being flipped through.
    slide_pause_s: float = float(os.getenv("SLIDE_PAUSE_S", "0.8"))
    #: Show the one approved picture that matches an answer (search_condo_info)
    #: on a machine that does NOT load the `slides` group — the picture, not
    #: the presentation. The owner took the deck off twice (11 Sep, 8 Oct) and
    #: on 2026-10-11 asked for pictures back: "ให้บริการ / ให้ชม อาจจะเป็น
    #: รูปภาพให้เขาดู ไม่ได้หมายถึงพาไปดู" -> "ทุกเรื่องที่มีภาพตรง". Off by
    #: default so a pull leaves the sales room's screen exactly as it was;
    #: the robot turns it on in data/robot-server/robot.env, and
    #: scripts/robot_server.py then ships the 48 manifest-pinned pictures.
    answer_images: bool = _get_bool("ANSWER_IMAGES", False)
    #: The Interactive Presentation Engine on the robot face (owner 12 Oct
    #: 2026: a question answered by voice AND a motion story on the portrait
    #: screen, beat by beat with her voice, ending on an overview the guest can
    #: tap). `present_story(topic)` -- the model picks WHICH story, never a
    #: number (app/stories.py, docs/emma-story-engine.md). Off by default so a
    #: pull leaves every machine byte-identical; also needs `stories` named in
    #: TOOL_GROUPS (opt-in, like `body`), the robot face's own session, the
    #: condo profile and an approved catalog. `robot_server.py deploy` ships the
    #: story pictures only while this is on in robot.env.
    stories_enabled: bool = _get_bool("STORIES_ENABLED", False)
    # Owner 7 Dec 2026 ("ตอบสั้นก่อน ค่อยเล่าเมื่อขอ"): a bare name or one narrow question of the guest's gets the few
    # lines of the story that answer it, the silence follow-up offers the rest (app/stories.py `brief_wanted`,
    # `brief_lines`, `brief_offer`). Off = every story told whole, as before; robot.env sets it.
    stories_brief: bool = _get_bool("STORIES_BRIEF", False)
    #: How long a slide's question waits for an answer before the tour moves
    #: on by itself. Long enough that a guest who is thinking isn't cut off,
    #: short enough that a room full of people who won't talk to a robot
    #: doesn't strand the presentation. Ends the wait early the moment anyone
    #: actually speaks.
    tour_ask_grace_s: float = float(os.getenv("TOUR_ASK_GRACE_S", "9.0"))

    # Longest `next_slide` may hold the function call open while it waits for
    # the guest to finish hearing the previous narration.
    #
    # Holding it is what keeps the picture and the words together, but on a
    # realtime session it also means the model is parked mid-turn for the
    # length of a paragraph. A tour that narrates a few slides and then goes
    # quiet points straight at this. Lower it if that happens: a slide that
    # turns slightly early is a much smaller problem than one that never
    # turns at all.
    slide_tool_budget_s: float = float(os.getenv("SLIDE_TOOL_BUDGET_S", "20.0"))

    # Longest a slide change waits for the Canva window to actually be on the
    # page before the model is allowed to start narrating it. This is the
    # first slide's problem: Chromium is cold-starting (measured around four
    # seconds), and without the wait the robot talks over a window still
    # loading the cover. A slow-but-working launch and a wedged one look the
    # same until the timeout fires, so this has to cover a real cold start
    # (hence 5s, above the ~4s seen) yet stay well under the dispatch cap so a
    # genuinely stuck window still lets the tour begin. Warm slides arrive by
    # arrow key in about a tenth of a second and never approach it.
    canva_arrival_timeout_s: float = float(os.getenv("CANVA_ARRIVAL_TIMEOUT_S", "5.0"))

    # --- Astronaut robot (Aobo SDK, via the app on its chest screen) ---
    #
    # Off by default. With this false, or with no robot app connected, the
    # movement tools run in mock mode: they succeed logically, change nothing
    # physically, and report `hardware: "mock"` so the model tells the guest
    # the truth. Same contract as the IR tools — see `_worst()` in
    # smarthome.py, which exists because "mock" was once reported as "ok" and
    # the assistant announced it had switched off an air conditioner that
    # never received anything.
    robot_enabled: bool = _get_bool("ROBOT_ENABLED", False)
    #: The robot app's own credential, carried inside `robot_ready`. Distinct
    #: from WS_TOKEN on purpose: WS_TOKEN is in every browser's URL on the
    #: LAN, and until 2026-09-01 any page that had it could send
    #: `robot_ready` and become "the robot" — `available()` would flip and
    #: every walk command would go to it. Empty = no socket is ever
    #: accepted as the robot (robot stays mock), which is the safe default.
    robot_token: str = os.getenv("ROBOT_TOKEN", "")
    #: How long a walk may take before the server stops believing the robot
    #: is still on its way. Without it, an app that crashed after taking
    #: the order left `moving=True` forever — no arrival, no error, and a
    #: model told to "wait for the arrival message" that never came.
    robot_arrival_timeout_s: float = float(os.getenv("ROBOT_ARRIVAL_TIMEOUT_S", "120"))
    #: Pretend destinations, so the guiding conversation can be rehearsed
    #: before the robot exists. Ignored the moment a real robot reports its
    #: own map. Never makes anything move — see `robot_link.places`.
    robot_mock_places: list[str] = field(default_factory=lambda: _get_list(
        "ROBOT_MOCK_PLACES", []))

    # --- The chassis underneath the Aobo badge (SLAMTEC Slamware REST) ---
    #
    # Empty by default, which is every machine that has ever run this code:
    # movement then takes the Android-app path `robot_link` was written for.
    # Set it and the server drives the chassis itself and the app is only a
    # voice client again — see `app/robot_chassis.py` for what that costs.
    #
    # The address is *not* the robot's Wi-Fi address. The navigation board
    # lives on the robot's own internal network (192.168.11.1), reachable
    # from the robot's tablet but not from the gallery LAN, so this is
    # normally the near end of a tunnel rather than the board itself.
    robot_chassis_url: str = os.getenv("ROBOT_CHASSIS_URL", "")
    # Connection permits inspection; motion needs a separate deliberate opt-in
    # after the physical stop and local operating area have been verified.
    robot_chassis_motion_enabled: bool = _get_bool("ROBOT_CHASSIS_MOTION_ENABLED", False)
    #: How often to ask the chassis what it is doing. This is the only clock
    #: that ends a walk: REST has no callback, so nothing reports an arrival
    #: unless somebody asks. Two seconds is well inside the guest's patience
    #: and nowhere near the board's rate limits.
    robot_chassis_poll_s: float = float(os.getenv("ROBOT_CHASSIS_POLL_S", "2.0"))
    #: Per-request timeout. Short on purpose: a hung read must become
    #: "unreachable" quickly, because the honest state while we cannot see
    #: the robot is "unknown", and `snapshot()` reports that rather than
    #: leaving a stale `moving` on screen.
    robot_chassis_timeout_s: float = float(os.getenv("ROBOT_CHASSIS_TIMEOUT_S", "5.0"))
    #: How close counts as arrived when the action ends without a status.
    #: The vendor documentation says a finished action simply disappears, so
    #: the fallback is the robot's own reported pose against where it was
    #: sent — a measurement, not an assumption that HTTP 200 meant arrival.
    robot_chassis_arrival_tolerance_m: float = float(
        os.getenv("ROBOT_CHASSIS_ARRIVAL_TOLERANCE_M", "0.6"))
    #: Hold-to-drive deadman. The joystick page re-sends its direction every
    #: ~150 ms while a button is held; if the server hears nothing for this
    #: long it cancels the chassis action itself. The board's own MoveByAction
    #: is documented to stop when not re-sent, but how long *that* takes has
    #: not been measured, and a robot must not depend on an unmeasured timer.
    robot_drive_timeout_ms: int = int(os.getenv("ROBOT_DRIVE_TIMEOUT_MS", "400"))
    #: Hold-to-drive will not push the robot toward anything the lidar sees
    #: closer than this, in the direction of travel (metres from the lidar,
    #: not from the shell). Owner's number, 2026-09-12. Turning in place and
    #: driving *away* from the obstacle are never blocked — a robot that
    #: cannot back out of a corner is stuck, not safe.
    robot_drive_min_clearance_m: float = float(os.getenv("ROBOT_DRIVE_MIN_CLEARANCE_M", "0.3"))
    #: "Save this spot" needs the robot to know where the spot is. Below this
    #: `localization_quality` (0..100) the pose is odometry drift — on
    #: 2026-09-12 that was (0, 0) for a robot really at (3.0, -4.1) — and a
    #: destination saved from it would send every future guest to nowhere.
    robot_poi_min_quality: int = int(os.getenv("ROBOT_POI_MIN_QUALITY", "50"))

    # --- The upper body: a Torobot servo board on a serial port ---
    #
    # Separate from the chassis in every way that matters. The chassis is a
    # navigation computer that answers questions about itself over HTTP; this
    # is a servo controller that takes text on a wire, says nothing back, and
    # has no stop command. Sharing one switch between them would mean turning
    # on the half nobody has stood next to yet.
    #
    # Off by default and staying that way until somebody has found the servo
    # power supply the manual says is on its own circuit, because that supply
    # is the only real stop this hardware has.
    robot_arm_enabled: bool = _get_bool("ROBOT_ARM_ENABLED", False)
    #: The device node on the *robot*, not on this machine. On 2026-09-10 the
    #: two USB-serial converters came up as ttyUSB10 and ttyUSB11 rather than
    #: the SDK's documented default of ttyUSB1, so this is left empty: a
    #: guessed path is a write into whatever else is on that port.
    robot_arm_port: str = os.getenv("ROBOT_ARM_PORT", "")
    #: Within the 9600-128000 the Astronaut manual lists for this board, and
    #: matching the SDK default. The board detects the rate itself; this sets
    #: the host end.
    robot_arm_baud: int = int(os.getenv("ROBOT_ARM_BAUD", "115200"))
    #: How far from centre a joint may be driven, in microseconds of pulse
    #: width. 200 of a possible 1000 — deliberately a fraction of the travel,
    #: to be widened by somebody who has watched the joint move and knows
    #: which way it goes.
    robot_arm_span: int = int(os.getenv("ROBOT_ARM_SPAN", "200"))
    #: Playing a stored action group is the one control here whose extent
    #: cannot be stated: the recording may drive any of the board's twenty
    #: channels anywhere in their range. `ROBOT_ARM_SPAN` and the four-channel
    #: list bound the stepping controls and do not touch it, so it gets its
    #: own switch rather than riding in on `ROBOT_ARM_ENABLED`.
    robot_arm_groups_enabled: bool = _get_bool("ROBOT_ARM_GROUPS_ENABLED", False)
    #: Let Emma accompany a spoken greeting with one stored arm gesture.
    #: This opt-in never bypasses the arm, motion, group, or disarm gates;
    #: it only asks `robot_arm.run_group()` after the greeting has reached
    #: the voice provider. Group 6 is the vendor face-recognition binding
    #: (`faceregroupaction=6`, labelled handshake/greeting), but it has not
    #: yet been physically confirmed on this robot.
    robot_greeting_gesture_enabled: bool = _get_bool(
        "ROBOT_GREETING_GESTURE_ENABLED", False
    )
    robot_greeting_arm_group: int = int(os.getenv("ROBOT_GREETING_ARM_GROUP", "6"))
    #: The arm's motion interlock, mirroring `robot_chassis_motion_enabled`.
    #: Off by default and switched off again on 2026-09-11 after the owner's
    #: probe showed `#STOP` acknowledged (`#STOP+OK`) while channel 5 kept
    #: moving to its target. Until a stop that has been *seen* to halt a
    #: joint exists, nothing here may start one. Stop, prepare and state stay
    #: available with this off — a lock that also disabled the brake would
    #: be worse than no lock.
    robot_arm_motion_enabled: bool = _get_bool("ROBOT_ARM_MOTION_ENABLED", False)
    #: The bridge to the robot's shell. There is no route from this server to
    #: that serial port except through the tablet the port is plugged into.
    robot_arm_adb: str = os.getenv("ROBOT_ARM_ADB", "adb")
    robot_arm_adb_serial: str = os.getenv("ROBOT_ARM_ADB_SERIAL", "")
    robot_arm_timeout_s: float = float(os.getenv("ROBOT_ARM_TIMEOUT_S", "8.0"))

    # --- Body by voice + navigation from the robot face ---
    # docs/emma-body-nav-design-2026-10-08.md §2h. Every one of these is off
    # (or inert) by default and the robot has its own key on top, because the
    # sales room pulls this repo and must not change on a pull. None of it has
    # run on the robot yet.
    #
    #: Server key for `move_body`. The `body` group must also be named in
    #: TOOL_GROUPS (it is opt-in), the robot must have `body_enabled`, and the
    #: ROBOT_ARM_* interlock above still applies — this adds a key, it never
    #: replaces one.
    # Follow-up after silence (owner 12 Oct: answer completely, then if the
    # guest says nothing for a while, ask ONE short follow-up; any voice in
    # that window cancels it and she listens). Seconds of real silence after
    # her voice has played out. Research: peers leave ~0.1-0.3 s between turns
    # and ~1 s already feels long (Stivers 2009, Jefferson 1989), but a guest
    # who has just been told something needs time to think -- 3 s+ of wait
    # time multiplies answers (Rowe), and voice assistants keep listening 5 s
    # (Alexa) to 8 s (Google). 0 = off, the default: the sales room's PC
    # behaves exactly as before; the robot turns it on in robot.env.
    follow_up_after_s: float = float(os.getenv("FOLLOW_UP_AFTER_S", "0"))
    # A heard question Gemini never answers (robot, 14 Oct 13:19: three
    # questions transcribed, then 146 s of nothing from the server -- no
    # reply, no usage, no error -- before it answered one; once in 104
    # replies over three days, the rest started 1-2 s after the guest's last
    # word, slowest 6 s; eval 361 turns, slowest 3.6 s). Seconds after
    # activity_end, with words transcribed and no sign of a reply, before the
    # provider completes the turn again (an empty turn_complete); then
    # REPLY_STALL_RECONNECT_S more before it rejoins the conversation on a new
    # socket (the resumption handle) and asks the question again as text.
    # Never for a segment with no words: silence is the right answer to room
    # noise. 0 = off, the default (the sales room's PC is unchanged); the
    # robot turns it on in robot.env. Evidence: `reply_stall` rows.
    reply_stall_s: float = float(os.getenv("REPLY_STALL_S", "0"))
    reply_stall_reconnect_s: float = float(os.getenv("REPLY_STALL_RECONNECT_S", "8"))
    # --- A bad network: the dial's own ceiling (26 Oct 2026, robustness) -------
    # Seconds the whole Gemini Live dial may take -- DNS, TCP, TLS, the upgrade
    # AND the SDK's wait for the setup reply -- before it fails as a network
    # fault (app/providers/gemini.py `_enter_within`). Every dial: the first,
    # the model fallback, a resume, a fresh session, the stall cut-over. Before
    # this the only ceilings were websockets' open_timeout (10 s, measured;
    # robot_dns adds 2 s per blackholed resolver) and, after the upgrade,
    # keepalive (~40 s, computed) -- a face saying "Connecting..." for most of
    # a minute. Robot connects measured 9-20 Oct: p50 1 s, p99 7.4 s, slowest
    # 10 s (first connect of the day p50 6 s), so a ceiling must sit above
    # 10 s. 0 = off, the default: the sales room's PC dials exactly as before.
    connect_timeout_s: float = float(os.getenv("CONNECT_TIMEOUT_S", "0"))
    #: Seconds a dropped call keeps trying to REJOIN (resume with its handle) while the dial fails on the network
    #: (app/providers/gemini.py `_rejoin_retry_s`; robot 30 Nov 15:18: one resume 150 ms after the drop hit "Network is
    #: unreachable", the call ended and the next call started from nothing -- the Wi-Fi was back in ~8 s). Waits 1/2/3 s
    #: between tries; then the old last try (resume + one fresh dial). Never the ceremony's call (its offline Keeper).
    #: 0 = off, the default: one try, as before (the sales room's PC unchanged).
    reconnect_retry_s: float = max(0.0, float(os.getenv("RECONNECT_RETRY_S") or 0))
    #: Seconds one mic send may wait in the socket's drain before the socket is taken for dead (app/providers/gemini.py
    #: `_stalled_send`; network review 26 Nov: a WAN outage with the Wi-Fi up wedged the whole call -- the send waited
    #: with no timeout and the face's socket went unread behind it). The write buffer (64 KiB) holds ~2 s of mic, so
    #: a send only waits at all once ~2 s went nowhere. 0 = off, the default: the sales room's PC sends as before.
    upstream_send_stall_s: float = float(os.getenv("UPSTREAM_SEND_STALL_S") or 0)
    #: The face socket's mic frames go up through a queue of this many frames, sent by their own task (session.py
    #: `_send_mic`; walking chat's review 27 Nov: the mic send was awaited INSIDE the face socket's reader, so with the
    #: internet down and the Wi-Fi up a stalled send held every message behind it -- a body ack read later than its
    #: 2.5 s, `_after_timeout` sent the body stop, the app latched 60 s and the walk ended `app_stop`). Full = the
    #: oldest frame is dropped (a socket that stalls this long is being given up anyway: UPSTREAM_SEND_STALL_S).
    #: 0 = off, the default: the frame is sent in the reader as before (the sales room's PC byte for byte).
    mic_send_queue: int = int(os.getenv("MIC_SEND_QUEUE") or 0)
    #: How much conversation each turn re-sends (Live API context window
    #: compression). 0 = the API default: compress at 80% of the model's
    #: context window -- on the robot 20 Oct a 23-minute call grew to 85,000
    #: prompt tokens a turn against this key's free-tier 65,000 tokens per
    #: MINUTE (AI Studio, 27 Oct: "Gemini 3.8 Live 65.37K / 65K"), and both
    #: 1011 drops that day came at the two context peaks. Older turns are
    #: dropped first; system instructions always stay (API reference). The
    #: target is what is kept after compressing (0 = trigger/2). Tokens, both
    #: (no "TOKEN" in the names: robot.env's secret check empties those).
    live_context_compress_at: int = int(os.getenv("LIVE_CONTEXT_COMPRESS_AT", "0") or 0)
    live_context_keep: int = int(os.getenv("LIVE_CONTEXT_KEEP", "0") or 0)
    # A reply that is only "ค่ะ" is not played or shown (owner 15 Oct: talk not
    # meant for Emma gets silence -- 24 of 142 robot turns 12-14 Oct were a bare
    # "ค่ะ"; the prompt cannot ask for silence, 3.8 speaks the stage direction).
    # The prompt keeps "ตอบแค่ ค่ะ" -- what the model does reliably -- and the
    # provider drops that turn (transcript_filter.BareAckGate). Off by default:
    # the sales room's PC unchanged; the robot turns it on in robot.env.
    silence_bare_ack: bool = _get_bool("SILENCE_BARE_ACK", False)
    # Her reply to a sound nobody could make out is not played or shown (owner
    # 29 Oct: "อะไรที่ฟังไม่ชัดก็ไม่ต้องตอบ ให้คิดว่าเป็น noise แต่ถ้าเสียงดังอยู่ใกล้
    # แต่ฟังไม่ทันก็บอกหรือถามใหม่"): the guest's side since her last reply opened
    # quieter than this rms, made at most 4 letters of caption (not her name,
    # not "what?"), and called no tool -> dropped (transcript_filter.NoiseReplyGate).
    # Louder than this, prompt rule 3's "please say it again" stands. 0 = off
    # (the sales room's PC unchanged); robot.env sets it.
    noise_reply_near_rms: float = float(os.getenv("NOISE_REPLY_NEAR_RMS", "0") or 0)
    # ...and her off-topic refusal ("ขออภัยค่ะ ดิฉันดูแลเฉพาะโครงการ ...") to words quiet at the robot that nobody
    # asked HER (no question mark, not her name) is not played either: talk among other people, where the prompt's
    # "ตอบแค่ ค่ะ" came out as a refusal instead (robot logs 9 Oct - 30 Nov: 28 such, every one of them staff/office
    # talk or a TV; transcript_filter `_APOLOGY`). Only with NOISE_REPLY_NEAR_RMS on. Off = as before; robot.env sets it.
    noise_reply_drop_refusals: bool = _get_bool("NOISE_REPLY_DROP_REFUSALS", False)
    # ...and at any loudness, when what she heard was a fragment of at most this many letters that asked nobody: staff
    # at the robot, 4 Dec, "บางทีมันฟังมั่ว" after "องศา" got the refusal (replay 9 Oct - 7 Dec: the ~60 loud refusals to
    # unasked captions of <= 20 letters were bits of other people's talk; transcript_filter `_NOT_CAUGHT`). 0 = off.
    noise_reply_fragment_letters: int = int(os.getenv("NOISE_REPLY_FRAGMENT_LETTERS", "0") or 0)
    # ...and her "ขอโทษค่ะ เอ็มม่าได้ยินไม่ชัด ..." to quiet unasked words is not played: the owner's 29 Oct rule says the
    # quiet unclear ones are noise (the near ones are asked again, and still are). Off = as before; robot.env sets it.
    noise_reply_drop_not_caught: bool = _get_bool("NOISE_REPLY_DROP_NOT_CAUGHT", False)
    #: While the base walks on a walk no guest is on (a route run from the PC,
    #: board_walk over adb, a joystick -- not the event host's), nothing she
    #: says reaches the speaker or the screen; tool calls (a stop) go through.
    #: Owner 4 Nov, the floor-2 survey: "พูดเองด้วย อาจจะต้องปรับเรื่องนี้ด้วย"
    #: -- she answered the office's own talk two dozen times. Robot.env on.
    walk_quiet: bool = _get_bool("WALK_QUIET", False)
    # Every tool result carries the conversation's language, kept by the server
    # from what the guest said (app/talk_lang.py) -- robot log 19 Oct: an English
    # talk went German on one accented line and Thai on a "yeah" heard as "ใช่".
    # Off by default: the sales room's PC unchanged; the robot turns it on.
    talk_language_note: bool = _get_bool("TALK_LANGUAGE_NOTE", False)
    # The language she starts in until the guest speaks (prompt rule "เริ่มต้น
    # ด้วยภาษา..."), and the language of the camera's greeting for somebody
    # recognised on the robot. Owner, 3 Nov 2026, on the robot: "ภาษาให้ตั้ง eng
    # เป็น default" -- that greeting came out Thai ("สวัสดีค่ะคุณโชกุน รู้จัก
    # โครงการของเรามาก่อนไหมคะ") and he picked English on the menu. A default,
    # not a pin: the guest's first sentence still sets the language (talk_lang).
    # "th" = the sales room's PC unchanged; robot.env sets "en".
    talk_default_language: str = (os.getenv("TALK_DEFAULT_LANGUAGE", "th") or "th").strip().lower()
    robot_body_enabled: bool = _get_bool("ROBOT_BODY_ENABLED", False)
    robot_body_ack_timeout_s: float = float(os.getenv("ROBOT_BODY_ACK_TIMEOUT_S", "2.5"))
    #: The heard-word guard (the `heard.py` precedent: "bit like" closed the
    #: deck). A body tool call asks instead of moving unless a fresh caption
    #: of this session holds the action's verb.
    robot_body_require_heard: bool = _get_bool("ROBOT_BODY_REQUIRE_HEARD", True)
    #: Arm gestures while Emma talks, right and left in turn (owner 15 Oct:
    #: "ให้ขยับซ้ายขวาสลับกันตอนคุย"; app/speech_gestures.py). Only on the robot
    #: face, only poses the robot reports playable (raise_right_arm /
    #: raise_left_arm recorded in the app's studio), and the app's own gates
    #: still decide. Off by default: the sales room PC never reaches it.
    speech_gestures: bool = _get_bool("SPEECH_GESTURES", False)
    #: After her voice starts, wait this long before the first gesture.
    speech_gesture_first_s: float = float(os.getenv("SPEECH_GESTURE_FIRST_S", "0.8"))
    #: Start a gesture only while at least this much of her voice is left
    #: to play: a short reply gets none (a recorded pose + rest is ~5-8 s).
    speech_gesture_min_left_s: float = float(os.getenv("SPEECH_GESTURE_MIN_LEFT_S", "4"))
    #: At most one gesture start per this many seconds (the app caps 6/min).
    #: Measured on the robot 15 Oct: a recorded pose (2 keyframes + rest)
    #: runs ~8 s from start to done, then the app's 3 s cooldown.
    speech_gesture_gap_s: float = float(os.getenv("SPEECH_GESTURE_GAP_S", "11.5"))
    #: The same two knobs when the app plays speech gestures back to back
    #: (body_caps "speech": true -- no rest and no cooldown between beats,
    #: short keyframes; owner 15 Oct "ท่ายังช้าแล้วดูไม่เป็นธรรมชาติ").
    #: 5.3 since 6 Nov: the arm comes down over 2 s (owner "ให้ขยับลงช้าๆ",
    #: BodyGestures.ARM_LOWER_MIN_MS), so a recorded beat is 1.0+0.8+0.8+2.0 =
    #: 4.6 s and a beat asked at 4.5 s found the arm still busy. The next ask
    #: must land while the arm HOLDS (4.6 .. 4.6+1.5 s, then group 99): the
    #: middle of that window, so a late start or a late ask has room either
    #: way (review 6 Nov; a "busy" retry 1.5 s later lands on group 99). Needs
    #: the app build with the slow lowering -- an older build's 3.6 s beat
    #: is resting by 5.1 s. 5.25 since 28 Nov (owner: every arm gesture "เร็วขึ้น
    #: ยกเว้นเอามือลงหลังจับมือ"): that APK plays a recorded pose's frames but the
    #: last at 80 % (BodyGestures.quicker), so its beat is 0.8+0.8+0.8+2.0 = 4.4 s
    #: and it holds 4.4 .. 5.9 s. 5.25 is the middle of the window BOTH builds
    #: hold in (4.6 .. 5.9 s): right before the new APK goes on and after.
    speech_gesture_beat_gap_s: float = float(os.getenv("SPEECH_GESTURE_BEAT_GAP_S", "5.25"))
    speech_gesture_beat_min_left_s: float = float(os.getenv("SPEECH_GESTURE_BEAT_MIN_LEFT_S", "3"))
    #: Voice nav on the robot face goes to the on-robot launcher, and the
    #: chassis planner refuses moves — one navigation system at a time.
    robot_nav_routes_enabled: bool = _get_bool("ROBOT_NAV_ROUTES_ENABLED", False)
    robot_nav_ack_timeout_s: float = float(os.getenv("ROBOT_NAV_ACK_TIMEOUT_S", "3.0"))
    robot_nav_places_file: str = os.getenv("ROBOT_NAV_PLACES_FILE", "data/robot-places/floor2.json")
    #: Server-side pre-check only (review 2, finding #16): the app and the
    #: launcher refuse a voice go on an unverified leg whatever this says,
    #: so on a real robot true only moves `leg_unverified` from the server
    #: to the robot. Kept for scripts/eval_live_qa.py's scripted robot.
    robot_nav_voice_unverified: bool = _get_bool("ROBOT_NAV_VOICE_UNVERIFIED", False)
    robot_nav_require_heard: bool = _get_bool("ROBOT_NAV_REQUIRE_HEARD", True)
    #: off | unlocked | on. The robot face talks to the public and "ไป" is in
    #: almost every sentence, so a verified leg plus a heard word was not
    #: enough to let a passer-by send the robot down the corridor (safety
    #: review #6). Anything unrecognised reads as `off`.
    robot_nav_voice: str = os.getenv("ROBOT_NAV_VOICE", "off").strip().lower()
    #: Oldest caption the body/nav heard guard accepts, in seconds.
    robot_heard_max_age_s: float = float(os.getenv("ROBOT_HEARD_MAX_AGE_S", "10"))
    #: off | pin | open — the face page's นำทาง slot. Forced to `off` at boot
    #: while routes are off (see `__post_init__`); read it through
    #: `nav_panel_mode()`, which re-applies that rule at runtime.
    robot_nav_panel: str = os.getenv("ROBOT_NAV_PANEL", "off").strip().lower()
    #: What .env asked for before the boot rule, so the warning can be
    #: repeated by whoever logs the boot (the import-time line may go to a
    #: stderr nobody reads).
    nav_boot_warnings: list[str] = field(default_factory=list, init=False, repr=False)
    robot_nav_pin: str = os.getenv("ROBOT_NAV_PIN", "").strip()
    #: Silence during a voice run before one announcement; also the "stale"
    #: bound of `robot_face_link.nav_activity()`.
    robot_nav_status_stale_s: float = float(os.getenv("ROBOT_NAV_STATUS_STALE_S", "20"))
    #: When set, the face session counts as the robot face only after a
    #: matching `face_hello`. Empty = the user agent decides, as before. The
    #: ROBOT_TOKEN/robot_ready fix of 1 Sep, applied to the face.
    robot_face_token: str = _get_token("ROBOT_FACE_TOKEN")
    #: `turn_complete` sets `turn_idle` only when no tool call is in flight
    #: (gemini-3.8 sends turn_complete before its tool call in 13/15 turns,
    #: docs/emma-live-qa-eval-2026-10-08.md). Off: the sales room's announce
    #: and nudge timing must not change on a pull.
    turn_idle_tracks_tools: bool = _get_bool("TURN_IDLE_TRACKS_TOOLS", False)
    #: Wait after `turn_idle` before an announcement. 0 = no sleep and no
    #: extra check. Revision 1 of the design had 0.8, which would have
    #: changed condo timing; P6 measures the gap, the owner sets it.
    announce_settle_s: float = float(os.getenv("ANNOUNCE_SETTLE_S", "0.0"))

    # --- Server ---
    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    cors_origins: list[str] = field(default_factory=lambda: _get_list("CORS_ORIGINS", ["*"]))
    ssl_certfile: str = os.getenv("SSL_CERTFILE", "")
    ssl_keyfile: str = os.getenv("SSL_KEYFILE", "")
    # Shared secret for every WebSocket, required the moment HOST leaves
    # 127.0.0.1: this server carries tools that open programs and press keys
    # on the machine, and an open LAN socket is an invitation. Empty = no
    # check (localhost-only development). The roadmap gated LAN exposure on
    # exactly this, and the gallery/home machines crossed that line today.
    ws_token: str = os.getenv("WS_TOKEN", "")
    # The room screen's copy of the robot face (owner 28 Oct: "ให้จอห้องนั้น
    # โชว์ตัวหน้าเหมือนในจอหุ่นเลย", app/face_mirror.py): a SECOND listener,
    # plain http on MIRROR_HOST:MIRROR_PORT, serving only the face page in
    # view-only mode and its read-only socket. The robot's own server stays
    # on 127.0.0.1 (robot_server.py). 0 = no listener (default: the sales room
    # and every PC unchanged). Never starts without MIRROR_TOKEN.
    mirror_port: int = int(os.getenv("MIRROR_PORT", "0") or 0)
    mirror_host: str = os.getenv("MIRROR_HOST", "0.0.0.0").strip() or "0.0.0.0"
    mirror_token: str = _get_token("MIRROR_TOKEN")
    # The robot puts that page up on a room's screen itself (app/room_screens.py,
    # owner 28 Oct: "สั่งให้เปิดจอก็ให้หุ่นเชื่อมจอเลย" / near the screen = on):
    # the `room_screen` tool (group `screens`, opt-in, robot face only) and the
    # proximity watcher. Off = nothing reaches any room PC. The file is
    # gitignored (each room PC's key); the robot's copy is pushed by
    # `robot_server.py secrets`. Sound on the room screen stays off: the robot
    # speaks in the same room and its microphone would hear itself.
    room_screens_enabled: bool = _get_bool("ROOM_SCREENS_ENABLED", False)
    room_screens_file: str = os.getenv("ROOM_SCREENS_FILE", "data/room-screens.json").strip()
    room_screen_sound: bool = _get_bool("ROOM_SCREEN_SOUND", False)
    # ROOM_SCREEN_SHOW_FIRST: the room screen the robot opens starts in the ceremony look (?show=1 -- black, no Emma, no
    # concierge bubble) instead of the sales face until the ceremony call's `ready` (owner 25 Nov ~23:55 "หน้าแปลกๆ").
    # Off = the sales room's screen as before; robot.env sets it on event days only.
    room_screen_show_first: bool = _get_bool("ROOM_SCREEN_SHOW_FIRST", False)
    # ROOM_SCREEN_BOOT_CLOSE: the server's start closes every room screen's kiosk (owner 28 Oct "ไม่มีเว็บค้างบนจอ").
    # On the event day every restart took the hall page down (26 Nov: 8 `room_screen close by=boot` rows; owner "ปุ่มจอใหญ่
    # หาย กดไปก็ไม่เห็นเชื่อมเลย") -- the page reconnects by itself across a restart (its cookie is MIRROR_TOKEN's), so false
    # = left as it is. Default true = the sales room as before; robot.env sets false on event days only.
    room_screen_boot_close: bool = _get_bool("ROOM_SCREEN_BOOT_CLOSE", True)
    # The room's amplifier goes to standby when nothing plays and wakes too late for her
    # first words (owner 16 Nov, the lobby screen: "พอไม่มีเสียงก็จะพักเสียงไปเองเลย ... กลัววันงาน
    # จะมีปัญหา"). "<hz>,<dB>" = the screen page holds one quiet tone the whole time it is
    # open, between her sentences and between calls too (only with ROOM_SCREEN_SOUND). "" = none (default). Which tone an
    # amplifier counts as a signal is its own: found by ear on the room's own set.
    room_screen_keep_tone: str = os.getenv("ROOM_SCREEN_KEEP_TONE", "").strip()
    # Her voice out of the room's speakers, a guest's voice in through a microphone that hears
    # those speakers (owner 17 Nov: the host wears the wireless mic, the sound comes out of the
    # lobby screen's amplifier, "ให้หุ่นแสดงท่าทางขยับตามพอ"). The robot face already drops its mic
    # while ITS speaker plays and 350 ms after (HALF_DUPLEX); the room's copy plays later (the
    # LAN, the screen page's queue, the amplifier, the room) and nothing knew. While a screen
    # is open with ROOM_SCREEN_SOUND, mic frames go up as silence until this long after her
    # voice ended by the server's clock. 0 = off (default: every machine as it was). The price
    # is the head of an answer that starts inside it -- set from the room, not from a guess.
    room_screen_echo_tail_s: float = float(os.getenv("ROOM_SCREEN_ECHO_TAIL_S", "0") or 0)
    # The ceremony's voice comes out of the ROBOT only (owner 24 Nov: "อาจจะเปลี่ยนให้ตอนที่คุยกะมิกิ ให้เสียงออก
    # หุ่นแทนแล้ว จะได้เหมือนคุยกับหุ่นจริงๆ" -> "ทั้งพิธีออกหุ่น": every recorded line and every ตอบสด answer).
    # On: the room screen in the ceremony's show mode plays her voice at its silent gain (the pictures, slides and
    # Thai subtitles still follow it; the debut's music and the keep-alive tone stay aloud where sound=1) and the
    # room echo tail is off (nothing of her voice is replayed late in the hall). Off (default): every page and the
    # sales robot exactly as they were.
    ceremony_voice_on_robot: bool = _get_bool("CEREMONY_VOICE_ON_ROBOT", False)
    # The debut driven by hand (owner 30 Nov ~17:50): staff boxes on the ceremony page that say card 1's recorded lines
    # with the scene's hand where the robot stands (app/ceremony_hand_lines.py). Off (default) = no boxes, the page as
    # it was; robot.env turns it on.
    ceremony_hand_lines: bool = _get_bool("CEREMONY_HAND_LINES", False)
    # The catwalk music under the gamepad's drive (owner 30 Nov ~21:50 "อยากให้มีเพลง catwalk เวลาขยับจอยด้วย"): the first
    # move of the wheels by the gamepad starts it on the hall's screen (the ceremony's show mode only), switching the drive
    # off ends it (robot_face_link._hand_drive_music). Off (default) = the music is card 1's alone, as it was.
    hand_drive_music: bool = _get_bool("HAND_DRIVE_MUSIC", False)
    #: Card 2's lights: after her line ("Turning off the lobby lights now.") the read-back line ("The lobby lights are
    #: off.") is said once the switches read back (event_order._lights_confirm, owner 26 Nov). false = it is marked said
    #: and never played (owner 28 Nov, rehearsal: "หุ่นพูด 2 ประโยค มันเลยทำให้คนสับสน") -- one sentence per press.
    ceremony_lights_confirm_line: bool = _get_bool("CEREMONY_LIGHTS_CONFIRM_LINE", True)
    #: % of the hall screen's width, from its left edge, the ceremony show keeps clear (owner 28 Nov: the robot's box
    #: stands in front of it) -- the show's stage and its Thai line start there, laid out in the width left. 0 = the
    #: whole screen (as before). Clamped 0..45. The robot's chest frame never takes it (app/face_mirror.py `_join`).
    hall_screen_left_pct: float = max(0.0, min(45.0, float(os.getenv("HALL_SCREEN_LEFT_PCT") or 0)))
    #: The mic is held while the Live socket is down and being rejoined (gemini.py `_hold_mic`, 24 Nov): a
    #: sentence begun in those 1-4 s is heard whole. Off = those seconds are dropped, as before.
    reconnect_keeps_mic: bool = _get_bool("RECONNECT_KEEPS_MIC", False)
    #: The music of card 1's walk on the hall's screen (app/catwalk_music.py, owner 24 Nov): the files of
    #: data/events/clips/catwalk_*. Off = nothing of it is sent or served.
    catwalk_music: bool = _get_bool("CATWALK_MUSIC", False)
    #: The ceremony's lights (owner 25 Nov ~18:30-18:40; app/event_tour.lights_moment): Shelly Gen4 switches on the
    #: robot's Wi-Fi, local RPC Switch.Set. "moment:on|off:ip/ch,ip/ch;..." -- moments: card1 (the press), miki (her
    #: arrival at Khun Miki), card2 (card 2's start), spot.<id> (a walk to that spot, e.g. card 3's beside_globe), wave (her
    #: greeting with the pageant pose). A moment may come twice, once on and once off ("wave:on:...;wave:off:...").
    #: Empty = nothing sent. Only private IPv4 addresses and channels 0-3 are taken.
    ceremony_lights: str = os.getenv("CEREMONY_LIGHTS", "").strip()
    #: The names the staff pages give those switches (owner 26 Nov ~10:50 "ไฟล็อบบี้ชั้น 1 ดับ ไม่เห็นบอกสถานะเลย";
    #: app/event_tour.lights_status): "ip/ch=ชื่อ,ip/ch=ชื่อ". A switch not named here is "ไฟ N" (its place in CEREMONY_LIGHTS).
    ceremony_lights_names: str = os.getenv("CEREMONY_LIGHTS_NAMES", "").strip()
    #: Card 1 not pressable until she is on the board's map (owner 26 Nov ~11:50 "A ก็ให้เช็คก่อน ถ้าไม่ใช่ก็ไม่สามารถกดได้
    #: เลย ... ให้ระบบเช็ค จนกว่ามันจะสามารถกดได้"; app/card1_ready.py): Q and the lidar's fit measured in the background,
    #: the press measured again. Off = nothing measured (the PC, the sales room).
    card1_map_check: bool = _get_bool("CARD1_MAP_CHECK", False)
    #: Card 1 closes the lobby curtain first and waits this long for it to close, then the lights go off and the rest as
    #: ever (owner 26 Nov ~16:35 "การ์ด 1 ต้องปิดม่าน รอให้ปิดเสร็จก็ดับไฟแล้วค่อยเริ่มต่อจากนั้นเลย"). RF is one-way: the
    #: curtain says nothing back, so "closed" is this many seconds after the hub took the command. 0 = no curtain.
    card1_curtain_close_s: float = float(os.getenv("CARD1_CURTAIN_CLOSE_S", "0") or 0)
    #: The venue device and action card 1 sends (data/events/venue_devices.json).
    card1_curtain: str = os.getenv("CARD1_CURTAIN", "lobby_curtain_left:close,lobby_curtain_right:close").strip()
    #: Card 1 walks out of the box to the corner FIRST, in silence, and the screen's debut (its music, its hit) plays at the
    #: corner; on the hit the wave and her line, no catwalk music there -- the music comes on the walk to Khun Miki (owner
    #: 27 Nov: "ปิดม่าน ปิดไฟ แล้วหุ่นตรงมาจนถึงจุดโค้ง ค่อยขึ้นเพลงกับภาพ เพราะต้องให้คนปิดกล่องก่อน ... จะไม่มีเสียงเดิน
    #: catwalk ตอนแรก"; app/event_tour.py `_out_then_reveal`). Off = the debut's hit walks her out of the box, as before.
    card1_reveal_at_corner: bool = _get_bool("CARD1_REVEAL_AT_CORNER", False)
    #: The ceremony's card 1 waves on the walk up to Khun Miki, not standing at the corner (owner 29 Nov: "ให้เดินไปหามิกิ
    #: ด้วยพร้อมโบก พอไปถึงเอาลงเร็วๆ แล้วหันหน้าจับมือเลย"; app/event_tour.py `_wave_on_the_way`): still at the corner, the
    #: counter leg sets out at once, the pageant comes up on it, her line after its lead, the hand down once her voice is
    #: over. Off = the standing wave at the corner, then the walk, as before.
    ceremony_wave_walking: bool = _get_bool("CEREMONY_WAVE_WALKING", False)
    #: A spot's `meet` is walked (card 3: to Khun Miki at the counter first, the left arm raised as an invitation, then on
    #: to the globe -- owner 26 Nov). Off (robot.env, owner 29 Nov "ไปลูกโลกตรงเลย") = straight to the spot, no
    #: invitation: event_host.meet_of answers None. On (default) = as before.
    card3_meet: bool = _get_bool("CARD3_MEET", True)
    #: A short Chinese / Japanese / Korean QUESTION counts for the language memory and the noise gate (review 26 Nov,
    #: finding 7; app/talk_lang.cjk_question). Off = as before (the sales room).
    talk_cjk_questions: bool = _get_bool("TALK_CJK_QUESTIONS", False)
    #: The LED globe's clip (owner 26 Nov ~13:20, app/globe_clip.py): the globe laptop's room agent (its address; its key
    #: in .env only -- never robot.env), the display of that laptop the globe is on ('' = its primary), and the spot whose
    #: arrival puts the picture up paused (card 3's beside_globe). Empty = nothing.
    globe_agent_url: str = os.getenv("GLOBE_AGENT_URL", "").strip()
    globe_agent_token: str = os.getenv("GLOBE_AGENT_TOKEN", "").strip()
    globe_agent_display: str = os.getenv("GLOBE_AGENT_DISPLAY", "").strip()
    globe_ready_spot: str = os.getenv("GLOBE_READY_SPOT", "").strip()
    #: The event's films kept on the hall laptop itself (owner 27 Nov "เก็บวิดีโอไว้ในโน้ตบุ๊กจอใหญ่", app/hall_films.py):
    #: the name, in the room-screens table (data/room-screens.json -- its agent address and key), of the screen whose
    #: laptop keeps them (ROOM_AGENT_HALL_FILMS there). The hall page then plays that copy and fetches nothing from the
    #: robot; a page that cannot reach it fetches the robot's as before. Empty (default) = nothing asked, the page as
    #: before. HALL_FILMS_PULL: that laptop may fetch a film it lacks from the robot, ONCE (off: copied in by hand or by
    #: the room package's --hall-film).
    hall_films_screen: str = os.getenv("HALL_FILMS_SCREEN", "").strip()
    hall_films_pull: bool = _get_bool("HALL_FILMS_PULL", False)
    #: The cards page's "เปิดจอใหญ่" (two taps: the room PC's kiosk full screen). Off = no button (owner 26 Nov ~15:00
    #: "ห้ามเปิดจอใหญ่" -- someone works on that laptop; the review found the button reachable in the folded header).
    staff_open_big_screen: bool = _get_bool("STAFF_OPEN_BIG_SCREEN", False)
    # The ceremony's film on the robot's own chest screen too (owner 24 Nov: "อยากจะให้ตอนพูด จอหุ่น กับจอคอมนี้ขึ้น
    # พรีเซ้นต์โมชั่นเหมือนกันเลย จะได้เหมือนซ้อมจริง"; app/face_film.py). On: in the Emma Ceremony app's call only, the
    # face page lays the room screen's own page (silent, same acts, same Thai subtitles, same clock) in a frame over
    # Emma, and her 3D body stops drawing under it. Needs MIRROR_TOKEN (the frame's entrance is a one-time ticket made
    # from it). Off (default): every page, the Event app and the sales robot exactly as they were.
    ceremony_face_film: bool = _get_bool("CEREMONY_FACE_FILM", False)
    # How sharp the chest screen's film is drawn: the frame is laid out at this fraction of its size and scaled up
    # again on its own layer (1 = every pixel). Measured on a desktop with the CPU slowed x4 (scripts/perf_face_film.py):
    # the heavy acts are bound by pixels -- 15 -> 31 fps at 0.5. The robot's own WebView is unmeasured.
    ceremony_face_film_scale: float = max(0.4, min(1.0, float(os.getenv("CEREMONY_FACE_FILM_SCALE", "1") or 1)))
    # Owner 25 Nov ~21:40, at the full run ("ที่จอหุ่นจะเปลี่ยนให้มันดำไปเลย"): the Emma Ceremony app's chest screen is
    # plain BLACK for the whole call instead of the film (CEREMONY_FACE_FILM is then not sent). A hold on it still brings
    # the mute / end controls back for 4.5 s. Off (default): as before.
    ceremony_face_black: bool = _get_bool("CEREMONY_FACE_BLACK", False)
    # "ทั้งพิธีคุยสด ไม่ใช้บทกด" (owner 24 Nov 2026; app/ceremony_follow.py): card 2 of the ceremony's order turns on
    # follow mode -- the SERVER matches the host's words (the input transcription) against the host line that
    # comes before each next cue of the running order and plays that cue exactly as a staff press would; anything
    # else the host says she answers live (the "ตอบสด" window, no 2-minute cap). Off (default): card 2 is not in
    # the order at all, nothing here runs -- the ceremony and the sales robot exactly as they were.
    ceremony_follow_host: bool = _get_bool("CEREMONY_FOLLOW_HOST", False)
    # "เพราะเขาจะพูดสด ... ให้หุ่นสามารถตอบได้แม้จะไม่ตรงกับบทมาก" (owner 24 Nov 11:00): in follow mode, while its live
    # window is open, her live answer does not need her name (NoiseReplyGate.named_only is relaxed for that window
    # only; the noise floor, focus rule 2 and the banter rule stay). A reply to an utterance is held until follow has
    # decided it (a matched cue = that reply is dropped, the recorded line plays alone). Off (default): named-only as before.
    ceremony_follow_answer_all: bool = _get_bool("CEREMONY_FOLLOW_ANSWER_ALL", False)
    # Owner 24 Nov rehearsal "เอาเรื่องกล้องไม่เห็นหน้าออกเลย ฟังเสียงจากไมค์พอ": in the ceremony's live window focus
    # does not ask the camera (app/focus.py `_decide`). Off (default) = rule 2 then rules 3-5 as before.
    ceremony_mic_only: bool = _get_bool("CEREMONY_MIC_ONLY", False)
    # Owner 24 Nov rehearsal "ทำไมยังพูดไทยเอาออกเลย": the ceremony call speaks English only (the language pin +
    # a rule in event_host.ceremony_block + the live brief). Off (default) = the language follows the host.
    ceremony_english_only: bool = _get_bool("CEREMONY_ENGLISH_ONLY", False)
    # Log review 28 Nov 2026 (app/ceremony_recital.py): on the ceremony app's call, a live reply of hers whose opening is
    # a script line's / an extra line's English (8 of her first 10 words in one run of it -- 16:03:57 the intro again, off
    # her own voice through the collar mic) is dropped as `recited_line`; and one that says an act line's act is
    # happening ("Turning off the lobby lights now." at 16:17:37, no light sent) while that line has not played in the
    # last minute, as `act_claim`. The recorded lines, the server's turns and the Event/sales apps are never judged.
    # Off (default) = the gate as before.
    ceremony_drop_recital: bool = _get_bool("CEREMONY_DROP_RECITAL", False)
    ceremony_drop_act_claim: bool = _get_bool("CEREMONY_DROP_ACT_CLAIM", False)
    # "เอาที่พูดสดเหมือนที่เราทำแอพเก่ามาใช้ได้นะ" (owner 24 Nov): in follow mode her live answer has the approved script
    # in context (event_host.script_block, the EVENT_SCRIPT_PROMPT mechanism of 6-7 Nov), so a lead-in the matcher
    # missed still gets roughly the scripted answer. Only the cues the server does not play itself (not the chain
    # punchlines / continuations). Needs CEREMONY_FOLLOW_HOST. Off (default): the system prompt is unchanged.
    ceremony_follow_script_prompt: bool = _get_bool("CEREMONY_FOLLOW_SCRIPT_PROMPT", False)
    # "อยากให้มันตอบสดเลย ไม่ต้องมากดตามบท การกดตามจะเป็นวิธีสุดท้ายหลังจากการตอบสดทำได้ดี" (owner 24 Nov ~11:40): True
    # (default) = follow mode as of 24 Nov morning -- a matched host line presses the cue, her live reply to it is held
    # and dropped. False = LIVE FIRST: nothing is pressed, held or dropped; she answers every time (Gemini, with the
    # script in context); a matched line only puts that cue's slide on the hall screen and moves the pointer on.
    # The staff's own press stays as the fallback.
    ceremony_follow_cues: bool = _get_bool("CEREMONY_FOLLOW_CUES", True)
    # "เวลามิกิพูดบางทีอาจจะพูดยาวแล้วค่อยมาถามเกี่ยวกับบทด้วย" (owner 24 Nov ~12:15): in LIVE FIRST (follow on, cues off) the
    # ceremony call's local VAD waits this many ms of silence before it closes the host's turn, so she does not start
    # answering in a pause of a long speech to the guests. 0 (default) = VAD_SILENCE_MS as every call. Ceremony call only.
    ceremony_live_end_silence_ms: int = int(os.getenv("CEREMONY_LIVE_END_SILENCE_MS", "0"))
    #: The pre-roll of the ceremony call's segments (that call alone: the one with CEREMONY_LIVE_END_SILENCE_MS). Long-talk
    #: test 24 Nov night: after a 2-4 s pause in a quiet hall "Emma," -- one short word, then a breath -- was over before the
    #: detector flagged speech, and 300 ms of pre-roll did not reach back to it (4 of 10): the caption had no name and the
    #: name-first rule refused the question. 0 = VAD_PREFIX_PADDING_MS as before.
    ceremony_prefix_padding_ms: int = int(os.getenv("CEREMONY_PREFIX_PADDING_MS", "0"))
    # The ceremony call's VAD valve (26 Nov noise test: babble held the host's turn open to the 60 s valve, and his
    # caption only comes after the turn ends). 0 = vad_gate.MAX_SEGMENT_S (60) as every other call.
    ceremony_max_segment_s: float = float(os.getenv("CEREMONY_MAX_SEGMENT_S", "0") or 0)
    # "ส่วนมุก ... ให้หุ่นเล่นไปเองเลย ต่อจากบทก่อนหน้า" (owner 24 Nov): in LIVE FIRST the two chain jokes (a set-up whose
    # step carries `chain`) are pressed by the server itself once the cue before them was taken and her live answer to it
    # is over and the host is quiet -- the approved words, through the staff press path. Off (default) = staff press them.
    ceremony_jokes_auto: bool = _get_bool("CEREMONY_JOKES_AUTO", False)
    # "งั้นเราอย่าไปโฟกัสกับสคริปเยอะไหม เพราะสุดท้ายก็คุยด้นสด ... เราแค่ปรับโมชั่นให้มันดีขึ้น โชว์อะไรมากขึ้น ... แค่ตอนที่โชว์โมชั่นจบก็ขึ้นหน้าโลโก้
    # แล้วรอฟังที่คุยกะมิกิ" (owner 24 Nov ~12:40): FREE TALK, on top of LIVE FIRST (follow on, cues off). She answers him freely and briefly
    # (no script line in her prompt, no nudge, no joke auto-play); the picker never marks/skips order steps; the hall shows the best motion
    # of each exchange (cue slide > a story she tells > topic slide) and returns to the logo CEREMONY_LOGO_AFTER_S after her answer ends.
    # Off (default) = live first exactly as before.
    ceremony_free_talk: bool = _get_bool("CEREMONY_FREE_TALK", False)
    ceremony_logo_after_s: float = max(0.0, float(os.getenv("CEREMONY_LOGO_AFTER_S", "4") or 4))
    # "ถ้าคำถามที่เขาคล้ายกับเรา ก็ให้ตอบตามสคริปที่เราทำ แล้วก็โชว์ไปเลย ส่วนโหมดเก่าก็เอาออกไปก่อน อันนั้นเอาไว้ใช้หลังคุยกับคุณมิกิเสร็จ
    # ... อะไรที่ไม่มีในบท ก็ให้หุ่นตอบแบบสดไปได้ แต่ไม่ต้องโชว์อะไร" (owner 24 Nov ~13:50): in the Emma Ceremony app's call the screens
    # show only the script's own slides (a matched/pressed cue). No motion story (present_story is not offered to the ceremony
    # profile: the robot face and the hall both) and no topic slide from the host's words. The Event app after the ceremony
    # keeps its stories. Off (default) = as before.
    ceremony_script_show_only: bool = _get_bool("CEREMONY_SCRIPT_SHOW_ONLY", False)
    # "ต่อให้มิกิจะพูดนานแค่ไหน แต่ถ้าบอกชื่อ emma หรือออกเสียงเรียก พร้อมคำถาม ถึงหุ่นจะตอบ" (owner 24 Nov ~15:38): in the answer-all
    # window her LIVE answer (off the script) goes out only when his words name her; a question of the script still plays
    # its line without the name (the matcher decides those). Off (default) = answer-all as before.
    ceremony_answer_named: bool = _get_bool("CEREMONY_ANSWER_NAMED", False)
    # "ให้ทั้งหมดที่หุ่นจะตอบก็ต่อเมื่อมีคำว่า emma ไม่ว่าจะถามไปแล้วหรือยังไม่ถาม" (owner 24 Nov ~17:40): with the script shown, a line
    # plays and she answers only when his words CALL her (or answer a question she just asked him); he may go on talking
    # after her name, nothing is decided until he stops; and a question that MEANS a line plays it whatever its words
    # (app/ceremony_call.py, host.json `means`). Off (default) = as before.
    ceremony_name_first: bool = _get_bool("CEREMONY_NAME_FIRST", False)
    # Owner 28 Nov afternoon, Khun Miki's script test: "พูดชื่ออยู่นะตอนถาม What makes our project different?" then "ลองทำมา"
    # -- the recogniser lost "Emma" from his question (robot 15:03:16) and card 2 stayed silent (`not_called`). With her
    # name first, the VERY NEXT script line (only that one) plays on a question that matches it on its own, her name or
    # not (ceremony_follow._unnamed_next). Off (default) = her name first as on 24 Nov.
    ceremony_unnamed_next: bool = _get_bool("CEREMONY_UNNAMED_NEXT", False)
    # Owner 28 Nov afternoon, same test: "แล้วทำให้มันตอบไวกว่านี้ได้ไหม" -- card 2 waited QUIET_S (0.9 s) after his last
    # caption ON TOP of the VAD's own VAD_SILENCE_MS (0.9 s on the robot) that closed his segment. With the segment closed
    # he has been silent that long already: the decision comes FAST_QUIET_S after the last caption (ceremony_follow.
    # `_quiet_delay`). His segment still open is waited for as long after his caption as before; with her name first only,
    # and with no VAD gate to ask, QUIET_S as before. Off (default) = as before.
    ceremony_fast_decide: bool = _get_bool("CEREMONY_FAST_DECIDE", False)
    # Card 2's prompter (owner 27 Nov 2026, after the rehearsal: "ลองทำแบบที่เป็นคอนเสิร์จเขาทำ ที่จะมีอีกจอให้ดูว่าต่อต้องพูดอะไร
    # ... เราอาจจะให้มันตามสคริปเลย จะปิดด้นสด แต่ก็ต้องฟังคำถาม ... ของเดิมก็เก็บไว้"; app/ceremony_prompter.py): the start value of the
    # "ตามบท" mode -- only the next question on the MC's iPad (and the one after it) plays by his words, she answers nothing
    # live. Staff switch it at runtime on /ceremony-prompter (two taps, no deploy). Off (default) = card 2 as before.
    ceremony_prompter_mode: bool = _get_bool("CEREMONY_PROMPTER_MODE", False)
    # "บางคำถามที่ในบทเราไม่มีโมชั่น ก้ไปเอาโมชั่นมาได้ไหม" (owner 24 Nov ~18:10): with her name first, the approved motion stories the
    # script does not answer (data/ceremony/offscript_stories.json) are told in the ceremony too (app/ceremony_stories.py).
    ceremony_offscript_stories: bool = _get_bool("CEREMONY_OFFSCRIPT_STORIES", False)
    # "ก็ให้มันทำเป็นบททั้งหมดเลย จะได้ไม่มีปัญหา ก็เหมือนเพิ่มสคริปให้เยอะขึ้น" (owner 24 Nov ~19:20): the same stories as lines of their
    # own -- recorded in her voice, signed, played by the server (app/ceremony_extra.py); the story tool above is then only
    # the fallback while none of them is signed.
    ceremony_extra_lines: bool = _get_bool("CEREMONY_EXTRA_LINES", False)
    # "ถ้าเอาซับไทยที่หุ่นตอบพอ ไม่มีซับคนพูด จะไวไหม" (owner 24 Nov): the hall screen's Thai subtitle band for her LIVE answers
    # (app/live_subtitle.py): her output transcript, sentence by sentence, translated to Thai by a fast Gemini text model off the
    # event loop (never delays her audio), shown by the hall page on the audio clock it plays. Only HER words: never the host's,
    # never English; a failed/late translation = no subtitle for that sentence. Live first (CEREMONY_FOLLOW_HOST on, cues off) only.
    ceremony_live_subtitle_th: bool = _get_bool("CEREMONY_LIVE_SUBTITLE_TH", False)
    ceremony_live_subtitle_model: str = os.getenv("CEREMONY_LIVE_SUBTITLE_MODEL", "gemini-3.5-flash-lite")
    ceremony_live_subtitle_timeout_s: float = max(0.5, float(os.getenv("CEREMONY_LIVE_SUBTITLE_TIMEOUT_S", "2.5") or 2.5))
    # Emma as the host of an event (owner 30 Oct: "ให้ emma เป็น host งานคอยรับแขก
    # ในวันงานอีเว้น ... เชิญลูกค้า แล้วพาไปยังจุดต่างๆ และคอยไปทักทายคนต่างๆที่โต๊ะ"
    # -- 25-26 Nov, office floor 1; app/event_host.py). A separate robot app
    # ("Emma Event") opens the face with event=1 = profile `event`; staff switch
    # its scenes from a phone page on a THIRD listener, plain http on
    # EVENT_CONTROL_HOST:EVENT_CONTROL_PORT, behind EVENT_CONTROL_KEY (its own
    # key: the phone never holds WS_TOKEN). 0 = no listener (default: every
    # machine unchanged). Never starts without the key.
    event_file: str = os.getenv("EVENT_FILE", "data/events/floor1_event.json").strip()
    # The opening ceremony is an app of its own since 9 Nov (owner: "อันนี้ทำแยกกับอันเดิมนะ
    # ไม่งั้นจะปนกัน อันนี้จะเป็นสำหรับพิธี ที่สามารถใช้ข้อมูลอันเก่าได้" -- "Emma Ceremony",
    # profile `ceremony`, app/ceremony.py): its script, its running order and its `replies`
    # (app/event_script.py), with its recorded lines in voice/ beside it. It shares the
    # event file's spots and clips (the order names them by id) but none of its scenes.
    # Empty = no ceremony on this machine (conftest empties it, like EVENT_FILE).
    ceremony_file: str = os.getenv("CEREMONY_FILE", "data/ceremony/floor1_ceremony.json").strip()
    event_control_port: int = int(os.getenv("EVENT_CONTROL_PORT", "0") or 0)
    event_control_host: str = os.getenv("EVENT_CONTROL_HOST", "0.0.0.0").strip() or "0.0.0.0"
    event_control_key: str = _get_token("EVENT_CONTROL_KEY")
    # Walking from the phone page (app/event_walk.py runs scripts/board_walk.py
    # on the robot). A second key on purpose: the scenes (what Emma says) can
    # be tried while the robot is off its spot -- 29 Oct: "อย่าเดินนะ ตอนนี้
    # หุ่นไม่ได้อยู่ที่ตำแหน่ง". Off = a scene with a spot only says so.
    event_walk_enabled: bool = _get_bool("EVENT_WALK_ENABLED", False)
    # A scene's line recorded ahead in a voice the owner picked by ear (`recorded` in the event file;
    # owner 10 Nov 2026, the debut's English pageant line in ElevenLabs' "Jessica" v3: "Jessica v3
    # รอบแรก (C) ชอบเสียงนี้ ... เราใช้โชว์แค่วันงาน"). Off = she says every line herself, as before;
    # robot.env turns it on. app/event_host.py `recorded_pcm`, scripts/voice_line.py.
    event_recorded_lines: bool = _get_bool("EVENT_RECORDED_LINES", False)
    # Card 1's whole opening in one press (owner 23 Nov 2026: "การ์ดแรก ให้หุ่นเปิดตัวตามที่ซ้อมไว้ ... จากนั้นไปหน้า
    # เคาน์เตอร์แล้วจับมือมิกิ แล้วหันหลัง ไปจับมือกับแขกสักสามจุด ... แล้วก็กลับมาหน้าเคาน์เตอร์"): a scene's `tour`
    # in the event file runs after its walk arrives (app/event_tour.py). Off = the scene as before (the debut alone);
    # robot.env turns it on.
    event_tour: bool = _get_bool("EVENT_TOUR", False)
    # The Emma Event app knows who is in front by name (owner 29-30 Nov 2026: "ถ้าเห็นหน้าใครอยู่ แล้วเขาถามรู้ไหมฉันเป็น
    # ใครก็ให้พูดชื่อที่ในกล่อง" / "เวลาคุยกันอยู่ก็มีชื่อเขาไปด้วยไหม ... บอกไปว่าทักไปแล้ว ทั้งที่ยังไม่ได้ทัก"): the
    # `recall_guest_name` tool, the name beside every tool result, and a greeting the camera owes kept owed
    # (app/guest_name.py). Off = the greeting's name for its one sentence, as before; robot.env turns it on.
    event_guest_names: bool = _get_bool("EVENT_GUEST_NAMES", False)
    # A guest's spoken greeting ("สวัสดี", "Hello Emma") answered with the handshake too, on the Emma Event app (owner
    # 30 Nov 2026: "อย่าลืมจับมือทักทายทุกครั้งที่เจอคนนะ หรือมีคนพูดด้วยเวลาทักทายพวกนี้"; app/greet_back.py). Off =
    # words only, as before; robot.env turns it on.
    event_greet_back: bool = _get_bool("EVENT_GREET_BACK", False)
    # The arm at rest before a walk the server runs (app/event_walk.py `_arm_rested`): the app does it
    # for its own walks, and cannot see these (review 6 Nov: a handshake's arm out ~20 s, a leg at 45 s).
    event_walk_arm_rest: bool = _get_bool("EVENT_WALK_ARM_REST", True)
    # An arm move sent down this long ago is taken as down (owner 25 Nov ~23:00, the costume on: "อาจทำให้คิดว่าไม่กลับ
    # แต่ความจริงก็ไม่ต่างจากท่าพัก" -- the app's "done" came 19 s / 3 min late, a walk refused). app/event_pageant.active,
    # app/event_walk._arm_settled. 0 = the app's word only (as before).
    arm_settled_after_s: float = float(os.getenv("ARM_SETTLED_AFTER_S", "0") or 0)
    # The debut's hand leads her line by this (owner 11 Nov: "เหมือนมือจะขึ้นช้ากว่าเสียงที่พูด" -- the
    # raise was 6.9 s, the line went with its start): seconds from the app's "started" for the pageant
    # (its frames going) to her line, app/event_pageant.hand_up. 2.2 = the raise's first two stages
    # (the arm out, the forearm up: Pageant.RAISE_MS + RAISE_UP_MS, 1.2 + 1.0 since 28 Nov -- owner: every arm
    # gesture "เร็วขึ้น ยกเว้นเอามือลงหลังจับมือ"; 1.5 + 1.2 = 2.7 from 23 Nov); the last two (1.6 s) land on
    # her "Hello everyone". 4.5 of the 6.9 s raise until 23 Nov (owner at the ceremony's opening on the robot:
    # "ยกมือช้าไปหน่อย อยากให้ไวกว่านี้ได้ไหม" -- the raise is 3.8 s now). 0 = the line with the start, as
    # before 11 Nov. Since 24 Nov only the FALLBACK for an app that says `pageant_v` 2 without its numbers
    # (or no caps at all): the app reports its own lead in body_caps (`pageant_lead_ms`, PageantTiming.java)
    # and an app without `pageant_v` is the old APK, 4.5 (event_pageant.lead_s; review 24 Nov: no version
    # handshake). tests/test_pageant_timing.py ties it to the app's frames.
    event_pageant_lead_s: float = float(os.getenv("EVENT_PAGEANT_LEAD_S", "2.2") or 0)
    # The ceremony's running order (app/event_order.py): progress older than this is a
    # rehearsal's and is cleared, and the live window never outlasts it. Not the mode's clock any
    # more (9 Nov): the mode is the Emma Ceremony app being open (app/ceremony.py), and an app
    # does not outlive the event the way scene.json did.
    event_ceremony_max_s: float = float(os.getenv("EVENT_CEREMONY_MAX_S", "10800") or 10800)
    # After a recorded ceremony cue (app/event_cues.py): tell the model the line as a context
    # note (send_context_note, turn_complete=False). Off: never measured live, and on 3.8 such
    # a note may hold the host's next reply -- nothing releases it on a PC, on the robot only
    # the reply watchdog's nudge (in a ceremony, only when she was named). The model learns of
    # the cue from the scene note beside tool results instead (event_host.scene_note).
    event_cue_context_note: bool = _get_bool("EVENT_CUE_CONTEXT_NOTE", False)
    # A cue-only ceremony ("replies": "cues" in CEREMONY_FILE, app/ceremony.py cue_only): the one live
    # step's window (event_host.live_open, the host asks, she answers live) closes by itself after
    # this long if staff never press "ถัดไป" -- or the mic would stay open through the speeches after it.
    event_live_max_s: float = float(os.getenv("EVENT_LIVE_MAX_S", "180") or 180)
    # The ceremony page's "ตอบสด" (owner 23 Nov: the host may go off-script, app/ceremony.py `adhoc_open`):
    # the same live window, opened by staff at any moment, closes by itself after this long (capped by
    # EVENT_CEREMONY_MAX_S). Shorter than the order's step: an ad-lib exchange is a question or two, and a
    # window forgotten open answers the host's next scripted "Emma ..." live before the cue is pressed --
    # staff press "ตอบสด" again (one tap) when he is still going.
    ceremony_adhoc_max_s: float = float(os.getenv("CEREMONY_ADHOC_MAX_S", "120") or 120)
    # The event venue's lights and curtains, sent by the robot's own server (owner 20 Nov 2026:
    # "เตรียมด้วยนะ หุ่นอาจจะต้องสั่งปิดไฟ ปิดม่านได้ ... อาจจะต้องทำระบบเผื่อไว้"; app/venue_devices.py).
    # What drives the floor-1 lobby's lights and curtains is not known yet: the devices are named in
    # VENUE_DEVICES_FILE (tracked, no secrets), each with an adapter (manual / broadlink / http).
    # Off = no device is in use: the ceremony's device steps are not in its order, the staff page has
    # no lights card, the morning check no row -- the ceremony exactly as before (conftest pins it).
    venue_devices: bool = _get_bool("VENUE_DEVICES", False)
    # A rehearsal without the hardware: a device press answers "mock" and nothing leaves the machine.
    # The morning check calls it NO-GO (on the day a press must send).
    venue_devices_dry_run: bool = _get_bool("VENUE_DEVICES_DRY_RUN", False)
    venue_devices_file: str = os.getenv("VENUE_DEVICES_FILE", "data/events/venue_devices.json").strip()
    # The learned IR/RF frames (scripts/venue_devices.py learn): never the sales room's IR_CODES_FILE.
    venue_codes_file: str = os.getenv("VENUE_CODES_FILE", "data/events/venue_codes.json").strip()
    # The venue's Broadlink hub (an RM4 Pro does IR and RF 433/315 MHz): `scripts/venue_devices.py find`
    # prints these three lines. A fixed IP (a DHCP reservation): there is no rediscovery here.
    venue_broadlink_host: str = _get_token("VENUE_BROADLINK_HOST")
    venue_broadlink_mac: str = _get_token("VENUE_BROADLINK_MAC")
    venue_broadlink_devtype: str = _get_token("VENUE_BROADLINK_DEVTYPE")
    # A webhook / Home Assistant: the base URL and the bearer token live in .env only (the devices file
    # names a method, a path and a body -- never a URL or a secret).
    venue_http_base_url: str = _get_token("VENUE_HTTP_BASE_URL")
    venue_http_token: str = _get_token("VENUE_HTTP_TOKEN")
    # One command's whole budget (the hub's auth retries, an http call and its state read back): past
    # it the press answers "unknown" -- it may have gone out.
    venue_device_timeout_s: float = float(os.getenv("VENUE_DEVICE_TIMEOUT_S", "8") or 8)
    # The launch ceremony's script (CEREMONY_FILE, app/event_script.py; owner
    # 6 Nov: "ส่ง gemini หรือให้ตอบจากสคริปต์ อันไหนดีกว่า วัดดู"): two ways for the LIVE session
    # to answer the host's script questions, measured by scripts/eval_live_qa.py --suite ceremony.
    # Both off = the event prompt and its tools byte for byte as before. Only approved cues ever
    # reach either (event_script.servable()).
    # EVENT_SCRIPT_PROMPT: a call of the ceremony app gets each cue -- the host's line and hers --
    # in its system prompt (event_host.script_block, in the ceremony block only since 9 Nov).
    event_script_prompt: bool = _get_bool("EVENT_SCRIPT_PROMPT", False)
    # EVENT_SCRIPT_TOOL: the `say_script_line(cue)` tool (app/tools/ceremony.py) -- the model
    # names which script question the host asked, the line is played recorded or said word for
    # word (app/event_cues.py). Group `ceremony` is opt-in: TOOL_GROUPS must name it too. The
    # ceremony profile only since 9 Nov (registry.allowed); a cue plays only while the ceremony app is on.
    event_script_tool: bool = _get_bool("EVENT_SCRIPT_TOOL", False)
    # A scene with `roam` walks a list of stops by itself (app/event_roam.py). She goes home under
    # the first figure, comes back at the second; both guesses until the rehearsal has measured
    # the battery over a day. Nobody about for IDLE_DOCK_S sends her home too (0 = never).
    event_roam_dock_battery: float = float(os.getenv("EVENT_ROAM_DOCK_BATTERY", "30") or 30)
    event_roam_resume_battery: float = float(os.getenv("EVENT_ROAM_RESUME_BATTERY", "70") or 70)
    event_roam_idle_dock_s: float = float(os.getenv("EVENT_ROAM_IDLE_DOCK_S", "600") or 0)
    # After the scene's press, before the first leg: her line, staff's hands off the phone.
    event_roam_first_wait_s: float = float(os.getenv("EVENT_ROAM_FIRST_WAIT_S", "15") or 0)
    # The staff page is the walk's dead man's switch: it polls every second,
    # and a walk with no poll for this long is stopped (a phone locked, its
    # Wi-Fi gone in the multimedia room -- CLAUDE.md "จุดอับ").
    event_walk_heartbeat_s: float = float(os.getenv("EVENT_WALK_HEARTBEAT_S", "5") or 5)
    # The same switch while the Emma Ceremony app owns the call (owner 25 Nov ~20:45, after card 1's rehearsal
    # ended "control_lost" at guest 2 on a Wi-Fi gap of over 5 s: "ยืดเป็น 15 วิช่วงพิธี"; ~21:00 "การ์ดเดินต่อเองเมื่อ
    # มือถือหลุด" = inf on the robot: a silent page never stops card 1/3, the E-stop is the stop then). The red stop
    # and the robot's E-stop still stop at once. 0 = the walk's own (EVENT_WALK_HEARTBEAT_S); "inf" = never.
    ceremony_heartbeat_s: float = float(os.getenv("CEREMONY_HEARTBEAT_S", "0") or 0)
    # Below this % a walk is refused unless it goes to the dock (the staff page shows
    # the battery; nothing did before, review 5 Nov). A guess until the rehearsal has
    # measured the battery over an event day (docs/emma-event-rehearsal.md).
    event_walk_min_battery: int = int(os.getenv("EVENT_WALK_MIN_BATTERY", "20") or 20)
    # Driving the robot by hand from the staff phone (app/event_drive.py, client/event-drive.html; owner 26 Nov ~02:30,
    # the night before the launch: "ถ้าระบบรู้ว่ามันมีปัญหาการเดินก็ขึ้นคอนโซลมาเดี๋ยวบังคับ"): hold-to-drive arrows on the
    # staff listener, the board's velocity control capped and gated by the lidar. Off = no page, no endpoint, no
    # `drive` key in the phones' state -- the staff server as before. robot.env turns it on.
    event_drive_console: bool = _get_bool("EVENT_DRIVE_CONSOLE", False)
    # Pictures of every walk (app/walk_frames.py; owner 31 Oct: "ลองให้เดินแล้วดู
    # ภาพประกอบด้วยจะได้ประเมินถูก"): while the robot walks, the head camera's
    # newest frame + the board's pose and lidar every WALK_FRAMES_EVERY_S, to
    # data/robot/walk-frames/<run>/ on the robot. People walk through these
    # pictures: kept WALK_FRAMES_KEEP_DAYS, never committed (data/robot/ is
    # gitignored), capped at WALK_FRAMES_MAX_MB. Off = nothing written.
    walk_frames: bool = _get_bool("WALK_FRAMES", False)
    walk_frames_every_s: float = float(os.getenv("WALK_FRAMES_EVERY_S", "1.0") or 1.0)
    walk_frames_keep_days: int = int(os.getenv("WALK_FRAMES_KEEP_DAYS", "7") or 7)
    walk_frames_max_mb: int = int(os.getenv("WALK_FRAMES_MAX_MB", "400") or 400)


    # --- Provider selection ---
    provider: str = os.getenv("VOICE_PROVIDER", "gemini")  # gemini | openai

    # --- Gemini Live (free tier available) ---
    gemini_api_key: str | None = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.8-live")
    gemini_voice: str = os.getenv("GEMINI_VOICE", "Despina")
    #: Her speaking pace (app/voice_pace.py; the boss's list 29 Nov, item 3: "สามารถปรับความเร็วการพูดของ
    #: Emma"): 0.90 = her voice at 90% of the speed Gemini spoke it, same pitch -- her live answers and the
    #: ceremony's recorded cues, stretched on the server so every clock that follows her voice stays right.
    #: Telling the model to speak slower does not work (27 Oct: 177 -> 181 wpm) and Live has no rate setting.
    #: 1.0 (default) = her voice exactly as it came, nothing computed. 0.80-1.20; anything else clamps/is 1.0.
    #: A pinned take played at another pace is that take stretched: listen to the samples before setting one.
    voice_pace: str = (os.getenv("VOICE_PACE") or "1.0").strip()
    #: Model to use if GEMINI_MODEL cannot be opened. Blank disables it.
    #:
    #: Even a stable model can be unavailable for a key, region, or quota. On
    #: the day that happens the assistant goes silent and the only trace may
    #: be a traceback nobody is watching. A slightly older voice is a much
    #: smaller problem than an assistant that does not answer.
    #:
    #: Only used for errors that say the *model* is unavailable — see
    #: `_model_is_unavailable`. A dropped connection still fails loudly.
    gemini_model_fallback: str = os.getenv(
        "GEMINI_MODEL_FALLBACK", "gemini-2.5-flash-native-audio-preview-12-2025")
    # Adapts the reply's tone to the guest's tone. Native-audio 2.5 only, and
    # needs the v1beta endpoint — ignored automatically on models without it.
    gemini_affective_dialog: bool = _get_bool("GEMINI_AFFECTIVE_DIALOG", False)
    # Lets the model stay quiet when speech clearly isn't aimed at it — useful
    # for a robot standing in a busy gallery. Native-audio 2.5 only.
    gemini_proactive_audio: bool = _get_bool("GEMINI_PROACTIVE_AUDIO", False)

    # Gemini 2.5 native audio enables *dynamic thinking by default*, which
    # adds a noticeable pause before the robot starts talking. A receptionist
    # answering from a fixed fact sheet doesn't need it, so default to 0
    # (off). Raise it if answers start feeling shallow.
    gemini_thinking_budget: int = int(os.getenv("GEMINI_THINKING_BUDGET", "0"))
    # Gemini 3.1 and Gemini 3.8 Extended Thinking use levels. The standard
    # Gemini 3.8 Live model rejects thinking_config, so the provider omits it.
    gemini_thinking_level: str = os.getenv("GEMINI_THINKING_LEVEL", "low")

    # --- OpenAI Realtime (paid) ---
    openai_api_key: str | None = os.getenv("OPENAI_API_KEY")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-realtime-2.1")
    openai_url: str = os.getenv("OPENAI_REALTIME_URL", "wss://api.openai.com/v1/realtime")
    openai_voice: str = os.getenv("OPENAI_VOICE", "marin")
    openai_transcribe_model: str = os.getenv("OPENAI_TRANSCRIBE_MODEL", "gpt-realtime-whisper")

    # --- Turn taking (applies to both, mapped per provider) ---
    # Docs recommend 500-800ms: shorter fragments an utterance at natural
    # pauses and hurts quality; longer just feels sluggish.
    vad_silence_ms: int = int(os.getenv("VAD_SILENCE_MS", "500"))
    vad_prefix_padding_ms: int = int(os.getenv("VAD_PREFIX_PADDING_MS", "300"))
    # Local Silero only: extra head kept while the detector hears speech that
    # the loudness floor or listening focus has not let through yet, so a
    # sentence they admit mid-way arrives whole (app/vad_gate.py; robot log
    # 28 Oct: in the media room a first sentence reached the model as its last word).
    # 0 = the old pre-roll exactly (the sales-room PC); robot.env sets 1500.
    vad_head_hold_ms: int = int(os.getenv("VAD_HEAD_HOLD_MS", "0"))
    # Local Silero only: reject clicks/bumps that resemble speech for one or
    # two frames. Pre-roll preserves the beginning while the detector waits.
    vad_min_speech_ms: int = int(os.getenv("VAD_MIN_SPEECH_MS", "250"))
    # Local Silero only: "speaker focus" for the END of a turn. Once a
    # segment is open, audio quieter than this fraction of the speaker's own
    # recent level counts as silence for the end-of-turn clock (it is still
    # forwarded). Measured 2026-10-08: background talk 14 dB under the
    # speaker kept the turn open until the room went quiet (8 s+ in the
    # test mix; up to the 60 s valve in a busy gallery); 0.30 ends it ~1.5 s
    # after the speaker stops, and split none of 51 real call segments
    # (0.35 split one: the same speaker, 4 dB softer). 0 = off (old chain).
    vad_focus_ratio: float = float(os.getenv("VAD_FOCUS_RATIO", "0.30"))

    # Gemini only. Read these carefully — the names are the opposite of what
    # they sound like:
    #   START LOW = detects the start of speech *less often* (misses quiet
    #               or short utterances entirely — the robot just sits there)
    #   END   LOW = decides speech has ended *less often* (slower replies)
    # HIGH is the API's own default for both and what you almost always want.
    # Do not reach for LOW to fix the robot hearing itself; use HALF_DUPLEX.
    vad_start_sensitivity: str = os.getenv("VAD_START_SENSITIVITY", "HIGH")  # HIGH | LOW
    vad_end_sensitivity: str = os.getenv("VAD_END_SENSITIVITY", "HIGH")      # HIGH | LOW

    # Half-duplex: stop sending microphone audio while the assistant is
    # speaking. Kills barge-in in ordinary modes; the EmmaJoke preview *can*
    # use an acoustic duck-and-check gate to admit a person who talks over
    # her — see ECHO_BARGE below. This is the reliable cure when speaker
    # output feeds back into the mic (laptop speakers, no headphones, no
    # hardware echo cancellation). Prefer headphones or a robot with
    # hardware AEC and leave this off.
    half_duplex: bool = _get_bool("HALF_DUPLEX", False)

    # The EmmaJoke barge-in exception (a page that loaded the acoustic gate
    # may interrupt her mid-sentence). Off by default since 2026-09-30 —
    # the owner tried it for a morning and ordered it out ("เอาพูดแทรกออก"):
    # the duck-and-check made her voice stutter, and being uninterruptible
    # was the lesser evil. The gate code stays; flip this to try it again.
    # Only ever applies to profile=joke + a page advertising echo_barge=1,
    # so the sales-room default is unchanged either way.
    echo_barge: bool = _get_bool("ECHO_BARGE", False)

    # The standing line (owner, 2026-09-30 "ทำเลย" on: ต่อสาย Gemini ค้างไว้
    # เวลาทักจะได้ไว). app/standing.py rings the standby browser whenever no
    # session is live, and session.py holds that summoned line open while it
    # is still virgin (ungreeted, nobody heard) instead of abandoning it at
    # 30s — so a face greeting costs a turn, not a 2-3s dial. A line that
    # HAS been used still dies by the ordinary idle rules: one visitor's
    # words must not sit in the model's context when the next one walks up,
    # and the loop then rings a fresh line. Costs ~nothing while idle only
    # because local VAD never streams silence; do not enable with
    # VAD_MODE=gemini. Off by default — the sales machine keeps wake/button.
    standing_line: bool = _get_bool("STANDING_LINE", False)

    # The mute hold outlives the page (owner, 5 Nov: "ปิดไมค์ แต่เหมือนรีแล้วก็
    # กลับมาพูด"). On: the server keeps it in MIC_HOLD_FILE, through an app
    # restart, a server restart and an Android reboot, until a tap on the mic or
    # the next MIC_HOLD_RESET_HOUR:00 on this machine's clock (app/wake.py).
    # Off (default): the page's sessionStorage, as before.
    mic_hold_persist: bool = _get_bool("MIC_HOLD_PERSIST", False)
    mic_hold_file: str = os.getenv("MIC_HOLD_FILE", "data/robot/mic_hold.json")
    mic_hold_reset_hour: int = int(os.getenv("MIC_HOLD_RESET_HOUR", "6"))
    # Owner, 14 Oct: "ตอน Mute ถ้ากล้องจับหน้าคนได้ จะต้องทักนะ" -- a face still
    # opens a call while muted, with the mic on for the person greeted. False:
    # muted means nothing opens and she greets nobody. Server log of 26-27 Oct:
    # the camera ended 5 of 10 mute spells, 2 of them within ~3 minutes.
    mute_camera_greets: bool = _get_bool("MUTE_CAMERA_GREETS", True)

    # Hold-speech (owner, 2026-09-30 "ทำเลย"): the third road between
    # barge-in (any noise cuts her sentence — rejected the same morning) and
    # plain half-duplex (words spoken while she talks are DROPPED, and
    # people talk over her constantly). With this on, a half-duplex page
    # keeps capturing during her speech, queues what clears the floor below,
    # and sends it the moment her audio finishes — she always finishes her
    # sentence, and the person never has to repeat theirs. The floor is what
    # makes it safe on the robot WITHOUT the duck-and-check that stuttered:
    # her own speaker echo measured ~0.025 peak in the robot's mic
    # (2026-09-14) while real speech lands 0.06+, so 0.04 passes the person
    # and starves the echo. Only meaningful with HALF_DUPLEX on and barge-in
    # off; old pages ignore the flag and keep dropping (safe).
    hold_speech: bool = _get_bool("HOLD_SPEECH", False)
    hold_speech_floor: float = float(os.getenv("HOLD_SPEECH_FLOOR", "0.04"))

    # Who decides when speech starts and ends.
    #   gemini (default) — Google's server-side detection; the mic streams
    #                      upstream continuously, silence included.
    #   local            — Silero VAD on this machine (sherpa-onnx, the wake
    #                      word's own runtime). Gemini's detection is turned
    #                      off and only speech is forwarded, wrapped in
    #                      explicit activity signals. Kills the silence-
    #                      hallucination class (我们走吧 from a quiet room)
    #                      at the source and stops metering silence.
    # Default stays gemini: the gallery must not change hearing behaviour on
    # a pull, and local needs a one-time model fetch.
    vad_mode: str = os.getenv("VAD_MODE", "gemini").strip().lower()
    vad_model: str = os.getenv("VAD_MODEL", "data/wake/silero_vad.onnx")
    #: VAD_MODE=local only — near-field floor. A speech segment opens only
    #: if its trigger chunk reaches this RMS; quieter speech (someone else's
    #: conversation across the room) is treated as silence and never sent.
    #: 0 = off. NOTE the scale depends on the mic chain in front of it:
    #: WakeStream's 0.05-0.2 reference was measured *behind* the MIC_BOOST
    #: compressor; with CALL_MIC_BOOST=1.0 (the pairing this floor wants —
    #: a compressor squeezing far voices up to near level defeats any
    #: loudness floor behind it) the same speech lands several times lower.
    #: Tune from the "vad floor: ... rms=X" log lines, not from theory —
    #: the first guess here was wrong by 3x for exactly this reason.
    vad_min_rms: float = float(os.getenv("VAD_MIN_RMS", "0"))
    #: Which assistant profiles listen FAR instead of near (owner, 2026-09-29:
    #: "แต่ละโหมดฟังเสียงต่างกัน บางโหมดจะต้องฟังเสียงคนด้านหน้า บางโหมด
    #: สามารถฟังได้ไกล" — EmmaJoke and the interpreter far, the sales host near).
    #: Blank = no split: every profile keeps exactly today's chain (MIC_AGC,
    #: VAD_MIN_RMS), so a machine that never asked is unchanged. Set = the
    #: split is real on BOTH ends: a far profile gets browser AGC on and the
    #: VAD_MIN_RMS_FAR floor; every other profile gets AGC OFF and the
    #: VAD_MIN_RMS floor. AGC off is not a side effect — AGC is what let a
    #: near-field call hear the whole room (the robot, 7/15 turns from
    #: somebody else), so a "near" mode that kept it would not be near.
    listen_far_profiles: frozenset = frozenset(
        p.strip().lower() for p in os.getenv("LISTEN_FAR_PROFILES", "").split(",") if p.strip())
    #: The loudness floor for a far-listening call. 0 = none: Silero alone
    #: decides what is speech, and SILENCE_RMS still stands underneath.
    vad_min_rms_far: float = float(os.getenv("VAD_MIN_RMS_FAR", "0"))

    # ---- listening focus: talk to the person in front of the camera ----
    # Owner, 9 Oct 2026: the robot answered people chatting nearby ("เป็นเสียง
    # คนคุยกันปกติ") and asked to talk only with whom it sees, separate
    # voices, and know who is speaking. app/focus.py arbitrates; spec in
    # docs/listening-focus-2026-10-09.md. Every switch is OFF by default:
    # the sales room (no robot camera) must behave byte-identically.
    #: Master switch. Off = none of the focus inputs change what is heard.
    focus_enabled: bool = _get_bool("FOCUS_ENABLED", False)
    #: A speech segment may open only while a face is "engaged": seen within
    #: FOCUS_HOLD_S, at least FOCUS_FACE_MIN_PX wide (a distance proxy), and
    #: turned toward the robot within FOCUS_YAW_MAX_DEG.
    focus_require_face: bool = _get_bool("FOCUS_REQUIRE_FACE", True)
    focus_face_min_px: int = int(os.getenv("FOCUS_FACE_MIN_PX", "90"))
    focus_yaw_max_deg: float = float(os.getenv("FOCUS_YAW_MAX_DEG", "35"))
    focus_hold_s: float = float(os.getenv("FOCUS_HOLD_S", "1.5"))
    #: Rule 2 waivers (13 Oct: on the robot 1,065 segments were denied "no face
    #: in front" to 86 opened; the guest at the chest screen is under the head
    #: camera, or so close the face is lost after a frame). Both 0 = off =
    #: today's rule. CONVERSE_HOLD_S: after a segment opens, a face is not
    #: required for this long (each open renews it). NEAR_RMS: a segment
    #: this loud opens without a face -- room chatter measured 0.02-0.04,
    #: opened segments p50 0.057; tune from focus_* rows, never by guess.
    focus_converse_hold_s: float = float(os.getenv("FOCUS_CONVERSE_HOLD_S", "0"))
    focus_near_rms: float = float(os.getenv("FOCUS_NEAR_RMS", "0"))
    #: Third waiver: a segment opening within this many seconds after her
    #: voice ended (greeting or answer) is the guest's reply -- turn-taking
    #: needs no camera. 0 = off. focus.her_turn_ended has the measurement.
    focus_reply_window_s: float = float(os.getenv("FOCUS_REPLY_WINDOW_S", "0"))
    #: Fourth: while the robot stands at a room's big screen (room_screens.
    #: at_screen -- owner 29 Oct "ผ่อน 'ต้องเห็นหน้า' ตอนหุ่นอยู่หน้าจอใหญ่"),
    #: a voice this loud opens without a face, and the call is not hung up or
    #: denied its follow-up for want of one (focus.at_big_screen). 0 = off =
    #: today's rules everywhere (the sales-room PC); robot.env sets it.
    focus_screen_rms: float = float(os.getenv("FOCUS_SCREEN_RMS", "0"))
    #: Near voices in, far voices out, by the lidar (app/near_voice.py, owner 5 Nov:
    #: "ฟังเสียงคนใกล้ คนไกลออก"). off | shadow (log what it would do, change nothing) |
    #: on. Needs HEAD_FOLLOW and LIDAR_PEOPLE, whose poller it only reads; any failure
    #: = no opinion = the rules above. Off = one setting read per door frame.
    voice_near_door: str = os.getenv("VOICE_NEAR_DOOR", "off")
    #: Somebody within this many metres of the lidar is "at the robot". The replay's
    #: best trade; a person at the chest screen read 0.4-1.5 m on 5 Nov.
    voice_near_m: float = float(os.getenv("VOICE_NEAR_M", "1.5"))
    #: Nobody on the lidar, but a frame this loud: they must be here. Level alone does
    #: not measure distance (the module's table), so only a high bar, as a way out.
    voice_near_loud_rms: float = float(os.getenv("VOICE_NEAR_LOUD_RMS", "0.2"))
    #: After any move the door has no opinion for this long: somebody who was standing
    #: there when she stopped is background until a leg moves (0 of 120 scans).
    voice_near_warm_s: float = float(os.getenv("VOICE_NEAR_WARM_S", "180"))
    #: A camera-summoned call is deaf until its greeting is heard, or this
    #: long if no greeting comes (the face was lost before it was judged).
    #: 13 Oct robot logs: ears opened 9-10 s after the dial on call after
    #: call -- a guest who spoke first was not heard at all in that window.
    summoned_hold_max_s: float = float(os.getenv("SUMMONED_HOLD_MAX_S", "10"))
    #: Tell the model who is speaking each turn ("ผู้พูด: คนที่ 1 / คุณ…").
    focus_speaker_labels: bool = _get_bool("FOCUS_SPEAKER_LABELS", False)
    # ---- engagement: behave like an established reception robot ----
    # Owner, 9 Oct 2026: "ลองปรับให้เหมือนหุ่นต้อนรับอื่นให้ดีที่สุด" (Google
    # Look and Talk, Pepper's engagement modes, Furhat's attention). Every
    # switch is OFF by default and every one needs FOCUS_ENABLED: off, the
    # call path is the focus path above, byte for byte. Spec section
    # "Engagement" in docs/listening-focus-2026-10-09.md.
    #: Look and Talk's "out of the zone, say the name": the wake-word
    #: detector (app/wake.py's model and spellings, its OWN bar below) runs on
    #: the audio of a camera-opened call. Hearing "Emma" opens a window in
    #: which focus rule 2 (a face in front) is waived; rules 3-5 still judge
    #: every face in view. app/call_wake.py has the CPU measurement.
    focus_wake: bool = _get_bool("FOCUS_WAKE", False)
    #: The in-call bar, scaled per spelling exactly like WAKE_THRESHOLD.
    #: Measured 9 Oct on 677 s of real call audio (data/call_debug): 0.10,
    #: 0.12 and 0.15 fire 4 times, 0.20 three -- a stricter bar barely buys
    #: anything there -- while 0.15 already halves the owner's real name
    #: clips caught (4 -> 2 of 60) and 0.25 loses the Thai female fixture.
    focus_wake_threshold: float = float(os.getenv("FOCUS_WAKE_THRESHOLD", "0.10"))
    #: How long after the name an out-of-view voice is heard.
    focus_wake_window_s: float = float(os.getenv("FOCUS_WAKE_WINDOW_S", "10"))
    #: Pepper's BasicAwareness (turn toward a voice), in words: an out-of-view
    #: caller is invited to step in front, once, through events.announce.
    focus_invite: bool = _get_bool("FOCUS_INVITE", False)
    #: At most one invitation per this many seconds per call.
    focus_invite_every_s: float = float(os.getenv("FOCUS_INVITE_EVERY_S", "60"))
    #: Also invite when this many "no face in front" denials in 20 s came
    #: from ONE direction (the array's DOA) -- somebody clearly talking to the
    #: robot from outside the lens without the name. 0 = off: without a
    #: bearing it cannot tell calling from chatting, and with one it still
    #: invites two people chatting side by side. Measure before turning on.
    focus_invite_denied_n: int = int(os.getenv("FOCUS_INVITE_DENIED_N", "0"))
    #: Pepper's engagement modes. semi = today (anybody engaged in front can
    #: speak; rule 5 lets a second customer join). full = once a main person
    #: is established (the session's main speaker, focus._main_person) every
    #: other face or voice is ignored until that person leaves (none of their
    #: face tracks engaged for FOCUS_HOLD_S), then anyone may engage.
    focus_engage_mode: str = os.getenv("FOCUS_ENGAGE_MODE", "semi").strip().lower()
    #: Furhat's attention cue: the robot face's mascot turns its head toward
    #: whoever is speaking (focus.attention), over the call's own socket.
    focus_attention: bool = _get_bool("FOCUS_ATTENTION", False)
    #: Two or more engaged faces and nobody's mouth or voice direction says who
    #: speaks: the attention cue (the mascot's eyes, and the real head with
    #: HEAD_FOLLOW) visits each face in turn, this many seconds each, left to
    #: right -- owner 2 Nov 2026: "ใช้การสบตาหรือหันหน้าไปหาทีละคน". Whoever
    #: speaks still wins at once. 0 = off: the nearest face, as before.
    focus_gaze_visit_s: float = float(os.getenv("FOCUS_GAZE_VISIT_S", "0") or 0)
    # The robot's REAL head follows the same cue (app/head_follow.py; owner
    # 31 Oct: "เวลาคุยอยากให้หุ่นลองหมุนหัวเพื่อหันหน้าไปคุยกับคน ... ก้มหน้าหรือ
    # ขึ้นลง เพื่อจับหน้าคน"). The server says where to look as a PERCENT of the
    # app's own head span (ch7 turn / ch8 tilt, its pulses and hard clamps are
    # the app's -- HeadLook.java); it never holds a pulse. Off by default, and
    # the app's "สั่งท่าทางด้วยเสียง" switch must be on too.
    head_follow: bool = _get_bool("HEAD_FOLLOW", False)
    #: The head locks on the first person it turns to and follows only them,
    #: and goes back to centre once they are gone -- owner 10 Nov: "เวลาหุ่นเห็น
    #: หน้าใครคนแรก อยากให้กล้องแทร็กตามคนนั้น ... พอเขาไปหุ่นก็กลับมาตรงเหมือนเดิม
    #: ไม่ต้องหันไปมาตลอดเวลา" (app/head_follow.py `_first_person`). The mascot's
    #: eyes still follow the attention cue. false = the head follows the cue too,
    #: as before (the nearest face / the visiting round / whoever speaks); the
    #: wider pan deadband (10, head_follow.PAN_DEADBAND_DEG) stays either way.
    head_follow_first: bool = _get_bool("HEAD_FOLLOW_FIRST", True)
    #: The head stays still in a ceremony call (profile `ceremony`, the Emma Ceremony app) -- owner 24 Nov
    #: 2026: "ไม่ต้องให้หุ่นหันหัวไปมาตอนพูดแล้วให้ขยับมือเหมือนที่ทำตอนแรกพอ". head_follow.py then sends
    #: ONE look to centre at the call's start and nothing else (no face lock, lidar/voice turn, look down,
    #: calibration sweep, walk scan). Server side only; other profiles are not touched. Her talking arms
    #: (SPEECH_GESTURES) are a separate switch.
    ceremony_head_still: bool = _get_bool("CEREMONY_HEAD_STILL", False)
    #: WHO that first person may be (owner 12 Nov 2026: "อยากให้หันตามคนที่พูดคนแรก
    #: หรืออยู่ด้านหน้า"). "first" = the first face attention gives -- what the robot
    #: did on 12 Nov: 37 locks, every one on "the biggest face in view", 35 gone within
    #: 10 s (people walking across the 19 deg lens). "speaker" = only a face whose voice
    #: opened her ears (attention's mouth / label / main), a face found where a voice
    #: aimed the head (the look down or the lidar's turn), or one that has stood in the
    #: picture HEAD_FRONT_STAND_S -- the most central first. Nobody else is turned to.
    #: Anything but "speaker" is "first" (the sales room PC and every test).
    head_lock_by: str = os.getenv("HEAD_LOCK_BY", "first").strip().lower()
    head_front_stand_s: float = float(os.getenv("HEAD_FRONT_STAND_S", "2.5") or 2.5)
    #: Degrees the head turns / tilts at 100% -- UNMEASURED (assumes ~10 us per
    #: degree over the app's +-200 us). Read it on the bench: the face's bearing
    #: shift after a look, divided into the percent sent (`head_look` rows).
    head_pan_full_deg: float = float(os.getenv("HEAD_PAN_FULL_DEG", "20") or 20)
    head_tilt_full_deg: float = float(os.getenv("HEAD_TILT_FULL_DEG", "20") or 20)
    #: Measure those two (and their SIGN) on the robot itself before following
    #: anybody: the first call with no data/robot/head_calibration.json sweeps
    #: the head left/right/down and reads how far the head camera's picture
    #: slid (app/head_follow.py). On by default -- a loop whose direction was
    #: never seen turns AWAY from a guest (neither ch7's sign nor the camera's
    #: mirroring has been checked on the robot). false = trust the two numbers above.
    head_calibrate: bool = _get_bool("HEAD_CALIBRATE", True)
    #: On a walk the head sweeps left / down / right / ahead instead of staying
    #: ahead, so the walk pictures see round the robot (owner 4 Nov: "หันตอนเดิน
    #: ไปด้วยไม่ได้หรอ ให้มันสแกนไปด้วยว่ารอบมีอะไร ตำแหน่งถูกไหม"). Needs HEAD_FOLLOW
    #: and an APK whose HeadLook has the walk box (4 Nov); an older one refuses
    #: the turn ("navigating") and the walk stays looking ahead.
    head_walk_scan: bool = _get_bool("HEAD_WALK_SCAN", False)
    #: The head camera as measured on the robot (4 Nov): ~19 deg wide (the
    #: base's own spot turns: 53-55 px a degree of yaw on a 1024 px picture,
    #: board odometry), and left-right mirrored (a left turn slides the picture
    #: left; text reads backwards). For the walk pictures and the map check's
    #: pictures (map_check.lens). The head loop and the face bearings stay in
    #: facewatch.ROBOT_CAMERA_HFOV_DEG's units -- the head sweep is measured in
    #: them. 0 / false = not measured.
    robot_camera_hfov_measured: float = float(os.getenv("ROBOT_CAMERA_HFOV_MEASURED", "0") or 0)
    robot_camera_mirrored: bool = _get_bool("ROBOT_CAMERA_MIRRORED", False)
    #: The lidar's people for the head (app/lidar_people.py; owner 31 Oct
    #: "เช็คเรดาห์ เลเซอร์ และภาพประกอบกัน"): where somebody stands round the
    #: base, for a voice with no face in view (turn toward them, not just look
    #: down), and paired with the camera's faces to measure the camera in the
    #: lidar's true degrees. Reads the board's scan only, and only while
    #: HEAD_FOLLOW is on too; it steers the head only once its pairs agree.
    lidar_people: bool = _get_bool("LIDAR_PEOPLE", False)
    lidar_people_every_s: float = float(os.getenv("LIDAR_PEOPLE_EVERY_S", "0.5") or 0.5)
    #: How far of that span the server may use, percent: the runtime range,
    #: inside the app's hard one. Small to start (the bench widens it).
    #: 4 Nov, measured at the dock (5 % steps, the head camera's picture shift):
    #: the head STOPS going down at ~22-23 % and up at ~16 % -- past that the
    #: servo pushes on a head that no longer moves (the walk scan's 40 % and an
    #: 80 % try both did; 12 Sep ch8 smoked "stuck, not knowing where it was").
    #: Pan ran to 60 % both ways without a stop. So down 18 / up 12, under the
    #: app's own ch8 clamp (HeadLook 1472-1540). Never raise these past the stops.
    head_pan_max: int = int(os.getenv("HEAD_PAN_MAX", "60") or 60)
    head_tilt_down_max: int = int(os.getenv("HEAD_TILT_DOWN_MAX", "18") or 18)
    head_tilt_up_max: int = int(os.getenv("HEAD_TILT_UP_MAX", "12") or 12)
    # Where the head is straight, in pan % of the app's span (owner 25 Nov: "หุ่นมันหันไปซ้ายเยอะกว่าปกติ" -- at the app's
    # centre, ch7 1500, it looks left of the body). Added to every look this server sends (robot_face_link.look), and a
    # centred head in the ceremony is re-sent (the app takes it to its own 1500 after 10 s of no look). 0 = as before.
    head_pan_trim_pct: int = max(-30, min(30, int(os.getenv("HEAD_PAN_TRIM_PCT", "0") or 0)))
    #: A voice AT the robot (rms >= HEAD_SEARCH_RMS) with no face in view: tilt
    #: down this much (percent) to find a guest under the camera -- 12-13 Oct,
    #: 983 of 983 "no face in front" had no face at all while people stood at
    #: the chest screen. 0 = no search. Never past head_tilt_down_max (it was
    #: 30 = into the 4 Nov stop).
    head_search_tilt: int = int(os.getenv("HEAD_SEARCH_TILT", "18") or 0)
    head_search_rms: float = float(os.getenv("HEAD_SEARCH_RMS", "0.06") or 0.06)
    #: ...and only when the lidar has somebody within the head's reach (owner 12 Nov "ทำเลย":
    #: 15:42-16:20 that day, with the GCK mic as her ears, nearly every voice was loud enough --
    #: 39 looks down and back in 37 min, the camera seeing a face in 45 of 5,971 frames, the
    #: lidar's nearest person mostly 60-100 deg off ahead where the head cannot reach). Nobody
    #: in reach = no look down (a `search_skipped` row says where they were). No fresh lidar,
    #: or LIDAR_PEOPLE off = the search as before.
    head_search_needs_lidar: bool = _get_bool("HEAD_SEARCH_NEEDS_LIDAR", False)
    #: That search turns toward the mic array's direction first ("ได้ยินเสียง
    #: คนมาจากทางซ้าย ... ให้หุ่นหันทัก", owner 31 Oct) -- only with the app
    #: owning the array (ARRAY_MIC) and a calibrated DOA (app/doa.py turns
    #: its bearing into the head camera's frame: the array does not turn
    #: with the head). Off: nobody has measured the array's accuracy yet.
    head_follow_doa: bool = _get_bool("HEAD_FOLLOW_DOA", False)
    #: A brief goodbye when the person a camera-opened conversation was with
    #: walks away mid-conversation, then the call ends (the standing line
    #: rings a fresh one). Off: a person reading a brochure loses their face
    #: for seconds too -- tune FOCUS_GOODBYE_AFTER_S from `focus_gap` rows
    #: (written whenever focus is on) before turning it on.
    focus_goodbye: bool = _get_bool("FOCUS_GOODBYE", False)
    focus_goodbye_after_s: float = float(os.getenv("FOCUS_GOODBYE_AFTER_S", "8"))
    #: Active speaker: mouth movement of each face, from facial landmarks on
    #: face crops at ASD_FPS (the robot camera page sends faster while on).
    asd_enabled: bool = _get_bool("ASD_ENABLED", False)
    asd_fps: float = float(os.getenv("ASD_FPS", "15"))
    #: Voice prints per speech segment (sherpa-onnx speaker embedding),
    #: clustered per session only -- never stored across sessions.
    voiceprint_enabled: bool = _get_bool("VOICEPRINT_ENABLED", False)
    voiceprint_model: str = os.getenv("VOICEPRINT_MODEL", "")
    #: One enrolled voice (app/one_voice.py, owner 19 Nov "ให้ไมค์มันจับแค่เสียงคนนั้น"): the profiles
    #: whose calls send speech upstream only when it is the voice recorded on /voice-lock --
    #: sentences judged by voice, short words by loudness (the policy and its risk: one_voice.py).
    #: Empty = off everywhere, the default: every profile byte-identical. Not in robot.env.
    one_voice_profiles: frozenset = frozenset(
        p.strip().lower() for p in os.getenv("ONE_VOICE_PROFILES", "").split(",") if p.strip())
    #: Which print (data/voice-lock/prints/<name>.npz); empty = the only one on file.
    one_voice_name: str = os.getenv("ONE_VOICE_NAME", "")
    one_voice_threshold: float = float(os.getenv("ONE_VOICE_THRESHOLD", "0.50"))
    one_voice_short_db: float = float(os.getenv("ONE_VOICE_SHORT_DB", "8"))
    #: Direction of arrival from the robot's mic array (the face app reads
    #: the 8-channel Bothlent array natively and reports TDOA features).
    doa_enabled: bool = _get_bool("DOA_ENABLED", False)
    #: 28 Nov: the GCK collar receiver over the Bothlent array -- acted on by scripts/emma_server.sh (root, the app's
    #: 30 s watchdog), which powers the array's hub port off while a "GCK" device is plugged in. Read there from the
    #: robot's .env; named here so robot.env's every key stays one this file knows (tests/test_robot_server.py).
    mic_prefer_collar: bool = _get_bool("MIC_PREFER_COLLAR", False)
    #: 28 Nov log review: which USB capture card Android is reading -- the GCK collar receiver or the Bothlent array --
    #: from /proc/asound (app/mic_card.py): into the `mic_device` row, the ceremony page's state, and a warning (never a
    #: refusal) on card 2 when the array is live. Off (default) / no /proc/asound (a PC) = "unknown", nothing changes.
    mic_card_status: bool = _get_bool("MIC_CARD_STATUS", False)
    #: The DOA bearings reach focus (rule 4 "the voice comes from where a face
    #: is", the mascot's eyes, HEAD_FOLLOW_DOA). On = what DOA_ENABLED always
    #: did. Off = the link, the calibration and ARRAY_MIC's audio run and
    #: nothing decides with a direction: the robot test of the array as the
    #: call's ears first, of its direction second (docs/emma-array-mic-2026-11-02.md).
    doa_focus: bool = _get_bool("DOA_FOCUS", True)
    # ---- the array as the conversation's ears (app/array_audio.py) ----
    # Owner, 9 Oct 2026: "คุยได้แบบไม่ติดขัดแม้จะมีคนเยอะ". Every switch below
    # is OFF by default and needs DOA_ENABLED (the link it rides on, and the
    # calibration it steers with): the sales room has no array and must stay
    # byte-identical, doa_ready included.
    #: The robot app beamforms channels 0-3 toward the focus target (the
    #: engaged face that last spoke, else the nearest engaged face) and sends
    #: the mono 16 kHz result up /ws/robot-doa; the robot face's session uses
    #: it instead of the page's mic while it is live, and falls back to the
    #: page the moment it is not (app/array_audio.py). The array has no AEC:
    #: nothing it hears is forwarded while Emma's audio may be playing.
    array_audio: bool = _get_bool("ARRAY_AUDIO", False)
    #: ds = delay-and-sum: cannot hurt the target, but buys little on a ~6 cm
    #: array (synthetic rooms: +0.1..+0.4 dB SIR, +1.0..+1.4 dB SNR).
    #: mvdr = noise covariance learned on hops the target is not talking in:
    #: +5.7..+9.0 dB SIR on a 4-mic circle, +1.2..+1.8 on a line -- and on a
    #: line steered 8-15 degrees wrong the target loses 1-2.6 dB. The real
    #: geometry is unknown: A/B on the robot (app/array_audio.py has steps).
    array_audio_beam: str = os.getenv("ARRAY_AUDIO_BEAM", "ds").strip().lower()
    #: What the array sends with no target (no calibration yet, nobody in
    #: front): mic0 (one raw microphone) or average (the plain mean of four).
    #: mic0 by default: four UNALIGNED mics averaged comb-filter the voice --
    #: log-spectral distance 12-19 dB on the synthetic circle vs 0.2 steered.
    array_audio_unsteered: str = os.getenv("ARRAY_AUDIO_UNSTEERED", "mic0").strip().lower()
    #: Gain on the array stream before it reaches the VAD (its level is not
    #: the page's: no browser chain). Tune from `array_report` rows
    #: (page_rms vs array_rms of the same moments), never from theory.
    array_audio_gain: float = float(os.getenv("ARRAY_AUDIO_GAIN", "1.0"))
    #: Array audio older than this (no chunk arrived) = the stream is not
    #: live: the next page frame goes up instead. 120, not the first 60
    #: (review 10 Oct): "older" is measured when the event loop gets to the
    #: page frame, so ANY loop stall longer than this reads as a dead array
    #: -- the page frames and beam chunks queued during the stall are
    #: processed in socket order, and the page frame first sees a beam clock
    #: that stopped when the loop did. 60 ms is under four 16 ms hops and
    #: well under asyncio's own 100 ms "slow callback" bar; on the robot the
    #: server shares an RK3588 with face, ASD and DOA threads under one GIL.
    #: A false fallback is not lost audio (the page frame goes up at once)
    #: but it splices microphones mid-utterance, holds the page mic until the
    #: next boundary, and puts `fallback` in array_report -- the very count
    #: the robot A/B reads as "the array is flaky". 120 = PAGE_GAP_S, the
    #: tap's bar for "the PAGE stream stopped" on the same loop; the price is
    #: a real death's hole of up to ~140 ms instead of ~80. Not measured on
    #: the robot yet: tune from array_report `max_gap_ms` (the longest chunk
    #: gap the server saw since the last row), never from theory.
    array_audio_stale_ms: int = int(os.getenv("ARRAY_AUDIO_STALE_MS", "120"))
    #: After Emma's audio (the server's own playback clock), the array stays
    #: closed this long. Shorter than the page's own 350 ms echo guard on
    #: purpose: the page reopening is then the moment the array comes back.
    array_audio_echo_tail_s: float = float(os.getenv("ARRAY_AUDIO_ECHO_TAIL_S", "0.25"))
    #: Debug only (channels 4-7 question): with this on, an adb broadcast on
    #: the robot uploads N seconds of the RAW 8-channel capture to
    #: data/array_capture8/ARRAY8-TEST-*.s16le, deleted ARRAY_CAPTURE8_KEEP_MIN
    #: minutes after it was made. Room audio on disk: on only for the test.
    array_capture8: bool = _get_bool("ARRAY_CAPTURE8", False)
    array_capture8_keep_min: float = float(os.getenv("ARRAY_CAPTURE8_KEEP_MIN", "10"))
    #: The app is the array's ONLY owner and the call's audio comes from it
    #: (owner 2 Nov 2026: "ต้องแก้แอปให้ถือไมค์เองและทำเส้นเสียงใหม่";
    #: docs/emma-array-mic-2026-11-02.md). The measured blocker of 10 Oct --
    #: the Bothlent array gives Android ONE capture stream, app first = the
    #: WebView's mic reads exact zeros -- is solved by never opening the page's
    #: mic while the app holds the array: the page sends a SILENT source on its
    #: own clock (half-duplex, echo guard, mute, summoned hold unchanged) and
    #: the tap puts the array's audio in every frame. Needs DOA_ENABLED (the
    #: link) and ARRAY_AUDIO (the stream) as well, and an APK that says
    #: EmmaArrayMic/1; with an older APK the link is refused (doa_off) so it
    #: never takes the array from the page. A dead stream hands the mic back
    #: to the page for the rest of that app run (ARRAY_MIC_DEAF_S). Off.
    array_mic: bool = _get_bool("ARRAY_MIC", False)
    #: The call's frames find the array delivering nothing (no chunk, exact
    #: zeros, the link down, the app not capturing) this long -> the page
    #: takes the mic back (getUserMedia) and keeps it until the app restarts.
    #: 2.0, not the stream's 120 ms staleness: a hand-back is for good, a
    #: loop stall is not a dead array (array_report max_gap_ms says how long
    #: the stalls really are on the robot -- tune from that, not from this).
    array_mic_deaf_s: float = float(os.getenv("ARRAY_MIC_DEAF_S", "2.0"))
    #: At a call's `ready`, wait at most this long for the array to be live
    #: (an app that resumed a moment ago is still opening it). Not live by
    #: then = the page takes the mic for the rest of the app run.
    array_mic_start_wait_s: float = float(os.getenv("ARRAY_MIC_START_WAIT_S", "1.5"))
    #: Light speech enhancement (sherpa-onnx GTCRN, 16 kHz, streaming) on the
    #: call stream before the VAD. Off: measured (scripts/eval_enhance.py) it
    #: rescues Silero in fan/HVAC-type noise but not against other people's
    #: speech -- the robot's problem -- and made babble+noise at 0 dB worse
    #: (app/enhance.py has the numbers). Never together with the page's NS.
    enhance_enabled: bool = _get_bool("ENHANCE_ENABLED", False)
    enhance_model: str = os.getenv("ENHANCE_MODEL", "data/enhance/gtcrn_simple.onnx")
    #: Near-field floor exceptions. Grace preserves a wake word tail while a
    #: session opens; summoned bypass lets a camera-opened conversation hear
    #: a reply from the doorway. A robot intended to hear only nearby people
    #: sets both to 0/false after measuring its own mic.
    vad_floor_grace_s: float = float(os.getenv("VAD_FLOOR_GRACE_S", "3"))
    vad_summoned_bypass: bool = _get_bool("VAD_SUMMONED_BYPASS", True)
    # OpenAI only: semantic_vad waits on whether the sentence sounds finished.
    openai_turn_detection: str = os.getenv("OPENAI_TURN_DETECTION", "semantic_vad")
    openai_vad_eagerness: str = os.getenv("OPENAI_VAD_EAGERNESS", "medium")

    # --- Project identity ---
    # Write this exactly as it should be spoken. The model repeats it aloud,
    # and a vague or lowercased name is one it will happily "correct" into
    # something that sounds similar.
    project_name: str = os.getenv("PROJECT_NAME", "[ชื่อโครงการ]")
    # Optional name for the robot itself, so it can introduce itself the way
    # a receptionist would. Leave blank for a generic introduction.
    robot_name: str = os.getenv("ROBOT_NAME", "")

    # Which languages the assistant may reply in. "auto" (default) lets it
    # answer in whatever language the guest used — Gemini's native-audio
    # models cover ~97 and switch mid-conversation on their own. Restrict
    # with a comma list (e.g. "th,en") if sales staff can only follow up in
    # certain languages; the first entry is the one it opens with.
    reply_languages: str = os.getenv("REPLY_LANGUAGES", "auto")

    # How the *on-screen transcript* picks a language (Gemini only). Separate
    # from what the assistant can speak — the model is speech-to-speech and
    # understands the guest's audio directly, so this only affects captions
    # and can never stop the robot replying in some language.
    #
    # These are hints, not a whitelist: detection still runs, biased toward
    # what's listed. Left on "auto" the recogniser guessed English for Thai
    # speech and romanised it — the guest's own words came back as "ao rummy".
    # Thai leads because the gallery is in Thailand; en/zh follow because
    # those are the walk-ins. Add codes for others (ru-RU, ja-JP, ko-KR) if
    # their captions come out wrong; the reply language is unaffected either
    # way. "auto" restores full detection.
    transcribe_languages: str = os.getenv("TRANSCRIBE_LANGUAGES", "th-TH,en-US,zh-CN")

    # `SMART` removes filler/repeated false starts, applies light cleanup and
    # resolves an inline self-correction before the automatic transcript is
    # shown. It remains a separate ASR result, not the native-audio model's
    # private interpretation of the sound. `VERBATIM` keeps every hesitation
    # when an operator needs the raw recogniser output for diagnosis.
    transcribe_mode: str = os.getenv("TRANSCRIBE_MODE", "SMART").strip().upper()

    # Opt-in. The recogniser puts spaces between Thai words ("เอา ทุก คน
    # เลย"); Thai isn't written that way. Turning this on collapses a space
    # whenever both sides are Thai, so "โครงการ Embassy World" is safe.
    #
    # Off by default because it cannot tell word-spacing from the spaces Thai
    # legitimately uses at clause boundaries, and removes those too:
    # "ขอโทษค่ะ ยังไม่มีข้อมูลราคา" -> "ขอโทษค่ะยังไม่มีข้อมูลราคา". Fixing
    # the language hints (TRANSCRIBE_LANGUAGES) addresses the root cause;
    # reach for this only if word-spacing survives that.
    thai_spacing: bool = os.getenv("THAI_SPACING", "false").lower() == "true"

    # --- slide search ---
    # Semantic (embedding) search over the slide library, alongside BM25.
    # This is what lets a question find a slide that doesn't share its words:
    # สระว่ายน้ำ -> "SKY POOL", or a Chinese guest's 游泳池 -> anything at all.
    # Uses the same GEMINI_API_KEY; the 144 slides are embedded once and
    # cached, so the running cost is one short embedding per lookup. Turn off
    # to run purely lexically.
    search_semantic: bool = os.getenv("SEARCH_SEMANTIC", "true").lower() != "false"
    # Cosine similarity thresholds. Unlike BM25 these are absolute (0–1), so
    # a fixed number means something. Defaults are conservative starting
    # points — run scripts/eval_search.py against your own deck to see where
    # the gap between related and unrelated actually falls, then set these.
    search_min_similarity: float = float(os.getenv("SEARCH_MIN_SIMILARITY", "0.653"))
    search_show_similarity: float = float(os.getenv("SEARCH_SHOW_SIMILARITY", "0.68"))
    # Local sentence-transformer cosine scores live on a different scale from
    # Gemini embeddings.  Keeping separate defaults prevents switching to the
    # offline backend from silently rejecting otherwise good multilingual hits.
    search_local_min_similarity: float = float(
        os.getenv("SEARCH_LOCAL_MIN_SIMILARITY", "0.389")
    )
    search_local_show_similarity: float = float(
        os.getenv("SEARCH_LOCAL_SHOW_SIMILARITY", "0.46")
    )
    search_local_min_coverage: float = float(
        os.getenv("SEARCH_LOCAL_MIN_COVERAGE", "0.34")
    )
    project_knowledge_file: str = os.getenv(
        "PROJECT_KNOWLEDGE_FILE", str(source_path("project_vocabulary", ACTIVE_PROJECT_ID))
    )
    # Optional cross-encoder second stage. Empty keeps startup light; set this
    # after benchmarking the target robot's CPU/RAM.
    search_reranker_model: str = os.getenv("SEARCH_RERANKER_MODEL", "")
    search_reranker_candidates: int = int(os.getenv("SEARCH_RERANKER_CANDIDATES", "8"))

    # --- Offline fallback (docs/emma-offline-mode.md, 26 Oct 2026) -------------
    # Owner: "what should Emma do when the internet is bad? ... build an
    # emergency backup." Off = nothing below is read: no probe runs, no model
    # loads, no provider is swapped -- the sales-room PC and the robot without
    # the switch behave byte-for-byte as before (snapshots + conftest pin).
    #: Switch. On: app/net_health.py probes Google every NET_PROBE_S and the
    #: session can open app/providers/offline.py instead of Gemini (approved
    #: fixed lines + approved story lines, pre-rendered audio, local ASR).
    offline_fallback: bool = _get_bool("OFFLINE_FALLBACK", False)
    #: The opening ceremony through an outage (app/ceremony_offline.py, 26 Nov; owner "อยากให้ถึงวันจริง
    #: สามารถรันทุกอย่างได้เองและดี"). On: the Emma Ceremony app's face call (profile `ceremony`, the robot
    #: face, Gemini) does not END when Gemini cannot be reached -- a failed dial or a dropped call whose
    #: rejoins failed puts the offline voice under the SAME call (staff-pressed recordings only: deaf,
    #: no answers, no captions), so the ceremony stays claimed and every press, walk, card, debut, screen
    #: and light keeps working; Gemini comes back in place at a quiet moment. Its own switch, not an
    #: OFFLINE_FALLBACK value: that one also changes every other profile's calls (offline-first dials,
    #: a listening backup that answers, the call ended when the link is back). Off = nothing of it is
    #: read and every call, the ceremony's too, is exactly what it was. robot.env only (ROBOT_ENV_ONLY).
    ceremony_offline_keep: bool = _get_bool("CEREMONY_OFFLINE_KEEP", False)
    #: The staff pages' "เน็ต" lamp (owner 10 Nov: "วิธีทำเน็ตไม่หลุด ... วันงานคนน่าจะต้องเยอะมาก"):
    #: the same probe of Google's Live host (app/net_health.py) every NET_PROBE_S. Shown on the pages; the
    #: decisions it feeds: the offline voice and the dial back-off (OFFLINE_FALLBACK), and -- since 26 Nov --
    #: CEREMONY_OFFLINE_KEEP's Keeper, which goes offline on it and dials back only once it passes (so its
    #: timeout, NET_PROBE_TIMEOUT_S, is a decision too). Before it, a dropped internet looked like Emma going quiet.
    net_status: bool = _get_bool("NET_STATUS", False)
    #: Seconds between background probes (DNS + TCP + TLS to the Live API
    #: host, no API call, no quota). 0 = no background probe.
    net_probe_s: float = float(os.getenv("NET_PROBE_S", "15"))
    #: One probe's whole budget, DNS included. The robot's resolver gives each
    #: server 2 s (scripts/robot_dns.py), so 3 s sees the first answer.
    net_probe_timeout_s: float = float(os.getenv("NET_PROBE_TIMEOUT_S", "3"))
    #: Where scripts/fetch_offline_models.py puts the two ASR models (gitignored).
    offline_asr_dir: str = os.getenv("OFFLINE_ASR_DIR", "data/offline/asr")
    #: Threads per ASR decode. The robot's four big cores are shared with the
    #: greeter and the WebView 3D face (models research, 26 Oct): 1.
    offline_asr_threads: int = int(os.getenv("OFFLINE_ASR_THREADS", "1"))
    #: Pre-rendered clips + index.json (scripts/render_offline_voice.py; gitignored).
    offline_voice_dir: str = os.getenv("OFFLINE_VOICE_DIR", "data/offline/voice")
    #: The one TTS model every clip is rendered with (render script only: the
    #: runtime reads the model from the index, so a clip is never played in
    #: another model's voice). gemini-3.8-flash-tts: Thai supported, the
    #: research's pick; the cache key carries model + GEMINI_VOICE + text.
    offline_voice_model: str = os.getenv("OFFLINE_VOICE_MODEL", "gemini-3.8-flash-tts")

    def __post_init__(self) -> None:
        # Before the condo-only checks below, which return early for every
        # other profile — the robot face runs `joke`, and the boot rule must
        # hold there most of all.
        self._apply_body_nav_boot_rules()
        if self.assistant_profile != "condo":
            return
        identity = project_identity(self.project_id)
        if self.project_name != identity["display_name"]:
            raise ValueError("PROJECT_NAME does not match PROJECT_ID")
        if self.inventory_project != identity["inventory_slug"]:
            raise ValueError("INVENTORY_PROJECT does not match PROJECT_ID")

    def _apply_body_nav_boot_rules(self) -> None:
        """Normalise the two mode switches and force the nav panel off
        while routes are off, loudly.

        The panel with the old chassis planner still live is two navigation
        systems on one set of wheels (design §2h, safety review #3). A
        warning and a forced `off`, not a refusal to boot: the
        `warn_if_open_to_the_network` precedent — a showroom that will not
        start twenty minutes before opening is worse than one that starts
        loudly with the risky part switched off. A typo reads as `off`, the
        same rule as an unknown profile reading as condo.
        """
        import logging

        log = logging.getLogger("condo_voice.config")
        notes: list[str] = []
        voice = (self.robot_nav_voice or "").strip().lower()
        if voice not in NAV_VOICE_MODES:
            notes.append("ROBOT_NAV_VOICE=%r is not off/unlocked/on — using off" % voice)
            voice = "off"
        self.robot_nav_voice = voice
        panel = (self.robot_nav_panel or "").strip().lower()
        if panel not in NAV_PANEL_MODES:
            notes.append("ROBOT_NAV_PANEL=%r is not off/pin/open — using off" % panel)
            panel = "off"
        if panel != "off" and not self.robot_nav_routes_enabled:
            notes.append(
                "SAFETY: ROBOT_NAV_PANEL=%s FORCED OFF because "
                "ROBOT_NAV_ROUTES_ENABLED=false — taps through the panel while "
                "the chassis planner still takes moves would be two navigation "
                "systems on one set of wheels. Turn routes on to use the panel."
                % panel)
            panel = "off"
        self.robot_nav_panel = panel
        self.nav_boot_warnings = notes
        for line in notes:
            log.warning(line)

    def nav_panel_mode(self) -> str:
        """The นำทาง slot's mode as it may be used *now*.

        The boot rule above runs once, on .env values; a value set later (a
        test, a console) would skip it. Every reader goes through here, so
        "panel on while routes off" cannot happen at runtime either.
        """
        panel = (self.robot_nav_panel or "").strip().lower()
        if panel not in NAV_PANEL_MODES or not self.robot_nav_routes_enabled:
            return "off"
        return panel

    def nav_voice_mode(self) -> str:
        """`ROBOT_NAV_VOICE` as it may be used now; anything else is `off`."""
        voice = (self.robot_nav_voice or "").strip().lower()
        return voice if voice in NAV_VOICE_MODES else "off"

    def api_key_for(self, provider: str | None = None) -> str | None:
        return self.gemini_api_key if (provider or self.provider) == "gemini" else self.openai_api_key

    def enabled_tool_groups(self) -> set[str] | None:
        """None means "all groups"; a set restricts to those named.

        With TOOL_GROUPS blank, the profile decides the default. Emma gets
        `smarthome` only: slides, documents, knowledge and the Astronaut
        robot are gallery equipment, and a tool the model can see is a tool
        it will eventually call — Emma with `start_presentation` would
        narrate a condo deck in the owner's living room. An explicit
        TOOL_GROUPS still wins, so trying tools out on either profile stays
        a one-line .env change.
        """
        if not self.tools_enabled:
            return set()
        groups = {g.strip() for g in self.tool_groups.split(",") if g.strip()}
        base: set[str] | None
        if groups:
            base = groups
        elif self.assistant_profile == "emma":
            base = {"smarthome", "reminders", "memory", "mydocs",
                    "websearch", "computer"}
        elif self.assistant_profile == "translator":
            # An interpreter has one job. A tool the model can see is a tool
            # it will eventually call — mid-translation.
            base = set()
        else:
            base = None
        if self.multi_session:
            # Decided here and nowhere else, because everything reads this
            # method — load_tools, the boot warnings, the prompt suffixes,
            # the reminder rearm hook. A second decision point is how the
            # config-vs-gate drift bug happens.
            if base is None:
                return set(MULTI_SESSION_DEFAULT)
            return base & MULTI_SESSION_SAFE
        return base


settings = Settings()

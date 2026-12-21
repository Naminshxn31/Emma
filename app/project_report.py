"""The project report as an approved customer source (owner, 12 Oct 2026).

"ข้อมูลพวกนี้อนุมัติให้หุ่นตอบได้ จะมีแค่เรื่องราคาห้องเท่านั้นที่ห้ามพูด" -- the
report built from the owner's `data embassyworld.zip` (6 Oct) may answer guests:
parking, sizes, heights, materials, the things the approved facts never
carried. Live, the same day, four such questions ("ที่จอดรถกี่คัน", "สระยาว
เท่าไหร่", "ฟิตเนสใหญ่แค่ไหน", "ตึกสูงเท่าไหร่") were all handed to the sales
team while the report had every answer -- because the whole document library
is closed to the sales profile (mydocs has no per-document approval).

So this is not "open the library". It is one folder, opened by an approval
manifest the knowledge policy evaluates like any other source
(`data/projects/<project>/sales/project_report_approval.json`):

* the six approval fields, checked by `evaluate_claim` -- deny by default;
* an allow-list of chapter files, each pinned by sha256: a report edited
  after the approval is not approved, so a changed file drops out until
  somebody approves it again (the unit-plan rule: bytes that still hash);
* chapters that are not customer facts stay out (method notes, the pricing
  and sales-status chapters, the source-conflict notes, the unit appendix);
* lines carrying money never leave the server -- room prices are the one
  thing the owner kept closed, and a chunk about room types can sit next to
  a price table. Cut at the source, like UNITS_SHOW_PRICE: a field never
  sent cannot be read out;
* lines naming what the owner overruled the same morning (Thermal Galaxy,
  Rooftop, Utapao's 40-60 minutes -- the facts carry 30) are cut too, in
  English AND Thai ("สวนบนดาดฟ้า"...), and a heading that names one takes
  its whole section with it (`clean`).

Built once, in the background warm-up (`search_condo_info("warm up")` at
startup): tokenising ~2 MB of Thai inside a tool call would blow its budget.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
from pathlib import Path

from app.config import ACTIVE_PROJECT_ID, settings

ROOT = Path(__file__).resolve().parent.parent

logger = logging.getLogger("condo_voice.project_report")

#: Results per question, and the judging floor (mydocs' numbers).
MAX_RESULTS = 2
MIN_COVERAGE = 0.5
#: How many BM25 neighbours coverage gets to judge.
POOL = 40

#: A line with money in it: room prices are the one thing that stays closed.
_MONEY = re.compile(r"บาท|ล้าน|THB|฿|baht|million|ราคา\S*\s*\d|price", re.IGNORECASE)
#: ...and a price said without a figure, and the sales board (audit 27 Oct:
#: "ห้องฝั่งสวนสาธารณะอยู่ตึกไหน" was answered with which buildings cost more,
#: "How many units are sold?" with the 30 Sep sold/available count -- the
#: owner: room prices stay closed, and never the rooms left, 12 Oct). Its
#: "ขายไปแล้วประมาณหนึ่งในสาม" came back in the live check of that fix: the
#: "should I hurry" answer says it with ไป. "ขายหมด" stays: the shops sold out
#: sits on the line that counts the 1,066 units, and the developer's sold-out
#: projects are his record, not this board.
#: ...and a building's price level said as a reach (15.5.4, the sales team's
#: words per building: "A และ F ... ราคาเข้าถึงง่าย เหมาะลูกค้าไทยงบไม่สูง" --
#: the row C/D's "แพงกว่า" went from on 27 Oct; robot 6 Nov "แล้วอยู่ตึกไหนดี"
#: brings this chunk back first). Measured on the served report: two lines,
#: that row and 14_units' "Studio ... ราคาเข้าถึงง่าย ... ผลตอบแทนค่าเช่า".
_PRICE_TALK = re.compile(r"ราคา(?:สูง|ต่ำ|แพง|ถูก|ไม่แพง|เข้าถึง)|งบไม่สูง|แพงกว่า|ถูกกว่า|more expensive|cheaper|"
                         r"ขาย(?:ไป)?แล้ว|ขาย\s*\**\s*\d+\s*\**\s*ว่าง|ยังว่าง|ว่าง\s*\**\s*\d+\s*\**\s*(?:ห้อง|ยูนิต)|\d[\d,]*\**\s+(?:units?\s+)?sold\b|available out of",
                         re.IGNORECASE)

_lock = threading.Lock()
_index: dict | None = None


def manifest_path(project_id: str | None = None) -> Path:
    return Path(ROOT) / "data" / "projects" / (project_id or ACTIVE_PROJECT_ID) / "sales" / \
        "project_report_approval.json"


def load_manifest(path: Path | None = None) -> dict | None:
    try:
        data = json.loads((path or manifest_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def approved(manifest: dict | None) -> bool:
    if not manifest:
        return False
    from app.knowledge_policy import evaluate_claim

    decision = evaluate_claim(manifest, settings.project_id)
    if not decision.allowed:
        logger.info("project report not usable: %s", decision.trace())
    return decision.allowed


_HEADING = re.compile(r"\s{0,3}(#{1,6})\s")
#: The old two-bedroom balcony (owner 28 Oct: cut the "2.8–3.8 m" lines --
#: 23.5, from his 22 Oct review, has the balcony read off the architect's
#: plans; the robot said "3.8 m" on 15 and 27 Oct). deny_terms cut the lines
#: that are only the balcony. Two lines carry it inside the two-bedroom
#: answer (148 units, sizes, buildings): cut whole, "How big is a two
#: bedroom unit?" lost its answer and the passage search handed back the
#: one-bedroom one (measured 28 Oct) -- so there the clause goes, the rest
#: stays. Runs before the deny check, so those two lines no longer match it.
_OLD_BALCONY = re.compile(
    r"\s*(?:และ)?ระเบียง(?:ยาว|กว้าง)ประมาณ\s*2\.8\s*[–-]\s*3\.8\s*เมตร"
    r"(?:\s*กว้างประมาณ\s*1\.37\s*[–-]\s*1\.40\s*เมตร)?(?:\s*\(ตามบทที่ 14:[^)]*\))?")
#: The corner premium at the end of "ห้องมุมดีกว่าห้องธรรมดาอย่างไร" (19.8). Whole, the line went
#: with its money, and with it the report's own "เอกสารไม่ได้ระบุว่าห้องมุมดีกว่าในเชิงแสงหรือลม
#: จึงไม่รับประกัน": live 8 Dec, "ห้องมุมดีกว่าห้องธรรมดายังไง" got "ได้รับแสงธรรมชาติและระบายอากาศได้
#: ดีกว่า" -- the very claim the report refuses. Only that clause goes (the premium is the sales
#: team's, like every price); the money gate still reads what is left.
#: The 217 answer ends in the writer's note to the bot, "ใช้ตัวเลข 217 ตอบลูกค้า เพราะเป็นห้องที่ระบบ
#: ราคาบวกราคาเพิ่ม" -- the premium again, without the figure (review 8 Dec: _PRICE_TALK refuses
#: "แพงกว่า" for the same reason): it goes too, the count and the split by building stay.
_CORNER_PREMIUM = re.compile(r"\s*(?:และราคาบวกเพิ่ม\s*100,000\s*บาท"
                             r"|ใช้ตัวเลข\s*217\s*ตอบลูกค้า\s*เพราะเป็นห้องที่ระบบราคาบวกราคาเพิ่ม)(?=\s*$)")
#: ...and its "the documents do not say" said the guest's way, the way clean() turns "ยังไม่มีข้อมูล"
#: into "ยังไม่สรุป" (owner 12 Oct: never sound as if she has no information) -- live 8 Dec, 3 of 3
#: answers said "เอกสารไม่ได้ระบุว่าห้องมุมดีกว่าในเชิงแสงหรือลม". Same meaning: not guaranteed.
_CORNER_NO_PROMISE = ("เอกสารไม่ได้ระบุว่าห้องมุมดีกว่าในเชิงแสงหรือลม จึงไม่รับประกัน",
                      "ห้องมุมไม่ได้รับประกันว่าแสงหรือลมจะดีกว่า")


def clean(text: str, deny_terms: list[str], state: dict | None = None) -> str:
    """Drop every line that carries money or a term the owner overruled --
    and, when a HEADING names an overruled thing, its whole section (up to
    the next heading of the same or a higher level).

    Line by line alone kept the wrong half (review 12 Oct): "## 12.12
    สวนบนดาดฟ้า และ Eco System Quality Dashboard" survived while the line
    under it saying the Rooftop Garden is in no landscape drawing was cut,
    and Emma turned the heading into "บนดาดฟ้ามีสวนลอยฟ้า...". Under "### 5.5.1
    สนามบินอู่ตะเภา" the bullets "≈ 41 กม. (≈ 55 นาที)" and "ให้ตอบ 40–60
    นาที" never name the airport, so they passed -- the very figure the owner
    overruled. `state` carries an open section across the chunks of one file
    (a section can span chunks)."""
    state = state if state is not None else {}
    keep = []
    # A FAQ question whose answer this cut leaves behind goes with it (8 Dec): "ห้องมุม" got a
    # passage of two bare questions, "**ถาม:** ห้องมุมดีกว่าห้องธรรมดาอย่างไร" / "**ถาม:**
    # ห้องมุมยังเหลือกี่ห้อง" (their answers carry the corner premium and the sold count) --
    # 111 of 1,521 questions measured got a passage with one. A question with no answer says
    # only that the report knows something she may not say.
    asked = None                                  # keep's index of a question still waiting for its answer
    orphan = False                                # the question before was cut: its answer goes too
    for line in text.splitlines():
        line = _CORNER_PREMIUM.sub("", _OLD_BALCONY.sub("", line))
        heading = _HEADING.match(line)
        level = len(heading.group(1)) if heading else 0
        denied = any(term and term.lower() in line.lower() for term in deny_terms)
        answer = _FAQ_A.match(line.strip()) is not None
        question = _FAQ_Q.match(line.strip()) is not None
        skip = state.get("skip_level")
        if skip and level and level <= skip:
            state["skip_level"] = skip = None      # the next section of that rank: open again
        if skip:
            continue
        if denied or _MONEY.search(line) or _PRICE_TALK.search(line) or (answer and orphan):
            if denied and level:
                state["skip_level"] = level
            if answer and asked is not None:
                keep[asked] = None
            if answer or question or level:
                asked = None
            if question or answer or level:
                orphan = question               # a cut prose line between them keeps it (review 8 Dec)
            continue
        if question:
            asked = len(keep)
        elif answer or level:
            asked = None
        if question or answer or level:
            orphan = False
        keep.append(line)
    keep = [line for line in keep if line is not None]
    # Owner 12 Oct: never "ไม่มีข้อมูล" to a guest. The report says it about
    # what is not settled yet ("ยังไม่มีข้อมูลความสูงเพดานสำเร็จรูป") and the
    # model repeats the report's words -- same meaning, the guest-facing word.
    # And the concept caveat the owner banned (10 Oct) is cut here as it is
    # from facts, slides and search results: report passages never went
    # through that door, and 22 of its 299 FAQ answers carry it (21 Oct --
    # "the co-working space is still not designed" on a tapped picture).
    from app.tools.retrieval import strip_concept_caveat

    text = "\n".join(strip_concept_caveat(line) for line in keep)
    return text.strip().replace("ยังไม่มีข้อมูล", "ยังไม่สรุป").replace(*_CORNER_NO_PROMISE)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build(manifest: dict) -> dict:
    from app.tools.mydocs import _chunks
    from app.tools.retrieval import BM25, content_tokens, robust_tokens, tokenize

    folder = Path(ROOT) / str(manifest.get("folder") or "")
    deny = [str(t) for t in manifest.get("deny_terms") or []]
    chunks: list[dict] = []
    faq: list[dict] = []
    skipped = []
    for name, pin in sorted((manifest.get("files") or {}).items()):
        path = folder / name
        try:
            if not path.is_file() or _sha256(path) != pin:
                skipped.append(name)
                continue
        except OSError:
            skipped.append(name)
            continue
        state: dict = {}                        # an overruled section may span chunks
        for chunk in _chunks(path, name):
            text = clean(chunk["text"], deny, state)
            if len(text) >= 40:
                chunks.append({"file": name, "text": text})
        faq.extend(_faq_pairs(path.read_text(encoding="utf-8"), name, deny))
    faq.extend(_faq_aliases(manifest, faq, deny))
    if skipped:
        logger.warning("project report: %d chapter(s) not served (missing or changed since "
                       "the approval): %s", len(skipped), ", ".join(skipped))
    bm25 = BM25([content_tokens(robust_tokens(c["text"])) for c in chunks])
    words = [set(content_tokens(tokenize(c["text"]))) for c in chunks]
    faq_words = [set(content_tokens(tokenize(_focus(f["q"])))) for f in faq]
    # Word rarity over the report's OWN questions: the English (FAQ_ALIASES)
    # are more questions to match, not a new calibration -- counted in, they
    # made "developer" common and "Who is the developer?", the FAQ's own
    # question word for word, fell under FAQ_MIN_INFORMATION (measured 20 Oct).
    own = [ws for ws, f in zip(faq_words, faq) if not f.get("alias")]
    df: dict[str, int] = {}
    for ws in own:
        for w in ws:
            df[w] = df.get(w, 0) + 1
    faq_idf = {w: math.log((len(own) + 1) / (n + 0.5)) for w, n in df.items()}
    # Worked out once here, not again in every search (11 Dec, robot: the FAQ's
    # share of a search was ~30 ms of Python): which questions hold a word,
    # what each one names, and the questions as written.
    holds: dict[str, list[int]] = {}
    for i, ws in enumerate(faq_words):
        for w in ws:
            holds.setdefault(w, []).append(i)
    exact: dict[str, list[int]] = {}
    for i, f in enumerate(faq):
        exact.setdefault(_as_asked(f["q"]), []).append(i)
    logger.info("project report indexed: %d chunk(s) from %d chapter(s), %d FAQ question(s)",
                len(chunks), len({c["file"] for c in chunks}), len(faq))
    return {"key": _index_key(manifest),
            "chunks": chunks, "bm25": bm25, "words": words,
            "faq": faq, "faq_words": faq_words, "faq_idf": faq_idf, "faq_own": len(own),
            "faq_holds": holds, "faq_named": [_named(f["q"]) for f in faq],
            # a question two ANSWERS are written under says nothing about which
            "faq_exact": {k: ix[0] for k, ix in exact.items()
                          if k and len({faq[i]["a"] for i in ix}) == 1},
            "faq_semantic": _faq_semantic(manifest, faq)}


#: The report answers its own questions (19_faq.md: **ถาม:** / **ตอบ:**, and
#: **Q:** / **A:** in its English part). Measured 12 Oct, offline over all 316
#: of them: the chunk search handed Emma the answer for 234; "เพดานห้องสูง
#: เท่าไร" found nothing because the report says ความสูงเพดาน, "1-Bedroom
#: ขนาดเท่าไร" because it says 1 ห้องนอน, and live "สองห้องนอนมีกี่ห้องน้ำ" went
#: to the sales team while chapter 14 says two. The guest's question is now
#: matched to the report's question -- by meaning (the same local model the
#: slide search uses) and by its words -- and the report's own answer comes
#: back, cleaned like every other passage.
#: English for the FAQ's Thai questions (robot 20 Oct): an English guest
#: question shares no WORD with a Thai FAQ question, so its coverage was 0
#: and only meaning >= FAQ_SURE_SIMILARITY could match -- "how high is the
#: ceiling" found "เพดานห้องสูงเท่าไร" at 0.845 and was dropped, while wrong
#: pairs sat right beside it ("start construction" -> "จะสร้างเสร็จเมื่อไร"
#: 0.839), so the bar could not come down. Each English question is tied to
#: its Thai question by exact text and brings back THAT question's approved
#: answer -- the file holds no answer text. A Thai question edited in the
#: report no longer matches, and its English drops out (logged).
FAQ_ALIASES = "project_report_faq_en.json"


def _alias_path(manifest: dict) -> Path:
    return manifest_path(manifest.get("project_id")).with_name(FAQ_ALIASES)


def _index_key(manifest: dict) -> str:
    """The manifest and the English questions: a change to either rebuilds."""
    path = _alias_path(manifest)
    try:
        aliases = _sha256(path) if path.is_file() else ""
    except OSError:
        aliases = ""
    return json.dumps(manifest, sort_keys=True, ensure_ascii=False) + "|" + aliases


def _faq_aliases(manifest: dict, faq: list[dict], deny: list[str]) -> list[dict]:
    path = _alias_path(manifest)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("project report FAQ: %s unreadable -- Thai questions only", path.name)
        return []
    pairs = {(f["file"], f["q"]): f for f in faq}
    chapter = data.get("chapter")
    out, stale = [], 0
    for item in data.get("aliases") or []:
        pair = (pairs.get((item.get("chapter") or chapter, item.get("th")))
                if isinstance(item, dict) else None)
        if pair is None:
            stale += 1
            continue
        # "en": the question in English. "ask" (11 Dec): other ways guests put
        # it, any language -- "มี EV Charger กี่ตัว" for "มีที่ชาร์จรถไฟฟ้า (EV)
        # ไหม มีกี่หัว...". Both only point at the report's own question.
        asks = item.get("ask") or []
        for at, text in enumerate((item.get("en") or []) + asks):
            if (isinstance(text, str) and text.strip()
                    and not any(t and t.lower() in text.lower() for t in deny)):
                out.append({"file": pair["file"], "q": text.strip(), "a": pair["a"],
                            # FAQ_ASK_COVERAGE (_faq_hits)
                            "ask": at >= len(item.get("en") or []),
                            # the Thai ones serve Thai questions too, and one in
                            # another script only its own (_faq_hits)
                            "alias": "th" if _THAI_CHAR.search(text)
                            else "other" if _OTHER_SCRIPT.search(text) else "en"})
    if stale:
        logger.warning("project report FAQ: %d English question(s) in %s name a Thai question the "
                       "served report no longer has -- left out", stale, path.name)
    return out


_FAQ_Q = re.compile(r"^\*\*(?:ถาม|Q):\*\*\s*(.+?)\s*$")
_FAQ_A = re.compile(r"^\*\*(?:ตอบ|A):\*\*\s*(.+?)\s*$")


def _faq_pairs(text: str, name: str, deny: list[str]) -> list[dict]:
    pairs, question, state = [], None, {}
    for raw in text.splitlines():
        line = raw.rstrip()
        if _HEADING.match(line):
            clean(line, deny, state)             # an overruled heading closes its section's answers
            question = None
            continue
        m = _FAQ_Q.match(line)
        if m:
            question = m.group(1)
            continue
        m = _FAQ_A.match(line)
        if m and question:
            answer = clean(m.group(1), deny, dict(state))
            if state.get("skip_level") is None and len(answer) >= 20 \
                    and not any(t and t.lower() in question.lower() for t in deny):
                pairs.append({"file": name, "q": question, "a": answer})
            question = None
    return pairs


def _faq_semantic(manifest: dict, faq: list[dict]):
    """The FAQ questions' embeddings, cached beside the manifest; None when no
    embedding model is available (the word match still works)."""
    if not faq:
        return None
    try:
        from app.tools.retrieval import SemanticIndex, choose_provider, fingerprint_of

        if choose_provider() == "off":
            return None
        index = SemanticIndex(manifest_path(manifest.get("project_id")).with_name("faq_embeddings.npz"))
        texts = [meaning_text(f["q"]) for f in faq]
        fingerprint = fingerprint_of(texts)
        if not index.load(fingerprint):
            index.build(texts, fingerprint)
        return index
    except Exception:
        logger.warning("project report FAQ: no embeddings, matching by words only", exc_info=True)
        return None


def _get_index(manifest: dict) -> dict:
    global _index
    key = _index_key(manifest)
    with _lock:
        if _index is None or _index["key"] != key:
            _index = _build(manifest)
        return _index


#: Every page of this report is about this project, so its name decides
#: nothing -- and it decided everything: live 12 Oct, "โครงการ Embassy World
#: ห่างจาก Terminal 21 กี่กิโลเมตร" ranked the address FAQ (dense in
#: "Embassy World ... ห่าง ... กิโลเมตร") over the travel table holding
#: "Terminal 21 Pattaya | 7.2 | 11.2 | 12". Dropped before ranking and judging.
#: Not the sister projects' names (robot 6 Nov 09:06): "Embassy Life" lost its
#: "Embassy" and was searched as the word "life" -- Biogenesis "life from
#: life" and "WEALTH IS A LIFE STYLE" came back, and a question the scope rule
#: calls the project's own ("โครงการอื่นของผู้พัฒนา") got the off-topic refusal,
#: while the FAQ answers "Embassy One และ Embassy Life คืออะไร".
_PROJECT_NAME = re.compile(r"(?i)\bembassy\s*world\b|\bembassy\b(?!\s*(?:life|one)\b)"
                           # the tone mark before the lookahead: "ซี่?(?!ไลฟ์)" backtracked off ่
                           # and stripped "เอ็มบาสซี" out of "เอ็มบาสซี่ไลฟ์" (review 6 Nov)
                           r"|เอ็มบาสซี่?\s*เวิลด์|เอ็มบาสซี(?!่?\s*(?:ไลฟ์|วัน))่?|โครงการนี้|โครงการ")
#: The guest's word -> the report's word (the report says พันธุ์ไม้; "โครงการ
#: มีพืชชนิดอะไรบ้าง" found nothing with 34 names in the appendix).
_SYNONYMS = {"พืช": "พันธุ์ไม้ ต้นไม้", "ต้นไม้": "พันธุ์ไม้", "plants": "พันธุ์ไม้", "trees": "พันธุ์ไม้",
             # the travel table names places in English ("Central Pattaya | 5.5 | 9.9")
             "เซ็นทรัล": "Central", "เทอร์มินอล": "Terminal", "วอล์คกิ้งสตรีท": "Walking Street",
             "วอล์กกิ้งสตรีท": "Walking Street", "สุวรรณภูมิ": "Suvarnabhumi", "ดอนเมือง": "Don Mueang",
             "โรงพยาบาล": "Hospital", "ห้าง": "Central Terminal",
             # the report names the types "Studio / 1-Bedroom / 2-Bedroom"; live 12 Oct
             # "สองห้องนอนมีกี่ห้องน้ำ" got the 1-Bedroom and Studio FAQ instead
             "สองห้องนอน": "2-Bedroom 2 ห้องนอน", "2 ห้องนอน": "2-Bedroom",
             "หนึ่งห้องนอน": "1-Bedroom 1 ห้องนอน", "1 ห้องนอน": "1-Bedroom", "ห้องนอนเดียว": "1-Bedroom",
             "สตูดิโอ": "Studio", "two bedroom": "2-Bedroom", "one bedroom": "1-Bedroom",
             # the travel chapters head their tables in Thai (4.9.7 ร้านอาหารและคาเฟ่,
             # หมวด ท่องเที่ยว); robot 20 Oct "nearest restaurant" got the convenience
             # stores and the beach, "tourist attraction" the banks -- both to the sales team
             "restaurant": "ร้านอาหาร", "cafe": "คาเฟ่", "tourist": "ท่องเที่ยว",
             "attraction": "ท่องเที่ยว", "sightseeing": "ท่องเที่ยว"}


#: The project's whole name only -- not `_PROJECT_NAME`'s bare "embassy" (the
#: Embassy AI app) or โครงการ (the words the meaning needs).
_WHOLE_NAME = re.compile(r"(?i)\bembassy\s*world\b|เอ็มบาสซี่?\s*เวิลด์")
_SISTER_NAME = re.compile(r"(?i)\bembassy\s*(?:life|one)\b|เอ็มบาสซี่?\s*(?:ไลฟ์|วัน)")
_OTHER_SCRIPT = re.compile(r"[^\W\d_a-zA-Z\u0e00-\u0e7f\u00c0-\u024f]")


def meaning_text(text: str) -> str:
    """The text whose MEANING is compared, question and FAQ alike: the project's
    name said as "the project".

    Every question here is about this project, so its name decides nothing --
    and it decided (robot 10 Dec): "When is Embassy World finishing completion
    date?" sat nearest "What is Embassy World?" (0.76), found no answer and went
    to the sales team, while a Thai guest the same day got the date; "Who is the
    developer of this project?" was closer to "...the contractor of this
    project?" (0.85) than to "...the developer of Embassy World?" and got the
    contractor's answer. `_focus` has always dropped it from the WORDS.
    A question that names a sister project keeps every name: there it is the
    point. Other scripts are left alone (no English word in a Chinese sentence)."""
    text = " ".join((text or "").split())
    if not _WHOLE_NAME.search(text) or _SISTER_NAME.search(text):
        return re.sub(r"(?i)\bthis project\b", "the project", text)
    if _THAI_CHAR.search(text):
        text = _WHOLE_NAME.sub(" โครงการ ", text)
        return re.sub(r"(?:โครงการ\s*(?:นี้)?\s*)+โครงการ", "โครงการ", " ".join(text.split()))
    if _OTHER_SCRIPT.search(text):
        return text
    text = re.sub(r"\s+(?=[?!.,;:'’])", "", " ".join(_WHOLE_NAME.sub(" the project ", text).split()))
    text = re.sub(r"(?i)\b(?:(?:the|this|our|your)\s+)+(?=the project\b)", "", text)
    text = re.sub(r"(?i)\bthe project(?:\s+project)+\b", "the project", text)
    return re.sub(r"(?i)\bthis project\b", "the project", text)


#: A question as a guest may repeat it: letters and digits only.
_NOT_WORDS = re.compile(r"[^\w\u0e00-\u0e7f]+")
_POLITE_END = re.compile(r"(?:นะ)?(?:คะ|ค่ะ|ครับ|คับ)$")


def _as_asked(text: str) -> str:
    return _POLITE_END.sub("", _NOT_WORDS.sub("", meaning_text(text).lower()))


def _focus(query: str) -> str:
    q = _PROJECT_NAME.sub(" ", query or "")
    extra = [v for k, v in _SYNONYMS.items() if k in q.lower()]
    q = " ".join([q] + extra).strip()
    return q or (query or "")


def _variants(query: str) -> list[tuple[list[str], tuple[str, ...]]]:
    """The question's words to judge coverage on: the guest's own, and --
    when a synonym applies -- the same question in the report's words, which
    counts only where the report's own English name is in the passage.

    A synonym is an ALTERNATIVE, not one more word to find. Added to the
    question (`_focus`, still what BM25 ranks on) it made the bar stricter:
    "สองห้องนอนมีกี่ห้องน้ำ" needed สอง AND 2-Bedroom in one passage, the
    table that answers it ("มีกี่ห้องน้ำ / แอร์ | 2 ห้องน้ำ") says only
    2-Bedroom, and the 1-Bedroom FAQ won (live 12 Oct). And the digit is not a
    content word, so "bedroom" alone would have let every 1-Bedroom passage
    through: the name ("2-bedroom", Latin -- matched as text, never Thai) must
    be there."""
    from app.tools.retrieval import content_tokens, tokenize

    q = _PROJECT_NAME.sub(" ", query or "")
    low = q.lower()
    out = [(content_tokens(tokenize(q)), ())]
    found = [(k, v) for k, v in sorted(_SYNONYMS.items(), key=lambda kv: -len(kv[0])) if k in low]
    if found:
        names = []
        for k, v in found:
            if k not in low:
                continue                  # inside a longer key already replaced
            low = low.replace(k, " " + v + " ")
            head = v.split()[0].lower()
            if head.isascii():
                names.append(head)
        out.append((content_tokens(tokenize(low)), tuple(names)))
    return out


def search(query: str) -> list[dict]:
    """Approved report passages for `query`, best first; [] when the report
    is not approved, missing, or has nothing close enough."""
    manifest = load_manifest()
    if not approved(manifest):
        return []
    from app.tools.mydocs import _coverage
    from app.tools.retrieval import content_tokens, robust_tokens, tokenize

    index = _get_index(manifest)
    if not index["chunks"] and not index.get("faq"):
        return []
    hits = _faq_hits(index, query, manifest)
    if not index["chunks"]:
        for h in hits:
            h.pop("a_text", None)
        return hits
    variants = _variants(query)
    query = _focus(query)
    scores = index["bm25"].scores(content_tokens(robust_tokens(query)))
    # BM25 over n-grams finds the neighbourhood; whole-word coverage decides
    # inside it. Live 12 Oct: the address FAQ scored 120 on "ห่าง ... กิโลเมตร"
    # n-grams at coverage 0.5, the travel table holding the Terminal 21 row
    # 20 at coverage 0.75 -- ranked by score alone the wrong page won.
    pool = [i for i in sorted(range(len(scores)), key=lambda i: -scores[i])[:POOL] if scores[i] > 0]

    def coverage(i: int) -> float:
        text = index["chunks"][i]["text"].lower()
        return max((_coverage(words, index["words"][i]) for words, names in variants
                    if all(n in text for n in names)), default=0.0)

    judged = [(round(coverage(i), 2), scores[i], i) for i in pool]
    passages = []
    for coverage, _score, i in sorted(judged, key=lambda t: (-t[0], -t[1])):
        if coverage < MIN_COVERAGE:
            break
        text = index["chunks"][i]["text"]
        if any(h["a_text"] in text for h in hits if h.get("a_text")):
            continue                              # the passage the FAQ answer already came from
        passages.append({"source_id": manifest.get("source_id"), "file": index["chunks"][i]["file"],
                         "text": text})
        if len(passages) >= MAX_RESULTS:
            break
    for h in hits:
        h.pop("a_text", None)
    return hits + passages


#: Calibrated 12 Oct on the local MiniLM against the 230 guest-style questions
#: of data/eval/qa_live_scenarios.json, eyeballing every match above 0.72, plus
#: off-topic questions (the highest, "ไปเชียงใหม่ยังไง" -> "ไปกรุงเทพฯ ใช้เวลา
#: เท่าไร", scored 0.71). Meaning alone is not precise for short Thai room
#: questions: "มีแบบห้องอะไรบ้าง" -> "ห้องมีเฟอร์นิเจอร์ให้ไหม" at 0.84, "ขอดูรูป
#: ห้องหน่อย" -> "ดูห้องตัวอย่างได้เมื่อไร" at 0.89. So the match also needs the
#: guest's DISTINCTIVE words (idf-weighted over the FAQ questions, as a share
#: of the rarest word's weight) in the FAQ question, and enough of them: "ห้อง"
#: alone (0.26) or "ยูนิต" alone (0.75) carries no question to match -- the
#: facts in the prompt answer those. With
#: these numbers: 34 accepted, 0 of the 20 known-wrong pairs. Cost, measured:
#: "สูงกี่เมตร", "โครงการอยู่ตรงไหน", "Where is the sauna?" no longer match by
#: FAQ (the passage search and the facts still answer them).
FAQ_MIN_SIMILARITY = 0.78
FAQ_MIN_WEIGHTED_COVERAGE = 0.5
FAQ_SURE_SIMILARITY = 0.92
FAQ_MIN_INFORMATION = 0.78
FAQ_MIN_QUESTIONS_FOR_RARITY = 30
#: Without an embedding model (words only): a stricter word bar.
FAQ_WORDS_ONLY_COVERAGE = 0.75
FAQ_MAX = 1
_THAI_CHAR = re.compile(r"[\u0e00-\u0e7f]")
#: Spoken fillers carry no question but counted as rare words the FAQ
#: lacks: "Okay, how high is the ceiling..." lost a fifth of its word cover
#: to "okay" (robot 20 Oct).
_FAQ_FILLERS = frozenset({"okay", "ok", "so", "well", "um", "uh", "hmm", "let", "let's", "lets",
                          "actually", "just"})
#: An "ask" phrasing (FAQ_ALIASES) is a guest's few words -- "parking", "สระลึก
#: เท่าไหร่" -- and by meaning it sits as near to every question that adds one
#: deciding word: review 11 Dec, "สระเด็กลึกเท่าไหร่" (0.89) took the MAIN pool's
#: 1.30 m, "Is there visitor parking?" (0.88) the car count over the report's
#: own visitor answer. So it speaks by meaning only when the question holds no
#: word its answer's questions lack. (Not Chinese or Japanese ones: what
#: `tokenize` makes of those is pairs of characters, not words.)
FAQ_ASK_COVERAGE = 0.999
#: The room types a question names. Two FAQ questions about different types
#: sit a word apart ("How big is a one bedroom unit?" / "... two bedroom
#: unit?") and their meaning scores alike -- 28 Oct: once the old balcony
#: line took the two-bedroom answer out (deny_terms), the two-bedroom question
#: matched the ONE-bedroom answer. A FAQ question naming types the guest's
#: question does not name is not its answer; either side naming none, or one
#: in common, the rest of the matcher decides as before.
_UNIT_TYPES = (
    ("studio", re.compile(r"studio|สตูดิโอ", re.IGNORECASE)),
    ("1br", re.compile(r"\b(?:one|1)[\s-]*bed(?:room)?s?\b|\b1\s*br\b|1\s*ห้องนอน|หนึ่งห้องนอน|ห้องนอนเดียว",
                       re.IGNORECASE)),
    ("2br", re.compile(r"\b(?:two|2)[\s-]*bed(?:room)?s?\b|\b2\s*br\b|2\s*ห้องนอน|สองห้องนอน", re.IGNORECASE)),
    ("3br", re.compile(r"\b(?:three|3)[\s-]*bed(?:room)?s?\b|3\s*ห้องนอน|สามห้องนอน", re.IGNORECASE)),
)


#: The same for WHO a question is about -- "Who is the developer of this
#: project?" got the contractor's answer (10 Dec measurement), "ใครเป็นผู้พัฒนา"
#: the architect's: one word apart in a sentence about the same thing.
_ROLES = (
    ("developer", re.compile(r"developer|ผู้พัฒนา|开发商|застройщик", re.IGNORECASE)),
    ("contractor", re.compile(r"contractor|รับเหมา|承包商|подрядчик", re.IGNORECASE)),
    ("designer", re.compile(r"architect|\bdesigner|\bdesigned\b|who designs|สถาปนิก|ผู้ออกแบบ|ใครออกแบบ|设计师|архитектор",
                            re.IGNORECASE)),
)
#: ...and for construction: when it starts is not when it is done ("when will
#: construction start" got the completion date).
_PHASES = (
    ("start", re.compile(r"\b(?:start|begin)\w*\s+(?:the\s+)?(?:construct|build)\w*|"
                         r"\b(?:construction|building)\s+(?:\w+\s+)?(?:start|begin|began)|"
                         r"เริ่ม(?:การ|งาน)?(?:ก่อ)?สร้าง", re.IGNORECASE)),
    ("finish", re.compile(r"finish|complet|เสร็จ", re.IGNORECASE)),
)
_KINDS = (_UNIT_TYPES, _ROLES, _PHASES)


def _unit_types(text: str) -> frozenset:
    return frozenset(name for name, pattern in _UNIT_TYPES if pattern.search(text or ""))


def _named(text: str) -> tuple:
    """What a question names, kind by kind (`_KINDS`)."""
    return tuple(frozenset(name for name, pattern in kind if pattern.search(text or "")) for kind in _KINDS)


def _another(asked: tuple, named: tuple) -> bool:
    """A FAQ question naming, in one kind, only what the guest did not."""
    return any(a and n and not (a & n) for a, n in zip(asked, named))


def _faq_bars(semantic) -> tuple[float, float]:
    """The meaning bars (with the word bar, alone) for the index's model.
    FAQ_MIN_SIMILARITY / FAQ_SURE_SIMILARITY are MiniLM's (12 Oct); another
    local model brings its own measured pair (retrieval.LOCAL_BARS -- bge-m3
    int8 0.83 / 0.85, 9 Dec: 125 right 6 wrong over 644 judged questions,
    where MiniLM at 0.78 / 0.92 was 121 right 11 wrong)."""
    if getattr(semantic, "provider", "") == "local":
        from app.tools.retrieval import local_bars

        bars = local_bars()
        if bars is not None:
            return bars["faq_min"], bars["faq_sure"]
    return FAQ_MIN_SIMILARITY, FAQ_SURE_SIMILARITY


def _faq_hits(index: dict, query: str, manifest: dict) -> list[dict]:
    """The report's own answer when the guest asks one of its questions."""
    faq = index.get("faq") or []
    if not faq:
        return []
    from app.tools.retrieval import content_tokens, tokenize

    # The question as the report (or its other ways of asking) has it, word for
    # word, is that question: nothing to weigh, nothing to embed.
    own_question = (index.get("faq_exact") or {}).get(_as_asked(query))
    if own_question is not None:
        return [_faq_hit(faq[own_question], manifest)]
    idf = index.get("faq_idf") or {}
    # ("ลึกแค่ไหนคะ" splits into ไห + นคะ, two words no question has: the polite
    # end comes off first)
    plain = _POLITE_END.sub("", " ".join((query or "").split()).rstrip(" ?!.,"))
    words = set(content_tokens(tokenize(_focus(plain)))) - _FAQ_FILLERS
    # A word the FAQ never uses still counts as information the FAQ lacks.
    # As a share of the rarest word's weight, so the bar does not move with
    # the number of questions (calibrated on 301).
    own = index.get("faq_own", len(faq))
    rarest = math.log((own + 1) / 0.5)
    weight = {w: idf.get(w, math.log(own + 1)) / rarest for w in words}
    information = sum(weight.values())
    # Word rarity means something only over many questions: with a handful,
    # every word is "rare" or "common" by accident (a 1-question FAQ weighed
    # "เพดาน" like "ห้อง"). Below that the meaning + coverage bars decide alone.
    if own >= FAQ_MIN_QUESTIONS_FOR_RARITY and information < FAQ_MIN_INFORMATION:
        return []
    if "faq_holds" in index:
        found: dict[int, list[float]] = {}
        for w in words:                      # the order the sum below always added in
            for i in index["faq_holds"].get(w, ()):
                found.setdefault(i, []).append(weight[w])
        covs = [0.0] * len(faq)
        for i, parts in found.items():
            covs[i] = sum(parts) / information
    else:
        covs = [sum(weight[w] for w in words if w in target) / information for target in index["faq_words"]]
    sims = None
    semantic = index.get("faq_semantic")
    if semantic is not None:
        try:
            sims = semantic.similarities(meaning_text(query))
        except Exception:
            logger.warning("project report FAQ: query embedding failed", exc_info=True)
    # One question in several phrasings (FAQ_ALIASES) is judged as one: its
    # best meaning and its best word cover, each from whichever phrasing has
    # it. Judged phrasing by phrasing, the top one decided alone -- "Why is
    # it called Biogenesis?" ranked the Thai original first (0.919, words
    # 0.26) and failed, while its English phrasing (words 1.0) was never
    # looked at. A question with no English is judged exactly as before.
    # The English phrasings are for guests who do not ask in Thai: a Thai
    # question is judged on the Thai ones alone, exactly as before -- with
    # the English meaning in the mix "ภาพ facility ใต้ดินเป็นของจริงไหม" took
    # the ground-floor answer (measured 20 Oct over 876 questions).
    thai = bool(_THAI_CHAR.search(query or ""))
    other_script = bool(_OTHER_SCRIPT.search(query or ""))
    asked = _named(query)
    names = index.get("faq_named") or [_named(f["q"]) for f in faq]
    groups: dict[str, list[int]] = {}
    for i, f in enumerate(faq):
        if thai and f.get("alias") and f["alias"] != "th":
            continue
        # The question goes back with its answer: "How many parking space are
        # there?" came back headed 停车场有多少个车位？ (11 Dec) -- a Chinese line
        # in an English call's result.
        if f.get("alias") == "other" and not other_script:
            continue
        if any(asked) and _another(asked, names[i]):
            continue
        groups.setdefault(f["a"], []).append(i)
    min_sim, sure_sim = _faq_bars(semantic)
    if own < FAQ_MIN_QUESTIONS_FOR_RARITY:
        # A FAQ too small for word rarity has no information gate, and that
        # gate is what keeps bge-m3's known wrong pair out ("ใครเป็นผู้พัฒนา"
        # -> "ใครเป็นผู้ออกแบบ" at 0.90, over its 0.85): meaning alone needs
        # MiniLM's stricter bar there (review 9 Dec). MiniLM: unchanged.
        sure_sim = max(sure_sim, FAQ_SURE_SIMILARITY)
    scored = []
    for members in groups.values():
        if sims is not None:
            cov = max(covs[i] for i in members)
            if cov < FAQ_ASK_COVERAGE:
                members = [i for i in members if not (faq[i].get("ask") and faq[i].get("alias") != "other")]
                if not members:
                    continue
            top = max(members, key=lambda i: float(sims[i]))
            sim = float(sims[top])
            ok = (sim >= min_sim and cov >= FAQ_MIN_WEIGHTED_COVERAGE) or sim >= sure_sim
            scored.append((sim, top, ok))
        else:
            top = max(members, key=lambda i: covs[i])
            scored.append((covs[top], top, covs[top] >= FAQ_WORDS_ONLY_COVERAGE))
    scored.sort(key=lambda t: -t[0])
    hits = []
    for _rank, i, ok in scored[:1]:
        if not ok:
            continue
        hits.append(_faq_hit(faq[i], manifest))
        if len(hits) >= FAQ_MAX:
            break
    return hits


def _faq_hit(f: dict, manifest: dict) -> dict:
    return {"source_id": manifest.get("source_id"), "file": f["file"],
            "text": "ถาม: %s\nตอบ: %s" % (f["q"], f["a"]), "a_text": f["a"][:120]}


def faq(query: str) -> list[dict]:
    """Only the report's own answer to `query` -- the strict FAQ matcher, no
    passages (the guest's words beside the model's query, knowledge.py)."""
    manifest = load_manifest()
    if not approved(manifest):
        return []
    index = _get_index(manifest)
    hits = _faq_hits(index, query, manifest)
    for h in hits:
        h.pop("a_text", None)
    return hits


def reset() -> None:
    global _index
    with _lock:
        _index = None

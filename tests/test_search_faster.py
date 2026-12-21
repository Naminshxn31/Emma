"""
Faster and more accurate lookups (owner 11 Dec 2026: "เวลาต่อการค้นหนึ่งครั้ง
ทำให้ไวและแม่นกว่านี้ได้ไหม").

Faster: the vectors a search wants are started before it asks for them
(EMBED_AHEAD), and a verified floor-plan picture is kept on the machine's own
disk (PLAN_PICTURE_CACHE). More accurate: the project's name no longer decides
which FAQ question is nearest, a question that names another role or phase is
not an answer, and the report's own question word for word is that question.
"""
import hashlib
import json
import random
import threading
import time

import httpx
import pytest

from app import plan_copies, project_report
from app.config import settings
from app.tools import retrieval, units

# ------------------------------------------------------------------ BM25 ----


def _bm25_as_it_was(bm, query_tokens):
    """`BM25.scores` before the posting lists (9 Dec), word for word."""
    out = [0.0] * bm.n
    for token in set(query_tokens):
        idf = bm.idf.get(token)
        if idf is None:
            continue
        for i, counts in enumerate(bm.freqs):
            f = counts.get(token)
            if not f:
                continue
            norm = 1 - retrieval.BM25_B + retrieval.BM25_B * (bm.lengths[i] / (bm.avg_length or 1))
            out[i] += idf * (f * (retrieval.BM25_K1 + 1)) / (f + retrieval.BM25_K1 * norm)
    return out


def test_the_posting_lists_score_every_document_as_before():
    rng = random.Random(1211)
    vocabulary = ["w%d" % i for i in range(60)]
    docs = [[rng.choice(vocabulary) for _ in range(rng.randint(0, 40))] for _ in range(200)]
    bm = retrieval.BM25(docs)
    for _ in range(200):
        query = [rng.choice(vocabulary + ["never seen"]) for _ in range(rng.randint(0, 8))]
        assert bm.scores(query) == _bm25_as_it_was(bm, query)      # the same floats, not nearly
    assert retrieval.BM25([]).scores(["a"]) == []


# -------------------------------------------------- what is being compared ----


@pytest.mark.parametrize("said, meant", [
    ("Who is the developer of Embassy World?", "Who is the developer of the project?"),
    ("Who is the developer of this project?", "Who is the developer of the project?"),
    ("who is the developer of the Embassy World project", "who is the developer of the project"),
    ("Embassy World อยู่ตรงไหน", "โครงการ อยู่ตรงไหน"),
    ("โครงการ Embassy World อยู่ตรงไหน", "โครงการ อยู่ตรงไหน"),
    ("โครงการเอ็มบาสซี่เวิลด์อยู่ตรงไหน", "โครงการ อยู่ตรงไหน"),
    # a sister project's name IS the question
    ("What is Embassy Life, next to Embassy World?", "What is Embassy Life, next to Embassy World?"),
    ("Embassy One", "Embassy One"),
    # no English word into another language's sentence
    ("Embassy World 在哪里？", "Embassy World 在哪里？"),
    ("ฟิตเนสเปิดกี่โมง", "ฟิตเนสเปิดกี่โมง"),
    ("", ""),
])
def test_the_projects_name_is_said_as_the_project(said, meant):
    assert project_report.meaning_text(said) == meant


def _faq_files(tmp_path, monkeypatch, pairs, aliases=()):
    folder = tmp_path / "report"
    folder.mkdir()
    chapter = folder / "19_faq.md"
    chapter.write_text("\n".join("**ถาม:** %s\n**ตอบ:** %s\n" % p for p in pairs), encoding="utf-8")
    manifest = tmp_path / "approval.json"
    manifest.write_text(json.dumps({
        "project_id": "embassy_world", "source_id": "project_report", "approval_status": "approved",
        "approved_by": "tester", "approved_at": "2026-10-12T09:00:00+07:00",
        "effective_at": "2026-10-12T09:00:00+07:00", "disclosure_scope": "customer",
        "content_state": "completed", "folder": str(folder), "deny_terms": [],
        "files": {"19_faq.md": hashlib.sha256(chapter.read_bytes()).hexdigest()}}), encoding="utf-8")
    manifest.with_name(project_report.FAQ_ALIASES).write_text(
        json.dumps({"chapter": "19_faq.md", "aliases": list(aliases)}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(project_report, "manifest_path", lambda project_id=None: manifest)
    project_report.reset()
    if not project_report.approved(project_report.load_manifest()):
        pytest.fail("the test's own manifest is not an approved one")


PAIRS = [("โครงการมีที่จอดรถกี่คัน", "ชั้นใต้ดินมีช่องจอดรถยนต์ประมาณ 224 ช่อง ตามแบบผังล่าสุด"),
         ("สระหลักยาวเท่าไร", "สระหลักของโครงการยาว 155 เมตร ตามรายการทางการ"),
         ("ใครเป็นผู้พัฒนาโครงการ", "กลุ่มผู้พัฒนาคือ Empire Group ตามเอกสารของโครงการ")]


@pytest.fixture
def faq(tmp_path, monkeypatch):
    _faq_files(tmp_path, monkeypatch, PAIRS, [
        {"th": "โครงการมีที่จอดรถกี่คัน", "en": ["How many parking spaces are there?"],
         "ask": ["ที่จอดรถพอไหม", "parking"]},
        {"th": "ใครเป็นผู้พัฒนาโครงการ", "en": ["Who is the developer of Embassy World?"]}])
    yield
    project_report.reset()


class _NoVectors:
    provider = "local"

    def similarities(self, _text):
        raise AssertionError("a question the report asks word for word needs no vector")


@pytest.mark.parametrize("asked, answer", [
    ("สระหลักยาวเท่าไร", "155"),
    ("สระหลักยาวเท่าไรคะ", "155"),
    ("สระหลัก ยาวเท่าไร ครับ", "155"),
    ("parking", "224"),                                   # one word: under every other bar
    ("ที่จอดรถพอไหมคะ", "224"),
    ("who is the developer of this project", "Empire"),   # the alias says "of Embassy World"
])
def test_the_reports_own_question_is_answered_without_a_vector(faq, asked, answer):
    index = project_report._get_index(project_report.load_manifest())
    index["faq_semantic"] = _NoVectors()
    hits = project_report.faq(asked)
    assert hits and answer in hits[0]["text"]


def test_a_question_written_under_two_answers_is_not_settled_by_its_words(tmp_path, monkeypatch):
    _faq_files(tmp_path, monkeypatch, PAIRS, [
        {"th": "โครงการมีที่จอดรถกี่คัน", "ask": ["how big"]},
        {"th": "สระหลักยาวเท่าไร", "ask": ["how big"]}])
    index = project_report._get_index(project_report.load_manifest())
    assert project_report._as_asked("how big") not in index["faq_exact"]
    project_report.reset()


def test_the_projects_names_alone_is_nobodys_question(faq):
    assert "" not in project_report._get_index(project_report.load_manifest())["faq_exact"]
    assert project_report.faq("???") == []


@pytest.mark.parametrize("asked, faq_question, another", [
    ("Who is the developer of this project?", "Who is the contractor of this project?", True),
    ("ใครเป็นผู้พัฒนา", "ใครเป็นผู้ออกแบบโครงการ", True),
    ("When will construction start?", "When will construction be finished?", True),
    ("เริ่มก่อสร้างเมื่อไร", "โครงการจะสร้างเสร็จเมื่อไร", True),
    ("How big is the studio?", "How big is the 2-bedroom?", True),
    # naming nothing, or the same thing, is not another
    ("Who is the developer?", "Who is the developer of Embassy World?", False),
    ("What is the completion date?", "When will construction be finished?", False),
    ("Where is the project?", "Who is the contractor of this project?", False),
    ("ใครสร้างโครงการนี้", "ใครเป็นผู้พัฒนาโครงการ Embassy World", False),
])
def test_a_question_about_another_role_or_phase_is_not_the_answer(asked, faq_question, another):
    assert project_report._another(project_report._named(asked), project_report._named(faq_question)) is another


class _Vectors:
    """Every FAQ question equally near, but the one told to be nearest."""
    provider = "local"

    def __init__(self, faq, nearest):
        self.values = [0.99 if f["q"] == nearest else 0.1 for f in faq]

    def similarities(self, _text):
        return self.values


def test_an_english_phrasing_serves_no_thai_question_and_a_thai_one_does(faq):
    index = project_report._get_index(project_report.load_manifest())
    index["faq_semantic"] = _Vectors(index["faq"], "How many parking spaces are there?")
    assert project_report.faq("จอดรถได้ทั้งหมดเท่าไหร่กัน") == []
    index["faq_semantic"] = _Vectors(index["faq"], "ที่จอดรถพอไหม")
    hits = project_report.faq("ที่จอดรถมีเท่าไหร่คะ")
    assert hits and "224" in hits[0]["text"]


NEIGHBOURS = [("สระหลักยาวเท่าไร", "สระลึกเท่าไหร่", "สระลึกแค่ไหนคะ", "สระเด็กลึกเท่าไหร่"),
              ("โครงการมีที่จอดรถกี่คัน", "Is there parking?", "Is there any parking?", "Is there visitor parking?"),
              ("โครงการมีที่จอดรถกี่คัน", "มีที่จอดรถไหม", "มีที่จอดรถบ้างไหม", "มีที่จอดรถสำหรับแขกไหม"),
              ("โครงการมีที่จอดรถกี่คัน", "มีห้องทั้งหมดกี่ห้อง", "ห้องทั้งหมดมีกี่ห้อง", "มีห้องประชุมทั้งหมดกี่ห้อง")]


@pytest.mark.parametrize("th, ask, same, neighbour", NEIGHBOURS)
def test_a_short_phrasing_does_not_take_the_question_next_to_it(tmp_path, monkeypatch, th, ask, same, neighbour):
    """Review 11 Dec, measured with bge: "สระเด็กลึกเท่าไหร่" 0.89 from the "ask"
    "สระลึกเท่าไหร่" -- the kids' pool answered with the main pool's depth."""
    _faq_files(tmp_path, monkeypatch, PAIRS, [{"th": th, "ask": [ask]}])
    index = project_report._get_index(project_report.load_manifest())
    index["faq_semantic"] = _Vectors(index["faq"], ask)         # by meaning: as near as can be
    assert project_report._as_asked(same) != project_report._as_asked(ask), "not word for word: by meaning"
    assert project_report.faq(neighbour) == []
    assert project_report.faq(same), "the same words another way round still find it"
    project_report.reset()


@pytest.mark.parametrize("tail", ["", "?", "คะ", "ค่ะ", "ครับ", "คะ?", " คะ ", "นะคะ"])
def test_a_polite_end_or_a_question_mark_is_no_word(tmp_path, monkeypatch, tail):
    """"ลึกแค่ไหนคะ" splits into ไห + นคะ, and the short phrasing's bar counted both."""
    _faq_files(tmp_path, monkeypatch, PAIRS, [{"th": "สระหลักยาวเท่าไร", "ask": ["สระลึกเท่าไหร่"]}])
    index = project_report._get_index(project_report.load_manifest())
    index["faq_semantic"] = _Vectors(index["faq"], "สระลึกเท่าไหร่")
    assert project_report.faq("สระลึกแค่ไหน" + tail)
    assert project_report._as_asked("สระลึกเท่าไหร่" + tail) == project_report._as_asked("สระลึกเท่าไหร่")
    project_report.reset()


def test_an_english_question_of_the_reports_own_is_judged_as_before(tmp_path, monkeypatch):
    """Only the "ask" phrasings carry that bar: "en" ones were calibrated without it."""
    en = "How many parking spaces are there?"
    _faq_files(tmp_path, monkeypatch, PAIRS, [{"th": "โครงการมีที่จอดรถกี่คัน", "en": [en]}])
    index = project_report._get_index(project_report.load_manifest())
    index["faq_semantic"] = _Vectors(index["faq"], en)
    assert project_report.faq("How many cars does the basement take?")
    project_report.reset()


def test_every_way_of_asking_when_it_is_done_gets_past_the_date_gate():
    """Review 11 Dec: the new "โครงการเสร็จปีอะไร" was the nearest phrasing to
    "โครงการสร้างเสร็จปีไหน" and its text did not pass `_DATE_QUESTION`: the answer
    was found and thrown away."""
    from pathlib import Path

    from app.tools import knowledge

    path = (Path(__file__).resolve().parent.parent / "data" / "projects" / "embassy_world" / "sales"
            / project_report.FAQ_ALIASES)
    items = json.loads(path.read_text(encoding="utf-8"))["aliases"]
    [done] = [i for i in items if i["th"] == "โครงการจะสร้างเสร็จเมื่อไร"]
    for text in [done["th"], *done["en"], *done["ask"]]:
        assert knowledge._DATE_QUESTION.search(text), text
    assert not knowledge._DATE_QUESTION.search("เงื่อนไขการชำระเงินตอนสร้างเสร็จเป็นอย่างไร")


def test_a_chinese_phrasing_never_heads_an_english_guests_answer(tmp_path, monkeypatch):
    """11 Dec, all 903 questions read: "How many parking space are there?" came
    back headed by the Chinese phrasing -- a Chinese line in an English call."""
    chinese = "停车场有多少个车位？"
    _faq_files(tmp_path, monkeypatch, PAIRS, [
        {"th": "โครงการมีที่จอดรถกี่คัน", "en": ["How many parking spaces are there?"], "ask": [chinese]}])
    index = project_report._get_index(project_report.load_manifest())
    index["faq_semantic"] = _Vectors(index["faq"], chinese)
    assert project_report.faq("How many cars fit in the car park?") == []
    hits = project_report.faq("停车场可以停多少辆车？")
    assert hits and "224" in hits[0]["text"]
    project_report.reset()


def test_the_word_tables_made_at_build_give_the_covers_the_loop_gave(faq):
    """`faq_holds` (built once) against the sum over `faq_words` it replaced."""
    index = project_report._get_index(project_report.load_manifest())
    slow = {k: v for k, v in index.items() if k not in ("faq_holds", "faq_named")}
    manifest = project_report.load_manifest()
    for q in ("จอดรถได้กี่คัน", "สระยาวเท่าไร", "Who is the developer?", "How many parking spaces?", "อะไร"):
        index["faq_semantic"] = slow["faq_semantic"] = None
        assert project_report._faq_hits(index, q, manifest) == project_report._faq_hits(slow, q, manifest)


# ----------------------------------------------------------- EMBED_AHEAD ----


@pytest.fixture
def local_model(monkeypatch):
    """The local model, loaded; what it was asked, in order."""
    import numpy as np

    asked = []
    gate = threading.Event()
    gate.set()

    def embed_local(texts):
        gate.wait(5)
        asked.extend(texts)
        if texts[0].startswith("broken"):
            raise RuntimeError("no vector")
        return np.asarray([[float(len(t)), 1.0] for t in texts])

    monkeypatch.setattr(settings, "embed_ahead", True)
    monkeypatch.setattr(settings, "embed_provider", "local")
    monkeypatch.setattr(retrieval, "_local", object())
    monkeypatch.setattr(retrieval, "_query_cache_path", None)
    monkeypatch.setattr(retrieval, "_embed_local", embed_local)
    retrieval._RECENT.clear()
    retrieval._AHEAD.clear()
    yield asked, gate
    gate.set()
    _drain()


def _drain():
    until = time.monotonic() + 5
    while retrieval._AHEAD and time.monotonic() < until:
        time.sleep(0.005)
    assert not retrieval._AHEAD


def test_a_vector_made_ahead_is_the_one_the_search_gets(local_model):
    asked, _gate = local_model
    assert retrieval.prefetch("สระลึกไหม")
    _drain()
    vector = retrieval.embed(["สระลึกไหม"], "RETRIEVAL_QUERY", "local")
    assert asked == ["สระลึกไหม"] and vector.tolist() == [[9.0, 1.0]]
    assert retrieval.prefetch("สระลึกไหม") is False        # already here


def test_a_search_waits_for_the_vector_on_its_way_instead_of_making_a_second(local_model):
    asked, gate = local_model
    gate.clear()
    assert retrieval.prefetch("how deep")
    threading.Timer(0.1, gate.set).start()
    assert retrieval.embed(["how deep"], "RETRIEVAL_QUERY", "local").tolist() == [[8.0, 1.0]]
    assert asked == ["how deep"]


def test_a_search_that_waited_too_long_makes_its_own(local_model, monkeypatch):
    asked, gate = local_model
    real = retrieval._embed_local
    monkeypatch.setattr(retrieval, "_AHEAD_WAIT_S", 0.05)
    gate.clear()
    assert retrieval.prefetch("how deep")
    time.sleep(0.02)                                       # the worker has it
    import numpy as np

    monkeypatch.setattr(retrieval, "_embed_local", lambda texts: np.asarray([[7.0, 7.0]]))
    assert retrieval.embed(["how deep"], "RETRIEVAL_QUERY", "local").tolist() == [[7.0, 7.0]]
    monkeypatch.setattr(retrieval, "_embed_local", real)


def test_a_failed_vector_ahead_leaves_the_search_to_try_itself(local_model):
    asked, _gate = local_model
    assert retrieval.prefetch("broken one")
    _drain()
    with pytest.raises(RuntimeError):
        retrieval.embed(["broken one"], "RETRIEVAL_QUERY", "local")
    assert asked == ["broken one", "broken one"]           # its own attempt, its own error


def test_only_a_few_are_ever_waiting(local_model):
    _asked, gate = local_model
    gate.clear()
    started = [retrieval.prefetch("question %d" % i) for i in range(10)]
    assert started == [True] * retrieval._AHEAD_MAX + [False] * (10 - retrieval._AHEAD_MAX)


@pytest.mark.parametrize("why", ["switch off", "model not loaded", "eval cache", "gemini", "nothing said"])
def test_nothing_is_embedded_ahead_when_it_should_not_be(local_model, monkeypatch, why):
    asked, _gate = local_model
    if why == "switch off":
        monkeypatch.setattr(settings, "embed_ahead", False)
    elif why == "model not loaded":
        monkeypatch.setattr(retrieval, "_local", None)     # never loads it itself
    elif why == "eval cache":
        monkeypatch.setattr(retrieval, "_query_cache_path", "somewhere")
    elif why == "gemini":
        monkeypatch.setattr(settings, "embed_provider", "gemini")    # a quota, not a CPU
    assert retrieval.prefetch("  " if why == "nothing said" else "how deep") is False
    _drain()
    assert asked == []


def test_a_search_starts_its_vectors_before_its_word_search(local_model, monkeypatch):
    from app.tools import knowledge

    order = []
    monkeypatch.setattr(retrieval, "prefetch", lambda text: order.append(text))
    monkeypatch.setattr(knowledge, "_guest_words", lambda q, **k: "Embassy World มีสระไหม")
    monkeypatch.setattr(knowledge, "_story_redirect", lambda q: order.append("stories"))
    monkeypatch.setattr(knowledge, "_report_hits", lambda q: order.append("report") or [])
    knowledge.search_condo_info("pools of Embassy World")
    assert order == ["stories", "pools of the project", "pools of Embassy World", "โครงการ มีสระไหม", "report"]
    order.clear()                          # a search a story answers embeds nothing
    monkeypatch.setattr(knowledge, "_story_redirect", lambda q: {"ok": True})
    knowledge.search_condo_info("pools of Embassy World")
    assert order == []


# ---------------------------------------------------- PLAN_PICTURE_CACHE ----

IMAGE = b"RIFF....WEBPVP8 a floor plan"
PIN = hashlib.sha256(IMAGE).hexdigest()


@pytest.fixture
def plans(tmp_path, monkeypatch):
    """A manifest of one floor, the sales app behind it, and an empty folder of copies."""
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "project_id": "embassy_world", "source_id": "floor_plan_assets",
        "floors": [{"floor": 1, "display_path": "/fpg1.webp", "display_derivative_sha256": PIN,
                    "status": "review-ready"}]}), encoding="utf-8")
    monkeypatch.setattr("app.data_sources.source_path", lambda source_id, project_id: manifest)
    monkeypatch.setattr(settings, "inventory_plan_base", "https://inventory.test")
    monkeypatch.setattr(settings, "plan_picture_dir", str(tmp_path / "copies"))
    monkeypatch.setattr(settings, "plan_picture_cache", True)
    served = {"body": IMAGE, "type": "image/webp", "down": False}
    asked = []

    class Response:
        headers = property(lambda self: {"content-type": served["type"]})
        request = httpx.Request("GET", "https://inventory.test/fpg1.webp")

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def raise_for_status(self):
            httpx.Response(served.get("status", 200), request=self.request).raise_for_status()

        def iter_bytes(self):
            yield served["body"][:5]
            yield served["body"][5:]

    def stream(method, url, **kwargs):
        asked.append(url)
        if served["down"]:
            raise httpx.ConnectError("no network")
        return Response()

    monkeypatch.setattr(httpx, "stream", stream)
    units.reset()
    yield served, asked, tmp_path / "copies", manifest
    _rechecks_done()
    units.reset()


def _rechecks_done():
    for t in threading.enumerate():
        if t.name == "plan-recheck":
            t.join(5)


def _later():
    """Five minutes on: nothing is verified any more, every check may run again."""
    units._PLAN_VERIFIED.clear()
    units._PLAN_RECHECKED.clear()


def test_a_verified_picture_is_kept_and_the_next_look_does_not_wait_for_it(plans):
    served, asked, copies, _ = plans
    assert units._verified_plan_asset(1).allowed and len(asked) == 1
    assert (copies / (PIN + ".webp")).read_bytes() == IMAGE
    _later()
    served["down"] = True                    # the network is not needed for the picture
    assert units._verified_plan_asset(1).allowed
    assert units.verified_plan_body(PIN) == IMAGE, "and the screen gets it"
    _rechecks_done()
    assert units._verified_plan_asset(1).allowed, "no answer from the sales app changes nothing"


def test_the_sales_app_is_asked_behind_a_copy_once_in_five_minutes(plans):
    _served, asked, _copies, _ = plans
    units._verified_plan_asset(1)
    _later()
    units._verified_plan_asset(1)
    _rechecks_done()
    assert len(asked) == 2
    units._PLAN_VERIFIED.clear()
    units._verified_plan_asset(1)
    _rechecks_done()
    assert len(asked) == 2


def test_a_picture_replaced_in_the_sales_app_is_blocked_as_before_it_had_a_copy(plans):
    served, asked, _copies, _ = plans
    units._verified_plan_asset(1)
    _later()
    served["body"] = b"another plan"
    assert units._verified_plan_asset(1).allowed        # this call did not wait to find out
    _rechecks_done()
    assert units.verified_plan_body(PIN) is None, "the screen no longer gets it"
    blocked = units._verified_plan_asset(1)
    assert not blocked.allowed and blocked.reason == "plan_checksum_mismatch"
    served["body"] = IMAGE                              # put back: allowed again, and the copy with it
    _later()
    assert units._verified_plan_asset(1).allowed
    served["down"] = True
    _later()
    assert units._verified_plan_asset(1).allowed


@pytest.mark.parametrize("status, kept", [(404, False), (410, False), (403, False),
                                          (500, True), (503, True), (429, True), (408, True)])
def test_a_plan_taken_down_is_not_shown_from_its_copy(plans, status, kept):
    """Review 11 Dec: a 404 read as "could not ask" kept the withdrawn plan on
    screen for good, restarts included."""
    served, _asked, copies, _ = plans
    units._verified_plan_asset(1)
    _later()
    served["status"] = status
    assert units._verified_plan_asset(1).allowed        # this call did not wait to find out
    _rechecks_done()
    assert (copies / (PIN + ".webp")).exists() is kept, "and a restart does not bring it back"
    _later()
    assert units._verified_plan_asset(1).allowed is kept


@pytest.mark.parametrize("change", ["gone", "replaced"])
def test_a_plan_taken_down_stays_down_when_its_copy_will_not_go(plans, monkeypatch, change):
    """The copy's own file may be held open (Windows): the plan is blocked all the same."""
    served, _asked, _copies, _ = plans
    units._verified_plan_asset(1)

    def held(self, missing_ok=False):
        raise PermissionError("held open")

    monkeypatch.setattr("pathlib.Path.unlink", held)
    _later()
    served.update({"status": 404} if change == "gone" else {"body": b"another picture"})
    units._verified_plan_asset(1)
    _rechecks_done()
    plan_copies.drop(PIN)                                # says so in the log, raises nothing
    _later()
    assert not units._verified_plan_asset(1).allowed


def test_a_copy_left_on_disk_is_nothing_with_the_switch_off(plans, monkeypatch):
    served, asked, copies, _ = plans
    units._verified_plan_asset(1)
    _later()
    monkeypatch.setattr(settings, "plan_picture_cache", False)
    served["down"] = True
    assert (copies / (PIN + ".webp")).exists()
    assert not units._verified_plan_asset(1).allowed, "switch off = as before: the sales app is asked"


def test_a_copy_is_only_ever_what_the_manifest_pins(plans):
    served, asked, copies, manifest = plans
    units._verified_plan_asset(1)
    other = b"the new plan"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["floors"][0]["display_derivative_sha256"] = hashlib.sha256(other).hexdigest()
    manifest.write_text(json.dumps(data), encoding="utf-8")
    _later()
    blocked = units._verified_plan_asset(1)             # the app still serves the old picture
    assert not blocked.allowed and blocked.reason == "plan_checksum_mismatch"
    data["floors"][0]["status"] = "draft"
    data["floors"][0]["display_derivative_sha256"] = PIN
    manifest.write_text(json.dumps(data), encoding="utf-8")
    _later()
    assert units._verified_plan_asset(1).reason == "plan_asset_not_ready"


def test_a_damaged_copy_is_downloaded_again(plans):
    _served, asked, copies, _ = plans
    units._verified_plan_asset(1)
    (copies / (PIN + ".webp")).write_bytes(IMAGE[:-3])
    _later()
    assert units._verified_plan_asset(1).allowed and len(asked) == 2
    assert (copies / (PIN + ".webp")).read_bytes() == IMAGE


def test_a_picture_that_failed_its_check_is_never_kept(plans):
    served, _asked, copies, _ = plans
    served["body"] = b"not it"
    assert not units._verified_plan_asset(1).allowed
    served.update(body=IMAGE, type="text/html")
    assert not units._verified_plan_asset(1).allowed
    assert not list(copies.glob("*")) if copies.exists() else True


def test_the_switch_off_downloads_every_time_and_writes_nothing(plans, monkeypatch):
    _served, asked, copies, _ = plans
    plan_copies.save(PIN, IMAGE)
    stamp = (copies / (PIN + ".webp")).stat().st_mtime_ns
    monkeypatch.setattr(settings, "plan_picture_cache", False)
    assert units._verified_plan_asset(1).allowed
    _later()
    assert units._verified_plan_asset(1).allowed
    _rechecks_done()
    assert len(asked) == 2 and (copies / (PIN + ".webp")).stat().st_mtime_ns == stamp


def test_a_folder_that_cannot_be_written_means_downloading(plans, monkeypatch, tmp_path):
    _served, asked, _copies, _ = plans
    (tmp_path / "a file").write_text("x")
    monkeypatch.setattr(settings, "plan_picture_dir", str(tmp_path / "a file" / "inside"))
    assert units._verified_plan_asset(1).allowed
    _later()
    assert units._verified_plan_asset(1).allowed and len(asked) == 2


@pytest.mark.parametrize("name", [None, "", "../../.env", "A" * 64, PIN.upper(), PIN + "0", 7])
def test_only_a_sha256_names_a_copy(plans, name):
    assert plan_copies.read(name) is None
    assert plan_copies.save(name, IMAGE) is False


def test_bytes_are_kept_only_under_their_own_hash(plans):
    _served, _asked, copies, _ = plans
    assert plan_copies.save(PIN, b"something else") is False
    assert not copies.exists()
    assert plan_copies.save(PIN, IMAGE) and not list(copies.glob("*.part"))


def test_old_pictures_are_swept(plans):
    _served, _asked, copies, _ = plans
    import os

    for i in range(plan_copies.MAX_FILES + 5):
        body = b"plan %d" % i
        sha = hashlib.sha256(body).hexdigest()
        assert plan_copies.save(sha, body)
        os.utime(copies / (sha + ".webp"), (1000 + i, 1000 + i))
    assert len(list(copies.glob("*.webp"))) <= plan_copies.MAX_FILES + 1
    assert plan_copies.read(sha) == body


def test_the_boot_fetches_only_the_floors_it_does_not_have(plans, monkeypatch):
    _served, asked, _copies, _ = plans
    monkeypatch.setattr(units, "live_configured", lambda: True)
    monkeypatch.setattr(units, "_plan_paths", lambda: {1: "/fpg1.webp"})
    assert units.warm_plan_pictures(pause_s=0) == 1 and len(asked) == 1
    units.reset()
    assert units.warm_plan_pictures(pause_s=0) == 1 and len(asked) == 1
    monkeypatch.setattr(settings, "plan_picture_cache", False)
    assert units.warm_plan_pictures(pause_s=0) == 0
    monkeypatch.setattr(settings, "plan_picture_cache", True)
    monkeypatch.setattr(units, "live_configured", lambda: False)
    assert units.warm_plan_pictures(pause_s=0) == 0 and len(asked) == 1


# ---------------------------------------------------- the settings' homes ----


def test_both_are_off_unless_asked_for_and_on_for_the_robot():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    source = (root / "app" / "config.py").read_text(encoding="utf-8")
    assert '_get_bool("EMBED_AHEAD", False)' in source
    assert '_get_bool("PLAN_PICTURE_CACHE", False)' in source
    robot = (root / "data" / "robot-server" / "robot.env").read_text(encoding="utf-8")
    assert "\nEMBED_AHEAD=true" in robot and "\nPLAN_PICTURE_CACHE=true" in robot
    assert "data/robot/" in (root / ".gitignore").read_text(encoding="utf-8")
    assert settings.plan_picture_dir.replace("\\", "/").startswith("data/robot/")


def test_the_needles_of_the_price_gate_follow_the_tokeniser(monkeypatch):
    """`_term_needle` keeps a term's words between questions; the tokeniser
    learns the deck's words once, and a needle cut before that must not live on."""
    monkeypatch.setattr(retrieval, "_tokeniser_ready", True)
    before = retrieval._term_needle("ราคา")
    assert before == retrieval._term_needle("ราคา")
    monkeypatch.setattr(retrieval, "_tokeniser_gen", retrieval._tokeniser_gen + 1)
    monkeypatch.setattr(retrieval, "tokenize", lambda text: ["รา", "คา"])
    assert retrieval._term_needle("ราคา") == " รา คา "

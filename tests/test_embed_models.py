"""A second local embedding model (9 Dec): bge-m3 int8 (Xenova), beside MiniLM.

What has to hold, each paid for by a measurement in CHANGELOG 2026-12-09:
  - its files are pinned (commit + sha256) and stage under their own basenames on the robot;
  - it pools the first token (bge-m3's modules.json), MiniLM still the mean;
  - it embeds one text per run (dynamic int8 moved a text's vector with its batch-mates);
  - it has no sentence-transformers twin: only its ONNX file may make its vectors;
  - each model's index lives in its own file, MiniLM's under the old name;
  - an index records its model, and a file of another model (or an old unrecorded one under a
    model that is not MiniLM) is stale -- "local" alone was never a space;
  - its own measured bars run the slide search and the FAQ match, MiniLM's stay as they were.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from app import embed_onnx
from app.tools import retrieval

BGE = embed_onnx.BGE_M3_INT8
MINILM = embed_onnx.MODEL


# ---- pins -----------------------------------------------------------------------------------

def test_the_second_model_is_pinned_to_a_commit_and_a_sha256_per_file():
    assert len(BGE.revision) == 40 and int(BGE.revision, 16) >= 0
    assert set(BGE.files) == {BGE.onnx_file, BGE.tokenizer_file}
    for name, (path, digest, size) in BGE.files.items():
        url = BGE.url(name)
        assert url == "https://huggingface.co/Xenova/bge-m3/resolve/%s/%s" % (BGE.revision, path)
        assert "/resolve/main/" not in url
        assert len(digest) == 64 and int(digest, 16) >= 0 and size > 0
    # the int8 export (542 MB), not the 2.2 GB fp32 one
    assert BGE.files[BGE.onnx_file][0] == "onnx/model_int8.onnx"
    assert BGE.pooling == "cls" and BGE.onnx_only is True and BGE.batch_size == 1
    # one core: the board cut power under sustained embedding (15 Oct; 9 Dec)
    assert BGE.threads == 1 and embed_onnx.spec_for(MINILM).threads == embed_onnx.THREADS == 2


def test_every_model_reaches_the_robot_and_no_two_files_share_a_basename():
    """The robot stages downloads as STAGE/models/<basename> (robot_server._MODEL_FETCH):
    a second tokenizer.json would overwrite MiniLM's."""
    fetch = embed_onnx.fetch_map()
    for name in BGE.files:
        assert fetch["%s/%s" % (BGE.rel_dir, name)] == BGE.url(name)
    for name in embed_onnx.FILES:
        assert "%s/%s" % (embed_onnx.REL_DIR, name) in fetch
    basenames = [Path(p).name for p in fetch]
    assert len(basenames) == len(set(basenames))


def test_each_model_name_finds_its_own_files_and_no_other():
    assert embed_onnx.spec_for(MINILM).model == MINILM
    assert embed_onnx.spec_for(MINILM).pooling == "mean"
    assert embed_onnx.spec_for(BGE.model) is BGE
    # bge-m3 by its sentence-transformers name is the fp32 weights: no export here is it
    assert embed_onnx.spec_for("BAAI/bge-m3") is None
    assert embed_onnx.spec_for("") is None


# ---- the encoder -----------------------------------------------------------------------------

class _Session:
    def __init__(self, hidden):
        self.hidden = hidden
        self.batches = []

    def get_inputs(self):
        return [type("I", (), {"name": n})() for n in ("input_ids", "attention_mask")]

    def get_outputs(self):
        return [type("O", (), {"name": "last_hidden_state"})()]

    def run(self, names, feed):
        self.batches.append(feed["input_ids"].shape[0])
        n, s = feed["input_ids"].shape
        return [self.hidden[:n, :s]]


class _Tok:
    def enable_truncation(self, max_length, **_):
        self.max_length = max_length

    def token_to_id(self, token):
        return 1

    def enable_padding(self, **_):
        pass

    def encode_batch(self, texts):
        return [type("E", (), {"ids": [0, 5, 6], "attention_mask": [1, 1, 0]})() for _ in texts]


def test_cls_pooling_takes_the_first_token_and_mean_still_averages():
    hidden = np.array([[[1.0, 0.0], [3.0, 4.0], [9.0, 9.0]]] * 4, dtype=np.float32)
    cls = embed_onnx.OnnxEncoder(_Session(hidden), _Tok(), pooling="cls").encode(["a"])
    mean = embed_onnx.OnnxEncoder(_Session(hidden), _Tok()).encode(["a"])
    np.testing.assert_allclose(cls[0], [1.0, 0.0])
    np.testing.assert_allclose(mean[0], [2.0, 2.0])          # the padded third token never votes
    with pytest.raises(ValueError):
        embed_onnx.OnnxEncoder(_Session(hidden), _Tok(), pooling="max")


def test_the_int8_model_is_loaded_one_text_per_run_from_its_own_files(tmp_path, monkeypatch):
    """Dynamic int8 scales a run's activations by the whole padded batch, so a text's
    vector moved with its batch-mates: the FAQ index built 32 at a time flipped answers at
    the bars against questions embedded alone (9 Dec)."""
    made = {}

    class FakeOrt:
        class SessionOptions:
            pass

        @staticmethod
        def InferenceSession(path, sess_options=None, providers=None):
            made["path"] = path
            made["threads"] = sess_options.intra_op_num_threads
            return _Session(np.zeros((4, 3, 2), dtype=np.float32))

    class FakeTokenizer:
        @staticmethod
        def from_file(path):
            made["tokenizer"] = path
            return _Tok()

    import sys
    import types
    monkeypatch.setitem(sys.modules, "onnxruntime", FakeOrt)
    monkeypatch.setitem(sys.modules, "tokenizers", types.SimpleNamespace(Tokenizer=FakeTokenizer))
    for name in BGE.files:
        (tmp_path / name).write_bytes(name.encode())
    pinned = {name: (p, embed_onnx.sha256_file(tmp_path / name), s) for name, (p, _d, s) in BGE.files.items()}
    spec = embed_onnx.Spec(BGE.model, BGE.repo, BGE.revision, BGE.rel_dir, pinned, BGE.onnx_file,
                           BGE.tokenizer_file, BGE.max_seq_length, BGE.pooling, BGE.onnx_only, BGE.batch_size,
                           BGE.threads)
    enc = embed_onnx.load(tmp_path, spec=spec)
    assert enc is not None
    assert made["threads"] == 1
    assert Path(made["path"]).name == "bge-m3-int8.onnx"
    assert Path(made["tokenizer"]).name == "bge-m3-tokenizer.json"
    assert enc.pooling == "cls" and enc.batch_size == 1 and enc.max_seq_length == 8192
    enc.encode(["a", "b", "c"])
    assert enc.session.batches == [1, 1, 1]
    # bytes that are not the pins never load
    (tmp_path / BGE.onnx_file).write_bytes(b"other weights")
    assert embed_onnx.load(tmp_path, spec=spec) is None


# ---- no sentence-transformers twin -------------------------------------------------------------

def test_an_onnx_only_model_never_runs_sentence_transformers(monkeypatch):
    """sentence-transformers would load bge-m3's fp32 weights under the int8 model's name:
    two spaces (mean cosine 0.983), one signature."""
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    monkeypatch.setitem(__import__("sys").modules, "sentence_transformers",
                        type("ST", (), {"SentenceTransformer": lambda *a, **k: pytest.fail("loaded ST")}))
    assert retrieval._st_encoder() is None
    asked = {}
    monkeypatch.setattr(embed_onnx, "load", lambda directory=None, spec=None: asked.setdefault("spec", spec))
    retrieval._onnx_encoder()
    assert asked["spec"] is BGE


def test_availability_of_an_onnx_only_model_is_its_files_not_sentence_transformers(monkeypatch, tmp_path):
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    present = {"sentence_transformers", "onnxruntime", "tokenizers"}
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: object() if name in present else None)
    monkeypatch.setattr(embed_onnx, "files_present", lambda directory=None, spec=None: False)
    assert retrieval.local_embeddings_installed() is False
    monkeypatch.setattr(embed_onnx, "files_present", lambda directory=None, spec=None: spec is BGE)
    assert retrieval.local_embeddings_installed() is True


def test_minilm_keeps_its_engines(monkeypatch):
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", MINILM)
    assert retrieval._onnx_only() is False
    asked = {}
    monkeypatch.setattr(embed_onnx, "load", lambda directory=None, **kw: asked.setdefault("kw", kw))
    retrieval._onnx_encoder()
    assert asked["kw"] == {}            # MiniLM loads exactly as before


# ---- one file per model ----------------------------------------------------------------------

def test_minilm_keeps_the_old_file_and_another_model_gets_its_own(monkeypatch, tmp_path):
    path = tmp_path / "faq_embeddings.npz"
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", MINILM)
    assert retrieval.model_cache_path(path) == path
    assert retrieval.SemanticIndex(path).path == path
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    assert retrieval.model_cache_path(path) == tmp_path / "faq_embeddings.xenova-bge-m3-int8.npz"
    assert retrieval.SemanticIndex(path).path.name == "faq_embeddings.xenova-bge-m3-int8.npz"
    assert retrieval.model_cache_path(None) is None


def test_the_eval_query_cache_never_answers_bge_with_a_minilm_vector(monkeypatch):
    """data/eval_query_cache.npz holds MiniLM's vectors under "local"/"local+onnx"
    (since August); another model reading them would be measuring MiniLM."""
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    assert retrieval._cache_space("local") == "local:%s" % BGE.model
    assert retrieval._cache_space("gemini") == "gemini"
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", MINILM)
    monkeypatch.setattr(retrieval, "_local_encoder", lambda: object())
    assert retrieval._cache_space("local") == "local"


def _robot_server():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import robot_server as rs
    return rs


def test_the_robots_model_is_read_as_its_env_will_have_it(tmp_path):
    rs = _robot_server()
    (tmp_path / "data" / "robot-server").mkdir(parents=True)
    (tmp_path / ".env").write_text("EMBED_LOCAL_MODEL=pc-model\nOTHER=1\n", encoding="utf-8")
    assert rs.robot_env_value("EMBED_LOCAL_MODEL", tmp_path) == "pc-model"
    (tmp_path / "data" / "robot-server" / "robot.env").write_text(
        'EMBED_LOCAL_MODEL="Xenova/bge-m3-int8"  # the robot\n', encoding="utf-8")
    assert rs.robot_env_value("EMBED_LOCAL_MODEL", tmp_path) == "Xenova/bge-m3-int8"
    assert rs.robot_env_value("NOT_THERE", tmp_path) == ""


def test_deploy_builds_the_robots_caches_in_the_robots_model(monkeypatch):
    """The robot never builds an index (EMBED_BUILD=false); a robot on another model
    than this PC gets its caches from a process of that model, never this one's."""
    rs = _robot_server()
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", MINILM)
    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: BGE.model)
    ran = {}

    def fake_run(cmd, **kw):
        ran.update(cmd=cmd, env=kw["env"])
        return type("R", (), {"returncode": 0, "stdout": "caches ok (x)\n", "stderr": ""})()

    monkeypatch.setattr(rs.subprocess, "run", fake_run)
    assert rs.refresh_faq_cache() == ""
    assert ran["cmd"][-1].endswith("build_embed_caches.py")
    assert ran["env"]["EMBED_LOCAL_MODEL"] == BGE.model and ran["env"]["EMBED_PROVIDER"] == "local"
    # a failed build is said, not swallowed
    monkeypatch.setattr(rs.subprocess, "run", lambda cmd, **kw: type(
        "R", (), {"returncode": 1, "stdout": "NOT built: slide text\n", "stderr": ""})())
    assert rs.refresh_faq_cache().startswith("WARNING")
    # same model as this PC: built here as before, no second process
    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: "")
    monkeypatch.setattr(rs.subprocess, "run", lambda *a, **k: pytest.fail("ran a process for MiniLM"))
    from app import project_report as pr
    monkeypatch.setattr(pr, "load_manifest", lambda *a, **k: None)
    assert rs.refresh_faq_cache() == ""


def test_a_minilm_robot_never_downloads_bge_and_a_bge_robot_does(monkeypatch):
    """568 MB the MiniLM robot never loads, one more copy in STAGE, one shell call
    without resume on event Wi-Fi (review 9 Dec)."""
    rs = _robot_server()
    bge_files = {"%s/%s" % (BGE.rel_dir, n) for n in BGE.files}
    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: "")
    assert rs.embed_files_the_robot_skips() == bge_files
    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: BGE.model)
    assert rs.embed_files_the_robot_skips() == set()
    src = __import__("inspect").getsource(rs.cmd_deploy)
    assert "f not in skip" in src and "embed_files_the_robot_skips()" in src


def test_deploy_refuses_a_bge_robot_this_pc_cannot_equip(monkeypatch):
    rs = _robot_server()
    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: BGE.model)
    monkeypatch.setattr(embed_onnx, "files_present", lambda directory=None, spec=None: False)
    assert "fetch_embed_model.py --model" in rs.robot_model_problem()
    with pytest.raises(rs.Fail):
        rs.cmd_deploy(None, dry=True)
    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: "unknown/model")
    assert "no pinned ONNX export" in rs.robot_model_problem()
    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: "")
    assert rs.robot_model_problem() == ""
    # files here, but the caches would not build: refused too (its caches are the robot's only index)
    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: BGE.model)
    monkeypatch.setattr(embed_onnx, "files_present", lambda directory=None, spec=None: True)
    monkeypatch.setattr(rs, "refresh_faq_cache", lambda: "WARNING: the robot's embedding caches were not built")
    with pytest.raises(rs.Fail, match="nothing deployed"):
        rs.cmd_deploy(None, dry=True)


def test_secrets_refuses_bge_until_the_robot_has_its_files_and_caches(monkeypatch):
    rs = _robot_server()

    class Robot:
        def __init__(self, have):
            self.have, self.written = have, []

        def hashes(self, base, files):
            return {f: h for f, h in self.have.items() if f in files}

        def write_secret(self, dst, data):
            self.written.append(dst)

    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: BGE.model)
    robot = Robot({})
    missing = rs.robot_model_missing(robot)
    assert any(f.endswith("bge-m3-int8.onnx") for f in missing)
    with pytest.raises(rs.Fail, match="deploy first"):
        rs.cmd_secrets(robot)
    assert robot.written == []
    # MiniLM: nothing to check, nothing asked of the robot
    monkeypatch.setattr(rs, "robot_env_value", lambda key, root=None: "")

    class NoHashes(Robot):
        def hashes(self, base, files):
            raise AssertionError("asked the robot for hashes for MiniLM")

    assert rs.robot_model_missing(NoHashes({})) == []


def test_deploy_ships_another_models_faq_cache():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import robot_server as rs
    assert "data/projects/*/sales/faq_embeddings.*.npz" in rs.EXTRA_GLOBS
    assert "data/projects/*/presentations/**/*.npz" in rs.EXTRA_GLOBS     # the slide-text cache, any name


# ---- an index records its model ---------------------------------------------------------------

def _write(path, signature=None, provider="local"):
    extra = {} if signature is None else {"signature": signature}
    np.savez_compressed(path, vectors=np.ones((2, 3), dtype="float32"), fingerprint="fp",
                        provider=provider, **extra)


def test_an_index_of_another_model_is_stale(monkeypatch, tmp_path):
    monkeypatch.setattr(retrieval, "choose_provider", lambda: "local")
    path = tmp_path / "e.npz"
    # MiniLM reading a file built by bge-m3
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", MINILM)
    _write(path, signature="local:%s" % BGE.model)
    assert retrieval.SemanticIndex(path).load("fp") is False
    _write(path, signature="local:%s" % MINILM)
    assert retrieval.SemanticIndex(path).load("fp") is True
    # a file from before the model was recorded = MiniLM's: loads for MiniLM ...
    _write(path)
    assert retrieval.SemanticIndex(path).load("fp") is True
    # ... and is stale for bge-m3 (same name copied over, or a rename)
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    monkeypatch.setattr(retrieval, "model_cache_path", lambda p: p)
    assert retrieval.SemanticIndex(path).load("fp") is False
    _write(path, signature="local:%s" % BGE.model)
    assert retrieval.SemanticIndex(path).load("fp") is True


def test_a_saved_index_records_its_model(monkeypatch, tmp_path):
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    index = retrieval.SemanticIndex(tmp_path / "e.npz")
    index.vectors, index.fingerprint, index.provider = np.ones((1, 2), dtype="float32"), "fp", "local"
    index.save()
    with np.load(index.path, allow_pickle=False) as data:
        assert str(data["signature"]) == "local:%s" % BGE.model


def test_a_gemini_index_without_a_record_still_loads(monkeypatch, tmp_path):
    monkeypatch.setattr(retrieval, "choose_provider", lambda: "gemini")
    path = tmp_path / "e.npz"
    _write(path, provider="gemini")
    assert retrieval.SemanticIndex(path).load("fp") is True


# ---- each model's own bars -------------------------------------------------------------------

def test_minilm_bars_are_unchanged_and_bge_runs_its_own(monkeypatch):
    from app import project_report as pr

    semantic = type("S", (), {"provider": "local"})()
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", MINILM)
    assert retrieval.local_bars() is None
    assert pr._faq_bars(semantic) == (pr.FAQ_MIN_SIMILARITY, pr.FAQ_SURE_SIMILARITY) == (0.78, 0.92)
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    assert pr._faq_bars(semantic) == (0.83, 0.85)
    # an index from the API is not judged by a local model's bars
    assert pr._faq_bars(type("S", (), {"provider": "gemini"})()) == (0.78, 0.92)
    assert pr._faq_bars(None) == (0.78, 0.92)


def _slide_index(sims):
    from app.tools import slide_search

    slides = [{"id": "s1", "title_th": "ฟิตเนส BIOGENESIS", "summary_th": "ห้องออกกำลังกาย"},
              {"id": "s2", "title_th": "สระว่ายน้ำ SKY POOL", "summary_th": "สระบนชั้นสาม"}]
    index = slide_search.SlideSearch(customer_text=True)
    index.build(slides)
    index.semantic = type("Sem", (), {"provider": "local",
                                      "similarities": lambda self, q: np.asarray(sims, dtype="float32")})()
    index._embedding_failed = False
    return index


def test_the_slide_search_uses_each_models_own_bars(monkeypatch):
    """MiniLM's are the SEARCH_LOCAL_* settings as ever; bge-m3's are its measured ones
    and .env.example's MiniLM values written out in full do not pull them back (review
    9 Dec: that machine would have run MiniLM's slide bars beside bge's FAQ bars)."""
    from app.config import settings

    monkeypatch.setattr(retrieval, "LOCAL_MODEL", MINILM)
    hit = _slide_index([0.9, 0.1]).search("ฟิตเนส")[0]
    assert (hit.min_similarity, hit.show_similarity, hit.min_coverage) == (
        settings.search_local_min_similarity, settings.search_local_show_similarity,
        settings.search_local_min_coverage)
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    for env, value in (("SEARCH_LOCAL_MIN_SIMILARITY", "0.389"), ("SEARCH_LOCAL_SHOW_SIMILARITY", "0.46"),
                       ("SEARCH_LOCAL_MIN_COVERAGE", "0.34")):
        monkeypatch.setenv(env, value)
    hit = _slide_index([0.9, 0.1]).search("ฟิตเนส")[0]
    assert (hit.min_similarity, hit.show_similarity, hit.min_coverage) == (0.53, 0.58, 0.34)


def test_a_model_without_measured_bars_says_so_once(monkeypatch, caplog):
    import logging
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", "some/other-model")
    monkeypatch.setattr(retrieval, "_unmeasured_warned", False)
    with caplog.at_level(logging.WARNING, logger="condo_voice.retrieval"):
        assert retrieval.local_bars() is None
        assert retrieval.local_bars() is None
    assert caplog.text.count("no measured bars") == 1


def test_a_small_faq_does_not_take_bge_on_meaning_alone_at_its_low_bar(monkeypatch):
    """The information gate keeps bge-m3's known wrong pair out (developer -> designer at
    0.90); a FAQ under FAQ_MIN_QUESTIONS_FOR_RARITY has no gate, so meaning alone needs
    MiniLM's 0.92 there (review 9 Dec)."""
    from app import project_report as pr

    faq = [{"file": "f.md", "q": "ใครเป็นคนวางผังโครงการ", "a": "สถาปนิกคือ Studio Qube Limited (QUBE) ค่ะ"},
           {"file": "f.md", "q": "ที่ดินโครงการกี่ไร่", "a": "ประมาณ 9 ไร่ 2 งาน 89 ตารางวา ตามแบบผังโครงการล่าสุด"}]
    sims = {"ใครเป็นผู้พัฒนาโครงการ": [0.90, 0.10]}
    semantic = type("S", (), {"provider": "local",
                              "similarities": lambda self, q: np.asarray(sims[q], dtype="float32")})()
    index = {"faq": faq, "faq_words": [set(), set()], "faq_idf": {}, "faq_own": 2, "faq_semantic": semantic}
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    assert pr._faq_hits(index, "ใครเป็นผู้พัฒนาโครงการ", {"source_id": "x"}) == []
    sims["ใครเป็นผู้พัฒนาโครงการ"] = [0.95, 0.10]
    assert len(pr._faq_hits(index, "ใครเป็นผู้พัฒนาโครงการ", {"source_id": "x"})) == 1


def test_one_search_embeds_the_question_once(monkeypatch):
    """The slide-text index and the report FAQ both embed the guest's question: the
    second is the first's vector (half the robot's CPU per search)."""
    calls = []

    class Enc:
        def encode(self, texts, **_):
            calls.append(list(texts))
            return np.ones((len(texts), 3), dtype="float32")

    monkeypatch.setattr(retrieval, "_local_encoder", lambda: Enc())
    monkeypatch.setattr(retrieval, "_query_cache_path", None)
    retrieval._RECENT.clear()
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", BGE.model)
    a = retrieval.embed(["ฟิตเนสอยู่ไหน"], "RETRIEVAL_QUERY", "local")
    b = retrieval.embed(["ฟิตเนสอยู่ไหน"], "RETRIEVAL_QUERY", "local")
    np.testing.assert_allclose(a, b)
    assert calls == [["ฟิตเนสอยู่ไหน"]]
    # another model, or another text, is embedded again; a batch (an index build) never comes from it
    monkeypatch.setattr(retrieval, "LOCAL_MODEL", MINILM)
    retrieval.embed(["ฟิตเนสอยู่ไหน"], "RETRIEVAL_QUERY", "local")
    retrieval.embed(["ฟิตเนสอยู่ไหน", "สระ"], "RETRIEVAL_DOCUMENT", "local")
    assert len(calls) == 3
    for i in range(retrieval._RECENT_MAX + 5):
        retrieval.embed(["q%d" % i], "RETRIEVAL_QUERY", "local")
    assert len(retrieval._RECENT) == retrieval._RECENT_MAX


# ---- the measurement on this PC ----------------------------------------------------------------

@pytest.mark.timeout(600)
def test_the_int8_model_on_this_pc_ranks_the_faq_as_measured():
    """Where the pinned files are here: the model is deterministic per text (one text per
    run) and finds the FAQ question a guest's English or Thai paraphrase asks."""
    if not embed_onnx.files_present(spec=BGE):
        pytest.skip("no bge-m3 int8 here (python scripts/fetch_embed_model.py --model %s): "
                    "its ranking was NOT checked" % BGE.model)
    if importlib.util.find_spec("onnxruntime") is None or importlib.util.find_spec("tokenizers") is None:
        pytest.skip("onnxruntime/tokenizers not installed: bge-m3 int8 ranking was NOT checked")
    enc = embed_onnx.load(spec=BGE)
    assert enc is not None
    faq = ["ลิฟต์มีกี่ตัวต่ออาคาร", "เพดานห้องสูงเท่าไร", "โครงการจะสร้างเสร็จเมื่อไร", "มีที่จอดมอเตอร์ไซค์ไหม",
           "ห้องมุมดีกว่าห้องธรรมดาอย่างไร", "ใครเป็นผู้ออกแบบโครงการ"]
    asked = {"How many lifts does each building have?": 0, "ฝ้าในห้องสูงกี่เมตร": 1,
             "Когда закончится строительство?": 2, "停车场有多少个车位？": None,
             "ห้อง มุม ต่าง จาก ห้อง ปกติ ยังไง": 4}

    def unit(v):
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    d = unit(enc.encode(faq))
    for q, want in asked.items():
        top = int(np.argmax(unit(enc.encode([q])) @ d.T))
        if want is not None:
            assert top == want, (q, faq[top])
    # one text per run: the same text alone or among others is the same vector
    alone = enc.encode([faq[0]])[0]
    among = enc.encode(faq)[0]
    np.testing.assert_allclose(alone, among, rtol=1e-5, atol=1e-6)

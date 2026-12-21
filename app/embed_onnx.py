"""The local embedding model without torch: the ONNX export of the SAME model.

Why this exists (9 Oct 2026): the whole Emma server now runs on the robot
(scripts/robot_server.py -- Python 3.14 on Android arm64). torch and
sentence-transformers are not there and must not be (hundreds of MB of wheels
for one matrix multiply a minute), so every query embed raised "local
embedding model is not available" and slide search ran lexical-only. The slide
index (embeddings.npz) is built on the PC with sentence-transformers; the robot
needs to put its *queries* in that same space or the index is useless to it.

So this is not "a small model for the robot". It is the same weights from the
same repo commit (`REVISION` = the snapshot in the PC's HF cache that built the
index), exported to ONNX by the model's own publisher, run through the same two
steps sentence-transformers runs for this model (modules.json at that commit):

    0  Transformer   max_seq_length 128 (sentence_bert_config.json)
    1  Pooling       mean over the attention mask (1_Pooling/config.json)

and nothing else -- there is no Normalize module; `retrieval._embed_local`
L2-normalises the output of either backend the same way. Same vectors, so
`embedding_signature` stays "local:<model>" and an index built by either
machine is valid on both. That claim is MEASURED, not assumed:
tests/test_embed_onnx.py compares the two backends text by text wherever both
exist (mean cosine >= 0.999, min >= 0.995), and the numbers are in CLAUDE.md.

Kept out of app/tools/ on purpose: importing anything under app.tools runs the
tool registry. scripts/robot_server.py and scripts/fetch_embed_model.py read
the pins below, and this module imports nothing but the standard library at
load time -- numpy, onnxruntime and tokenizers only inside `load()`.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

logger = logging.getLogger("condo_voice.retrieval")

#: The one model this export IS. retrieval refuses to serve any other
#: EMBED_LOCAL_MODEL through these files: MiniLM vectors under another model's
#: signature would be two spaces with one name -- the bug the signature exists
#: to make impossible.
MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
#: The repo commit of the PC's sentence-transformers cache (refs/main on
#: 2026-10-09), i.e. the weights that built embeddings.npz. The ONNX file and
#: the tokenizer come from this commit, not from `main`, so the pins below stay
#: true if the publisher re-exports later.
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
#: Where the files live, relative to the repo root (gitignored: 480 MB of
#: weights that one command restores -- scripts/fetch_embed_model.py on a PC,
#: robot_server.py's FETCH_ON_ROBOT on the robot).
REL_DIR = "data/models/paraphrase-multilingual-MiniLM-L12-v2"
DIR = Path(__file__).resolve().parent.parent / REL_DIR

#: file on disk -> (path in the HF repo at REVISION, sha256, bytes).
#:
#: fp32 (`onnx/model.onnx`), chosen by measurement on 2026-10-09 against
#: sentence-transformers on this PC (48 indexed slides + 126 eval questions +
#: Thai/English/Chinese probes): fp32 min cosine 0.9999998, eval_search 112/126
#: with identical per-question outcomes; the int8 export of the same commit
#: (`onnx/model_qint8_arm64.onnx`, 118 MB, ~2x faster) mean 0.9929 min 0.9712
#: -- under the bar (mean >= 0.999, min >= 0.995), so it would need its own
#: signature and a rebuilt index on every machine. The robot has 16 GB of RAM
#: and downloads at ~6 MB/s, so 470 MB costs ~80 s once.
#: The tokenizer is byte-identical to the one sentence-transformers loads on
#: the PC (same sha256 as the HF cache's snapshot).
FILES: dict[str, tuple[str, str, int]] = {
    "model.onnx": ("onnx/model.onnx",
                   "10f7a088420252b26caf819236ca2c9d2987afd0fc06fec7553b542a5655a05a", 470301610),
    "tokenizer.json": ("tokenizer.json",
                       "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8", 9081518),
}
#: sentence_bert_config.json at REVISION. Longer text is cut here by both
#: backends; a different number here is a different vector for every slide
#: longer than 128 tokens (most of them).
MAX_SEQ_LENGTH = 128
#: Two cores, like FACE_THREADS: the robot's face recogniser runs on the same
#: CPU, and a one-question embed is small (PC, 2 threads: median 4.8 ms, p95
#: 6 ms -- sentence-transformers with every core: ~12 ms). onnxruntime's
#: default is every core.
THREADS = 2
_BATCH = 32         # sentence-transformers' default batch size


class Spec:
    """One ONNX embedding model: what EMBED_LOCAL_MODEL names, where its pinned
    files come from and live, and the two steps it runs (truncate, pool).

    `onnx_only`: no sentence-transformers twin. MiniLM's ONNX is the PC's
    model (measured equal), so `auto` may run either; an int8 export is its OWN
    space (bge-m3 int8 vs fp32: mean cosine 0.983, 9 Dec) -- sentence-
    transformers would load the fp32 weights under its name, so only this file
    may produce its vectors, on the PC (index builds) as on the robot."""

    def __init__(self, model, repo, revision, rel_dir, files, onnx_file, tokenizer_file,
                 max_seq_length, pooling, onnx_only, batch_size=_BATCH, threads=THREADS):
        self.model, self.repo, self.revision, self.rel_dir = model, repo, revision, rel_dir
        self.files, self.onnx_file, self.tokenizer_file = files, onnx_file, tokenizer_file
        self.max_seq_length, self.pooling, self.onnx_only = max_seq_length, pooling, onnx_only
        self.batch_size, self.threads = batch_size, threads

    @property
    def directory(self) -> Path:
        return Path(__file__).resolve().parent.parent / self.rel_dir

    def url(self, name: str) -> str:
        return "https://huggingface.co/%s/resolve/%s/%s" % (self.repo, self.revision, self.files[name][0])


#: bge-m3 (BAAI, MIT), int8 as Xenova (Hugging Face) publishes it -- chosen 9 Dec
#: by measurement on Emma's own texts (CHANGELOG 2026-12-09): FAQ by meaning,
#: right at rank 1 for English questions 0.93 (MiniLM 0.86), guest-style Thai
#: 0.89 (0.56), Russian/Chinese 0.83 (0.67); same quality as the fp32 export
#: (0.94/0.87/0.83) at a quarter of the size and 3-4x the speed (robot, one
#: question at a time, Emma's page locked: 1 thread p50 86 ms, 2 threads 66
#: ms; MiniLM 2 threads 16 ms -- measured 9 Dec on the robot's second run;
#: the first run, with her page live, ended in a power cut -- CHANGELOG).
#: ONE thread: the robot's board cut power under sustained embedding before
#: (15 Oct, 299 questions at app start, six resets) and once more on 9 Dec
#: while this model loaded; one core draws less than two. CLS pooling
#: (bge-m3's modules.json: Pooling cls_token, then Normalize -- retrieval
#: normalises). Files renamed on disk because the robot stages downloads by
#: basename (robot_server.FETCH_ON_ROBOT) and MiniLM already has
#: tokenizer.json; the tokenizer is byte-identical to BAAI's own (same sha256).
BGE_M3_INT8 = Spec(
    model="Xenova/bge-m3-int8", repo="Xenova/bge-m3",
    revision="4de13258303883538bd53b696b452bf8099f0858",
    rel_dir="data/models/bge-m3-int8",
    files={"bge-m3-int8.onnx": ("onnx/model_int8.onnx",
                                "a206e10e995aa2a833924bcd725ba5dd6c3425cd34bac3cf2b5677cd2a1c51d6", 568456694),
           "bge-m3-tokenizer.json": ("tokenizer.json",
                                     "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790", 17082821)},
    onnx_file="bge-m3-int8.onnx", tokenizer_file="bge-m3-tokenizer.json",
    # bge-m3's own limit (sentence_bert_config.json); a guest question is a
    # few dozen tokens, only the PC's index build ever reads long text
    max_seq_length=8192, pooling="cls", onnx_only=True,
    # One text per run: dynamic int8 quantises each run's activations with a
    # scale taken from the WHOLE padded batch, so a text's vector moved with
    # its batch-mates (9 Dec: the FAQ index built 32 at a time vs the
    # questions one at a time flipped answers at the bars). The robot embeds a
    # question alone; the PC's index is built the same way (~0.03 s a text).
    # A change to anything here (pooling, length, batch, revision) is a new
    # space under the same name -- the index files record only the name, so
    # give such a change a new model name.
    batch_size=1, threads=1)


def _minilm() -> Spec:
    """MiniLM from the module's names, read at call time (tests pin FILES/DIR)."""
    spec = Spec(MODEL, MODEL, REVISION, REL_DIR, FILES, "model.onnx", "tokenizer.json",
                MAX_SEQ_LENGTH, "mean", False)
    spec.__dict__["_dir"] = DIR
    return spec


def spec_for(model: str) -> Spec | None:
    """The ONNX files that ARE this model, or None (no export serves it)."""
    if model == MODEL:
        return _minilm()
    if model == BGE_M3_INT8.model:
        return BGE_M3_INT8
    return None


def _dir_of(spec: Spec) -> Path:
    return spec.__dict__.get("_dir") or spec.directory


def url(name: str, spec: Spec | None = None) -> str:
    """The pinned download URL of a file (immutable: a commit, not main)."""
    if spec is None:
        return "https://huggingface.co/%s/resolve/%s/%s" % (MODEL, REVISION, FILES[name][0])
    return spec.url(name)


def fetch_map() -> dict[str, str]:
    """repo-relative path -> URL, for robot_server.FETCH_ON_ROBOT -- every model
    (deploy ships only what this PC has fetched)."""
    out = {"%s/%s" % (REL_DIR, name): url(name) for name in FILES}
    out.update({"%s/%s" % (BGE_M3_INT8.rel_dir, name): BGE_M3_INT8.url(name) for name in BGE_M3_INT8.files})
    return out


def files_present(directory: Path | None = None, spec: Spec | None = None) -> bool:
    """Are the files there -- without reading them (startup banner path)."""
    spec = spec or _minilm()
    directory = Path(directory or _dir_of(spec))
    return all((directory / name).is_file() for name in spec.files)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def mean_pool(hidden, mask):
    """sentence-transformers' Pooling(mean_tokens): the average of the token
    vectors the attention mask keeps, divided by max(count, 1e-9) -- padding
    never votes. hidden (batch, seq, dim), mask (batch, seq) -> (batch, dim)."""
    import numpy as np

    weights = np.asarray(mask)[..., None].astype(np.float32)
    summed = (np.asarray(hidden, dtype=np.float32) * weights).sum(axis=1)
    return summed / np.clip(weights.sum(axis=1), 1e-9, None)


def cls_pool(hidden):
    """sentence-transformers' Pooling(cls_token): the first token's vector
    (bge-m3). hidden (batch, seq, dim) -> (batch, dim)."""
    import numpy as np

    return np.asarray(hidden, dtype=np.float32)[:, 0, :]


class OnnxEncoder:
    """`SentenceTransformer.encode` for this one model: tokenise (truncate at
    MAX_SEQ_LENGTH, pad to the longest in the batch), run the transformer,
    mean-pool. Not normalised -- `retrieval._embed_local` does that for both
    backends, so the two cannot drift apart on that step.

    `session` and `tokenizer` are passed in so the pooling and the
    tokenizer settings are testable with fakes; `load()` builds the real ones.
    Both are safe to share between threads once configured here (onnxruntime
    sessions are; the tokenizer is only read after __init__).
    """

    def __init__(self, session, tokenizer, max_seq_length: int = MAX_SEQ_LENGTH,
                 batch_size: int = _BATCH, pooling: str = "mean") -> None:
        tokenizer.enable_truncation(max_length=max_seq_length)
        pad_id = tokenizer.token_to_id("<pad>")
        tokenizer.enable_padding(pad_id=1 if pad_id is None else pad_id, pad_token="<pad>")
        self.session = session
        self.tokenizer = tokenizer
        self.max_seq_length = max_seq_length
        self.batch_size = batch_size
        if pooling not in ("mean", "cls"):
            raise ValueError("pooling must be mean or cls, not %r" % pooling)
        self.pooling = pooling
        self._inputs = {i.name for i in session.get_inputs()}
        outputs = [o.name for o in session.get_outputs()]
        # The publisher's export names it; fall back to the first output so a
        # re-export with another name fails the equivalence test, not silently.
        self._output = "last_hidden_state" if "last_hidden_state" in outputs else outputs[0]

    def encode(self, texts, **_ignored):
        """Same call shape as SentenceTransformer.encode; kwargs like
        convert_to_numpy/show_progress_bar are accepted and meaningless here."""
        import numpy as np

        texts = [str(t) for t in texts]
        chunks = []
        for start in range(0, len(texts), self.batch_size):
            batch = self.tokenizer.encode_batch(texts[start:start + self.batch_size])
            ids = np.asarray([e.ids for e in batch], dtype=np.int64)
            mask = np.asarray([e.attention_mask for e in batch], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                # XLM-R has one segment type; the PC's tokenizer does not even
                # send this input, and the model reads it as zeros.
                feed["token_type_ids"] = np.zeros_like(ids)
            hidden = self.session.run([self._output], feed)[0]
            chunks.append(cls_pool(hidden) if self.pooling == "cls" else mean_pool(hidden, mask))
        if not chunks:
            return np.zeros((0, 0), dtype=np.float32)
        return np.concatenate(chunks).astype(np.float32)


def load(directory: Path | None = None, spec: Spec | None = None) -> OnnxEncoder | None:
    """The encoder, or None with one log line saying why. Never raises.

    The sha256 of every file is checked before onnxruntime sees it (~0.3 s
    for 470 MB, once per process, in the search warm-up thread). A file that
    is merely *present* is not enough: other weights under this signature
    would rank slides with plausible numbers and no error anywhere -- the
    mixed-space failure, arriving through a copied folder instead of a
    setting. A truncated download fails here too, instead of inside
    onnxruntime with a protobuf message nobody can act on.

    `spec` None = MiniLM, exactly as before the second model existed.
    """
    spec = spec or _minilm()
    directory = Path(directory or _dir_of(spec))
    missing = [name for name in spec.files if not (directory / name).is_file()]
    if missing:
        logger.info("ONNX embedding model not on this machine (%s missing in %s) -- "
                    "fetch it with: python scripts/fetch_embed_model.py%s",
                    ", ".join(missing), directory,
                    "" if spec.model == MODEL else " --model " + spec.model)
        return None
    try:
        import numpy  # noqa: F401
        import onnxruntime as ort
        from tokenizers import Tokenizer
    except ImportError as exc:
        logger.info("ONNX embeddings unavailable: %s", exc)
        return None
    bad = [name for name, (_path, digest, _size) in spec.files.items()
           if sha256_file(directory / name) != digest]
    if bad:
        logger.warning("ONNX embedding files do not match their pinned sha256 (%s) -- not "
                       "loading them: other bytes are another embedding space. Re-fetch with: "
                       "python scripts/fetch_embed_model.py --force%s", ", ".join(bad),
                       "" if spec.model == MODEL else " --model " + spec.model)
        return None
    try:
        options = ort.SessionOptions()
        options.intra_op_num_threads = spec.threads
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(str(directory / spec.onnx_file), sess_options=options,
                                       providers=["CPUExecutionProvider"])
        tokenizer = Tokenizer.from_file(str(directory / spec.tokenizer_file))
        encoder = OnnxEncoder(session, tokenizer, max_seq_length=spec.max_seq_length,
                              batch_size=spec.batch_size, pooling=spec.pooling)
    except Exception:
        logger.warning("could not load the ONNX embedding model", exc_info=True)
        return None
    logger.info("local embedding model ready: ONNX %s (%d threads, sha256 verified)", spec.model, spec.threads)
    return encoder

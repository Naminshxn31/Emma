#!/usr/bin/env python3
"""Build the semantic index caches the robot loads, in THIS process's embedding space.

    EMBED_LOCAL_MODEL=Xenova/bge-m3-int8 python scripts/build_embed_caches.py

The robot never builds an index (EMBED_BUILD=false: building one there hard-
reset it, 15 Oct), so every cache it uses is made on this PC and shipped by
`robot_server.py deploy`. EMBED_LOCAL_MODEL is read at import, so a robot on
another model than this PC runs gets its caches from a process of its own --
`robot_server.refresh_faq_cache` runs this script with the robot's model.

Builds (or loads, when current) the two indexes guests meet:
  - the report FAQ's questions  (app/project_report.py, faq_embeddings[.<model>].npz)
  - the approved slide text      (search_condo_info, embeddings[.<model>].npz)
Each model's files sit beside the others' (retrieval.model_cache_path): MiniLM's
keep their old names, so the sales-room PC's caches are never touched.

Prints "caches ok" when both are in place; exits 1 with the reason otherwise.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    from app.config import settings
    from app import project_report as pr
    from app.knowledge_policy import evaluate_claim
    from app.tools import retrieval, slide_search
    from app.tools.slides import load_slides

    if retrieval.choose_provider() != "local":
        print("EMBED_PROVIDER is not local here -- nothing built")
        return 1
    problems = []
    manifest = pr.load_manifest()
    if manifest and pr.approved(manifest):
        index = pr._get_index(manifest)
        semantic = index.get("faq_semantic")
        if index.get("faq") and semantic is None:
            problems.append("report FAQ: no embeddings (see the log)")
        elif semantic is not None:
            print("report FAQ: %d questions, %s (%s)" % (len(index["faq"]), semantic.path.name,
                                                       retrieval.embedding_signature("local")))
    approved = [s for s in load_slides() if s.get("source_id") == "slide_catalog"
                and evaluate_claim(s, settings.project_id).allowed]
    if approved:
        text_index = slide_search.get_text_index(approved)
        if text_index.semantic is None:
            problems.append("slide text: no embeddings (see the log)")
        else:
            print("slide text: %d slides, %s" % (len(approved), text_index.semantic.path.name))
    if problems:
        print("NOT built: " + "; ".join(problems))
        return 1
    print("caches ok (%s)" % retrieval.LOCAL_MODEL)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

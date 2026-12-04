"""Menentukan ambang skor bukti tidak cukup dan di luar topik dari golden dataset.

Menulis data/index/thresholds.json dan menyimpan rincian di data/evaluation/results/.
"""

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import EMBEDDING_DIM, INDEX_DIR, get_settings  # noqa: E402
from app.embeddings.cache import QueryEmbeddings  # noqa: E402
from app.embeddings.gemini import GeminiEmbedder  # noqa: E402
from app.gemini_http import SCRIPT_RETRY  # noqa: E402
from app.generation.thresholds import calibrate  # noqa: E402
from app.retrieval.vector_index import VectorIndex  # noqa: E402

GOLDEN = ROOT / "data" / "evaluation" / "golden_dataset.json"
RESULTS_DIR = ROOT / "data" / "evaluation" / "results"


def main() -> int:
    settings = get_settings()
    embedder = (
        GeminiEmbedder(settings.api_key, settings.embedding_model, dim=EMBEDDING_DIM, retry=SCRIPT_RETRY)
        if settings.api_key
        else None
    )
    queries = QueryEmbeddings(embedder, embedder.model if embedder else settings.embedding_model)
    chunks = json.loads((INDEX_DIR / "chunks.json").read_text(encoding="utf-8"))
    index = VectorIndex.load(chunks, INDEX_DIR / "vectors.npz")
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))

    rows = []
    for item in golden["items"]:
        hit = index.search(queries.get(item["question"]), k=1)[0]
        group = "answerable" if item["relevant"] else item["expected_status"]
        rows.append({"id": item["id"], "language": item["language"], "group": group, "top_score": round(hit.score, 4), "top_chunk": hit.chunk["chunk_id"]})

    groups = {g: [r["top_score"] for r in rows if r["group"] == g] for g in ("answerable", "insufficient_evidence", "out_of_scope")}
    result = calibrate(groups["answerable"], groups["insufficient_evidence"], groups["out_of_scope"])
    now = dt.datetime.now()
    provenance = {
        "date": now.isoformat(timespec="seconds"),
        "golden_version": golden.get("version"),
        "embedding_model": index.meta.get("embedding_model"),
        "chunks_sha256": index.meta.get("chunks_sha256"),
    }
    thresholds = {"out_of_scope": result["out_of_scope"], "insufficient_evidence": result["insufficient_evidence"], **provenance}
    (INDEX_DIR / "thresholds.json").write_text(json.dumps(thresholds, indent=2) + "\n", encoding="utf-8")

    stats = {
        g: {"n": len(s), "min": min(s), "max": max(s), "median": sorted(s)[len(s) // 2]} for g, s in groups.items() if s
    }
    report = {"type": "thresholds", **provenance, **result, "stats": stats, "questions": rows}
    out = RESULTS_DIR / f"thresholds_{now:%Y-%m-%d_%H%M%S}.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    for g, s in stats.items():
        print(f"{g:<22} n={s['n']:>2} min={s['min']:.4f} max={s['max']:.4f} median={s['median']:.4f}")
    print(f"Ambang di luar topik     : {result['out_of_scope']}")
    print(f"Ambang bukti tidak cukup : {result['insufficient_evidence']}")
    print(f"Efek: {result['effect']}")
    print(f"Ditulis data/index/thresholds.json dan {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Mengukur Recall@k dan MRR untuk embedding dan TF-IDF pada beberapa ukuran chunk.

Chunk dan vektor percobaan disimpan di data/evaluation/experiments/ (tidak masuk git).
Hasil disimpan di data/evaluation/results/.
"""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import EMBEDDING_DIM, INDEX_DIR, get_settings  # noqa: E402
from app.embeddings.gemini import TASK_QUERY, EmbeddingError, GeminiEmbedder  # noqa: E402
from app.ingestion.chunking import MAX_TOKENS, OVERLAP_TOKENS  # noqa: E402
from app.ingestion.pipeline import build_chunks, validate_chunks  # noqa: E402
from app.retrieval.evaluate import evaluate, retrieval_items, unresolvable  # noqa: E402
from app.retrieval.tfidf import TfidfIndex  # noqa: E402
from app.retrieval.vector_index import VectorIndex  # noqa: E402

EXP_DIR = ROOT / "data" / "evaluation" / "experiments"
RESULTS_DIR = ROOT / "data" / "evaluation" / "results"
GOLDEN = ROOT / "data" / "evaluation" / "golden_dataset.json"
QUERY_CACHE = EXP_DIR / "query_embeddings.json"


def parse_configs(text: str) -> list[tuple[int, int]]:
    return [tuple(int(x) for x in part.split(":")) for part in text.split(",")]


def make_chunks(max_tokens: int, overlap: int) -> tuple[list[dict], Path]:
    sources = json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))
    chunks, _ = build_chunks(sources, ROOT, max_tokens, overlap)
    problems = validate_chunks(chunks)
    if problems:
        raise SystemExit(f"Chunk {max_tokens}/{overlap} tidak lolos validasi: {problems[:3]}")
    path = EXP_DIR / f"chunks_{max_tokens}_{overlap}.json"
    path.write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    return chunks, path


class QueryEmbeddings:
    """Cache embedding pertanyaan supaya evaluasi ulang tidak memanggil API lagi."""

    def __init__(self, embedder: GeminiEmbedder | None, model: str | None):
        self.embedder = embedder
        self.model = model
        self.cache = json.loads(QUERY_CACHE.read_text(encoding="utf-8")) if QUERY_CACHE.exists() else {}

    def get(self, text: str) -> np.ndarray:
        key = f"{self.model}|{EMBEDDING_DIM}|{TASK_QUERY}|{text}"
        if key not in self.cache:
            if self.embedder is None:
                raise EmbeddingError("GEMINI_API_KEY belum diisi dan embedding pertanyaan belum ada di cache.")
            self.cache[key] = self.embedder.embed_query(text).tolist()
            QUERY_CACHE.write_text(json.dumps(self.cache), encoding="utf-8")
        return np.asarray(self.cache[key], dtype=np.float32)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", default="500:80,650:90,800:100", help="max_tokens:overlap dipisah koma")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--embed", action="store_true", help="bangun vektor percobaan yang belum ada (memanggil API)")
    parser.add_argument("--final", action="store_true", help="evaluasi index final di data/index/ tanpa membangun ulang chunk")
    args = parser.parse_args()

    EXP_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    items = retrieval_items(golden)
    settings = get_settings()
    embedder = None
    if settings.api_key and settings.embedding_model:
        embedder = GeminiEmbedder(settings.api_key, settings.embedding_model, dim=EMBEDDING_DIM, retries=4, retry_wait=15.0)
    queries = QueryEmbeddings(embedder, embedder.model if embedder else settings.embedding_model)

    runs = []
    if args.final:
        plan = [("final", INDEX_DIR / "chunks.json", INDEX_DIR / "vectors.npz")]
    else:
        plan = [((m, o), None, EXP_DIR / f"vectors_{m}_{o}.npz") for m, o in parse_configs(args.configs)]
    for config, chunks_path, vec_path in plan:
        if config == "final":
            chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
            max_tokens, overlap = MAX_TOKENS, OVERLAP_TOKENS
        else:
            max_tokens, overlap = config
            chunks, chunks_path = make_chunks(max_tokens, overlap)
        bad = unresolvable(items, chunks)
        if bad:
            print(f"PERINGATAN {max_tokens}/{overlap}: label relevansi tidak cocok dengan chunk mana pun: {bad}")
        run = {
            "index": "final" if config == "final" else "experiment",
            "max_tokens": max_tokens,
            "overlap": overlap,
            "chunk_count": len(chunks),
            "unresolvable": bad,
            "methods": {},
        }

        tfidf = TfidfIndex(chunks)
        run["methods"]["tfidf_glossary"] = evaluate(items, lambda q: tfidf.search(q, k=None), args.k)
        run["methods"]["tfidf_plain"] = evaluate(items, lambda q: tfidf.search(q, k=None, use_glossary=False), args.k)

        try:
            if not vec_path.exists() and args.embed:
                from scripts.build_index import build

                build(chunks_path, vec_path)
            if not vec_path.exists():
                raise EmbeddingError("vektor belum dibangun, jalankan dengan --embed dan GEMINI_API_KEY")
            index = VectorIndex.load(chunks, vec_path)
            run["embedding_model"] = index.meta.get("embedding_model")
            run["methods"]["embedding"] = evaluate(items, lambda q: index.search(queries.get(q), k=None), args.k)
        except (EmbeddingError, ValueError) as e:
            run["methods"]["embedding"] = {"skipped": str(e)}
        runs.append(run)

    now = dt.datetime.now()
    result = {
        "type": "retrieval",
        "date": now.isoformat(timespec="seconds"),
        "golden_version": golden.get("version"),
        "question_count": len(items),
        "k": args.k,
        "mrr_note": "MRR dihitung dari peringkat hasil relevan pertama di urutan lengkap semua chunk.",
        "embedding_dim": EMBEDDING_DIM,
        "runs": runs,
    }
    out = RESULTS_DIR / f"retrieval_{now:%Y-%m-%d_%H%M%S}.json"
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    rk = f"recall@{args.k}"
    print(f"{len(items)} pertanyaan, k={args.k}. Hasil: {out.relative_to(ROOT)}")
    print(f"{'chunk':<16}{'n':>5}  {'metode':<16}{rk:>10}{'MRR':>8}{'R@k id':>9}{'R@k en':>9}")
    for run in runs:
        for name, res in run["methods"].items():
            label = ("final " if run["index"] == "final" else "") + f"{run['max_tokens']}/{run['overlap']}"
            if "skipped" in res:
                print(f"{label:<16}{run['chunk_count']:>5}  {name:<16}  dilewati: {res['skipped']}")
                continue
            s = res["summary"]
            print(
                f"{label:<16}{run['chunk_count']:>5}  {name:<16}{s['all'][rk]:>10.3f}{s['all']['mrr']:>8.3f}"
                f"{s['lang:id'][rk]:>9.3f}{s['lang:en'][rk]:>9.3f}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

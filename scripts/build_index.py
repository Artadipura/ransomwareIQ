"""Membangun vectors.npz dari chunks.json memakai Gemini embedding (task type dokumen, 768 dimensi)."""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import EMBEDDING_DIM, INDEX_DIR, get_settings  # noqa: E402
from app.embeddings.gemini import BUILD_TOKENS_PER_MINUTE, TASK_DOCUMENT, EmbeddingError, GeminiEmbedder  # noqa: E402
from app.retrieval.vector_index import VectorIndex, document_title, save_vectors  # noqa: E402


def build(chunks_path: Path, out_path: Path, retries: int = 4) -> dict:
    settings = get_settings()
    # Build offline boleh menunggu lebih lama daripada request pengguna, jadi
    # percobaan ulang untuk 429 dibuat lebih banyak dari batas satu kali di PRD.
    embedder = GeminiEmbedder(
        settings.api_key,
        settings.embedding_model,
        dim=EMBEDDING_DIM,
        retries=retries,
        retry_wait=30.0,
        tokens_per_minute=BUILD_TOKENS_PER_MINUTE,
    )
    chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
    vectors = embedder.embed(
        [c["text"] for c in chunks], TASK_DOCUMENT, titles=[document_title(c) for c in chunks]
    )
    meta = {
        "embedding_model": embedder.model,
        "task_type": TASK_DOCUMENT,
        "title_field": "source_title: section",
        "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "chunks_file": chunks_path.name,
    }
    save_vectors(out_path, vectors, chunks, meta)
    return {**meta, "count": len(chunks)}


def reuse(chunks_path: Path, vectors_path: Path, out_path: Path) -> dict:
    """Memakai vektor yang sudah ada tanpa memanggil API, hanya kalau dibangun dari isi chunk yang sama."""
    chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
    index = VectorIndex.load(chunks, vectors_path)
    meta = {
        **{k: v for k, v in index.meta.items() if k not in ("chunks_sha256", "count", "dim")},
        "chunks_file": chunks_path.name,
        "reused_from": vectors_path.name,
    }
    save_vectors(out_path, index.vectors, chunks, meta)
    return {**meta, "count": len(chunks)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chunks", type=Path, default=INDEX_DIR / "chunks.json")
    parser.add_argument("--out", type=Path, default=INDEX_DIR / "vectors.npz")
    parser.add_argument("--reuse", type=Path, help="vectors.npz lain yang dibangun dari chunk identik")
    args = parser.parse_args()
    try:
        info = reuse(args.chunks, args.reuse, args.out) if args.reuse else build(args.chunks, args.out)
    except (EmbeddingError, ValueError) as e:
        print(f"Gagal membangun index: {e}")
        return 1
    print(f"Ditulis {info['count']} vektor ke {args.out} dengan model {info['embedding_model']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

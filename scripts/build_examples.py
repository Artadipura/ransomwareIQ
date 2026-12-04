"""Membuat jawaban tersimpan untuk pertanyaan contoh di data/demo/example_questions.json.

Dijalankan sekali saat build. Contoh yang sudah punya jawaban dengan konfigurasi sama dilewati,
jadi script bisa dicicil kalau kuota habis di tengah jalan.
"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import EMBEDDING_DIM, INDEX_DIR, get_settings  # noqa: E402
from app.embeddings.gemini import GeminiEmbedder  # noqa: E402
from app.gemini_http import SCRIPT_RETRY, GeminiAPIError  # noqa: E402
from app.generation.answer import AnswerService, Thresholds  # noqa: E402
from app.generation.examples import EXAMPLES_FILE, QUESTIONS_FILE, capture, load_examples  # noqa: E402
from app.generation.gemini_client import GeminiGenerator  # noqa: E402
from app.generation.prompts import PROMPT_VERSION  # noqa: E402
from app.retrieval.vector_index import VectorIndex, chunks_digest  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--delay", type=float, default=5.0)
    args = parser.parse_args()

    s = get_settings()
    chunks = json.loads((INDEX_DIR / "chunks.json").read_text(encoding="utf-8"))
    service = AnswerService(
        VectorIndex.load(chunks, INDEX_DIR / "vectors.npz"),
        GeminiEmbedder(s.api_key, s.embedding_model, dim=EMBEDDING_DIM, retry=SCRIPT_RETRY),
        GeminiGenerator(s.api_key, s.generation_model, timeout=60.0, retry=SCRIPT_RETRY),
        Thresholds.load(),
    )
    questions = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))["questions"]
    existing = json.loads(EXAMPLES_FILE.read_text(encoding="utf-8"))["examples"] if EXAMPLES_FILE.exists() else []
    digest = chunks_digest(chunks)

    def current(rec):
        return rec["generation_model"] == s.generation_model and rec["prompt_version"] == PROMPT_VERSION and rec["chunks_sha256"] == digest

    kept = {r["question"]: r for r in existing if current(r)}
    for q in questions:
        if q in kept:
            print(f"lewati (sudah ada): {q}")
            continue
        try:
            kept[q] = capture(service, q, s.generation_model)
        except GeminiAPIError as e:
            print(f"berhenti di '{q}': {e}")
            if e.quota_exhausted:
                break
            continue
        print(f"{kept[q]['decided_by']:<24} {q}")
        EXAMPLES_FILE.write_text(
            json.dumps({"examples": [kept[x] for x in questions if x in kept]}, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        if kept[q]["raw"] is not None:
            time.sleep(args.delay)

    loaded = load_examples(chunks)
    print(f"{len(loaded)} dari {len(questions)} contoh siap ditampilkan setelah lewat validator.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

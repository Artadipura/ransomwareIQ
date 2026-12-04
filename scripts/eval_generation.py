"""Evaluasi generation atas golden dataset dengan Gemini sungguhan. Bisa dicicil beberapa hari.

Contoh:
  python scripts/eval_generation.py --run sample-v1 --ids q001,q011
  python scripts/eval_generation.py --run full-v1

Hasil per pertanyaan: data/evaluation/results/generation_<run>.jsonl
Ringkasan: data/evaluation/results/generation_<run>_summary.json
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import EMBEDDING_DIM, INDEX_DIR, get_settings  # noqa: E402
from app.embeddings.gemini import GeminiEmbedder  # noqa: E402
from app.gemini_http import SCRIPT_RETRY  # noqa: E402
from app.generation.answer import TOP_K, AnswerService, Thresholds  # noqa: E402
from app.generation.eval_runner import ConfigMismatch, run, summarize  # noqa: E402
from app.generation.gemini_client import MAX_OUTPUT_TOKENS, TEMPERATURE, THINKING_LEVEL, GeminiGenerator  # noqa: E402
from app.generation.prompts import PROMPT_VERSION  # noqa: E402
from app.ingestion.chunking import MAX_TOKENS, OVERLAP_TOKENS  # noqa: E402
from app.retrieval.vector_index import VectorIndex  # noqa: E402

GOLDEN = ROOT / "data" / "evaluation" / "golden_dataset.json"
RESULTS_DIR = ROOT / "data" / "evaluation" / "results"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, help="nama run, dipakai untuk nama file hasil")
    parser.add_argument("--ids", help="daftar ID pertanyaan dipisah koma. Kosong berarti semua.")
    parser.add_argument("--delay", type=float, default=5.0, help="jeda antar panggilan generation, detik")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument(
        "--thinking-level",
        default=THINKING_LEVEL,
        help="level thinking untuk pembanding. 'bawaan' berarti tanpa thinkingConfig.",
    )
    args = parser.parse_args()
    thinking = None if args.thinking_level == "bawaan" else args.thinking_level

    s = get_settings()
    chunks = json.loads((INDEX_DIR / "chunks.json").read_text(encoding="utf-8"))
    index = VectorIndex.load(chunks, INDEX_DIR / "vectors.npz")
    thresholds = Thresholds.load()
    service = AnswerService(
        index,
        GeminiEmbedder(s.api_key, s.embedding_model, dim=EMBEDDING_DIM, retry=SCRIPT_RETRY),
        GeminiGenerator(s.api_key, s.generation_model, timeout=args.timeout, retry=SCRIPT_RETRY, thinking_level=thinking),
        thresholds,
    )
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    items = golden["items"]
    if args.ids:
        wanted = args.ids.split(",")
        by_id = {q["id"]: q for q in items}
        items = [by_id[i] for i in wanted]

    config = {
        "generation_model": s.generation_model,
        "embedding_model": s.embedding_model,
        "prompt_version": PROMPT_VERSION,
        "temperature": TEMPERATURE,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "thinking_level": thinking or "bawaan",
        "top_k": TOP_K,
        "thresholds": {"out_of_scope": thresholds.out_of_scope, "insufficient_evidence": thresholds.insufficient},
        "chunks_sha256": index.meta.get("chunks_sha256"),
        "chunking": {"max_tokens": MAX_TOKENS, "overlap": OVERLAP_TOKENS},
        "golden_version": golden.get("version"),
        "retry": "503 dicoba ulang sekali setelah 30 detik, 429 menghentikan run",
        "timeout_s": args.timeout,
    }
    path = RESULTS_DIR / f"generation_{args.run}.jsonl"
    try:
        outcome = run(path, items, config, service.ask, delay=args.delay)
    except ConfigMismatch as e:
        print(e)
        return 1
    summary = summarize(path)
    (RESULTS_DIR / f"generation_{args.run}_summary.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        f"Dicoba {outcome.attempted}, sukses {outcome.succeeded}, gagal {outcome.failed}, "
        f"dilewati karena sudah ada {outcome.skipped}."
        + (" Berhenti karena kuota habis." if outcome.stopped_on_quota else "")
    )
    print(json.dumps({k: v for k, v in summary.items() if k != "config"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

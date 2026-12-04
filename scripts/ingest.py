"""Membangun data/index/chunks.json dari file di data/raw/."""

import argparse
import json
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ingestion.chunking import MAX_TOKENS, OVERLAP_TOKENS  # noqa: E402
from app.ingestion.pipeline import build_chunks, validate_chunks  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS)
    parser.add_argument("--overlap", type=int, default=OVERLAP_TOKENS)
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "index" / "chunks.json")
    parser.add_argument("--sample", type=int, default=5)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    sources = json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))
    chunks, warnings = build_chunks(sources, ROOT, args.max_tokens, args.overlap)
    for w in warnings:
        print(f"PERINGATAN {w}")

    problems = validate_chunks(chunks)
    if problems:
        print("Validasi gagal:")
        for p in problems:
            print(f"  {p}")
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(chunks, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    by_source = defaultdict(list)
    for c in chunks:
        by_source[c["source_id"]].append(c["token_count"])
    print(f"Ditulis {len(chunks)} chunk ke {args.out} (max {args.max_tokens}, overlap {args.overlap})")
    print(f"{'sumber':<16}{'chunk':>6}{'rata2':>8}{'median':>8}{'min':>6}{'max':>6}")
    for sid, counts in by_source.items():
        print(f"{sid:<16}{len(counts):>6}{statistics.mean(counts):>8.0f}{statistics.median(counts):>8.0f}{min(counts):>6}{max(counts):>6}")
    allc = [c["token_count"] for c in chunks]
    print(f"{'total':<16}{len(allc):>6}{statistics.mean(allc):>8.0f}{statistics.median(allc):>8.0f}{min(allc):>6}{max(allc):>6}")

    if args.sample:
        rng = random.Random(args.seed)
        for c in rng.sample(chunks, min(args.sample, len(chunks))):
            loc = f"hlm {c['page_start']}-{c['page_end']}" if c["page_start"] else "tanpa halaman"
            print(f"\n===== {c['chunk_id']} | {c['section']} | {loc} | {c['token_count']} token")
            print(c["text"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

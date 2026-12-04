"""Jawaban tersimpan untuk pertanyaan contoh. Dibuat sekali saat build lewat scripts/build_examples.py.

File menyimpan keluaran mentah model dan chunk_id hasil retrieval, bukan respons jadi.
Saat dimuat, respons dibangun ulang dari chunks.json yang berlaku dan selalu lewat validator sitasi.
"""

import datetime as dt
import json
from pathlib import Path

from app.config import ROOT
from app.generation.answer import AnswerService, abstain, body_from_model
from app.generation.language import detect_language
from app.generation.prompts import PROMPT_VERSION
from app.retrieval.vector_index import Hit, chunks_digest

DEMO_DIR = ROOT / "data" / "demo"
QUESTIONS_FILE = DEMO_DIR / "example_questions.json"
EXAMPLES_FILE = DEMO_DIR / "examples.json"


def capture(service: AnswerService, question: str, generation_model: str) -> dict:
    result = service.ask(question)
    return {
        "question": question,
        "language": result.meta["language"],
        "decided_by": result.meta["decided_by"],
        "retrieved": result.meta["retrieved"],
        "raw": result.meta.get("raw"),
        "generation_model": generation_model,
        "prompt_version": PROMPT_VERSION,
        "chunks_sha256": chunks_digest(service.index.chunks),
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


def rebuild(record: dict, chunks_by_id: dict[str, dict]) -> dict | None:
    """Respons untuk satu contoh tersimpan, atau None kalau chunk yang dirujuk sudah tidak ada."""
    hits = []
    for rank, r in enumerate(record["retrieved"], start=1):
        chunk = chunks_by_id.get(r["chunk_id"])
        if chunk is None:
            return None
        hits.append(Hit(chunk, r["score"], rank))
    language = record.get("language") or detect_language(record["question"])
    if record.get("raw") is not None:
        body, _ = body_from_model(record["raw"], hits, language, record["question"])
    else:
        status = "out_of_scope" if record["decided_by"] == "threshold_out_of_scope" else "insufficient_evidence"
        body = abstain(status, language, hits, record["question"])
    return {
        "question": record["question"],
        "status": body["status"],
        "mode": "normal",
        "cached": True,
        "generated_at": record["generated_at"],
        **{k: v for k, v in body.items() if k != "status"},
    }


def load_examples(chunks: list[dict], path: Path = EXAMPLES_FILE) -> list[dict]:
    if not path.exists():
        return []
    records = json.loads(path.read_text(encoding="utf-8"))["examples"]
    by_id = {c["chunk_id"]: c for c in chunks}
    out = []
    for record in records:
        response = rebuild(record, by_id)
        if response is not None:
            out.append(response)
    return out

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.citations.validator import validate
from app.config import INDEX_DIR
from app.generation.language import detect_language
from app.generation.prompts import (
    PROMPT_VERSION,
    RESPONSE_SCHEMA,
    SYSTEM_INSTRUCTION,
    build_user_message,
    context_id,
)
from app.retrieval.vector_index import Hit, VectorIndex

TOP_K = 5
NEAREST_SOURCES = 3
SNIPPET_CHARS = 280
THRESHOLDS_FILE = INDEX_DIR / "thresholds.json"

MESSAGES = {
    "insufficient_evidence": {
        "id": "Dokumen sumber yang ditemukan belum cukup untuk menjawab pertanyaan ini. "
        "Berikut potongan sumber terdekat yang bisa diperiksa sendiri.",
        "en": "The source documents found are not enough to answer this question. "
        "Below are the closest source passages for you to check.",
    },
    "out_of_scope": {
        "id": "Pertanyaan ini di luar topik RansomwareIQ. RansomwareIQ hanya menjawab pertanyaan seputar "
        "pertahanan ransomware dan respons insiden berdasarkan dokumen CISA, NIST, dan MITRE ATT&CK.",
        "en": "This question is outside the scope of RansomwareIQ. RansomwareIQ only answers questions about "
        "ransomware defense and incident response based on CISA, NIST, and MITRE ATT&CK documents.",
    },
}


@dataclass(frozen=True)
class Thresholds:
    """Skor cosine teratas di bawah out_of_scope dianggap di luar topik, di bawah insufficient dianggap
    bukti tidak cukup. Keduanya tidak memanggil model generation."""

    out_of_scope: float
    insufficient: float

    @classmethod
    def load(cls, path: Path = THRESHOLDS_FILE) -> "Thresholds":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(out_of_scope=data["out_of_scope"], insufficient=data["insufficient_evidence"])


@dataclass
class AnswerResult:
    response: dict
    meta: dict = field(default_factory=dict)


def snippet(text: str, limit: int = SNIPPET_CHARS) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut + " ..."


def citation_card(cid: str, chunk: dict) -> dict:
    return {
        "id": cid,
        "source_title": chunk["source_title"],
        "section": chunk["section"],
        "page_start": chunk["page_start"],
        "page_end": chunk["page_end"],
        "url": chunk["url"],
        "snippet": snippet(chunk["text"]),
    }


class AnswerService:
    def __init__(self, index: VectorIndex, embedder, generator, thresholds: Thresholds, k: int = TOP_K):
        self.index = index
        self.embedder = embedder
        self.generator = generator
        self.thresholds = thresholds
        self.k = k

    def ask(self, question: str) -> AnswerResult:
        started = time.perf_counter()
        language = detect_language(question)
        query_vector = self.embedder.embed_query(question)
        embed_ms = round((time.perf_counter() - started) * 1000)
        hits = self.index.search(query_vector, k=self.k)
        top_score = hits[0].score if hits else 0.0
        meta = {
            "prompt_version": PROMPT_VERSION,
            "language": language,
            "top_score": round(top_score, 4),
            "retrieved": retrieved_meta(hits),
            "generation_called": False,
            "embed_ms": embed_ms,
        }

        if top_score < self.thresholds.out_of_scope:
            body = abstain("out_of_scope", language, hits)
            meta["decided_by"] = "threshold_out_of_scope"
        elif top_score < self.thresholds.insufficient:
            body = abstain("insufficient_evidence", language, hits)
            meta["decided_by"] = "threshold_insufficient"
        else:
            meta["generation_called"] = True
            gen_started = time.perf_counter()
            generated = self.generator.generate(
                SYSTEM_INSTRUCTION, build_user_message(question, [h.chunk for h in hits], language), RESPONSE_SCHEMA
            )
            raw = generated.data
            meta["generation_ms"] = round((time.perf_counter() - gen_started) * 1000)
            meta["usage"] = generated.usage
            meta["retry_waits_s"] = generated.retry_waits
            meta["raw"] = raw
            body, meta["validation"] = body_from_model(raw, hits, language)
            meta["decided_by"] = "model"

        response = {"status": body["status"], "mode": "normal", **{k: v for k, v in body.items() if k != "status"}}
        response["latency_ms"] = round((time.perf_counter() - started) * 1000)
        return AnswerResult(response=response, meta=meta)


def retrieved_meta(hits: list[Hit]) -> list[dict]:
    return [{"id": context_id(h.rank), "chunk_id": h.chunk["chunk_id"], "score": round(h.score, 4)} for h in hits]


def abstain(status: str, language: str, hits: list[Hit]) -> dict:
    sources = hits[:NEAREST_SOURCES] if status == "insufficient_evidence" else []
    return {
        "status": status,
        "answer": MESSAGES[status][language],
        "points": [],
        "citations": [citation_card(context_id(h.rank), h.chunk) for h in sources],
    }


def body_from_model(raw: dict, hits: list[Hit], language: str) -> tuple[dict, dict]:
    """Mengubah keluaran mentah model menjadi isi respons. Selalu lewat validator sitasi,
    baik untuk jawaban langsung maupun jawaban tersimpan."""
    by_id = {context_id(h.rank): h.chunk for h in hits}
    checked = validate(raw, set(by_id))
    report = {
        "removed_citations": checked.report.removed_citations,
        "dropped_points": checked.report.dropped_points,
        "downgraded": checked.report.downgraded,
    }
    if checked.status != "answered":
        return abstain(checked.status, language, hits), report
    cited = sorted(checked.cited_ids, key=lambda c: int(c[1:]))
    body = {
        "status": "answered",
        "answer": checked.answer,
        "points": checked.points,
        "citations": [citation_card(cid, by_id[cid]) for cid in cited],
    }
    return body, report

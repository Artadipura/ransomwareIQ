import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.citations.validator import validate
from app.config import INDEX_DIR
from app.gemini_http import GeminiAPIError
from app.generation.fallback import ANSWERS, REASONS, reason_for
from app.generation.language import detect_language
from app.generation.prompts import (
    PROMPT_VERSION,
    RESPONSE_SCHEMA,
    SYSTEM_INSTRUCTION,
    build_user_message,
    context_id,
)
from app.retrieval.glossary import expand_query
from app.retrieval.tfidf import TfidfIndex, tokenize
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


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def snippet(text: str, limit: int = SNIPPET_CHARS, focus: str = "") -> str:
    """Kutipan pendek dari teks chunk. Kalau focus diisi, kutipan dimulai dari kalimat yang paling
    banyak memuat kata dari focus, supaya yang tampil adalah bagian yang benar-benar dikutip.
    Isinya tetap teks asli chunk, hanya titik mulainya yang dipilih."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    start = 0
    terms = set(tokenize(expand_query(focus))) if focus else set()
    if terms:
        starts = [0] + [m.end() for m in _SENTENCE_END.finditer(text)]
        best = (0, 0)
        for i, s in enumerate(starts):
            end = starts[i + 1] if i + 1 < len(starts) else len(text)
            # Kalimat pembuka yang cocok lebih diutamakan daripada jendela yang hanya
            # memuat kalimat cocok di bagian belakangnya.
            score = (len(terms & set(tokenize(text[s:end]))), len(terms & set(tokenize(text[s : s + limit]))))
            if score > best:
                best, start = score, s
    window = text[start : start + limit]
    cut = window if start + limit >= len(text) else window.rsplit(" ", 1)[0] + " ..."
    return ("... " if start else "") + cut


def citation_card(cid: str, chunk: dict, focus: str = "") -> dict:
    return {
        "id": cid,
        "source_title": chunk["source_title"],
        "section": chunk["section"],
        "page_start": chunk["page_start"],
        "page_end": chunk["page_end"],
        "url": chunk["url"],
        "snippet": snippet(chunk["text"], focus=focus),
    }


class AnswerService:
    """Alur tanya jawab. Tanpa keyword_index, error Gemini diteruskan ke pemanggil, dipakai oleh
    script evaluasi. Dengan keyword_index, error Gemini berubah menjadi respons mode cadangan."""

    def __init__(
        self,
        index: VectorIndex,
        embedder,
        generator,
        thresholds: Thresholds,
        k: int = TOP_K,
        keyword_index: TfidfIndex | None = None,
    ):
        self.index = index
        self.embedder = embedder
        self.generator = generator
        self.thresholds = thresholds
        self.k = k
        self.keyword_index = keyword_index

    def ask(self, question: str) -> AnswerResult:
        started = time.perf_counter()
        language = detect_language(question)
        try:
            query_vector = self.embedder.embed_query(question)
        except GeminiAPIError as e:
            if self.keyword_index is None:
                raise
            hits = [h for h in self.keyword_index.search(question, k=self.k) if h.score > 0]
            return self._fallback(e, "embedding", "keyword", hits, language, started, question)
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
            body = abstain("out_of_scope", language, hits, question)
            meta["decided_by"] = "threshold_out_of_scope"
        elif top_score < self.thresholds.insufficient:
            body = abstain("insufficient_evidence", language, hits, question)
            meta["decided_by"] = "threshold_insufficient"
        else:
            meta["generation_called"] = True
            gen_started = time.perf_counter()
            try:
                generated = self.generator.generate(
                    SYSTEM_INSTRUCTION, build_user_message(question, [h.chunk for h in hits], language), RESPONSE_SCHEMA
                )
            except GeminiAPIError as e:
                if self.keyword_index is None:
                    raise
                result = self._fallback(e, "generation", "semantic", hits, language, started, question)
                result.meta = {**meta, **result.meta}
                return result
            raw = generated.data
            meta["generation_ms"] = round((time.perf_counter() - gen_started) * 1000)
            meta["usage"] = generated.usage
            meta["retry_waits_s"] = generated.retry_waits
            meta["raw"] = raw
            body, meta["validation"] = body_from_model(raw, hits, language, question)
            meta["decided_by"] = "model"

        response = {"status": body["status"], "mode": "normal", **{k: v for k, v in body.items() if k != "status"}}
        response["latency_ms"] = round((time.perf_counter() - started) * 1000)
        return AnswerResult(response=response, meta=meta)

    def _fallback(
        self,
        error: GeminiAPIError,
        failed: str,
        retrieval: str,
        hits: list[Hit],
        language: str,
        started: float,
        question: str = "",
    ) -> AnswerResult:
        reason = reason_for(error)
        answer_key = "keyword_empty" if retrieval == "keyword" and not hits else retrieval
        response = {
            "status": "fallback",
            "mode": "fallback",
            "answer": ANSWERS[answer_key][language],
            "points": [],
            "citations": [citation_card(context_id(h.rank), h.chunk, question) for h in hits],
            "fallback": {"reason": reason, "message": REASONS[reason][language], "retrieval": retrieval},
            "latency_ms": round((time.perf_counter() - started) * 1000),
        }
        meta = {
            "language": language,
            "decided_by": "fallback",
            "failed_step": failed,
            "error": {"status": error.status, "kind": error.kind},
            "retrieved": retrieved_meta(hits),
        }
        return AnswerResult(response=response, meta=meta)


def retrieved_meta(hits: list[Hit]) -> list[dict]:
    return [{"id": context_id(h.rank), "chunk_id": h.chunk["chunk_id"], "score": round(h.score, 4)} for h in hits]


def abstain(status: str, language: str, hits: list[Hit], question: str = "") -> dict:
    sources = hits[:NEAREST_SOURCES] if status == "insufficient_evidence" else []
    return {
        "status": status,
        "answer": MESSAGES[status][language],
        "points": [],
        "citations": [citation_card(context_id(h.rank), h.chunk, question) for h in sources],
    }


def body_from_model(raw: dict, hits: list[Hit], language: str, question: str = "") -> tuple[dict, dict]:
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
        return abstain(checked.status, language, hits, question), report
    cited = sorted(checked.cited_ids, key=lambda c: int(c[1:]))
    body = {
        "status": "answered",
        "answer": checked.answer,
        "points": checked.points,
        "citations": [citation_card(cid, by_id[cid], focus_for(cid, checked.points, question)) for cid in cited],
    }
    return body, report


def focus_for(cid: str, points: list[dict], question: str) -> str:
    """Teks pemandu kutipan untuk satu sitasi: pertanyaan dan poin-poin yang mengutipnya."""
    return " ".join([question, *(p["text"] for p in points if cid in p["citations"])])

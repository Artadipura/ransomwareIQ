"""Aplikasi FastAPI: /api/health, /api/ask, dan /api/examples."""

import json
import logging
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app.config import EMBEDDING_DIM, INDEX_DIR, Settings, get_settings
from app.embeddings.gemini import GeminiEmbedder
from app.generation.answer import AnswerService, Thresholds
from app.generation.examples import load_examples
from app.generation.fallback import REASONS, UnavailableClient
from app.generation.gemini_client import GeminiGenerator
from app.retrieval.tfidf import TfidfIndex
from app.retrieval.vector_index import VectorIndex

log = logging.getLogger("ransomwareiq")

MAX_QUESTION_CHARS = 500
DEFAULT_RATE_LIMIT_PER_MINUTE = 5
# Batas waktu dipilih supaya embedding, generation, dan satu percobaan ulang masing-masing
# masih muat dalam maxDuration fungsi Vercel di vercel.json.
EMBED_TIMEOUT_S = 10.0
GENERATION_TIMEOUT_S = 20.0
# Setelah Gemini gagal, /api/health melaporkan mode cadangan selama jendela ini atau
# sampai ada panggilan yang berhasil.
FALLBACK_WINDOW_S = 120.0


class RateLimiter:
    """Batas request per IP di memori. Di serverless hanya berlaku per instance."""

    def __init__(self, limit: int, window: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.limit = limit
        self.window = window
        self.clock = clock
        self.hits: dict[str, deque] = {}
        self.lock = threading.Lock()

    def retry_after(self, key: str) -> int | None:
        """None kalau request boleh lewat, atau jumlah detik sampai boleh mencoba lagi."""
        now = self.clock()
        with self.lock:
            if len(self.hits) > 10_000:
                self.hits = {k: q for k, q in self.hits.items() if q and now - q[-1] < self.window}
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(1, int(self.window - (now - q[0])) + 1)
            q.append(now)
            return None


@dataclass
class GeminiStatus:
    configured: bool
    clock: Callable[[], float] = time.monotonic
    last_failure: float | None = None
    last_reason: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def record(self, result_meta: dict, response: dict) -> None:
        with self.lock:
            if response.get("mode") == "fallback":
                self.last_failure = self.clock()
                self.last_reason = response["fallback"]["reason"]
            elif result_meta.get("generation_called") or "embed_ms" in result_meta:
                self.last_failure = None
                self.last_reason = None

    def mode(self) -> tuple[str, str | None]:
        if not self.configured:
            return "fallback", "not_configured"
        with self.lock:
            if self.last_failure is not None and self.clock() - self.last_failure < FALLBACK_WINDOW_S:
                return "fallback", self.last_reason
        return "normal", None


@dataclass
class AppState:
    service: AnswerService | None
    examples: list[dict]
    settings: Settings
    status: GeminiStatus
    limiter: RateLimiter
    chunk_count: int
    load_error: str | None = None


def build_state(settings: Settings | None = None) -> AppState:
    settings = settings or get_settings()
    configured = bool(settings.api_key and settings.embedding_model and settings.generation_model)
    limit = int(os.environ.get("RATE_LIMIT_PER_MINUTE") or DEFAULT_RATE_LIMIT_PER_MINUTE)
    limiter = RateLimiter(limit)
    try:
        chunks = json.loads((INDEX_DIR / "chunks.json").read_text(encoding="utf-8"))
        index = VectorIndex.load(chunks, INDEX_DIR / "vectors.npz")
        thresholds = Thresholds.load()
    except (OSError, ValueError, KeyError) as e:
        log.error("Index gagal dimuat: %s", type(e).__name__)
        return AppState(None, [], settings, GeminiStatus(configured), limiter, 0, load_error=type(e).__name__)

    if configured:
        embedder = GeminiEmbedder(settings.api_key, settings.embedding_model, dim=EMBEDDING_DIM, timeout=EMBED_TIMEOUT_S)
        generator = GeminiGenerator(settings.api_key, settings.generation_model, timeout=GENERATION_TIMEOUT_S)
    else:
        embedder = generator = UnavailableClient("GEMINI_API_KEY atau model ID belum diisi.")
    service = AnswerService(index, embedder, generator, thresholds, keyword_index=TfidfIndex(chunks))
    return AppState(service, load_examples(chunks), settings, GeminiStatus(configured), limiter, len(chunks))


def error(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=headers)


def client_ip(request: Request) -> str:
    # Vercel menimpa x-forwarded-for dengan IP klien yang sebenarnya, jadi nilai pertama bisa dipakai.
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


def create_app(state_factory: Callable[[], AppState] = build_state) -> FastAPI:
    app = FastAPI(title="RansomwareIQ", docs_url=None, redoc_url=None, openapi_url=None)
    holder: dict[str, AppState] = {}
    holder_lock = threading.Lock()

    def state() -> AppState:
        # Index dimuat sekali per instance saat request pertama, bukan saat import.
        if "state" not in holder:
            with holder_lock:
                if "state" not in holder:
                    holder["state"] = state_factory()
        return holder["state"]

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.error("Error tak terduga di %s: %s", request.url.path, type(exc).__name__)
        return error(500, "internal_error", "Terjadi kesalahan di server. Coba lagi beberapa saat lagi.")

    @app.get("/api/health")
    def health() -> dict:
        s = state()
        mode, reason = s.status.mode()
        body = {
            "status": "ok" if s.service else "error",
            "mode": mode,
            "index_loaded": s.service is not None,
            "chunk_count": s.chunk_count,
            "embedding_model": s.settings.embedding_model,
            "generation_model": s.settings.generation_model,
        }
        if mode == "fallback":
            body["fallback_reason"] = reason
            body["fallback_message"] = REASONS[reason]["id"]
        return body

    @app.get("/api/examples")
    def examples() -> dict:
        return {"examples": state().examples}

    @app.post("/api/ask")
    async def ask(request: Request) -> JSONResponse:
        s = state()
        wait = s.limiter.retry_after(client_ip(request))
        if wait is not None:
            return error(
                429,
                "rate_limited",
                f"Terlalu banyak pertanyaan dalam waktu singkat. Coba lagi dalam {wait} detik.",
                headers={"Retry-After": str(wait)},
            )
        try:
            payload = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            payload = None
        question = payload.get("question") if isinstance(payload, dict) else None
        if not isinstance(question, str):
            return error(400, "invalid_input", "Kirim pertanyaan sebagai teks di field question.")
        question = question.strip()
        if not question:
            return error(400, "invalid_input", "Pertanyaan tidak boleh kosong.")
        if len(question) > MAX_QUESTION_CHARS:
            return error(400, "invalid_input", f"Pertanyaan maksimal {MAX_QUESTION_CHARS} karakter.")
        if s.service is None:
            return error(500, "index_unavailable", "Index dokumen belum termuat di server. Coba lagi nanti.")

        result = await run_in_threadpool(s.service.ask, question)
        s.status.record(result.meta, result.response)
        return JSONResponse(result.response)

    return app

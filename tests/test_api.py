"""Test API dengan Gemini disimulasikan lewat transport tiruan. Tidak butuh API key atau internet."""

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import INDEX_DIR, Settings
from app.embeddings.gemini import GeminiEmbedder
from app.gemini_http import GeminiAPIError
from app.generation.answer import AnswerService, Thresholds
from app.generation.examples import load_examples
from app.generation.fallback import UnavailableClient
from app.generation.gemini_client import GeminiGenerator
from app.retrieval.tfidf import TfidfIndex
from app.retrieval.vector_index import VectorIndex
from app.web import AppState, GeminiStatus, RateLimiter, build_state, create_app

CHUNKS = json.loads((INDEX_DIR / "chunks.json").read_text(encoding="utf-8"))
INDEX = VectorIndex.load(CHUNKS, INDEX_DIR / "vectors.npz")
TFIDF = TfidfIndex(CHUNKS)

# Vektor chunk pertama memberi skor 1.0 sehingga lolos kedua ambang.
ON_TOPIC = INDEX.vectors[0].tolist()
# Kebalikan rata-rata semua vektor dokumen, skornya jauh di bawah ambang di luar topik.
_off = -INDEX.vectors.mean(axis=0)
OFF_TOPIC = (_off / np.linalg.norm(_off)).tolist()

ANSWER = {
    "status": "answered",
    "answer": "Simpan backup secara offline.",
    "points": [{"text": "Backup offline dan terenkripsi.", "citations": ["c1"]}, {"text": "Palsu.", "citations": ["c9"]}],
}


def embed_ok(vector=ON_TOPIC):
    return {"embeddings": [{"values": vector}]}


def gen_ok(raw=ANSWER):
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(raw)}]}, "finishReason": "STOP"}]}


def http_error(status):
    return GeminiAPIError(f"Gemini API mengembalikan HTTP {status}", status=status)


TIMEOUT = GeminiAPIError("Gemini API tidak menjawab sebelum batas waktu.", kind="timeout")


class Script:
    """Transport tiruan yang mengembalikan hasil sesuai urutan, lalu mengulang hasil terakhir."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self, url, body, headers, timeout):
        self.calls += 1
        item = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(item, Exception):
            raise item
        return item


def make_client(embed=None, gen=None, limit=100, configured=True):
    embed = embed or Script(embed_ok())
    gen = gen or Script(gen_ok())
    if configured:
        embedder = GeminiEmbedder("k", "gemini-embedding-001", dim=768, transport=embed, sleep=lambda s: None)
        generator = GeminiGenerator("k", "gemini-test", transport=gen, sleep=lambda s: None)
        settings = Settings("k", "gemini-embedding-001", "gemini-test")
    else:
        embedder = generator = UnavailableClient("belum diisi")
        settings = Settings(None, None, None)
    service = AnswerService(INDEX, embedder, generator, Thresholds.load(), keyword_index=TFIDF)
    state = AppState(service, load_examples(CHUNKS), settings, GeminiStatus(configured), RateLimiter(limit), len(CHUNKS))
    return TestClient(create_app(lambda: state)), embed, gen


def ask(client, question="Why should ransomware backups be kept offline?"):
    return client.post("/api/ask", json={"question": question})


# Health dan contoh


def test_health_reports_index_and_models():
    client, _, _ = make_client()
    body = client.get("/api/health").json()
    assert body == {
        "status": "ok",
        "mode": "normal",
        "index_loaded": True,
        "chunk_count": len(CHUNKS),
        "embedding_model": "gemini-embedding-001",
        "generation_model": "gemini-test",
    }


def test_health_without_key_reports_fallback():
    client, _, _ = make_client(configured=False)
    body = client.get("/api/health").json()
    assert body["mode"] == "fallback" and body["fallback_reason"] == "not_configured"
    assert body["index_loaded"] is True


def test_build_state_without_key_loads_real_index(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    state = build_state(Settings(None, None, None))
    assert state.chunk_count == len(CHUNKS) > 0
    assert state.limiter.limit == 3
    client = TestClient(create_app(lambda: state))
    r = ask(client).json()
    assert r["mode"] == "fallback" and r["fallback"]["reason"] == "not_configured"
    assert r["fallback"]["retrieval"] == "keyword"


def test_examples_are_cached_and_validated():
    client, embed, gen = make_client()
    examples = client.get("/api/examples").json()["examples"]
    assert 4 <= len(examples) <= 6
    for ex in examples:
        assert ex["cached"] is True
        cited = {cid for p in ex["points"] for cid in p["citations"]}
        assert cited <= {c["id"] for c in ex["citations"]}
    assert embed.calls == 0 and gen.calls == 0


# Jalur normal


def test_answered_response_follows_contract():
    client, _, gen = make_client()
    r = ask(client)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "answered" and body["mode"] == "normal"
    assert set(body) == {"status", "mode", "answer", "points", "citations", "latency_ms"}
    assert [c["id"] for c in body["citations"]] == ["c1"]
    assert body["citations"][0]["source_title"] == CHUNKS[0]["source_title"]
    assert gen.calls == 1


def test_off_topic_is_refused_without_generation():
    client, _, gen = make_client(embed=Script(embed_ok(OFF_TOPIC)))
    body = ask(client, "Resep rendang yang enak bagaimana?").json()
    assert body["status"] == "out_of_scope" and body["mode"] == "normal"
    assert gen.calls == 0


# Mode cadangan


@pytest.mark.parametrize(
    "failure, reason, embed_calls",
    [
        (http_error(429), "quota", 1),
        (http_error(503), "unavailable", 2),
        (TIMEOUT, "timeout", 1),
    ],
)
def test_embedding_failure_falls_back_to_keyword_search(failure, reason, embed_calls):
    client, embed, gen = make_client(embed=Script(failure))
    body = ask(client, "How do I keep backups safe from ransomware?").json()
    assert body["status"] == "fallback" and body["mode"] == "fallback"
    assert body["fallback"]["reason"] == reason
    assert body["fallback"]["retrieval"] == "keyword"
    assert body["points"] == []
    assert 0 < len(body["citations"]) <= 5
    assert embed.calls == embed_calls and gen.calls == 0
    assert client.get("/api/health").json()["mode"] == "fallback"


@pytest.mark.parametrize(
    "failure, reason, gen_calls",
    [
        (http_error(429), "quota", 1),
        (http_error(503), "unavailable", 2),
        (TIMEOUT, "timeout", 1),
        ({"candidates": [{"content": {"parts": [{"text": "bukan json"}]}, "finishReason": "STOP"}]}, "invalid_output", 1),
    ],
)
def test_generation_failure_shows_semantic_sources(failure, reason, gen_calls):
    client, _, gen = make_client(gen=Script(failure))
    body = ask(client, "Kenapa backup harus offline?").json()
    assert body["status"] == "fallback"
    assert body["fallback"] == {
        "reason": reason,
        "message": body["fallback"]["message"],
        "retrieval": "semantic",
    }
    assert body["answer"].startswith("Jawaban AI sedang tidak tersedia")
    assert [c["id"] for c in body["citations"]] == ["c1", "c2", "c3", "c4", "c5"]
    assert gen.calls == gen_calls


def test_503_then_success_on_retry_answers_normally():
    client, _, gen = make_client(gen=Script(http_error(503), gen_ok()))
    body = ask(client).json()
    assert body["status"] == "answered" and gen.calls == 2


def test_health_returns_to_normal_after_success():
    client, _, _ = make_client(gen=Script(http_error(429), gen_ok()))
    assert ask(client).json()["mode"] == "fallback"
    assert client.get("/api/health").json()["mode"] == "fallback"
    assert ask(client).json()["mode"] == "normal"
    assert client.get("/api/health").json()["mode"] == "normal"


# Validasi input dan rate limit


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"question": "   "}, "tidak boleh kosong"),
        ({"question": "a" * 501}, "maksimal 500 karakter"),
        ({"question": 42}, "field question"),
        ({}, "field question"),
        (["question"], "field question"),
    ],
)
def test_invalid_input_returns_400_in_indonesian(payload, message):
    client, embed, _ = make_client()
    r = client.post("/api/ask", json=payload)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_input"
    assert message in r.json()["error"]["message"]
    assert embed.calls == 0


def test_body_that_is_not_json_returns_400():
    client, _, _ = make_client()
    r = client.post("/api/ask", content=b"{bukan json", headers={"content-type": "application/json"})
    assert r.status_code == 400


def test_question_of_exactly_500_chars_is_accepted():
    client, _, _ = make_client()
    assert ask(client, "backup " * 71 + "abc").status_code == 200


def test_rate_limit_per_ip():
    client, _, _ = make_client(limit=2)
    headers = {"x-forwarded-for": "203.0.113.7"}
    for _ in range(2):
        assert client.post("/api/ask", json={"question": "backup"}, headers=headers).status_code == 200
    r = client.post("/api/ask", json={"question": "backup"}, headers=headers)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["Retry-After"]) >= 1
    other = client.post("/api/ask", json={"question": "backup"}, headers={"x-forwarded-for": "198.51.100.1"})
    assert other.status_code == 200


def test_rate_limiter_window_slides():
    now = [0.0]
    limiter = RateLimiter(2, window=60, clock=lambda: now[0])
    assert limiter.retry_after("a") is None and limiter.retry_after("a") is None
    assert limiter.retry_after("a") == 61
    now[0] = 60.0
    assert limiter.retry_after("a") is None


def test_unexpected_error_returns_generic_500():
    class Broken:
        def embed_query(self, text):
            raise RuntimeError("detail internal yang tidak boleh bocor")

    service = AnswerService(INDEX, Broken(), None, Thresholds.load(), keyword_index=TFIDF)
    state = AppState(service, [], Settings("k", "e", "g"), GeminiStatus(True), RateLimiter(10), len(CHUNKS))
    client = TestClient(create_app(lambda: state), raise_server_exceptions=False)
    r = ask(client)
    assert r.status_code == 500
    assert "detail internal" not in r.text
    assert r.json()["error"]["code"] == "internal_error"


def test_missing_index_is_reported():
    state = AppState(None, [], Settings("k", "e", "g"), GeminiStatus(True), RateLimiter(10), 0, load_error="OSError")
    client = TestClient(create_app(lambda: state))
    health = client.get("/api/health").json()
    assert health["index_loaded"] is False and health["chunk_count"] == 0 and health["status"] == "error"
    assert ask(client).status_code == 500


def test_vercel_entrypoint_serves_api_paths(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    from api.index import app as entry

    c = TestClient(entry)
    assert c.get("/api/health").json()["chunk_count"] > 0
    assert c.get("/health").status_code == 200
    assert len(c.get("/api/examples").json()["examples"]) == 6
    r = c.post("/api/ask", json={"question": ""})
    assert r.status_code == 400 and "error" in r.json()

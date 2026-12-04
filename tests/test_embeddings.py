import numpy as np
import pytest

from app.config import get_settings
from app.embeddings.gemini import TASK_DOCUMENT, TASK_QUERY, EmbeddingError, GeminiEmbedder


class FakeTransport:
    """Meniru batchEmbedContents. Bisa diatur untuk gagal beberapa kali dengan status tertentu."""

    def __init__(self, dim=4, fail_with=()):
        self.dim = dim
        self.fail_with = list(fail_with)
        self.calls = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append((url, body, headers, timeout))
        if self.fail_with:
            raise EmbeddingError("gagal", status=self.fail_with.pop(0))
        return {"embeddings": [{"values": [float(i + 1)] * self.dim} for i in range(len(body["requests"]))]}


def _embedder(transport, **kw):
    return GeminiEmbedder("test-key", "gemini-embedding-001", dim=transport.dim, transport=transport, sleep=lambda s: None, **kw)


def test_request_shape_and_normalized_output():
    t = FakeTransport()
    vecs = _embedder(t).embed(["a", "b"], TASK_DOCUMENT, titles=["T1", "T2"])
    url, body, headers, _ = t.calls[0]
    assert url.endswith("/models/gemini-embedding-001:batchEmbedContents")
    assert headers["x-goog-api-key"] == "test-key"
    req = body["requests"][0]
    assert req["taskType"] == TASK_DOCUMENT
    assert req["outputDimensionality"] == 4
    assert req["title"] == "T1"
    assert vecs.shape == (2, 4)
    assert np.allclose(np.linalg.norm(vecs, axis=1), 1.0)


def test_query_has_no_title_and_uses_query_task():
    t = FakeTransport()
    vec = _embedder(t).embed_query("apa itu backup")
    req = t.calls[0][1]["requests"][0]
    assert req["taskType"] == TASK_QUERY
    assert "title" not in req
    assert vec.shape == (4,)


def test_batches_of_100():
    t = FakeTransport()
    vecs = _embedder(t).embed([f"t{i}" for i in range(250)], TASK_DOCUMENT)
    assert [len(c[1]["requests"]) for c in t.calls] == [100, 100, 50]
    assert vecs.shape == (250, 4)


def test_one_retry_on_500_then_success():
    t = FakeTransport(fail_with=[500])
    _embedder(t).embed_query("x")
    assert len(t.calls) == 2


def test_gives_up_after_retry_limit():
    t = FakeTransport(fail_with=[502, 502])
    with pytest.raises(EmbeddingError):
        _embedder(t).embed_query("x")
    assert len(t.calls) == 2


def test_api_path_never_retries_quota():
    t = FakeTransport(fail_with=[429])
    with pytest.raises(EmbeddingError) as err:
        _embedder(t).embed_query("x")
    assert err.value.status == 429
    assert len(t.calls) == 1


def test_api_path_retries_503_once():
    t = FakeTransport(fail_with=[503])
    _embedder(t).embed_query("x")
    assert len(t.calls) == 2


def test_no_retry_on_client_error():
    t = FakeTransport(fail_with=[400])
    with pytest.raises(EmbeddingError):
        _embedder(t).embed_query("x")
    assert len(t.calls) == 1


def test_missing_key_or_model_rejected():
    with pytest.raises(EmbeddingError, match="GEMINI_API_KEY"):
        GeminiEmbedder("", "gemini-embedding-001")
    with pytest.raises(EmbeddingError, match="GEMINI_EMBEDDING_MODEL"):
        GeminiEmbedder("key", None)


def test_wrong_dimension_rejected():
    t = FakeTransport(dim=3)
    embedder = GeminiEmbedder("k", "m", dim=4, transport=t, sleep=lambda s: None)
    with pytest.raises(EmbeddingError, match="Dimensi"):
        embedder.embed_query("x")


@pytest.mark.live
@pytest.mark.skipif(not get_settings().api_key, reason="GEMINI_API_KEY tidak ada")
def test_live_query_embedding():
    from app.config import EMBEDDING_DIM

    settings = get_settings()
    vec = GeminiEmbedder(settings.api_key, settings.embedding_model, dim=EMBEDDING_DIM).embed_query("offline backups")
    assert vec.shape == (EMBEDDING_DIM,)
    assert abs(float(np.linalg.norm(vec)) - 1.0) < 1e-4


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def test_batches_split_by_token_budget():
    t = FakeTransport()
    clock = FakeClock()
    embedder = GeminiEmbedder("k", "m", dim=4, transport=t, sleep=clock.sleep, clock=clock, tokens_per_minute=1000)
    texts = ["x" * 1600] * 5  # sekitar 400 token per teks
    vecs = embedder.embed(texts, TASK_DOCUMENT)
    assert vecs.shape == (5, 4)
    assert [len(c[1]["requests"]) for c in t.calls] == [2, 2, 1]


def test_pacing_waits_for_token_window():
    t = FakeTransport()
    clock = FakeClock()
    embedder = GeminiEmbedder("k", "m", dim=4, transport=t, sleep=clock.sleep, clock=clock, tokens_per_minute=1000)
    embedder.embed(["x" * 1600] * 5, TASK_DOCUMENT)
    # Batch kedua dan ketiga masing-masing harus menunggu jendela 60 detik bergeser.
    assert len(clock.sleeps) == 2
    assert all(s >= 60 for s in clock.sleeps)


def test_no_pacing_without_budget():
    t = FakeTransport()
    clock = FakeClock()
    embedder = GeminiEmbedder("k", "m", dim=4, transport=t, sleep=clock.sleep, clock=clock)
    embedder.embed(["x" * 1600] * 5, TASK_DOCUMENT)
    assert clock.sleeps == []
    assert len(t.calls) == 1

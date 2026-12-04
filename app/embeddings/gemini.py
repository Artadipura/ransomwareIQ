import json
import time
from collections import deque
import urllib.error
import urllib.request
from collections.abc import Callable

import numpy as np

from app.ingestion.tokens import estimate_tokens

API_BASE = "https://generativelanguage.googleapis.com/v1beta"
BATCH_SIZE = 100
TASK_DOCUMENT = "RETRIEVAL_DOCUMENT"
TASK_QUERY = "RETRIEVAL_QUERY"
# Batas free tier gemini-embedding-001 adalah 30.000 token per menit per project.
# Build index memakai anggaran di bawahnya karena jumlah token di sini hanya perkiraan.
FREE_TIER_TOKENS_PER_MINUTE = 30_000
BUILD_TOKENS_PER_MINUTE = 20_000

# Transport menerima (url, body, headers, timeout) dan mengembalikan JSON hasil
# decode. Dipisah supaya test bisa memakai transport tiruan tanpa internet.
Transport = Callable[[str, dict, dict, float], dict]


class EmbeddingError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def urllib_transport(url: str, body: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # Isi respons error tidak diteruskan karena bisa memuat detail request.
        raise EmbeddingError(f"Gemini API mengembalikan HTTP {e.code}", status=e.code) from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise EmbeddingError(f"Gagal menghubungi Gemini API: {type(e).__name__}") from None


def normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (vectors / norms).astype(np.float32)


class GeminiEmbedder:
    def __init__(
        self,
        api_key: str,
        model: str,
        dim: int = 768,
        timeout: float = 20.0,
        retries: int = 1,
        retry_wait: float = 2.0,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
        tokens_per_minute: int | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        if not api_key:
            raise EmbeddingError("GEMINI_API_KEY belum diisi.")
        if not model:
            raise EmbeddingError("GEMINI_EMBEDDING_MODEL belum diisi.")
        self.api_key = api_key
        self.model = model.removeprefix("models/")
        self.dim = dim
        self.timeout = timeout
        self.retries = retries
        self.retry_wait = retry_wait
        self.transport = transport
        self.sleep = sleep
        self.tokens_per_minute = tokens_per_minute
        self.clock = clock
        self._sent: deque[tuple[float, int]] = deque()

    def _batches(self, sizes: list[int]) -> list[tuple[int, int]]:
        """Rentang indeks per request. Dibatasi jumlah teks dan, kalau diatur, jumlah token per menit."""
        batches, start, total = [], 0, 0
        for i, size in enumerate(sizes):
            too_many = i - start >= BATCH_SIZE
            too_big = self.tokens_per_minute is not None and total + size > self.tokens_per_minute
            if i > start and (too_many or too_big):
                batches.append((start, i))
                start, total = i, 0
            total += size
        if start < len(sizes):
            batches.append((start, len(sizes)))
        return batches

    def _wait_for_budget(self, tokens: int) -> None:
        if self.tokens_per_minute is None:
            return
        while True:
            now = self.clock()
            while self._sent and now - self._sent[0][0] >= 60:
                self._sent.popleft()
            used = sum(t for _, t in self._sent)
            if not self._sent or used + tokens <= self.tokens_per_minute:
                return
            self.sleep(60 - (now - self._sent[0][0]) + 0.5)

    def _request(self, body: dict) -> dict:
        url = f"{API_BASE}/models/{self.model}:batchEmbedContents"
        headers = {"Content-Type": "application/json", "x-goog-api-key": self.api_key}
        for attempt in range(self.retries + 1):
            try:
                return self.transport(url, body, headers, self.timeout)
            except EmbeddingError as e:
                retryable = e.status is None or e.status == 429 or e.status >= 500
                if attempt >= self.retries or not retryable:
                    raise
                self.sleep(self.retry_wait * (2**attempt))
        raise AssertionError("tidak terjangkau")

    def embed(self, texts: list[str], task_type: str, titles: list[str] | None = None) -> np.ndarray:
        """Embedding ternormalisasi, satu baris per teks."""
        out = []
        sizes = [estimate_tokens(t) + (estimate_tokens(titles[i]) if titles else 0) for i, t in enumerate(texts)]
        for start, end in self._batches(sizes):
            batch = texts[start:end]
            batch_tokens = sum(sizes[start:end])
            self._wait_for_budget(batch_tokens)
            requests = []
            for i, text in enumerate(batch):
                req = {
                    "model": f"models/{self.model}",
                    "content": {"parts": [{"text": text}]},
                    "taskType": task_type,
                    "outputDimensionality": self.dim,
                }
                if titles and task_type == TASK_DOCUMENT:
                    req["title"] = titles[start + i]
                requests.append(req)
            data = self._request({"requests": requests})
            self._sent.append((self.clock(), batch_tokens))
            embeddings = data.get("embeddings", [])
            if len(embeddings) != len(batch):
                raise EmbeddingError("Jumlah embedding dari API tidak sama dengan jumlah teks.")
            out.extend(e["values"] for e in embeddings)
        vectors = np.asarray(out, dtype=np.float32).reshape(len(texts), -1)
        if len(texts) and vectors.shape[1] != self.dim:
            raise EmbeddingError(f"Dimensi embedding {vectors.shape[1]}, seharusnya {self.dim}.")
        return normalize(vectors)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text], TASK_QUERY)[0]

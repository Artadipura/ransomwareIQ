import json
from pathlib import Path

import numpy as np

from app.config import EMBEDDING_DIM, ROOT
from app.embeddings.gemini import TASK_QUERY, EmbeddingError, GeminiEmbedder

QUERY_CACHE = ROOT / "data" / "evaluation" / "experiments" / "query_embeddings.json"


class QueryEmbeddings:
    """Cache embedding pertanyaan evaluasi supaya evaluasi ulang tidak memanggil API lagi."""

    def __init__(self, embedder: GeminiEmbedder | None, model: str | None, path: Path = QUERY_CACHE):
        self.embedder = embedder
        self.model = model
        self.path = path
        self.cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def get(self, text: str) -> np.ndarray:
        key = f"{self.model}|{EMBEDDING_DIM}|{TASK_QUERY}|{text}"
        if key not in self.cache:
            if self.embedder is None:
                raise EmbeddingError("GEMINI_API_KEY belum diisi dan embedding pertanyaan belum ada di cache.")
            self.cache[key] = self.embedder.embed_query(text).tolist()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.cache), encoding="utf-8")
        return np.asarray(self.cache[key], dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self.get(text)

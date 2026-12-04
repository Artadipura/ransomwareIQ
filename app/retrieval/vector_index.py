import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class Hit:
    chunk: dict
    score: float
    rank: int


def chunks_digest(chunks: list[dict]) -> str:
    """Hash isi chunk, dipakai untuk memastikan vectors.npz dibangun dari chunks.json yang sama."""
    payload = json.dumps([[c["chunk_id"], c["section"], c["text"]] for c in chunks], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def document_title(chunk: dict) -> str:
    return f"{chunk['source_title']}: {chunk['section']}"


def save_vectors(path: Path, vectors: np.ndarray, chunks: list[dict], meta: dict) -> None:
    meta = {**meta, "chunks_sha256": chunks_digest(chunks), "count": len(chunks), "dim": int(vectors.shape[1])}
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        path,
        vectors=vectors.astype(np.float32),
        chunk_ids=np.array([c["chunk_id"] for c in chunks]),
        meta=np.array(json.dumps(meta)),
    )


def rank_by_score(scores: np.ndarray, chunks: list[dict], k: int | None) -> list[Hit]:
    order = np.argsort(-scores, kind="stable")
    if k is not None:
        order = order[:k]
    return [Hit(chunks[i], float(scores[i]), rank) for rank, i in enumerate(order, start=1)]


class VectorIndex:
    def __init__(self, chunks: list[dict], vectors: np.ndarray, meta: dict):
        if len(chunks) != len(vectors):
            raise ValueError("Jumlah chunk dan vektor tidak sama.")
        self.chunks = chunks
        self.vectors = vectors.astype(np.float32)
        self.meta = meta

    @classmethod
    def load(cls, chunks: list[dict], path: Path) -> "VectorIndex":
        data = np.load(path, allow_pickle=False)
        meta = json.loads(str(data["meta"]))
        ids = [str(x) for x in data["chunk_ids"]]
        if ids != [c["chunk_id"] for c in chunks] or meta.get("chunks_sha256") != chunks_digest(chunks):
            raise ValueError(f"{path.name} tidak cocok dengan chunks.json. Jalankan ulang scripts/build_index.py.")
        return cls(chunks, data["vectors"], meta)

    def search(self, query_vector: np.ndarray, k: int | None = 5) -> list[Hit]:
        """Cosine similarity. Vektor dokumen dan query sudah dinormalisasi, jadi cukup dot product."""
        return rank_by_score(self.vectors @ query_vector.astype(np.float32), self.chunks, k)

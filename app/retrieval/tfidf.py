import math
import re
from collections import Counter

import numpy as np

from app.retrieval.glossary import expand_query
from app.retrieval.vector_index import Hit, rank_by_score

_TOKEN = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*")

STOPWORDS = frozenset(
    """a an and are as at be been but by can could did do does for from had has have how if in into is it its
    may might more most must no not of on or our should so such than that the their them then there these they
    this those to too up use used using was we were what when where which while who why will with would your you
    apa yang dan di ke dari untuk dengan ini itu atau adalah dalam pada juga akan bisa kalau jika saat apakah
    bagaimana kenapa mengapa siapa kapan perlu harus sebaiknya oleh tidak belum sudah ada""".split()
)


def tokenize(text: str) -> list[str]:
    tokens = []
    for tok in _TOKEN.findall(text.casefold()):
        if tok in STOPWORDS or len(tok) < 2:
            continue
        tokens.append(tok)
        # Kode seperti "pr.ds-11" atau "multi-factor" juga dipecah supaya bagian-bagiannya bisa cocok.
        if "." in tok or "-" in tok:
            tokens += [p for p in re.split(r"[.\-]", tok) if len(p) >= 2 and p not in STOPWORDS]
    return tokens


def chunk_document(chunk: dict) -> str:
    return f"{chunk['section']}\n{chunk['text']}"


class TfidfIndex:
    """TF-IDF dengan tf sublinear dan idf halus, dibangun dari chunks.json saat aplikasi start."""

    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        docs = [Counter(tokenize(chunk_document(c))) for c in chunks]
        df: Counter[str] = Counter()
        for d in docs:
            df.update(d.keys())
        self.vocab = {term: i for i, term in enumerate(sorted(df))}
        n = len(chunks)
        self.idf = np.array([math.log((1 + n) / (1 + df[t])) + 1 for t in sorted(df)], dtype=np.float32)
        matrix = np.zeros((n, len(self.vocab)), dtype=np.float32)
        for row, d in enumerate(docs):
            for term, count in d.items():
                matrix[row, self.vocab[term]] = 1 + math.log(count)
        matrix *= self.idf
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        self.matrix = matrix / norms

    def vectorize(self, text: str) -> np.ndarray:
        vec = np.zeros(len(self.vocab), dtype=np.float32)
        for term, count in Counter(tokenize(text)).items():
            idx = self.vocab.get(term)
            if idx is not None:
                vec[idx] = (1 + math.log(count)) * self.idf[idx]
        norm = np.linalg.norm(vec)
        return vec / norm if norm else vec

    def search(self, query: str, k: int | None = 5, use_glossary: bool = True) -> list[Hit]:
        text = expand_query(query) if use_glossary else query
        return rank_by_score(self.matrix @ self.vectorize(text), self.chunks, k)

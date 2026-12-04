"""Recall@k dan MRR untuk retrieval. Relevansi dicek di level sumber dan halaman fisik atau bagian, bukan chunk_id."""

from app.retrieval.vector_index import Hit


def is_relevant(chunk: dict, relevant: list[dict]) -> bool:
    for rel in relevant:
        if chunk["source_id"] != rel["source_id"]:
            continue
        pages = rel.get("pages")
        if pages and chunk.get("page_start") is not None:
            if any(chunk["page_start"] <= p <= chunk["page_end"] for p in pages):
                return True
        sections = rel.get("sections")
        if sections and any(chunk["section"].startswith(f"{s} ") or chunk["section"] == s for s in sections):
            return True
    return False


def first_relevant_rank(hits: list[Hit], relevant: list[dict]) -> int | None:
    for hit in hits:
        if is_relevant(hit.chunk, relevant):
            return hit.rank
    return None


def summarize(ranks: list[int | None], k: int = 5) -> dict:
    """ranks berisi peringkat hasil relevan pertama per pertanyaan di urutan lengkap, None kalau tidak ada."""
    n = len(ranks)
    if n == 0:
        return {"n": 0, f"recall@{k}": None, "mrr": None}
    recall = sum(1 for r in ranks if r is not None and r <= k) / n
    mrr = sum(1 / r for r in ranks if r is not None) / n
    return {"n": n, f"recall@{k}": round(recall, 4), "mrr": round(mrr, 4)}

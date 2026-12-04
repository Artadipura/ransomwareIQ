from collections import defaultdict
from collections.abc import Callable

from app.retrieval.metrics import first_relevant_rank, is_relevant, summarize
from app.retrieval.vector_index import Hit

# Fungsi pencarian menerima teks pertanyaan dan mengembalikan urutan lengkap hasil.
SearchFn = Callable[[str], list[Hit]]


def retrieval_items(golden: dict) -> list[dict]:
    return [q for q in golden["items"] if q.get("relevant")]


def unresolvable(items: list[dict], chunks: list[dict]) -> list[str]:
    """ID pertanyaan yang label relevansinya tidak cocok dengan chunk mana pun."""
    return [q["id"] for q in items if not any(is_relevant(c, q["relevant"]) for c in chunks)]


def evaluate(items: list[dict], search: SearchFn, k: int = 5) -> dict:
    per_question = []
    groups: dict[str, list[int | None]] = defaultdict(list)
    for q in items:
        hits = search(q["question"])
        rank = first_relevant_rank(hits, q["relevant"])
        per_question.append(
            {"id": q["id"], "rank": rank, "top": [h.chunk["chunk_id"] for h in hits[:k]]}
        )
        groups["all"].append(rank)
        groups[f"lang:{q['language']}"].append(rank)
        groups[f"cat:{q['category']}"].append(rank)
    return {
        "summary": {name: summarize(ranks, k) for name, ranks in sorted(groups.items())},
        "per_question": per_question,
    }

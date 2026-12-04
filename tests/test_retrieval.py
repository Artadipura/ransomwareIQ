import numpy as np
import pytest

from app.retrieval.evaluate import evaluate, unresolvable
from app.retrieval.glossary import expand_query
from app.retrieval.metrics import first_relevant_rank, is_relevant, summarize
from app.retrieval.tfidf import TfidfIndex, tokenize
from app.retrieval.vector_index import Hit, VectorIndex, save_vectors


def _chunk(cid, source, section, text, pages=(None, None)):
    return {
        "chunk_id": cid,
        "source_id": source,
        "source_title": source.upper(),
        "section": section,
        "text": text,
        "page_start": pages[0],
        "page_end": pages[1],
    }


CHUNKS = [
    _chunk("c0", "cisa_srg", "Preparing", "Maintain offline encrypted backups and test restoration regularly.", (5, 6)),
    _chunk("c1", "cisa_srg", "Phishing", "Implement DMARC and user awareness training against phishing emails.", (10, 11)),
    _chunk("c2", "nist_sp80061r3", "Incident Response", "Containment prevents the expansion of an incident.", (40, 40)),
    _chunk("c3", "mitre_attack", "T1490 Inhibit System Recovery", "Adversaries delete shadow copies with vssadmin."),
    _chunk("c4", "mitre_attack", "M1053 Data Backup", "Take and store data backups offline."),
]


def test_tokenize_keeps_codes_and_splits_parts():
    toks = tokenize("PR.DS-11 requires multi-factor auth and the backups")
    assert "pr.ds-11" in toks and "ds" in toks and "11" in toks
    assert "multi-factor" in toks and "factor" in toks
    assert "the" not in toks and "and" not in toks


def test_glossary_expands_indonesian_terms_longest_first():
    expanded = expand_query("Bagaimana autentikasi multifaktor dan cadangan data?")
    assert "multi-factor authentication MFA" in expanded
    assert "backup" in expanded
    assert expand_query("What is MFA?") == "What is MFA?"


def test_tfidf_ranks_matching_chunk_first():
    index = TfidfIndex(CHUNKS)
    assert index.search("offline backups restoration", k=1)[0].chunk["chunk_id"] in {"c0", "c4"}
    assert index.search("DMARC phishing", k=1)[0].chunk["chunk_id"] == "c1"


def test_tfidf_glossary_helps_indonesian_query():
    index = TfidfIndex(CHUNKS)
    plain = index.search("penahanan insiden", k=None, use_glossary=False)
    expanded = index.search("penahanan insiden", k=None)
    assert plain[0].score == 0.0
    assert expanded[0].chunk["chunk_id"] == "c2"


def test_tfidf_unknown_query_returns_zero_scores():
    hits = TfidfIndex(CHUNKS).search("xyzzy", k=3)
    assert len(hits) == 3 and all(h.score == 0.0 for h in hits)


def test_vector_index_search_and_roundtrip(tmp_path):
    vecs = np.eye(5, 4, dtype=np.float32)
    vecs[4] = [0, 0, 0, 1]
    path = tmp_path / "v.npz"
    save_vectors(path, vecs, CHUNKS, {"embedding_model": "fake"})
    index = VectorIndex.load(CHUNKS, path)
    hits = index.search(np.array([0, 1, 0, 0], dtype=np.float32), k=2)
    assert hits[0].chunk["chunk_id"] == "c1" and hits[0].rank == 1
    assert index.meta["embedding_model"] == "fake"


def test_vector_index_rejects_changed_chunks(tmp_path):
    path = tmp_path / "v.npz"
    save_vectors(path, np.eye(5, 4, dtype=np.float32), CHUNKS, {})
    changed = [dict(c) for c in CHUNKS]
    changed[0]["text"] = "different"
    with pytest.raises(ValueError, match="tidak cocok"):
        VectorIndex.load(changed, path)


def test_relevance_by_page_overlap_and_section():
    assert is_relevant(CHUNKS[0], [{"source_id": "cisa_srg", "pages": [6]}])
    assert not is_relevant(CHUNKS[0], [{"source_id": "cisa_srg", "pages": [7]}])
    assert not is_relevant(CHUNKS[0], [{"source_id": "nist_ir8374", "pages": [5]}])
    assert is_relevant(CHUNKS[3], [{"source_id": "mitre_attack", "sections": ["T1490"]}])
    assert not is_relevant(CHUNKS[3], [{"source_id": "mitre_attack", "sections": ["T149"]}])


def test_metrics():
    hits = [Hit(c, 1.0 - i / 10, i + 1) for i, c in enumerate(CHUNKS)]
    assert first_relevant_rank(hits, [{"source_id": "mitre_attack", "sections": ["M1053"]}]) == 5
    s = summarize([1, 2, None, 6], k=5)
    assert s["recall@5"] == 0.5
    assert s["mrr"] == round((1 + 0.5 + 1 / 6) / 4, 4)


def test_evaluate_groups_and_unresolvable():
    items = [
        {"id": "q1", "question": "backups offline", "language": "en", "category": "in_scope",
         "relevant": [{"source_id": "cisa_srg", "pages": [5]}]},
        {"id": "q2", "question": "cadangan", "language": "id", "category": "paraphrase",
         "relevant": [{"source_id": "cisa_srg", "pages": [99]}]},
    ]
    index = TfidfIndex(CHUNKS)
    res = evaluate(items, lambda q: index.search(q, k=None), k=5)
    assert res["summary"]["all"]["n"] == 2
    assert res["summary"]["lang:id"]["recall@5"] == 0.0
    assert res["per_question"][1]["rank"] is None
    assert unresolvable(items, CHUNKS) == ["q2"]


def test_golden_dataset_draft_is_consistent():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    golden = json.loads((root / "data" / "evaluation" / "golden_dataset.json").read_text(encoding="utf-8"))
    chunks = json.loads((root / "data" / "index" / "chunks.json").read_text(encoding="utf-8"))
    items = golden["items"]
    assert len(items) >= 30
    assert len({q["id"] for q in items}) == len(items)
    assert sum(q["language"] == "id" for q in items) * 3 >= len(items)
    assert unresolvable([q for q in items if q["relevant"]], chunks) == []

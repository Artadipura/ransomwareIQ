import json

import pytest

from app.gemini_http import GeminiAPIError
from app.generation.answer import AnswerResult
from app.generation.eval_runner import ConfigMismatch, run, summarize
from app.generation.examples import load_examples

CONFIG = {
    "generation_model": "m",
    "embedding_model": "e",
    "prompt_version": "v1",
    "temperature": 0.2,
    "top_k": 5,
    "thresholds": {"out_of_scope": 0.5, "insufficient_evidence": 0.6},
    "chunks_sha256": "abc",
}
ITEMS = [
    {"id": f"q{i}", "question": f"Pertanyaan {i}?", "language": "id", "expected_status": "answered"} for i in range(1, 5)
]


def _result(question):
    response = {
        "status": "answered",
        "mode": "normal",
        "answer": "Simpan backup secara offline.",
        "points": [{"text": "Backup harus offline dan diuji.", "citations": ["c1"]}],
        "citations": [{"id": "c1"}],
        "latency_ms": 1200,
    }
    meta = {
        "retrieved": [{"id": f"c{i}", "chunk_id": f"x{i}", "score": 0.7} for i in range(1, 6)],
        "generation_called": True,
        "embed_ms": 200,
        "generation_ms": 1000,
        "validation": {"removed_citations": [], "dropped_points": 0, "downgraded": False},
    }
    return AnswerResult(response, meta)


class Asker:
    def __init__(self, fail_at=None):
        self.fail_at = fail_at or {}
        self.asked = []

    def __call__(self, question):
        self.asked.append(question)
        if question in self.fail_at:
            raise self.fail_at[question]
        return _result(question)


def _run(path, asker, config=CONFIG):
    return run(path, ITEMS, config, asker, log=lambda s: None)


def test_quota_stops_run_and_resume_skips_finished(tmp_path):
    path = tmp_path / "gen.jsonl"
    first = Asker({"Pertanyaan 3?": GeminiAPIError("HTTP 429", status=429)})
    out = _run(path, first)
    assert out.stopped_on_quota and out.succeeded == 2 and out.attempted == 2
    assert first.asked == ["Pertanyaan 1?", "Pertanyaan 2?", "Pertanyaan 3?"]

    second = Asker()
    out = _run(path, second)
    assert out.skipped == 2 and out.succeeded == 2
    assert second.asked == ["Pertanyaan 3?", "Pertanyaan 4?"]
    assert summarize(path)["records"] == 4


def test_failed_question_is_retried_on_next_run(tmp_path):
    path = tmp_path / "gen.jsonl"
    _run(path, Asker({"Pertanyaan 2?": GeminiAPIError("HTTP 503", status=503)}))
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [r.get("ok") for r in lines[1:]] == [True, False, True, True]
    again = Asker()
    _run(path, again)
    assert again.asked == ["Pertanyaan 2?"]


def test_resume_refuses_different_config(tmp_path):
    path = tmp_path / "gen.jsonl"
    _run(path, Asker())
    with pytest.raises(ConfigMismatch, match="generation_model"):
        _run(path, Asker(), {**CONFIG, "generation_model": "lain"})


def test_summary_checks_citations_and_language(tmp_path):
    path = tmp_path / "gen.jsonl"
    _run(path, Asker())
    s = summarize(path)
    assert s["citations_within_retrieval"] == 4
    assert s["language_match_answered"] == 4
    assert s["latency_ms_with_generation"] == {"min": 1200, "median": 1200, "max": 1200}


# Cache jawaban contoh


def _chunk(i):
    return {
        "chunk_id": f"x{i}",
        "source_id": "s",
        "source_title": "Guide",
        "section": f"S{i}",
        "page_start": i,
        "page_end": i,
        "url": f"https://e.org/g.pdf#page={i}",
        "text": f"Isi {i}.",
    }


def _example(raw, retrieved_ids=("x1", "x2", "x3")):
    return {
        "question": "Kenapa backup harus offline?",
        "language": "id",
        "decided_by": "model",
        "retrieved": [{"id": f"c{n}", "chunk_id": cid, "score": 0.7} for n, cid in enumerate(retrieved_ids, 1)],
        "raw": raw,
        "generation_model": "m",
        "prompt_version": "v1",
        "chunks_sha256": "abc",
        "generated_at": "2026-12-04T00:00:00+00:00",
    }


def _write(tmp_path, examples):
    path = tmp_path / "examples.json"
    path.write_text(json.dumps({"examples": examples}), encoding="utf-8")
    return path


def test_cached_example_passes_through_validator(tmp_path):
    raw = {
        "status": "answered",
        "answer": "Backup offline.",
        "points": [{"text": "Offline", "citations": ["c2"]}, {"text": "Karangan", "citations": ["c9"]}],
    }
    path = _write(tmp_path, [_example(raw)])
    [ex] = load_examples([_chunk(i) for i in range(1, 4)], path)
    assert ex["cached"] is True and ex["status"] == "answered"
    assert ex["points"] == [{"text": "Offline", "citations": ["c2"]}]
    assert [c["id"] for c in ex["citations"]] == ["c2"]
    assert ex["citations"][0]["url"].endswith("#page=2")


def test_cached_example_with_missing_chunk_is_dropped(tmp_path):
    raw = {"status": "answered", "answer": "a", "points": [{"text": "x", "citations": ["c1"]}]}
    path = _write(tmp_path, [_example(raw, ("x1", "hilang", "x3"))])
    assert load_examples([_chunk(i) for i in range(1, 4)], path) == []


def test_cached_threshold_abstention(tmp_path):
    rec = {**_example(None), "decided_by": "threshold_out_of_scope"}
    [ex] = load_examples([_chunk(i) for i in range(1, 4)], _write(tmp_path, [rec]))
    assert ex["status"] == "out_of_scope" and ex["citations"] == []

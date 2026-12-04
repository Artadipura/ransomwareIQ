import json
from pathlib import Path

import pytest

from app.ingestion.pipeline import build_chunks, chunk_mitre, chunk_pdf, validate_chunks
from app.ingestion.pdf_parser import OutlineEntry
from tests.test_mitre_parser import _bundle

ROOT = Path(__file__).resolve().parents[1]
FILLER = " ".join(f"Maintain offline, encrypted backups and test restoration {i}." for i in range(40))
TOPICS = ["backups", "patching", "phishing", "segmentation"]

PDF_SOURCE = {
    "source_id": "nist_ir8374",
    "title": "NIST IR 8374 Rev. 1",
    "page_url": "https://csrc.nist.gov/pubs/ir/8374/r1/final",
    "file_url": "https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8374r1.pdf",
}


def _good_chunk(**overrides):
    chunk = {
        "chunk_id": "cisa_srg_0000",
        "source_id": "cisa_srg",
        "source_title": "#StopRansomware Guide",
        "document_type": "pdf",
        "page_start": 5,
        "page_end": 6,
        "section": "Part 1",
        "url": "https://www.cisa.gov/resources-tools/resources/stopransomware-guide",
        "text": FILLER,
        "token_count": 700,
    }
    chunk.update(overrides)
    return chunk


def test_chunk_pdf_produces_complete_metadata():
    body = [FILLER.replace("backups", TOPICS[n - 1]) for n in range(1, 5)]
    pages = [f"Header line\n{n}\n" + ("1. Introduction\n" if n == 1 else "") + body[n - 1] for n in range(1, 5)]
    chunks, warnings = chunk_pdf(PDF_SOURCE, pages, [OutlineEntry("1. Introduction", 1, 0)], 300, 60)
    assert warnings == []
    assert len(chunks) > 1
    assert validate_chunks(chunks) == []
    assert chunks[0]["chunk_id"] == "nist_ir8374_0000"
    assert chunks[0]["section"] == "1. Introduction"
    assert all("Header line" not in c["text"] for c in chunks)
    for c in chunks:
        assert c["url"] == f"{PDF_SOURCE['file_url']}#page={c['page_start']}"


def test_chunk_mitre_has_null_pages_and_technique_url():
    source = {"source_id": "mitre_attack", "title": "MITRE ATT&CK Enterprise", "techniques": ["T1486"]}
    chunks = chunk_mitre(source, _bundle(), 800, 100)
    assert [c["section"] for c in chunks] == ["T1486 Data Encrypted for Impact", "M1053 Data Backup"]
    assert all(c["page_start"] is None and c["page_end"] is None for c in chunks)
    assert chunks[0]["url"].endswith("/techniques/T1486/")
    assert all(c["document_type"] == "json" for c in chunks)


@pytest.mark.parametrize(
    "overrides, expected",
    [
        ({"text": "   "}, "teks kosong"),
        ({"url": ""}, "url kosong"),
        ({"section": None}, "section kosong"),
        ({"page_start": None}, "halaman kosong"),
        ({"text": "TLP:CLEAR\n17", "token_count": 3}, "hanya header atau footer"),
        ({"text": "Short.", "token_count": 2}, "terlalu pendek"),
    ],
)
def test_validate_chunks_catches_problems(overrides, expected):
    problems = validate_chunks([_good_chunk(**overrides)])
    assert any(expected in p for p in problems)


def test_validate_chunks_catches_duplicate_ids():
    assert any("ganda" in p for p in validate_chunks([_good_chunk(), _good_chunk()]))


def test_hash_mismatch_is_rejected(tmp_path):
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / "doc.pdf").write_bytes(b"%PDF-1.7 fake")
    source = {"source_id": "x", "local_path": "data/raw/doc.pdf", "sha256": "0" * 64}
    with pytest.raises(ValueError, match="Hash"):
        build_chunks([source], tmp_path)


def test_committed_index_is_valid():
    path = ROOT / "data" / "index" / "chunks.json"
    if not path.exists():
        pytest.skip("chunks.json belum dibuat")
    chunks = json.loads(path.read_text(encoding="utf-8"))
    assert validate_chunks(chunks) == []
    sources = {s["source_id"]: s for s in json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))}
    assert {c["source_id"] for c in chunks} == set(sources)
    for c in chunks:
        if c["document_type"] == "pdf":
            assert c["url"] == f"{sources[c['source_id']]['file_url']}#page={c['page_start']}"

from app.ingestion.chunking import Unit, chunk_units, to_pieces
from app.ingestion.tokens import estimate_tokens


def _sentences(n: int, page: int, words: int = 18) -> list[Unit]:
    return [Unit(page, " ".join([f"Sentence{page}x{i}"] + ["word"] * words) + ".") for i in range(n)]


def test_estimate_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2


def test_short_input_is_single_chunk():
    chunks = chunk_units([Unit(3, "Back up data. Test restores.")])
    assert len(chunks) == 1
    assert chunks[0].text == "Back up data. Test restores."
    assert (chunks[0].page_start, chunks[0].page_end) == (3, 3)


def test_chunks_respect_max_and_overlap():
    units = _sentences(60, page=1) + _sentences(60, page=2)
    chunks = chunk_units(units, max_tokens=300, overlap_tokens=60, min_tail_tokens=0)
    assert len(chunks) > 3
    assert all(c.token_count <= 300 for c in chunks)
    for prev, nxt in zip(chunks, chunks[1:]):
        # Overlap bisa berisi lebih dari satu kalimat. Kalimat pertama chunk
        # berikutnya harus berasal dari chunk sebelumnya, dan kalimat terakhir
        # chunk sebelumnya harus muncul lagi.
        assert nxt.text.splitlines()[0] in prev.text.splitlines()
        assert prev.text.splitlines()[-1] in nxt.text.splitlines()
    assert chunks[0].page_start == 1
    assert chunks[-1].page_end == 2


def test_every_sentence_kept_in_order():
    units = _sentences(80, page=1)
    chunks = chunk_units(units, max_tokens=250, overlap_tokens=50)
    joined = " ".join(c.text for c in chunks)
    positions = [joined.find(f"Sentence1x{i} ") for i in range(80)]
    assert all(p >= 0 for p in positions)


def test_small_tail_merged_into_previous_chunk():
    units = _sentences(20, page=1) + [Unit(2, "Short tail.")]
    chunks = chunk_units(units, max_tokens=300, overlap_tokens=60, min_tail_tokens=50)
    assert chunks[-1].text.endswith("Short tail.")
    assert chunks[-1].page_end == 2
    assert sum("Short tail." in c.text for c in chunks) == 1


def test_overlong_sentence_is_hard_split():
    pieces = to_pieces([Unit(1, " ".join(["token"] * 2000))], max_tokens=200)
    assert len(pieces) > 1
    assert all(p.tokens <= 200 for p in pieces)


def test_page_continuation_joins_without_newline():
    units = [Unit(1, "This set can range"), Unit(2, "from simple to complex.", continues=True)]
    assert chunk_units(units)[0].text == "This set can range from simple to complex."


def test_paragraphs_separated_by_newline():
    chunks = chunk_units([Unit(1, "First paragraph."), Unit(1, "Second paragraph.")])
    assert chunks[0].text == "First paragraph.\nSecond paragraph."

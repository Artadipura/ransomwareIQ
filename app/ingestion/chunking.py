import re
from dataclasses import dataclass

from app.ingestion.tokens import CHARS_PER_TOKEN, estimate_tokens

MAX_TOKENS = 800
OVERLAP_TOKENS = 100
# Ekor bagian yang lebih pendek dari ini digabung ke chunk sebelumnya
# supaya tidak ada chunk yang isinya hampir seluruhnya overlap.
MIN_TAIL_TOKENS = 120

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[\"“(\[A-Z0-9•])")


@dataclass
class Unit:
    """Satu paragraf beserta halaman asalnya. Halaman bernilai None untuk sumber non-PDF."""

    page: int | None
    text: str
    # True kalau paragraf ini lanjutan kalimat dari halaman sebelumnya.
    continues: bool = False


@dataclass
class Piece:
    page: int | None
    text: str
    starts_paragraph: bool
    tokens: int


@dataclass
class ChunkDraft:
    text: str
    page_start: int | None
    page_end: int | None
    token_count: int


def _hard_split(text: str, max_tokens: int) -> list[str]:
    limit = max_tokens * CHARS_PER_TOKEN
    parts, current = [], ""
    for word in text.split():
        if current and len(current) + 1 + len(word) > limit:
            parts.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    if current:
        parts.append(current)
    return parts


def to_pieces(units: list[Unit], max_tokens: int = MAX_TOKENS) -> list[Piece]:
    """Memecah paragraf menjadi kalimat, lalu memecah kalimat yang masih terlalu panjang."""
    pieces = []
    for unit in units:
        first = not unit.continues
        for sentence in _SENTENCE_SPLIT.split(unit.text.strip()):
            sentence = sentence.strip()
            if not sentence:
                continue
            for part in _hard_split(sentence, max_tokens) if estimate_tokens(sentence) > max_tokens else [sentence]:
                pieces.append(Piece(unit.page, part, first, estimate_tokens(part)))
                first = False
    return pieces


def _render(pieces: list[Piece]) -> ChunkDraft:
    text = ""
    for i, p in enumerate(pieces):
        if i == 0:
            text = p.text
        else:
            text += ("\n" if p.starts_paragraph else " ") + p.text
    pages = [p.page for p in pieces if p.page is not None]
    return ChunkDraft(
        text=text,
        page_start=min(pages) if pages else None,
        page_end=max(pages) if pages else None,
        token_count=estimate_tokens(text),
    )


def _size(pieces: list[Piece]) -> int:
    return sum(p.tokens + 1 for p in pieces)


def chunk_units(
    units: list[Unit],
    max_tokens: int = MAX_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
    min_tail_tokens: int = MIN_TAIL_TOKENS,
) -> list[ChunkDraft]:
    """Mengisi chunk sampai max_tokens. Chunk berikutnya diawali kalimat terakhir chunk sebelumnya sebagai overlap."""
    pieces = to_pieces(units, max_tokens)
    groups: list[list[Piece]] = []
    current: list[Piece] = []
    fresh = 0
    for piece in pieces:
        if fresh and _size(current) + piece.tokens + 1 > max_tokens:
            groups.append(current)
            tail: list[Piece] = []
            for prev in reversed(current):
                if _size(tail) + prev.tokens + 1 > overlap_tokens or len(tail) + 1 >= len(current):
                    break
                tail.insert(0, prev)
            current, fresh = tail, 0
            if _size(current) + piece.tokens + 1 > max_tokens:
                current = []
        current.append(piece)
        fresh += 1
    if fresh:
        new_part = current[len(current) - fresh:]
        if groups and _size(new_part) < min_tail_tokens:
            groups[-1] = groups[-1] + new_part
        else:
            groups.append(current)
    return [_render(g) for g in groups]

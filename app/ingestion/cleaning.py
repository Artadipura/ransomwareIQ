import re
import unicodedata
from collections import Counter

HEADER_ZONE = 6
FOOTER_ZONE = 3
REPEAT_RATIO = 0.5
HEADER_MAX_WORDS = 8

_PRIVATE_USE = re.compile("[-]")
_PAGE_NUMBER = re.compile(r"^(page\s*\|?\s*)?(\d{1,3}|[ivxlc]{1,6})$", re.IGNORECASE)
_BULLET = re.compile(r"^(•|-|o\s|▪|\d{1,2}[.)]\s)")
_SENTENCE_END = re.compile(r"[.:?!]$")


def normalize_text(text: str) -> str:
    # Simbol bullet Wingdings di PDF CISA terbaca sebagai karakter private use.
    text = _PRIVATE_USE.sub("-", text)
    # NFKC juga mengubah ligatur seperti "ﬁ" dan spasi tak terputus menjadi bentuk biasa.
    return unicodedata.normalize("NFKC", text)



def _line_key(line: str) -> str:
    line = re.sub(r"\s+", " ", line).strip().casefold()
    # Angka diabaikan hanya untuk baris pendek, supaya "Page | 2" dan "Page | 3"
    # dianggap baris yang sama tanpa ikut menghapus kalimat isi yang mirip.
    if len(line.split()) <= HEADER_MAX_WORDS:
        line = re.sub(r"\d+", "#", line)
    return line


def is_page_number(line: str) -> bool:
    return bool(_PAGE_NUMBER.match(line.strip()))


def _zone(lines: list[str]) -> list[int]:
    idx = list(range(min(HEADER_ZONE, len(lines))))
    idx += [i for i in range(max(0, len(lines) - FOOTER_ZONE), len(lines)) if i not in idx]
    return idx


def find_repeated_lines(pages: list[list[str]]) -> set[str]:
    """Baris di area header atau footer yang muncul di setidaknya separuh halaman."""
    if len(pages) < 3:
        return set()
    counts: Counter[str] = Counter()
    for lines in pages:
        counts.update({_line_key(lines[i]) for i in _zone(lines) if lines[i].strip()})
    return {k for k, n in counts.items() if n / len(pages) >= REPEAT_RATIO}


def clean_pages(raw_pages: list[str]) -> list[list[str]]:
    """Mengembalikan baris per halaman tanpa header, footer, nomor halaman, dan baris kosong."""
    pages = [normalize_text(p).splitlines() for p in raw_pages]
    repeated = find_repeated_lines(pages)
    cleaned = []
    for lines in pages:
        zone = set(_zone(lines))
        keep = []
        for i, line in enumerate(lines):
            if i in zone and (_line_key(line) in repeated or is_page_number(line)):
                continue
            line = re.sub(r"\s+", " ", line).strip()
            if line:
                keep.append(line)
        cleaned.append(keep)
    return cleaned


def join_lines(lines: list[str]) -> list[str]:
    """Menyambung baris hasil ekstraksi PDF menjadi paragraf."""
    paragraphs: list[str] = []
    for line in lines:
        if not paragraphs:
            paragraphs.append(line)
            continue
        prev = paragraphs[-1]
        new_block = bool(_BULLET.match(line)) or (
            bool(_SENTENCE_END.search(prev)) and line[:1].isupper()
        )
        if new_block:
            paragraphs.append(line)
        elif prev.endswith("-") and len(prev) > 1 and prev[-2].isalpha():
            paragraphs[-1] = prev + line
        else:
            paragraphs[-1] = prev + " " + line
    return paragraphs

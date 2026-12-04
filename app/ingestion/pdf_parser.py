import re
from dataclasses import dataclass, field
from pathlib import Path

from app.ingestion.chunking import Unit
from app.ingestion.cleaning import clean_pages, join_lines
from app.ingestion.tokens import estimate_tokens

# Bagian kecil (misalnya pengantar singkat sebelum subbagian pertama) digabung
# ke bagian berikutnya supaya tidak menjadi chunk yang terlalu pendek.
MIN_SECTION_TOKENS = 100


@dataclass
class OutlineEntry:
    title: str
    page: int
    level: int


@dataclass
class Section:
    title: str
    units: list[Unit] = field(default_factory=list)

    @property
    def tokens(self) -> int:
        return sum(estimate_tokens(u.text) for u in self.units)


def read_pdf(path: Path) -> tuple[list[str], list[OutlineEntry]]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    pages = [p.extract_text() or "" for p in reader.pages]
    outline: list[OutlineEntry] = []

    def walk(items, level):
        for item in items:
            if isinstance(item, list):
                walk(item, level + 1)
            else:
                page = reader.get_destination_page_number(item)
                if page is not None and page >= 0:
                    outline.append(OutlineEntry(item.title.strip(), page + 1, level))

    walk(reader.outline, 0)
    return pages, outline


def _norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text).strip().casefold()


def _find_heading(lines: list[tuple[int, str]], start: int, entry: OutlineEntry) -> int | None:
    """Indeks baris tempat judul bagian dimulai, dicari di halaman bookmark dan satu halaman sesudahnya."""
    target = _norm(entry.title)
    for i in range(start, len(lines)):
        page = lines[i][0]
        if page < entry.page:
            continue
        if page > entry.page + 1:
            break
        window = " ".join(_norm(text) for _, text in lines[i : i + 4])
        if window.startswith(target):
            return i
    return None


def split_sections(
    pages: list[list[str]],
    outline: list[OutlineEntry],
    excluded: set[str] = frozenset(),
) -> tuple[list[Section], list[str]]:
    """Memotong teks per bagian sesuai bookmark. Teks sebelum bookmark pertama dibuang."""
    lines = [(n, line) for n, page_lines in enumerate(pages, start=1) for line in page_lines]
    warnings: list[str] = []
    starts: list[tuple[int, OutlineEntry]] = []
    cursor = 0
    for entry in outline:
        idx = _find_heading(lines, cursor, entry)
        if idx is None:
            warnings.append(f"Judul '{entry.title}' tidak ditemukan di halaman {entry.page}, dipakai awal halaman.")
            idx = next((i for i in range(cursor, len(lines)) if lines[i][0] >= entry.page), len(lines))
        starts.append((idx, entry))
        cursor = idx

    sections: list[Section] = []
    for k, (idx, entry) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        if entry.title in excluded or end <= idx:
            continue
        section = Section(entry.title)
        page_lines: list[str] = []
        current_page = lines[idx][0]
        for page, text in lines[idx:end]:
            if page != current_page:
                section.units += _page_units(current_page, page_lines, bool(section.units))
                page_lines, current_page = [], page
            page_lines.append(text)
        section.units += _page_units(current_page, page_lines, bool(section.units))
        sections.append(section)
    return merge_small_sections(sections), warnings


def _page_units(page: int, page_lines: list[str], has_previous: bool) -> list[Unit]:
    units = [Unit(page, p) for p in join_lines(page_lines)]
    if units and has_previous and units[0].text[:1].islower():
        units[0].continues = True
    return units


def merge_small_sections(sections: list[Section], min_tokens: int = MIN_SECTION_TOKENS) -> list[Section]:
    merged: list[Section] = []
    carry: list[Unit] = []
    titles: list[str] = []
    for section in sections:
        units = carry + section.units
        titles.append(section.title)
        if sum(estimate_tokens(u.text) for u in units) < min_tokens:
            carry = units
            continue
        merged.append(Section(" / ".join(titles), units))
        carry, titles = [], []
    if carry:
        if merged:
            merged[-1].units += carry
            merged[-1].title = " / ".join([merged[-1].title, *titles])
        else:
            merged.append(Section(" / ".join(titles), carry))
    return merged


def parse_pdf_pages(
    raw_pages: list[str],
    outline: list[OutlineEntry],
    excluded: set[str] = frozenset(),
) -> tuple[list[Section], list[str]]:
    return split_sections(clean_pages(raw_pages), outline, excluded)

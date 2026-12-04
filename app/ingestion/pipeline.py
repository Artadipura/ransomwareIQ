import hashlib
from pathlib import Path

from app.ingestion import mitre_parser, pdf_parser
from app.ingestion.chunking import MAX_TOKENS, OVERLAP_TOKENS, Unit, chunk_units
from app.ingestion.cleaning import is_page_number

# Bagian yang tidak masuk index karena isinya bukan panduan (judul sampul,
# riwayat perubahan, daftar pustaka, daftar singkatan, disclaimer, ucapan terima kasih).
EXCLUDED_SECTIONS: dict[str, set[str]] = {
    "cisa_srg": {"#StopRansomware Guide", "Change Record", "DISCLAIMER OF ENDORSEMENT", "ACKNOWLEDGEMENTS"},
    "nist_ir8374": set(),
    "nist_sp80061r3": {
        "References",
        "Appendix A. List of Symbols, Abbreviations, and Acronyms",
        "Appendix C. Change Log",
    },
}

MIN_CHUNK_TOKENS = 20


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def pdf_page_url(file_url: str, page: int) -> str:
    """Link ke file PDF yang langsung membuka halaman fisik tempat chunk dimulai."""
    return f"{file_url}#page={page}"


def _make_chunk(source: dict, n: int, draft, section: str, url: str, doc_type: str) -> dict:
    return {
        "chunk_id": f"{source['source_id']}_{n:04d}",
        "source_id": source["source_id"],
        "source_title": source["title"],
        "document_type": doc_type,
        "page_start": draft.page_start,
        "page_end": draft.page_end,
        "section": section,
        "url": url,
        "text": draft.text,
        "token_count": draft.token_count,
    }


def chunk_pdf(source: dict, raw_pages: list[str], outline, max_tokens: int, overlap_tokens: int):
    sections, warnings = pdf_parser.parse_pdf_pages(
        raw_pages, outline, EXCLUDED_SECTIONS.get(source["source_id"], set())
    )
    chunks = []
    for section in sections:
        for draft in chunk_units(section.units, max_tokens, overlap_tokens):
            url = pdf_page_url(source["file_url"], draft.page_start)
            chunks.append(_make_chunk(source, len(chunks), draft, section.title, url, "pdf"))
    return chunks, warnings


def chunk_mitre(source: dict, objects: list[dict], max_tokens: int, overlap_tokens: int):
    chunks = []
    for doc in mitre_parser.build_docs(objects, source["techniques"]):
        units = [Unit(None, p) for p in doc.paragraphs if p.strip()]
        for draft in chunk_units(units, max_tokens, overlap_tokens):
            chunks.append(_make_chunk(source, len(chunks), draft, doc.section, doc.url, "json"))
    return chunks


def build_chunks(
    sources: list[dict],
    root: Path,
    max_tokens: int = MAX_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
) -> tuple[list[dict], list[str]]:
    all_chunks: list[dict] = []
    warnings: list[str] = []
    for source in sources:
        path = root / source["local_path"]
        if not path.exists():
            raise FileNotFoundError(f"File sumber {source['source_id']} tidak ada di {path}. Unduh dulu sesuai data/sources.json.")
        if sha256_file(path) != source["sha256"]:
            raise ValueError(f"Hash {path.name} tidak cocok dengan data/sources.json.")
        if path.suffix == ".pdf":
            pages, outline = pdf_parser.read_pdf(path)
            chunks, warn = chunk_pdf(source, pages, outline, max_tokens, overlap_tokens)
            warnings += [f"{source['source_id']}: {w}" for w in warn]
        else:
            chunks = chunk_mitre(source, mitre_parser.load_objects(path), max_tokens, overlap_tokens)
        all_chunks += chunks
    return all_chunks, warnings


def validate_chunks(chunks: list[dict]) -> list[str]:
    """Daftar masalah. Kosong berarti semua chunk punya sumber, lokasi, URL, dan isi yang layak."""
    problems = []
    seen = set()
    for c in chunks:
        cid = c.get("chunk_id")
        if cid in seen:
            problems.append(f"{cid}: chunk_id ganda")
        seen.add(cid)
        for key in ("source_id", "source_title", "section", "url"):
            if not c.get(key):
                problems.append(f"{cid}: {key} kosong")
        if c.get("document_type") == "pdf" and not (c.get("page_start") and c.get("page_end")):
            problems.append(f"{cid}: halaman kosong")
        text = (c.get("text") or "").strip()
        if not text:
            problems.append(f"{cid}: teks kosong")
            continue
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if all(is_page_number(ln) or ln.strip().casefold() in {"tlp:clear"} for ln in lines):
            problems.append(f"{cid}: isinya hanya header atau footer")
        if c.get("token_count", 0) < MIN_CHUNK_TOKENS:
            problems.append(f"{cid}: terlalu pendek ({c.get('token_count')} token)")
    return problems

from app.ingestion.chunking import Unit
from app.ingestion.pdf_parser import OutlineEntry, Section, merge_small_sections, parse_pdf_pages


def filler(tag: str) -> str:
    return " ".join(f"Organizations should keep tested offline backups of {tag} data set {i}." for i in range(12))


def _raw(n: int, body: list[str]) -> str:
    return "\n".join(["NIST IR 8374r1 Ransomware Risk Management", "June 2026 A CSF 2.0 Community Profile", str(n), *body])


def _doc():
    return [
        _raw(1, ["Table of Contents", "1. Introduction ....... 1"]),
        _raw(2, ["1. Introduction", filler("a"), "1.1 The Ransomware", "Challenge", filler("b")]),
        _raw(3, ["continued sentence from the previous page.", "2. Appendix", filler("c")]),
        _raw(4, ["References", "[CSF] Some citation."]),
    ]


OUTLINE = [
    OutlineEntry("1. Introduction", 2, 0),
    OutlineEntry("1.1 The Ransomware Challenge", 2, 1),
    OutlineEntry("2. Appendix", 3, 0),
    OutlineEntry("References", 4, 0),
]


def test_sections_follow_outline_and_skip_front_matter():
    sections, warnings = parse_pdf_pages(_doc(), OUTLINE, excluded={"References"})
    assert warnings == []
    assert [s.title for s in sections] == ["1. Introduction", "1.1 The Ransomware Challenge", "2. Appendix"]
    all_text = " ".join(u.text for s in sections for u in s.units)
    assert "Table of Contents" not in all_text
    assert "Some citation" not in all_text
    assert "NIST IR 8374r1" not in all_text
    assert "June 2026" not in all_text


def test_heading_split_across_lines_found():
    sections, _ = parse_pdf_pages(_doc(), OUTLINE)
    challenge = sections[1]
    assert challenge.units[0].text.startswith("1.1 The Ransomware Challenge")
    assert {u.page for u in challenge.units} == {2, 3}
    assert challenge.units[-1].continues


def test_missing_heading_falls_back_to_page_start():
    outline = [OutlineEntry("1. Introduction", 2, 0), OutlineEntry("Nonexistent Heading", 3, 0)]
    sections, warnings = parse_pdf_pages(_doc(), outline)
    assert len(warnings) == 1
    assert sections[-1].units[0].page == 3


def test_small_sections_merge_forward_with_combined_title():
    small = Section("Part 1", [Unit(5, "Short intro.")])
    big = Section("Preparing", [Unit(5, filler("d"))])
    merged = merge_small_sections([small, big], min_tokens=50)
    assert len(merged) == 1
    assert merged[0].title == "Part 1 / Preparing"
    assert merged[0].units[0].text == "Short intro."


def test_small_last_section_merges_backward():
    big = Section("Recovery", [Unit(7, filler("e"))])
    small = Section("Purpose", [Unit(8, "Short.")])
    merged = merge_small_sections([big, small], min_tokens=50)
    assert [s.title for s in merged] == ["Recovery / Purpose"]

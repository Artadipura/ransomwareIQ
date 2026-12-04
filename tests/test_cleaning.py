from app.ingestion.cleaning import clean_pages, find_repeated_lines, is_page_number, join_lines, normalize_text


def _page(n: int, body: list[str]) -> str:
    return "\n".join(["TLP:CLEAR", f"Page | {n} TLP:CLEAR", *body, "TLP:CLEAR"])


def test_page_number_detection():
    assert is_page_number("12")
    assert is_page_number(" iv ")
    assert is_page_number("Page | 7")
    assert not is_page_number("2. Introduction")
    assert not is_page_number("Backups")


def test_repeated_header_and_footer_removed():
    topics = ["backups", "patching", "phishing", "segmentation", "logging"]
    raw = [_page(n, [f"Notes on {t}.", f"More about {t}."]) for n, t in enumerate(topics, start=1)]
    pages = clean_pages(raw)
    for lines, t in zip(pages, topics):
        assert lines == [f"Notes on {t}.", f"More about {t}."]


def test_long_lines_differing_only_in_numbers_are_kept():
    raw = [
        _page(n, [f"Step {n} of the response checklist covers containment and eradication work.", f"Topic {chr(96 + n)}."])
        for n in range(1, 6)
    ]
    pages = clean_pages(raw)
    assert all(len(lines) == 2 for lines in pages)


def test_repeated_lines_need_majority_of_pages():
    pages = [["Header", "a"], ["Header", "b"], ["Other", "c"], ["Other2", "d"], ["Other3", "e"]]
    assert "header" not in find_repeated_lines(pages)


def test_repeated_line_outside_zone_is_kept():
    body = [f"line {i}" for i in range(10)]
    raw = ["\n".join(["NIST IR 8374r1", *body[:5], "NIST IR 8374r1", *body[5:]]) for _ in range(4)]
    pages = clean_pages(raw)
    assert pages[0].count("NIST IR 8374r1") == 1


def test_private_use_bullet_normalized():
    assert normalize_text(" Use MFA") == "- Use MFA"
    assert normalize_text("ﬁle\u00a0name") == "file name"


def test_join_lines_builds_paragraphs():
    lines = [
        "Maintain offline, encrypted backups of critical",
        "data and test them regularly.",
        "• Use multi-",
        "factor authentication for remote access.",
        "• Patch internet-facing systems.",
        "mission-",
        "critical services",
    ]
    assert join_lines(lines) == [
        "Maintain offline, encrypted backups of critical data and test them regularly.",
        "• Use multi-factor authentication for remote access.",
        "• Patch internet-facing systems. mission-critical services",
    ]

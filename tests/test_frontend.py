"""Memastikan isi halaman statis sama dengan data asli: contoh pertanyaan, sumber, dan angka evaluasi."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app.generation.fallback import REASONS

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
RESULTS = ROOT / "data" / "evaluation" / "results"
PAGES = ["index.html", "chat.html", "evaluasi.html"]


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text: list[str] = []
        self.examples: list[str] = []
        self.sources: dict[str, str] = {}
        self.metrics: dict[str, str] = {}
        self._skip = 0
        self._capture: list | None = None
        self._metric: str | None = None
        self._in_value = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        if "data-example" in a:
            self._capture = []
        if "data-source" in a:
            self.sources[a["data-source"]] = a["href"]
        if "data-metric" in a:
            self._metric = a["data-metric"]
        if a.get("class") == "value" and self._metric:
            self._in_value = True
            self.metrics[self._metric] = ""

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip -= 1
        if tag in ("a", "button") and self._capture is not None:
            q = " ".join("".join(self._capture).split())
            self.examples.append(q.split(" ID ")[0].split(" EN ")[0].removesuffix("IDTanyakan").removesuffix("ENTanyakan"))
            self._capture = None
        if tag == "span" and self._in_value:
            self._in_value = False

    def handle_data(self, data):
        if self._skip:
            return
        self.text.append(data)
        if self._capture is not None:
            self._capture.append(data)
        if self._in_value:
            self.metrics[self._metric] += data


def parse(name: str) -> Page:
    p = Page()
    p.feed((PUBLIC / name).read_text(encoding="utf-8"))
    return p


def example_cards(name: str) -> list[str]:
    # Teks pertanyaan ada di elemen .q (beranda) atau langsung di tombol chip (chat).
    html = (PUBLIC / name).read_text(encoding="utf-8")
    cards = re.findall(r'<span class="q">(.*?)</span>', html) or re.findall(r"<button class=\"chip\"[^>]*>(.*?)</button>", html)
    return [c.replace("&amp;", "&") for c in cards]


DEMO = json.loads((ROOT / "data" / "demo" / "example_questions.json").read_text(encoding="utf-8"))
GOLDEN = {q["question"]: q for q in json.loads((ROOT / "data" / "evaluation" / "golden_dataset.json").read_text(encoding="utf-8"))["items"]}


@pytest.mark.parametrize("page", ["index.html", "chat.html"])
def test_example_questions_come_from_golden_and_are_cached(page):
    cards = example_cards(page)
    assert cards
    for q in cards:
        assert q in GOLDEN, q
        assert GOLDEN[q]["expected_status"] == "answered"
        assert q in DEMO["questions"], f"{q} tidak punya jawaban tersimpan"
    langs = [GOLDEN[q]["language"] for q in cards]
    assert 1 <= langs.count("en") <= 2
    assert langs.count("id") > langs.count("en")


def test_home_examples_link_to_chat_with_same_question():
    html = (PUBLIC / "index.html").read_text(encoding="utf-8")
    from urllib.parse import unquote

    links = [unquote(h) for h in re.findall(r'href="/chat\?q=([^"]+)"', html)]
    assert links == example_cards("index.html")


def test_source_links_match_sources_json():
    sources = {s["source_id"]: s for s in json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))}
    links = parse("index.html").sources
    assert set(links) == set(sources)
    for sid, href in links.items():
        assert href == sources[sid]["page_url"]
    text = " ".join(parse("index.html").text)
    for s in sources.values():
        assert s["title"] in text


def _num(v: float, digits: int = 3) -> str:
    return f"{v:.{digits}f}"


def test_evaluation_numbers_match_result_files():
    retrieval = json.loads((RESULTS / "retrieval_2026-12-04_223547.json").read_text(encoding="utf-8"))
    methods = retrieval["runs"][0]["methods"]
    full = json.loads((RESULTS / "generation_full-v1_summary.json").read_text(encoding="utf-8"))
    lines = (RESULTS / "generation_full-v1.jsonl").read_text(encoding="utf-8").splitlines()
    records = {r["id"]: r for r in map(json.loads, lines[1:]) if r.get("ok")}
    insufficient = [r for r in records.values() if r["expected_status"] == "insufficient_evidence"]
    thresholds = json.loads((RESULTS / "thresholds_2026-12-04_223614.json").read_text(encoding="utf-8"))
    m = {k: " ".join(v.split()) for k, v in parse("evaluasi.html").metrics.items()}

    assert m["embedding_recall"] == _num(methods["embedding"]["summary"]["all"]["recall@5"])
    assert m["embedding_mrr"] == _num(methods["embedding"]["summary"]["all"]["mrr"])
    assert m["tfidf_recall"] == _num(methods["tfidf_glossary"]["summary"]["all"]["recall@5"])
    assert m["tfidf_mrr"] == _num(methods["tfidf_glossary"]["summary"]["all"]["mrr"])
    assert full["records"] == len(records) == 61
    assert m["citation_accuracy"] == f"{full['citations_within_retrieval']}/ {full['records']}"
    assert full["removed_citations_total"] == 0
    assert m["status_match"] == f"{full['status_match']}/ {full['records']}"
    assert m["language_match"] == f"{full['language_match_answered']}/ {full['answered']}"
    median = full["latency_ms_without_retry_wait"]["median"] / 1000
    assert m["latency"] == f"{median:.1f}".replace(".", ",") + "detik"
    assert m["out_of_scope_threshold"] == f"{thresholds['effect']['out_of_scope_caught']}/ 10"
    assert thresholds["effect"]["answerable_blocked"] == 0
    refused = sum(r["response"]["status"] != "answered" for r in insufficient)
    assert m["insufficient_refused"] == f"{refused}/ {len(insufficient)}"
    for pending in ("citation_support", "fallback_e2e"):
        assert m[pending] == "Belum tersedia"


def test_readme_numbers_match_result_files():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    retrieval = json.loads((RESULTS / "retrieval_2026-12-04_223547.json").read_text(encoding="utf-8"))
    methods = retrieval["runs"][0]["methods"]
    full = json.loads((RESULTS / "generation_full-v1_summary.json").read_text(encoding="utf-8"))
    for name in ("embedding", "tfidf_glossary"):
        summary = methods[name]["summary"]["all"]
        assert f"| {_num(summary['recall@5'])} | {_num(summary['mrr'])} |" in readme
    assert f"| {full['status_match']} dari {full['records']} |" in readme
    assert f"| {full['citations_within_retrieval']} dari {full['records']}, tidak ada sitasi" in readme
    assert f"| {full['language_match_answered']} dari {full['answered']} |" in readme
    lat = full["latency_ms_without_retry_wait"]
    sec = lambda ms: f"{ms / 1000:.1f}".replace(".", ",")
    assert f"{sec(lat['median'])} detik ({sec(lat['min'])} sampai {sec(lat['max'])} detik, {full['generation_calls']} pertanyaan" in readme
    assert "—" not in readme and ";" not in readme


@pytest.mark.parametrize("page", PAGES)
def test_visible_text_has_no_em_dash_or_semicolon(page):
    text = "".join(parse(page).text)
    assert "—" not in text
    assert ";" not in text


@pytest.mark.parametrize("page", PAGES)
def test_every_page_has_footer_disclaimer(page):
    text = " ".join(" ".join(parse(page).text).split())
    assert "Tidak berafiliasi resmi dengan CISA, NIST, maupun MITRE" in text
    assert "Bukan pengganti konsultasi profesional keamanan siber" in text
    assert "The MITRE Corporation" in text


def test_chat_has_text_for_every_fallback_reason():
    js = (PUBLIC / "assets" / "chat.js").read_text(encoding="utf-8")
    block = js[js.index("const FALLBACK = {") : js.index("const RETRIEVAL")]
    assert set(re.findall(r"^\s{4}(\w+): \{", block, re.M)) == set(REASONS)
    strings = re.findall(r'"([^"]*)"', block)
    assert all("—" not in s and ";" not in s for s in strings)


@pytest.mark.parametrize("page", PAGES)
def test_every_page_has_intro_and_github_link(page):
    html = (PUBLIC / page).read_text(encoding="utf-8")
    assert 'class="splash"' in html
    assert 'sessionStorage.getItem("riq-intro")' in html
    assert 'href="https://github.com/Artadipura/ransomwareIQ"' in html

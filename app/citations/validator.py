import re
from dataclasses import dataclass, field

STATUSES = ("answered", "insufficient_evidence", "out_of_scope")
_INLINE_ID = re.compile(r"\s*\[(c\d+(?:\s*,\s*c\d+)*)\]")


@dataclass
class ValidationReport:
    removed_citations: list[str] = field(default_factory=list)
    dropped_points: int = 0
    downgraded: bool = False


@dataclass
class ValidatedAnswer:
    status: str
    answer: str
    points: list[dict]
    report: ValidationReport

    @property
    def cited_ids(self) -> list[str]:
        seen: list[str] = []
        for p in self.points:
            for cid in p["citations"]:
                if cid not in seen:
                    seen.append(cid)
        return seen


def _clean_text(text: str) -> str:
    # ID sitasi seharusnya hanya ada di field citations. Kalau model tetap
    # menulisnya di teks, penanda itu dibuang supaya tidak tampil ganda.
    return _INLINE_ID.sub("", str(text or "")).strip()


def validate(raw: dict, context_ids: set[str]) -> ValidatedAnswer:
    """Membuang sitasi yang tidak ada di konteks dan poin yang tidak punya sitasi sah.

    Jawaban berstatus answered yang tidak menyisakan satu poin pun diturunkan menjadi insufficient_evidence.
    """
    report = ValidationReport()
    status = raw.get("status")
    if status not in STATUSES:
        status = "insufficient_evidence"
        report.downgraded = True

    points: list[dict] = []
    if status == "answered":
        for point in raw.get("points") or []:
            if not isinstance(point, dict):
                report.dropped_points += 1
                continue
            valid: list[str] = []
            for cid in point.get("citations") or []:
                cid = str(cid).strip().strip("[]").lower()
                if cid in context_ids:
                    if cid not in valid:
                        valid.append(cid)
                else:
                    report.removed_citations.append(cid)
            text = _clean_text(point.get("text", ""))
            if valid and text:
                points.append({"text": text, "citations": valid})
            else:
                report.dropped_points += 1
        if not points:
            status = "insufficient_evidence"
            report.downgraded = True

    answer = _clean_text(raw.get("answer", "")) if status == "answered" else ""
    return ValidatedAnswer(status=status, answer=answer, points=points, report=report)

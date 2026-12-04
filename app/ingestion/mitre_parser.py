import json
import re
from dataclasses import dataclass
from pathlib import Path

TECHNIQUE_URL = "https://attack.mitre.org/techniques/{id}/"
MITIGATION_URL = "https://attack.mitre.org/mitigations/{id}/"

_CITATION = re.compile(r"\s*\(Citation:[^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HTML_TAG = re.compile(r"</?[a-z]+[^>]*>")


@dataclass
class MitreDoc:
    section: str
    url: str
    paragraphs: list[str]


def clean_description(text: str) -> str:
    text = _CITATION.sub("", text or "")
    text = _MD_LINK.sub(r"\1", text)
    text = _HTML_TAG.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{2,}", "\n", text).strip()


def external_id(obj: dict) -> str | None:
    for ref in obj.get("external_references", []):
        if ref.get("source_name") == "mitre-attack":
            return ref.get("external_id")
    return None


def _active(obj: dict) -> bool:
    return not obj.get("revoked") and not obj.get("x_mitre_deprecated")


def load_objects(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["objects"]


def _tactics(obj: dict) -> str:
    phases = [p["phase_name"] for p in obj.get("kill_chain_phases", []) if p.get("kill_chain_name") == "mitre-attack"]
    return ", ".join(p.replace("-", " ").title() for p in phases)


def build_docs(objects: list[dict], technique_ids: list[str]) -> list[MitreDoc]:
    """Satu dokumen per teknik di daftar, lalu satu dokumen per mitigasi yang terhubung ke teknik itu."""
    by_stix = {o["id"]: o for o in objects}
    techniques = {
        external_id(o): o
        for o in objects
        if o.get("type") == "attack-pattern" and _active(o) and external_id(o) in technique_ids
    }
    missing = [t for t in technique_ids if t not in techniques]
    if missing:
        raise ValueError(f"Teknik tidak ada atau sudah tidak aktif di bundle ATT&CK: {', '.join(missing)}")

    links: dict[str, list[tuple[dict, str]]] = {t: [] for t in technique_ids}
    mitigation_targets: dict[str, list[str]] = {}
    mitigations: dict[str, dict] = {}
    stix_to_tech = {o["id"]: t for t, o in techniques.items()}
    for rel in objects:
        if rel.get("type") != "relationship" or rel.get("relationship_type") != "mitigates" or not _active(rel):
            continue
        tech = stix_to_tech.get(rel["target_ref"])
        coa = by_stix.get(rel["source_ref"])
        if tech is None or coa is None or coa.get("type") != "course-of-action" or not _active(coa):
            continue
        mid = external_id(coa)
        links[tech].append((coa, clean_description(rel.get("description", ""))))
        mitigations[mid] = coa
        mitigation_targets.setdefault(mid, []).append(tech)

    docs: list[MitreDoc] = []
    for tid in technique_ids:
        tech = techniques[tid]
        paragraphs = [
            f"{tid} {tech['name']}",
            f"Tactics: {_tactics(tech)}. Platforms: {', '.join(tech.get('x_mitre_platforms', []))}.",
            *clean_description(tech.get("description", "")).split("\n"),
        ]
        rels = sorted(links[tid], key=lambda x: external_id(x[0]))
        if rels:
            paragraphs.append(f"Mitigations for {tid} {tech['name']}:")
            paragraphs += [f"- {external_id(c)} {c['name']}: {desc}".rstrip(": ") for c, desc in rels]
        docs.append(MitreDoc(f"{tid} {tech['name']}", TECHNIQUE_URL.format(id=tid), paragraphs))

    for mid in sorted(mitigations):
        coa = mitigations[mid]
        related = ", ".join(f"{t} {techniques[t]['name']}" for t in technique_ids if t in mitigation_targets[mid])
        paragraphs = [
            f"{mid} {coa['name']} (ATT&CK mitigation)",
            *clean_description(coa.get("description", "")).split("\n"),
            f"Mitigates these ransomware-related techniques: {related}.",
        ]
        docs.append(MitreDoc(f"{mid} {coa['name']}", MITIGATION_URL.format(id=mid), paragraphs))
    return docs

import pytest

from app.ingestion.mitre_parser import build_docs, clean_description


def _ref(ext_id):
    return [{"source_name": "mitre-attack", "external_id": ext_id}]


def _bundle():
    return [
        {
            "type": "attack-pattern",
            "id": "attack-pattern--1",
            "name": "Data Encrypted for Impact",
            "external_references": _ref("T1486"),
            "kill_chain_phases": [{"kill_chain_name": "mitre-attack", "phase_name": "impact"}],
            "x_mitre_platforms": ["Windows", "Linux"],
            "description": "Adversaries may encrypt data.(Citation: US-CERT Ransomware 2016) See [Inhibit System Recovery](https://attack.mitre.org/techniques/T1490).",
        },
        {
            "type": "attack-pattern",
            "id": "attack-pattern--old",
            "name": "Impair Defenses",
            "external_references": _ref("T1562"),
            "revoked": True,
        },
        {
            "type": "course-of-action",
            "id": "course-of-action--1",
            "name": "Data Backup",
            "external_references": _ref("M1053"),
            "description": "Take and store data backups offline.",
        },
        {
            "type": "course-of-action",
            "id": "course-of-action--dep",
            "name": "Old Mitigation",
            "external_references": _ref("M1999"),
            "x_mitre_deprecated": True,
        },
        {
            "type": "relationship",
            "id": "relationship--1",
            "relationship_type": "mitigates",
            "source_ref": "course-of-action--1",
            "target_ref": "attack-pattern--1",
            "description": "Keep backups in a separate location.(Citation: Ready.gov IT DRP)",
        },
        {
            "type": "relationship",
            "id": "relationship--2",
            "relationship_type": "mitigates",
            "source_ref": "course-of-action--dep",
            "target_ref": "attack-pattern--1",
        },
    ]


def test_clean_description_removes_citations_links_and_tags():
    text = "Use <code>vssadmin</code>.(Citation: X) Read [ATT&CK](https://attack.mitre.org)."
    assert clean_description(text) == "Use vssadmin. Read ATT&CK."


def test_technique_and_linked_mitigation_docs():
    docs = build_docs(_bundle(), ["T1486"])
    assert [d.section for d in docs] == ["T1486 Data Encrypted for Impact", "M1053 Data Backup"]
    tech, mit = docs
    assert tech.url == "https://attack.mitre.org/techniques/T1486/"
    assert mit.url == "https://attack.mitre.org/mitigations/M1053/"
    text = "\n".join(tech.paragraphs)
    assert "Tactics: Impact." in text
    assert "Citation" not in text
    assert "Inhibit System Recovery" in text and "https://" not in text
    assert "- M1053 Data Backup: Keep backups in a separate location." in text
    assert "M1999" not in text
    assert "T1486 Data Encrypted for Impact" in mit.paragraphs[-1]


def test_revoked_technique_is_rejected():
    with pytest.raises(ValueError, match="T1562"):
        build_docs(_bundle(), ["T1486", "T1562"])

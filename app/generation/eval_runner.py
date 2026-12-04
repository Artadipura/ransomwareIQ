"""Evaluasi generation yang bisa dicicil. Hasil per pertanyaan ditulis ke JSONL begitu selesai.

Baris pertama file adalah header berisi konfigurasi. Run yang sama hanya boleh dilanjutkan
dengan konfigurasi yang sama, supaya hasil dari model atau prompt berbeda tidak tercampur.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.gemini_http import GeminiAPIError
from app.generation.language import detect_language

CONFIG_KEYS = (
    "generation_model",
    "embedding_model",
    "prompt_version",
    "temperature",
    "thinking_level",
    "top_k",
    "thresholds",
    "chunks_sha256",
)


class ConfigMismatch(Exception):
    pass


@dataclass
class RunOutcome:
    attempted: int
    succeeded: int
    failed: int
    skipped: int
    stopped_on_quota: bool


def load_run(path: Path, config: dict) -> dict[str, dict]:
    """Hasil sukses terakhir per ID pertanyaan dari run yang sudah ada."""
    if not path.exists():
        return {}
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines or lines[0].get("type") != "header":
        raise ConfigMismatch(f"{path.name} tidak punya header.")
    saved = {k: lines[0]["config"].get(k) for k in CONFIG_KEYS}
    current = {k: config.get(k) for k in CONFIG_KEYS}
    if saved != current:
        diff = [k for k in CONFIG_KEYS if saved[k] != current[k]]
        raise ConfigMismatch(f"Konfigurasi {path.name} berbeda ({', '.join(diff)}). Pakai nama run lain.")
    done = {}
    for rec in lines[1:]:
        if rec.get("type") == "record" and rec.get("ok"):
            done[rec["id"]] = rec
    return done


def _append(path: Path, obj: dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()


def checks(item: dict, response: dict, meta: dict) -> dict:
    retrieved = {r["id"] for r in meta.get("retrieved", [])}
    cited = {cid for p in response.get("points", []) for cid in p["citations"]}
    card_ids = {c["id"] for c in response.get("citations", [])}
    out = {
        "status_match": response["status"] == item["expected_status"],
        "citations_within_retrieval": cited <= retrieved and card_ids <= retrieved,
        "removed_citations": len((meta.get("validation") or {}).get("removed_citations", [])),
    }
    if response["status"] == "answered":
        text = " ".join([response["answer"], *(p["text"] for p in response["points"])])
        out["answer_language"] = detect_language(text)
        out["language_match"] = out["answer_language"] == item["language"]
    return out


def run(
    path: Path,
    items: list[dict],
    config: dict,
    ask: Callable[[str], object],
    delay: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print,
) -> RunOutcome:
    done = load_run(path, config)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        _append(path, {"type": "header", "config": config})
    outcome = RunOutcome(0, 0, 0, 0, False)
    for item in items:
        if item["id"] in done and done[item["id"]]["question"] == item["question"]:
            outcome.skipped += 1
            continue
        outcome.attempted += 1
        try:
            result = ask(item["question"])
        except GeminiAPIError as e:
            if e.quota_exhausted:
                outcome.stopped_on_quota = True
                outcome.attempted -= 1
                log(f"{item['id']} berhenti: kuota habis (HTTP 429). Hasil yang sudah ada tetap tersimpan.")
                break
            outcome.failed += 1
            _append(path, {"type": "record", "id": item["id"], "question": item["question"], "ok": False, "error": str(e)})
            log(f"{item['id']} gagal: {e}")
            continue
        record = {
            "type": "record",
            "id": item["id"],
            "question": item["question"],
            "language": item["language"],
            "expected_status": item["expected_status"],
            "ok": True,
            "response": result.response,
            "meta": result.meta,
            "checks": checks(item, result.response, result.meta),
        }
        _append(path, record)
        outcome.succeeded += 1
        log(_line(record))
        if result.meta.get("generation_called") and delay:
            sleep(delay)
    return outcome


def _line(record: dict) -> str:
    r, m, c = record["response"], record["meta"], record["checks"]
    lang = c.get("answer_language", "-")
    u = m.get("usage") or {}
    tokens = f" thinking {u.get('thoughtsTokenCount', 0)} output {u.get('candidatesTokenCount', 0)}" if u else ""
    if m.get("retry_waits_s"):
        tokens += f" (termasuk jeda coba ulang {sum(m['retry_waits_s']):.0f} dtk)"
    return (
        f"{record['id']} {r['status']:<22} harapan {record['expected_status']:<22} "
        f"{'cocok' if c['status_match'] else 'BEDA ':<5} sitasi {len(r['citations'])} "
        f"bahasa {lang}/{record['language']} {r['latency_ms']} ms{tokens}"
    )


def summarize(path: Path) -> dict:
    """Ringkasan dari hasil sukses terakhir per pertanyaan."""
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    latest = {}
    for rec in lines[1:]:
        if rec.get("ok"):
            latest[rec["id"]] = rec
    recs = list(latest.values())
    answered = [r for r in recs if r["response"]["status"] == "answered"]
    generated = [r for r in recs if r["meta"].get("generation_called")]
    lat = sorted(r["meta"]["generation_ms"] + r["meta"]["embed_ms"] for r in generated)
    # Latensi tanpa jeda percobaan ulang: waktu yang benar-benar dipakai embedding dan model.
    net = sorted(
        r["meta"]["generation_ms"] + r["meta"]["embed_ms"] - round(1000 * sum(r["meta"].get("retry_waits_s", []))) for r in generated
    )
    usage = [r["meta"].get("usage") or {} for r in generated]
    return {
        "config": lines[0]["config"],
        "records": len(recs),
        "status_match": sum(r["checks"]["status_match"] for r in recs),
        "citations_within_retrieval": sum(r["checks"]["citations_within_retrieval"] for r in recs),
        "removed_citations_total": sum(r["checks"]["removed_citations"] for r in recs),
        "answered": len(answered),
        "language_match_answered": sum(r["checks"].get("language_match", False) for r in answered),
        "generation_calls": len(generated),
        "latency_ms_with_generation": {"min": lat[0], "median": lat[len(lat) // 2], "max": lat[-1]} if lat else None,
        "latency_ms_without_retry_wait": {"min": net[0], "median": net[len(net) // 2], "max": net[-1]} if net else None,
        "requests_with_retry": sum(bool(r["meta"].get("retry_waits_s")) for r in generated),
        "thoughts_tokens_total": sum(u.get("thoughtsTokenCount", 0) for u in usage),
        "output_tokens_total": sum(u.get("candidatesTokenCount", 0) for u in usage),
    }

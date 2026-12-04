"""Aturan penentuan ambang skor dari skor cosine teratas pertanyaan golden dataset."""

# Jarak aman di bawah skor terendah pertanyaan yang bisa dijawab. Ambang ini
# hanya menentukan kapan model generation tidak dipanggil, jadi kesalahan
# ke arah terlalu rendah lebih murah (model masih bisa menolak sendiri)
# daripada terlalu tinggi (pertanyaan yang bisa dijawab langsung ditolak).
SAFETY_MARGIN = 0.02


def calibrate(answerable: list[float], insufficient: list[float], out_of_scope: list[float], margin: float = SAFETY_MARGIN) -> dict:
    if not answerable or not out_of_scope:
        raise ValueError("Butuh skor pertanyaan yang bisa dijawab dan pertanyaan di luar topik.")
    min_answerable = min(answerable)
    others = answerable + insufficient
    oos_max, others_min = max(out_of_scope), min(others)
    if oos_max < others_min:
        t_oos = (oos_max + others_min) / 2
        rule_oos = "titik tengah antara skor tertinggi di luar topik dan skor terendah pertanyaan lain"
    else:
        t_oos = min_answerable - margin
        rule_oos = "skor terendah pertanyaan yang bisa dijawab dikurangi margin, karena kelompok tidak terpisah"
    t_ie = max(t_oos, min_answerable - margin)

    def below(scores: list[float], t: float) -> int:
        return sum(s < t for s in scores)

    return {
        "out_of_scope": round(t_oos, 4),
        "insufficient_evidence": round(t_ie, 4),
        "margin": margin,
        "rule_out_of_scope": rule_oos,
        "rule_insufficient_evidence": "skor terendah pertanyaan yang bisa dijawab dikurangi margin, minimal sama dengan ambang di luar topik",
        "effect": {
            "answerable_blocked": below(answerable, t_ie),
            "insufficient_caught_by_threshold": below(insufficient, t_ie) - below(insufficient, t_oos),
            "insufficient_marked_out_of_scope": below(insufficient, t_oos),
            "out_of_scope_caught": below(out_of_scope, t_oos),
            "out_of_scope_marked_insufficient": below(out_of_scope, t_ie) - below(out_of_scope, t_oos),
        },
    }

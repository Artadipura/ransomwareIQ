import re

_ID_WORDS = frozenset(
    """yang dan di ke dari untuk dengan ini itu atau adalah dalam pada apa apakah bagaimana kenapa mengapa siapa
    kapan berapa sebaiknya harus perlu bisa kalau jika saat sudah belum tidak kami kita saya cara supaya agar
    terkena terjadi menurut setelah sebelum""".split()
)
_EN_WORDS = frozenset(
    """the and of to in for with is are what how why when who which should can does do our we my your if after
    before from about against""".split()
)


def detect_language(text: str) -> str:
    """Menebak bahasa pertanyaan (id atau en) dari kata fungsi yang umum. Dipakai untuk pesan tetap tanpa model."""
    words = re.findall(r"[a-z]+", text.casefold())
    id_score = sum(w in _ID_WORDS for w in words)
    en_score = sum(w in _EN_WORDS for w in words)
    return "id" if id_score >= en_score and id_score > 0 else "en"

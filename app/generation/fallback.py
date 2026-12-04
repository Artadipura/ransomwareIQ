"""Mode cadangan saat Gemini API gagal. Tidak ada jawaban AI di mode ini, hanya potongan sumber."""

from app.gemini_http import GeminiAPIError

REASONS = {
    "quota": {
        "id": "Kuota gratis Gemini API untuk saat ini sudah habis.",
        "en": "The free Gemini API quota has run out for now.",
    },
    "unavailable": {
        "id": "Gemini API sedang sibuk atau tidak bisa dihubungi.",
        "en": "The Gemini API is busy or cannot be reached.",
    },
    "timeout": {
        "id": "Gemini API tidak menjawab dalam batas waktu.",
        "en": "The Gemini API did not respond in time.",
    },
    "invalid_output": {
        "id": "Jawaban dari Gemini API tidak bisa dipakai.",
        "en": "The Gemini API returned an answer that could not be used.",
    },
    "rejected": {
        "id": "Gemini API menolak permintaan ini.",
        "en": "The Gemini API rejected this request.",
    },
    "not_configured": {
        "id": "Server belum dikonfigurasi untuk memanggil Gemini API.",
        "en": "The server is not configured to call the Gemini API.",
    },
}

ANSWERS = {
    "semantic": {
        "id": "Jawaban AI sedang tidak tersedia. Berikut potongan dokumen yang paling relevan dengan pertanyaan. "
        "Buka sumbernya untuk membaca penjelasan lengkap.",
        "en": "AI answers are not available right now. Below are the document passages most relevant to the "
        "question. Open the sources to read the full explanation.",
    },
    "keyword": {
        "id": "Jawaban AI dan pencarian berdasarkan makna sedang tidak tersedia. Berikut potongan dokumen dari "
        "pencarian kata kunci. Untuk pertanyaan berbahasa Indonesia, hasilnya bisa kurang tepat.",
        "en": "AI answers and meaning-based search are not available right now. Below are document passages "
        "from a keyword search.",
    },
    "keyword_empty": {
        "id": "Jawaban AI dan pencarian berdasarkan makna sedang tidak tersedia, dan pencarian kata kunci tidak "
        "menemukan potongan dokumen yang cocok. Coba lagi beberapa saat lagi.",
        "en": "AI answers and meaning-based search are not available right now, and the keyword search found "
        "no matching passages. Please try again later.",
    },
}


def reason_for(error: GeminiAPIError) -> str:
    if error.kind == "config":
        return "not_configured"
    if error.kind == "timeout":
        return "timeout"
    if error.kind == "network":
        return "unavailable"
    if error.status == 429:
        return "quota"
    if error.status is None:
        # Request berhasil tetapi isi jawabannya rusak, misalnya bukan JSON atau terpotong.
        return "invalid_output"
    if error.status >= 500:
        return "unavailable"
    return "rejected"


class UnavailableClient:
    """Pengganti embedder atau generator saat API key atau model ID belum diisi."""

    def __init__(self, message: str):
        self.message = message

    def _fail(self, *args, **kwargs):
        raise GeminiAPIError(self.message, kind="config")

    embed_query = _fail
    generate = _fail

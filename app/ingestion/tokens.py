import math

# Perkiraan kasar untuk model Gemini: satu token sekitar empat karakter teks Inggris.
# Angka pastinya baru bisa dicek lewat API count_tokens di Tahap 3.
CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN)

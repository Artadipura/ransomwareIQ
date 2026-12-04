import json
import time
from collections.abc import Callable

from app.gemini_http import API_BASE, API_RETRY, GeminiAPIError, RetryPolicy, Transport, post_with_retry, urllib_transport

GenerationError = GeminiAPIError

TEMPERATURE = 0.2
# Model dengan thinking memakai sebagian anggaran output untuk proses berpikir,
# jadi batasnya dibuat jauh di atas panjang jawaban yang diminta.
MAX_OUTPUT_TOKENS = 4096


class GeminiGenerator:
    def __init__(
        self,
        api_key: str | None,
        model: str | None,
        timeout: float = 30.0,
        retry: RetryPolicy = API_RETRY,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not api_key:
            raise GenerationError("GEMINI_API_KEY belum diisi.")
        if not model:
            raise GenerationError("GEMINI_MODEL belum diisi.")
        self.api_key = api_key
        self.model = model.removeprefix("models/")
        self.timeout = timeout
        self.retry = retry
        self.transport = transport
        self.sleep = sleep

    def generate_json(self, system: str, user: str, schema: dict) -> dict:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": TEMPERATURE,
                "maxOutputTokens": MAX_OUTPUT_TOKENS,
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }
        url = f"{API_BASE}/models/{self.model}:generateContent"
        data = post_with_retry(self.transport, url, body, self.api_key, self.timeout, self.retry, self.sleep)
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "tanpa alasan")
            raise GenerationError(f"Gemini tidak mengembalikan jawaban ({reason}).")
        candidate = candidates[0]
        finish = candidate.get("finishReason")
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if finish not in (None, "STOP"):
            raise GenerationError(f"Jawaban Gemini berhenti sebelum selesai ({finish}).")
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            raise GenerationError("Jawaban Gemini bukan JSON yang valid.") from None
        if not isinstance(result, dict):
            raise GenerationError("Jawaban Gemini bukan objek JSON.")
        return result

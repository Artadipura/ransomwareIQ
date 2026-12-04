import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.gemini_http import API_BASE, API_RETRY, GeminiAPIError, RetryPolicy, Transport, post_with_retry, urllib_transport

GenerationError = GeminiAPIError

TEMPERATURE = 0.2
# Model dengan thinking memakai sebagian anggaran output untuk proses berpikir,
# jadi batasnya dibuat jauh di atas panjang jawaban yang diminta.
MAX_OUTPUT_TOKENS = 4096
# Level terendah yang diterima gemini-3.5-flash-lite. thinkingBudget 0 ditolak dengan HTTP 400.
# None berarti tidak mengirim thinkingConfig sehingga model memakai setelan bawaannya.
THINKING_LEVEL = "minimal"
USAGE_KEYS = ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount", "totalTokenCount")


@dataclass
class Generation:
    data: dict
    usage: dict = field(default_factory=dict)
    # Jeda percobaan ulang ikut terhitung di waktu tunggu, jadi dicatat terpisah
    # supaya latensi model bisa dibedakan dari waktu menunggu.
    retry_waits: list[float] = field(default_factory=list)


class GeminiGenerator:
    def __init__(
        self,
        api_key: str | None,
        model: str | None,
        timeout: float = 30.0,
        retry: RetryPolicy = API_RETRY,
        transport: Transport = urllib_transport,
        sleep: Callable[[float], None] = time.sleep,
        thinking_level: str | None = THINKING_LEVEL,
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
        self.thinking_level = thinking_level

    def generate_json(self, system: str, user: str, schema: dict) -> dict:
        return self.generate(system, user, schema).data

    def generate(self, system: str, user: str, schema: dict) -> Generation:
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
        if self.thinking_level:
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": self.thinking_level}
        url = f"{API_BASE}/models/{self.model}:generateContent"
        waits: list[float] = []

        def sleep(seconds: float) -> None:
            waits.append(seconds)
            self.sleep(seconds)

        data = post_with_retry(self.transport, url, body, self.api_key, self.timeout, self.retry, sleep)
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
        meta = data.get("usageMetadata") or {}
        usage = {k: meta.get(k, 0) for k in USAGE_KEYS}
        return Generation(result, usage, waits)

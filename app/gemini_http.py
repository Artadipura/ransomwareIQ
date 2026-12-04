"""Lapisan HTTP bersama untuk Gemini API: transport, error, dan kebijakan percobaan ulang."""

import json
import socket
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

API_BASE = "https://generativelanguage.googleapis.com/v1beta"

# Transport menerima (url, body, headers, timeout) dan mengembalikan JSON hasil
# decode. Dipisah supaya test bisa memakai transport tiruan tanpa internet.
Transport = Callable[[str, dict, dict, float], dict]


class GeminiAPIError(Exception):
    """kind bernilai http, timeout, atau network. status hanya terisi untuk kind http."""

    def __init__(self, message: str, status: int | None = None, kind: str = "http"):
        super().__init__(message)
        self.status = status
        self.kind = kind

    @property
    def quota_exhausted(self) -> bool:
        return self.status == 429


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int
    wait: float
    statuses: frozenset[int]
    retry_network: bool = False

    def should_retry(self, error: GeminiAPIError) -> bool:
        if error.kind == "http":
            return error.status in self.statuses
        return error.kind == "network" and self.retry_network


# Jalur /api/ask: 503 dan error server lain dicoba ulang sekali setelah 2 detik, lalu
# masuk mode cadangan. 429 berarti kuota habis, jadi tidak pernah dicoba ulang.
# Timeout tidak dicoba ulang karena akan menggandakan waktu tunggu pengguna.
API_RETRY = RetryPolicy(max_retries=1, wait=2.0, statuses=frozenset({500, 502, 503, 504}), retry_network=True)

# Script build dan evaluasi: hanya 503 yang dicoba ulang, sekali, dengan jeda
# 30 detik. 429 tidak pernah dicoba ulang supaya kuota harian tidak terbuang.
SCRIPT_RETRY = RetryPolicy(max_retries=1, wait=30.0, statuses=frozenset({503}))


def urllib_transport(url: str, body: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # Isi respons error tidak diteruskan karena bisa memuat detail request.
        raise GeminiAPIError(f"Gemini API mengembalikan HTTP {e.code}", status=e.code) from None
    except (TimeoutError, socket.timeout):
        raise GeminiAPIError("Gemini API tidak menjawab sebelum batas waktu.", kind="timeout") from None
    except urllib.error.URLError as e:
        kind = "timeout" if isinstance(e.reason, (TimeoutError, socket.timeout)) else "network"
        raise GeminiAPIError(f"Gagal menghubungi Gemini API: {type(e.reason).__name__}", kind=kind) from None


def post_with_retry(
    transport: Transport,
    url: str,
    body: dict,
    api_key: str,
    timeout: float,
    policy: RetryPolicy,
    sleep: Callable[[float], None],
) -> dict:
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
    for attempt in range(policy.max_retries + 1):
        try:
            return transport(url, body, headers, timeout)
        except GeminiAPIError as e:
            if attempt >= policy.max_retries or not policy.should_retry(e):
                raise
            sleep(policy.wait)
    raise AssertionError("tidak terjangkau")

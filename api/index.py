"""Entry point fungsi Python di Vercel. Vercel mengenali file ini sebagai aplikasi FastAPI
dan meneruskan request yang bukan file statis di public/ ke sini dengan path aslinya."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.web import create_app  # noqa: E402

api = create_app()


async def app(scope, receive, send):
    # Pengaman kalau platform meneruskan path tanpa awalan /api. Semua route API
    # didefinisikan dengan awalan /api, jadi path seperti /health dikembalikan ke /api/health.
    if scope["type"] == "http" and not scope["path"].startswith("/api/"):
        scope = {k: v for k, v in scope.items() if k != "raw_path"} | {"path": "/api" + scope["path"]}
    await api(scope, receive, send)

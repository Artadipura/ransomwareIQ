"""Entry point fungsi Python di Vercel. Semua route /api/* diarahkan ke sini lewat vercel.json."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.web import create_app  # noqa: E402

app = create_app()

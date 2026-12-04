"""Server lokal untuk pengembangan: API FastAPI ditambah halaman statis dari public/.

Di Vercel, halaman statis disajikan langsung oleh Vercel dan hanya /api/* yang masuk ke fungsi Python.
Jalankan: python scripts/dev_server.py, lalu buka http://127.0.0.1:8000
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from app.web import create_app  # noqa: E402

PUBLIC = ROOT / "public"
app = create_app()

# Meniru cleanUrls di vercel.json: /chat menyajikan chat.html.
for route, page in {"/": "index.html", "/chat": "chat.html", "/evaluasi": "evaluasi.html"}.items():
    app.add_api_route(route, (lambda p=page: FileResponse(PUBLIC / p)), methods=["GET"], include_in_schema=False)
app.mount("/", StaticFiles(directory=PUBLIC), name="public")

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    uvicorn.run(app, host="127.0.0.1", port=port)

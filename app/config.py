import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX_DIR = ROOT / "data" / "index"
EMBEDDING_DIM = 768


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Membaca .env sederhana (KEY=VALUE). Variabel yang sudah ada di environment tidak ditimpa."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    api_key: str | None
    embedding_model: str | None
    generation_model: str | None


def get_settings() -> Settings:
    load_dotenv()
    return Settings(
        api_key=os.environ.get("GEMINI_API_KEY") or None,
        embedding_model=os.environ.get("GEMINI_EMBEDDING_MODEL") or None,
        generation_model=os.environ.get("GEMINI_MODEL") or None,
    )

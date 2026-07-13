from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = PROJECT_DIR.parent


@dataclass(frozen=True)
class DbConfig:
    host: str = os.getenv("PGHOST", "localhost")
    port: str = os.getenv("PGPORT", "5432")
    database: str = os.getenv("PGDATABASE", "pvsk_app")
    user: str = os.getenv("PGUSER", "pvsk_app")
    password: str = os.getenv("PGPASSWORD", "pvsk123")


@dataclass(frozen=True)
class DeepSeekConfig:
    api_key: str
    base_url: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1/chat/completions")
    model: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    timeout_seconds: int = int(os.getenv("DEEPSEEK_TIMEOUT_SECONDS", "90"))


def read_deepseek_key() -> str:
    env_key = os.getenv("DEEPSEEK_API_KEY")
    if env_key:
        return env_key.strip()

    key_path = ROOT_DIR / "deepseek apikey.txt"
    if not key_path.exists():
        raise FileNotFoundError(
            f"DeepSeek API key not found. Set DEEPSEEK_API_KEY or create {key_path}"
        )
    key = key_path.read_text(encoding="utf-8").strip()
    if not key:
        raise ValueError(f"DeepSeek API key file is empty: {key_path}")
    return key


def doi_to_filename(doi: str, suffix: str) -> str:
    safe = doi.lower().replace("/", "_").replace(":", "_")
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in safe)
    return f"{safe}{suffix}"


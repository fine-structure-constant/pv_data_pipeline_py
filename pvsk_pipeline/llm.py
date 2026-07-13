from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import requests

from .config import DeepSeekConfig, PROJECT_DIR, read_deepseek_key
from .textio import trim_for_llm


PROMPT_PATH = PROJECT_DIR / "prompts" / "extraction_prompt.md"


def load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def parse_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:].strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start >= 0 and end > start:
            return json.loads(stripped[start : end + 1])
        raise


def call_deepseek(article_text: str, doi: str, seed_composition: str | None) -> dict[str, Any]:
    cfg = DeepSeekConfig(api_key=read_deepseek_key())
    system_prompt = load_prompt()
    user_prompt = (
        f"DOI: {doi}\n"
        f"Seed composition from crawler: {seed_composition or 'unknown'}\n\n"
        "ARTICLE TEXT:\n"
        f"{trim_for_llm(article_text)}"
    )
    payload = {
        "model": cfg.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    response = requests.post(
        cfg.base_url,
        headers={
            "Authorization": f"Bearer {cfg.api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=cfg.timeout_seconds,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    parsed = parse_json_object(content)
    if "records" not in parsed or not isinstance(parsed["records"], list):
        raise ValueError("DeepSeek response missing records list")
    parsed["records"] = [record for record in parsed["records"] if record.get("perovskite_composition")]
    return parsed


def read_text_file(text_path: str) -> str:
    path = Path(text_path)
    if not path.is_absolute():
        path = PROJECT_DIR / path
    return path.read_text(encoding="utf-8", errors="replace")


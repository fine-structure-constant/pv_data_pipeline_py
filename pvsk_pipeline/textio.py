from __future__ import annotations

import re
from pathlib import Path

from bs4 import BeautifulSoup


def html_to_text(content: bytes) -> str:
    soup = BeautifulSoup(content, "lxml")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = soup.get_text("\n")
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def pdf_to_text(path: Path, max_pages: int = 30) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF parser missing. Install requirements.txt to enable PDF extraction.") from exc

    reader = PdfReader(str(path))
    chunks: list[str] = []
    for page in reader.pages[:max_pages]:
        chunks.append(page.extract_text() or "")
    text = "\n".join(chunks)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def trim_for_llm(text: str, max_chars: int = 70000) -> str:
    if len(text) <= max_chars:
        return text
    head = text[: int(max_chars * 0.45)]
    tail = text[-int(max_chars * 0.25) :]

    keywords = (
        "power conversion efficiency",
        "PCE",
        "stability",
        "device",
        "additive",
        "passivation",
        "FAPb",
        "CsPb",
        "FASn",
        "CsSn",
    )
    middle_hits: list[str] = []
    lower = text.lower()
    for keyword in keywords:
        start = lower.find(keyword.lower())
        if start >= 0:
            middle_hits.append(text[max(0, start - 2500) : start + 4500])
    middle = "\n\n".join(middle_hits)
    merged = f"{head}\n\n[MIDDLE KEYWORD CONTEXT]\n{middle}\n\n[TAIL]\n{tail}"
    return merged[:max_chars]


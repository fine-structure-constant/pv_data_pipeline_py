from __future__ import annotations

import mimetypes
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .config import PROJECT_DIR, doi_to_filename
from .db import relative_path
from .textio import html_to_text, pdf_to_text


RAW_DIR = PROJECT_DIR / "data" / "raw"
TEXT_DIR = PROJECT_DIR / "data" / "text"
PDF_DIR = PROJECT_DIR / "data" / "pdfs"
MIN_EXTRACTED_TEXT_CHARS = 80
SCIENCEDIRECT_COOKIE_ENV = "SCIENCEDIRECT_COOKIE"


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    return s


def crossref_links(doi: str, s: requests.Session) -> list[str]:
    url = f"https://api.crossref.org/works/{doi}"
    response = s.get(url, timeout=30)
    if response.status_code >= 400:
        return []
    message = response.json().get("message", {})
    links = []
    for link in message.get("link", []) or []:
        candidate = link.get("URL")
        if candidate:
            links.append(candidate)
    resource = message.get("resource", {})
    primary = resource.get("primary", {}).get("URL")
    if primary:
        links.append(primary)
    return dedupe(links)


def crossref_metadata(doi: str, s: requests.Session) -> dict[str, Any] | None:
    url = f"https://api.crossref.org/works/{doi}"
    response = s.get(url, timeout=30)
    if response.status_code >= 400:
        return None
    return response.json().get("message", {})


def clean_crossref_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return " ".join(clean_crossref_value(item) for item in value if item is not None)
    return str(value).strip()


def google_scholar_pdf_links(doi: str, title: str | None, s: requests.Session) -> list[str]:
    queries = [f"{doi} pdf"]
    if title:
        queries.append(f'"{title}" pdf')

    links: list[str] = []
    for query in queries:
        url = "https://scholar.google.com/scholar?" + urlencode({"q": query, "hl": "en"})
        try:
            response = s.get(url, timeout=30)
        except requests.RequestException:
            continue
        if response.status_code != 200:
            continue
        text_lower = response.text.lower()
        if "unusual traffic" in text_lower or "not a robot" in text_lower or "captcha" in text_lower:
            continue

        from bs4 import BeautifulSoup

        soup = BeautifulSoup(response.text, "lxml")
        for anchor in soup.find_all("a", href=True):
            label = " ".join(anchor.get_text(" ", strip=True).split()).lower()
            href = urljoin("https://scholar.google.com", anchor["href"])
            parsed = urlparse(href)
            if parsed.path == "/scholar_url":
                target = parse_qs(parsed.query).get("url", [None])[0]
                if target:
                    href = target
            if ".pdf" in href.lower() or "pdf" in label:
                links.append(href)
        time.sleep(2.5)
    return dedupe(links)


def publisher_pdf_candidates(doi: str) -> list[str]:
    candidates: list[str] = []
    doi_lower = doi.lower()
    if doi_lower.startswith("10.1002/"):
        candidates.extend(
            [
                f"https://onlinelibrary.wiley.com/doi/pdf/{doi}",
                f"https://onlinelibrary.wiley.com/doi/epdf/{doi}",
            ]
        )
    return candidates


def save_crossref_metadata_text(doi: str, metadata: dict[str, Any]) -> dict[str, Any] | None:
    title = clean_crossref_value(metadata.get("title"))
    abstract = clean_crossref_value(metadata.get("abstract"))
    container = clean_crossref_value(metadata.get("container-title"))
    published = metadata.get("published-print") or metadata.get("published-online") or metadata.get("created") or {}
    date_parts = published.get("date-parts", [[]])
    published_text = "-".join(str(part) for part in (date_parts[0] if date_parts else []) if part)
    if not title and not abstract:
        return None

    text = "\n".join(
        part
        for part in (
            f"DOI: {doi}",
            f"Title: {title}" if title else "",
            f"Journal: {container}" if container else "",
            f"Published: {published_text}" if published_text else "",
            f"Abstract: {abstract}" if abstract else "",
            "Note: Open full text was not accessible. This text was built from Crossref metadata.",
        )
        if part
    )
    path = RAW_DIR / doi_to_filename(doi, ".crossref.txt")
    path.write_text(text, encoding="utf-8")
    return {
        "local_path": relative_path(path),
        "content_type": "text/plain; source=crossref",
        "fulltext_url": f"https://api.crossref.org/works/{doi}",
    }


def unpaywall_links(doi: str, email: str | None, s: requests.Session) -> list[str]:
    if not email:
        return []
    url = f"https://api.unpaywall.org/v2/{doi}"
    response = s.get(url, params={"email": email}, timeout=30)
    if response.status_code >= 400:
        return []
    payload = response.json()
    links: list[str] = []
    best = payload.get("best_oa_location") or {}
    for key in ("url_for_pdf", "url"):
        if best.get(key):
            links.append(best[key])
    for location in payload.get("oa_locations", []) or []:
        for key in ("url_for_pdf", "url"):
            if location.get(key):
                links.append(location[key])
    return dedupe(links)


def semantic_scholar_links(doi: str, s: requests.Session) -> list[str]:
    url = f"https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}"
    try:
        response = s.get(
            url,
            params={"fields": "title,isOpenAccess,openAccessPdf,externalIds"},
            timeout=30,
        )
    except requests.RequestException:
        return []
    if response.status_code >= 400:
        return []
    payload = response.json()
    pdf = payload.get("openAccessPdf") or {}
    candidate = pdf.get("url")
    return [candidate] if candidate else []


def doi_landing_url(doi: str) -> str:
    return f"https://doi.org/{doi}"


def dedupe(values: list[str]) -> list[str]:
    seen = set()
    output = []
    for value in values:
        if value not in seen:
            seen.add(value)
            output.append(value)
    return output


def is_sciencedirect_url(url: str) -> bool:
    hostname = urlparse(url).hostname or ""
    return any(
        domain in hostname
        for domain in ("sciencedirect.com", "linkinghub.elsevier.com", "elsevier.com")
    )


def request_headers(url: str) -> dict[str, str] | None:
    cookie = os.getenv(SCIENCEDIRECT_COOKIE_ENV, "").strip()
    if cookie and is_sciencedirect_url(url):
        return {"Cookie": cookie}
    return None


def html_redirect_url(content: bytes, base_url: str) -> str | None:
    soup = BeautifulSoup(content, "lxml")

    for meta in soup.find_all("meta"):
        if (meta.get("http-equiv") or "").lower() != "refresh":
            continue
        refresh = meta.get("content") or ""
        match = re.search(r"url\s*=\s*['\"]?([^'\";]+)", refresh, flags=re.IGNORECASE)
        if match:
            return urljoin(base_url, match.group(1).replace("&amp;", "&"))

    hidden = soup.find("input", {"id": "redirectURL"}) or soup.find("input", {"name": "redirectURL"})
    if hidden and hidden.get("value"):
        return urljoin(base_url, unquote(hidden["value"]))
    return None


def local_pdf_for_doi(doi: str) -> Path | None:
    exact = PDF_DIR / doi_to_filename(doi, ".pdf")
    if exact.exists():
        return exact
    safe_prefix = doi_to_filename(doi, "").lower()
    for path in PDF_DIR.glob("*.pdf"):
        if path.stem.lower() == safe_prefix:
            return path
    return None


def save_response(doi: str, response: requests.Response) -> dict[str, Any]:
    content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
    url_lower = response.url.lower()
    is_pdf = (
        response.content[:1024].lstrip().startswith(b"%PDF")
        or content_type == "application/pdf"
        or url_lower.endswith(".pdf")
    )
    suffix = ".pdf" if is_pdf else ".html"
    out_dir = PDF_DIR if is_pdf else RAW_DIR
    path = out_dir / doi_to_filename(doi, suffix)
    path.write_bytes(response.content)
    return {
        "local_path": relative_path(path),
        "content_type": content_type or mimetypes.guess_type(str(path))[0],
        "fulltext_url": response.url,
    }


def download_fulltext(
    doi: str,
    unpaywall_email: str | None,
    prefer_local: bool,
    allow_metadata_fallback: bool = True,
) -> dict[str, Any] | None:
    if prefer_local:
        pdf = local_pdf_for_doi(doi)
        if pdf:
            return {
                "local_path": relative_path(pdf),
                "content_type": "application/pdf",
                "fulltext_url": None,
            }

    s = session()
    metadata = crossref_metadata(doi, s)
    title = clean_crossref_value(metadata.get("title")) if metadata else None
    candidates = []
    candidates.extend(unpaywall_links(doi, unpaywall_email, s))
    candidates.extend(semantic_scholar_links(doi, s))
    candidates.extend(publisher_pdf_candidates(doi))
    candidates.extend(google_scholar_pdf_links(doi, title, s))
    if metadata:
        for link in metadata.get("link", []) or []:
            candidate = link.get("URL")
            if candidate:
                candidates.append(candidate)
        resource = metadata.get("resource", {})
        primary = resource.get("primary", {}).get("URL")
        if primary:
            candidates.append(primary)
    else:
        candidates.extend(crossref_links(doi, s))
    candidates.append(doi_landing_url(doi))
    candidates = dedupe(candidates)

    for url in candidates:
        try:
            response = s.get(url, timeout=45, allow_redirects=True, headers=request_headers(url))
        except requests.RequestException:
            continue
        if response.status_code >= 400 or not response.content:
            continue
        content_type = response.headers.get("Content-Type", "").lower()
        looks_like_pdf = response.content[:1024].lstrip().startswith(b"%PDF")
        looks_like_html = "text/html" in content_type
        if looks_like_html and len(html_to_text(response.content).strip()) < MIN_EXTRACTED_TEXT_CHARS:
            redirect_url = html_redirect_url(response.content, response.url)
            if redirect_url and redirect_url not in candidates:
                candidates.append(redirect_url)
            continue
        if looks_like_pdf or "application/pdf" in content_type or looks_like_html or response.url.lower().endswith(".pdf"):
            return save_response(doi, response)
        time.sleep(0.2)

    if allow_metadata_fallback and metadata:
        return save_crossref_metadata_text(doi, metadata)
    return None


def extract_text_from_local(local_path: str, doi: str) -> dict[str, Any]:
    path = Path(local_path)
    if not path.is_absolute():
        path = PROJECT_DIR / path
    if not path.exists():
        raise FileNotFoundError(f"Local fulltext file not found: {path}")

    if path.suffix.lower() == ".pdf":
        text = pdf_to_text(path)
    elif path.suffix.lower() == ".txt":
        text = path.read_text(encoding="utf-8", errors="replace")
    else:
        text = html_to_text(path.read_bytes())

    text_path = TEXT_DIR / doi_to_filename(doi, ".txt")
    text_path.write_text(text, encoding="utf-8")
    return {"text_path": relative_path(text_path)}

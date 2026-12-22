"""Public HTML & PDF fetcher with block/login detection and page-numbered PDF extraction."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

BLOCK_MARKERS = (
    "captcha",
    "verify you are human",
    "are you a robot",
    "cloudflare",
    "access denied",
    "please log in",
    "sign in to continue",
    "vendor login required",
)

CLAUSE_PATTERN = re.compile(
    r"(women[-\s]?owned|wosb|wbe|mwbe|mbe|dbe|sbe|8\(a\)|hubzone|sdvosb|"
    r"veteran[-\s]?owned|set[-\s]?aside|subcontracting\s+goal|participation\s+goal|"
    r"ccwis|sacwis|child\s+welfare|hipaa|hitech|soc\s*2|fedramp|stateramp|"
    r"mandatory\s+qualification|minimum\s+qualification|vendor\s+registration|"
    r"onshore|u\.s\.\s+citizen|bonding|local\s+presence)",
    re.IGNORECASE,
)


@dataclass
class FetchedDocument:
    url: str
    content_type: str
    status_code: int
    text: str
    page_count: int = 0
    document_links: list[str] = field(default_factory=list)
    qualification_snippets: list[str] = field(default_factory=list)
    blocked: bool = False
    block_reason: str = ""
    snapshot_path: str = ""
    content_hash: str = ""


def extract_qualification_snippets(text: str, max_snippets: int = 25) -> list[str]:
    """Extract lines/sentences mentioning set-asides, certifications, or compliance."""
    if not text:
        return []
    snippets: list[str] = []
    seen: set[str] = set()
    # Split into paragraphs or sentences while keeping page markers
    chunks = re.split(r"\n{1,2}|(?<=[.!?])\s+", text)
    current_page = ""
    for chunk in chunks:
        clean = " ".join(chunk.split())
        if not clean:
            continue
        page_match = re.match(r"^\[Page\s+(\d+)\]", clean)
        if page_match:
            current_page = f"[Page {page_match.group(1)}] "
        if CLAUSE_PATTERN.search(clean):
            snippet = clean if clean.startswith("[Page") else f"{current_page}{clean}"
            snippet = snippet[:420]
            norm = snippet.lower()
            if norm not in seen:
                seen.add(norm)
                snippets.append(snippet)
                if len(snippets) >= max_snippets:
                    break
    return snippets


def parse_pdf_bytes(raw_bytes: bytes, max_pages: int = 80) -> tuple[str, int]:
    """Extract page-numbered text from PDF bytes."""
    reader = PdfReader(io.BytesIO(raw_bytes))
    total_pages = len(reader.pages)
    pages_to_read = min(total_pages, max_pages)
    parts: list[str] = []
    for idx in range(pages_to_read):
        page_text = (reader.pages[idx].extract_text() or "").strip()
        if page_text:
            parts.append(f"[Page {idx + 1}]\n{page_text}")
    return "\n\n".join(parts), total_pages


def parse_html_bytes(raw_html: str, base_url: str) -> tuple[str, list[str]]:
    """Extract readable text and linked PDF/solicitation document URLs from HTML."""
    soup = BeautifulSoup(raw_html, "html.parser")
    doc_links: list[str] = []
    seen_links: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        full_url = urljoin(base_url, href)
        lower = full_url.lower()
        link_text = (a.get_text(" ", strip=True) or "").lower()
        if (
            lower.endswith(".pdf")
            or ".pdf?" in lower
            or any(k in link_text for k in ("rfp", "rfq", "rfi", "solicitation", "addendum", "attachment", "bid"))
        ):
            if full_url not in seen_links:
                seen_links.add(full_url)
                doc_links.append(full_url)

    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    text = soup.get_text("\n", strip=True)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines), doc_links[:25]


async def fetch_url_content(
    url: str,
    snapshots_dir: Path | None = None,
    timeout: float = 20.0,
) -> FetchedDocument:
    """Fetch a public URL (HTML or PDF) with block detection and local snapshot caching."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (compatible; GovTechResearchBot/0.1; +https://github.com/kamatchivenkatesh06-commits/GovTech-Agent)"
        ),
        "Accept": "text/html,application/pdf,application/xhtml+xml;q=0.9,*/*;q=0.8",
    }

    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
            resp = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        return FetchedDocument(
            url=url,
            content_type="error",
            status_code=0,
            text="",
            blocked=True,
            block_reason=f"Network/fetch error: {exc}",
        )

    status = resp.status_code
    ctype = (resp.headers.get("content-type") or "").lower()
    raw = resp.content
    content_hash = hashlib.sha256(raw).hexdigest()[:16]

    if status in (401, 403, 429):
        return FetchedDocument(
            url=str(resp.url),
            content_type=ctype,
            status_code=status,
            text="",
            blocked=True,
            block_reason=f"Portal returned HTTP {status} (login or access restriction).",
            content_hash=content_hash,
        )

    is_pdf = "application/pdf" in ctype or urlparse(str(resp.url)).path.lower().endswith(".pdf")

    snapshot_path = ""
    if snapshots_dir is not None:
        snapshots_dir.mkdir(parents=True, exist_ok=True)
        ext = ".pdf" if is_pdf else ".html"
        snap_file = snapshots_dir / f"{content_hash}{ext}"
        if not snap_file.exists():
            snap_file.write_bytes(raw)
        snapshot_path = str(snap_file)

    if is_pdf:
        try:
            text, page_count = parse_pdf_bytes(raw)
        except Exception as exc:
            return FetchedDocument(
                url=str(resp.url),
                content_type=ctype,
                status_code=status,
                text="",
                blocked=True,
                block_reason=f"Unable to parse PDF: {exc}",
                snapshot_path=snapshot_path,
                content_hash=content_hash,
            )
        return FetchedDocument(
            url=str(resp.url),
            content_type="application/pdf",
            status_code=status,
            text=text[:60000],
            page_count=page_count,
            qualification_snippets=extract_qualification_snippets(text),
            snapshot_path=snapshot_path,
            content_hash=content_hash,
        )

    html_text = resp.text
    lower_sample = html_text[:6000].lower()
    for marker in BLOCK_MARKERS:
        if marker in lower_sample and len(html_text) < 15000:
            return FetchedDocument(
                url=str(resp.url),
                content_type=ctype,
                status_code=status,
                text="",
                blocked=True,
                block_reason=f"Portal appears gated or bot-protected ('{marker}').",
                snapshot_path=snapshot_path,
                content_hash=content_hash,
            )

    clean_text, doc_links = parse_html_bytes(html_text, str(resp.url))
    return FetchedDocument(
        url=str(resp.url),
        content_type="text/html",
        status_code=status,
        text=clean_text[:50000],
        document_links=doc_links,
        qualification_snippets=extract_qualification_snippets(clean_text),
        snapshot_path=snapshot_path,
        content_hash=content_hash,
    )

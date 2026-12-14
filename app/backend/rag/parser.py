from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader


@dataclass
class ParsedChunk:
    chunk_index: int
    content: str
    page_number: int | None = None
    section_title: str | None = None
    token_count: int = 0


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, int(len(text.split()) * 1.35))


def extract_pages_from_bytes(filename: str, raw: bytes) -> list[tuple[int | None, str]]:
    """Extract (page_number, text) segments from PDF, DOCX, MD, or TXT."""
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(raw))
        pages: list[tuple[int | None, str]] = []
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append((idx, txt))
        return pages
    if ext == ".docx":
        doc = DocxDocument(io.BytesIO(raw))
        paras = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
        return [(1, "\n\n".join(paras))] if paras else []
    if ext in (".txt", ".md", ".markdown", ".csv", ".json"):
        text = raw.decode("utf-8", errors="replace").strip()
        return [(1, text)] if text else []
    raise ValueError(f"Unsupported file extension: {ext}")


def smart_chunk_pages(
    pages: list[tuple[int | None, str]],
    chunk_size_chars: int = 900,
    overlap_chars: int = 150,
) -> list[ParsedChunk]:
    """Heading- and paragraph-aware recursive chunker with overlap."""
    chunks: list[ParsedChunk] = []
    idx = 0

    for page_num, text in pages:
        current_heading: str | None = None
        paragraphs = re.split(r"\n{2,}", text)
        buffer = ""

        def flush_buf(buf: str, heading: str | None, p_num: int | None = page_num) -> None:
            nonlocal idx
            cleaned = buf.strip()
            if not cleaned:
                return
            chunks.append(
                ParsedChunk(
                    chunk_index=idx,
                    content=cleaned,
                    page_number=p_num,
                    section_title=heading,
                    token_count=estimate_tokens(cleaned),
                )
            )
            idx += 1

        for para in paragraphs:
            p = para.strip()
            if not p:
                continue
            if re.match(r"^#{1,6}\s+", p):
                current_heading = p.lstrip("#").strip()[:120]

            if len(p) > chunk_size_chars:
                if buffer:
                    flush_buf(buffer, current_heading)
                    buffer = ""
                start = 0
                while start < len(p):
                    end = min(len(p), start + chunk_size_chars)
                    piece = p[start:end]
                    flush_buf(piece, current_heading)
                    if end >= len(p):
                        break
                    start = max(0, end - overlap_chars)
            elif len(buffer) + len(p) + 2 <= chunk_size_chars:
                buffer = f"{buffer}\n\n{p}" if buffer else p
            else:
                flush_buf(buffer, current_heading)
                tail = buffer[-overlap_chars:] if len(buffer) > overlap_chars else ""
                buffer = f"{tail}\n\n{p}".strip() if tail else p

        if buffer:
            flush_buf(buffer, current_heading)

    return chunks

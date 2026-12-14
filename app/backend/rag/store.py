from __future__ import annotations

import math
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.config import get_settings
from app.backend.models import Document, DocumentChunk
from app.backend.rag.embeddings import (
    EMBEDDING_DIM,
    batch_local_embed,
    local_offline_embed,
    tokenize_bilingual,
)


class VectorStore:
    """Embedded SQLite float32 vector store in ./data/vectors/vectors.sqlite."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (get_settings().vectors_dir / "vectors.sqlite")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_table()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_table(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chunk_vectors (
                    chunk_id INTEGER PRIMARY KEY,
                    document_id INTEGER NOT NULL,
                    dim INTEGER NOT NULL,
                    vector BLOB NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_chunk_vectors_doc ON chunk_vectors(document_id)"
            )

    def upsert_vectors(self, items: list[tuple[int, int, list[float]]]) -> None:
        if not items:
            return
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO chunk_vectors(chunk_id, document_id, dim, vector)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(chunk_id) DO UPDATE SET
                    document_id=excluded.document_id,
                    dim=excluded.dim,
                    vector=excluded.vector
                """,
                [
                    (cid, did, len(vec), np.asarray(vec, dtype=np.float32).tobytes())
                    for cid, did, vec in items
                ],
            )

    def get_vectors_for_chunks(self, chunk_ids: list[int]) -> dict[int, np.ndarray]:
        if not chunk_ids:
            return {}
        placeholders = ",".join("?" for _ in chunk_ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT chunk_id, dim, vector FROM chunk_vectors WHERE chunk_id IN ({placeholders})",
                chunk_ids,
            ).fetchall()
        out: dict[int, np.ndarray] = {}
        for cid, dim, blob in rows:
            arr = np.frombuffer(blob, dtype=np.float32)
            if len(arr) == dim:
                out[int(cid)] = arr.copy()
        return out

    def delete_document_vectors(self, document_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM chunk_vectors WHERE document_id = ?", (document_id,))


def _bm25_scores(query_tokens: list[str], docs_tokens: list[list[str]], k1: float = 1.5, b: float = 0.75) -> list[float]:
    n_docs = len(docs_tokens)
    if n_docs == 0 or not query_tokens:
        return [0.0] * n_docs

    avg_dl = sum(len(d) for d in docs_tokens) / max(1, n_docs)
    df: Counter[str] = Counter()
    tfs: list[Counter[str]] = []
    for d in docs_tokens:
        c = Counter(d)
        tfs.append(c)
        for term in c:
            df[term] += 1

    scores: list[float] = []
    q_unique = set(query_tokens)
    for idx, d in enumerate(docs_tokens):
        dl = len(d)
        score = 0.0
        tf_map = tfs[idx]
        for term in q_unique:
            if term not in tf_map:
                continue
            tf = tf_map[term]
            n_q = df[term]
            idf = math.log((n_docs - n_q + 0.5) / (n_q + 0.5) + 1.0)
            denom = tf + k1 * (1.0 - b + b * (dl / max(1.0, avg_dl)))
            score += idf * ((tf * (k1 + 1.0)) / max(1e-9, denom))
        scores.append(score)
    return scores


async def index_document_chunks(
    db: AsyncSession,
    document: Document,
    chunks: list[DocumentChunk],
    precomputed_vectors: list[list[float]] | None = None,
) -> None:
    vectors = precomputed_vectors or batch_local_embed([c.content for c in chunks], dim=EMBEDDING_DIM)
    store = VectorStore()
    items = [(c.id, document.id, vec) for c, vec in zip(chunks, vectors, strict=True)]
    store.upsert_vectors(items)


async def hybrid_search(
    db: AsyncSession,
    query: str,
    user_id: int,
    top_k: int = 5,
    doc_ids: list[int] | None = None,
    excluded_chunk_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Hybrid search combining Okapi BM25 + Vector Cosine Similarity + RRF + local reranker."""
    stmt = (
        select(DocumentChunk, Document)
        .join(Document, DocumentChunk.document_id == Document.id)
        .where((Document.user_id == user_id) | (Document.is_shared.is_(True)))
    )
    if doc_ids:
        stmt = stmt.where(Document.id.in_(doc_ids))
    res = await db.execute(stmt)
    rows = res.all()
    if excluded_chunk_ids:
        rows = [(c, d) for c, d in rows if c.id not in excluded_chunk_ids]
    if not rows:
        return []

    chunk_objs = [c for c, _ in rows]
    doc_map = {d.id: d for _, d in rows}
    chunk_ids = [c.id for c in chunk_objs]

    # 1. BM25 lexical ranking
    q_tokens = tokenize_bilingual(query)
    docs_tokens = [tokenize_bilingual(c.content) for c in chunk_objs]
    bm25 = _bm25_scores(q_tokens, docs_tokens)

    # 2. Vector cosine similarity
    store = VectorStore()
    vec_map = store.get_vectors_for_chunks(chunk_ids)
    q_vec = np.asarray(local_offline_embed(query, dim=EMBEDDING_DIM), dtype=np.float32)
    vec_sims: list[float] = []
    for c in chunk_objs:
        v = vec_map.get(c.id)
        if v is None or len(v) != len(q_vec):
            vec_sims.append(0.0)
        else:
            vec_sims.append(float(np.dot(q_vec, v)))

    # 3. Reciprocal Rank Fusion (RRF)
    n = len(chunk_objs)
    bm25_order = sorted(range(n), key=lambda i: bm25[i], reverse=True)
    vec_order = sorted(range(n), key=lambda i: vec_sims[i], reverse=True)
    bm25_rank = {idx: rank for rank, idx in enumerate(bm25_order, start=1)}
    vec_rank = {idx: rank for rank, idx in enumerate(vec_order, start=1)}

    q_set = set(q_tokens)
    scored: list[tuple[float, int]] = []
    for i in range(n):
        rrf = (1.0 / (60 + bm25_rank[i])) + (1.0 / (60 + vec_rank[i]))
        # Local rerank boost for exact phrase / high query-term coverage
        d_set = set(docs_tokens[i])
        coverage = len(q_set & d_set) / max(1, len(q_set))
        exact_boost = 0.08 if query.strip() and query.strip().lower() in chunk_objs[i].content.lower() else 0.0
        final_score = rrf + 0.04 * coverage + 0.03 * max(0.0, vec_sims[i]) + exact_boost
        scored.append((final_score, i))

    scored.sort(key=lambda x: x[0], reverse=True)
    results: list[dict[str, Any]] = []
    for score, i in scored[:top_k]:
        c = chunk_objs[i]
        doc = doc_map[c.document_id]
        results.append(
            {
                "chunk_id": c.id,
                "document_id": doc.id,
                "filename": doc.filename_original,
                "page_number": c.page_number,
                "section_title": c.section_title,
                "content": c.content,
                "bm25_score": round(bm25[i], 4),
                "vector_score": round(vec_sims[i], 4),
                "score": round(score, 4),
            }
        )
    return results

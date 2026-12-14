from __future__ import annotations

import re
from typing import Any

import numpy as np

from app.backend.rag.embeddings import local_offline_embed, tokenize_bilingual


def split_claims(text: str) -> list[str]:
    """Split assistant response into verifiable sentence-level claims, ignoring code fences."""
    cleaned = re.sub(r"```[\s\S]*?```", " ", text)
    raw_parts = re.split(r"(?<=[\.\!\؟\?\n])\s+", cleaned.strip())
    claims: list[str] = []
    for part in raw_parts:
        s = part.strip(" -*•\t\r\n")
        if len(s) >= 12:
            claims.append(s)
    return claims[:30]


def analyze_evidence(answer_text: str, retrieved_chunks: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Confidence & Evidence Lens:
    Match every claim in `answer_text` against `retrieved_chunks` and tag each claim as
    `supported`, `partial`, or `ungrounded`.
    """
    claims = split_claims(answer_text)
    if not claims:
        return {"overall_confidence": 1.0 if retrieved_chunks else 0.35, "claims": []}

    chunk_vecs = [np.asarray(local_offline_embed(c["content"]), dtype=np.float32) for c in retrieved_chunks]
    chunk_tokens = [set(tokenize_bilingual(c["content"])) for c in retrieved_chunks]

    analyzed_claims: list[dict[str, Any]] = []
    score_sum = 0.0

    for claim in claims:
        if not retrieved_chunks:
            analyzed_claims.append(
                {
                    "claim": claim,
                    "status": "ungrounded",
                    "confidence": 0.25,
                    "citation": None,
                }
            )
            score_sum += 0.25
            continue

        c_vec = np.asarray(local_offline_embed(claim), dtype=np.float32)
        c_toks = set(tokenize_bilingual(claim))

        best_idx = -1
        best_score = 0.0
        for idx, (cv, ct) in enumerate(zip(chunk_vecs, chunk_tokens, strict=True)):
            cos = float(np.dot(c_vec, cv))
            jaccard = len(c_toks & ct) / max(1, len(c_toks))
            combined = 0.55 * max(0.0, cos) + 0.45 * jaccard
            if combined > best_score:
                best_score = combined
                best_idx = idx

        if best_score >= 0.42:
            status_label = "supported"
        elif best_score >= 0.24:
            status_label = "partial"
        else:
            status_label = "ungrounded"

        citation = None
        if best_idx >= 0 and status_label != "ungrounded":
            ch = retrieved_chunks[best_idx]
            citation = {
                "chunk_id": ch["chunk_id"],
                "document_id": ch["document_id"],
                "filename": ch["filename"],
                "page_number": ch.get("page_number"),
                "excerpt": ch["content"][:280],
            }

        conf = round(min(0.99, max(0.15, best_score * 1.4)), 2)
        score_sum += conf
        analyzed_claims.append(
            {
                "claim": claim,
                "status": status_label,
                "confidence": conf,
                "citation": citation,
            }
        )

    overall = round(score_sum / max(1, len(analyzed_claims)), 2)
    return {
        "overall_confidence": overall,
        "supported_count": sum(1 for c in analyzed_claims if c["status"] == "supported"),
        "partial_count": sum(1 for c in analyzed_claims if c["status"] == "partial"),
        "ungrounded_count": sum(1 for c in analyzed_claims if c["status"] == "ungrounded"),
        "claims": analyzed_claims,
    }


def compute_self_consistency(samples: list[str]) -> dict[str, Any]:
    """Compare multiple sampled answers using pairwise semantic/lexical agreement."""
    if len(samples) < 2:
        return {"agreement_score": 1.0, "sample_count": len(samples), "samples": samples}
    vecs = [np.asarray(local_offline_embed(s), dtype=np.float32) for s in samples]
    sims: list[float] = []
    for i in range(len(vecs)):
        for j in range(i + 1, len(vecs)):
            sims.append(max(0.0, float(np.dot(vecs[i], vecs[j]))))
    agreement = round(sum(sims) / max(1, len(sims)), 3)
    return {
        "agreement_score": agreement,
        "confidence_level": "high" if agreement >= 0.75 else ("medium" if agreement >= 0.45 else "low"),
        "sample_count": len(samples),
        "samples": samples,
    }

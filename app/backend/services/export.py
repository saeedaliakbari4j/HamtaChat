from __future__ import annotations

import json
from typing import Any

from fpdf import FPDF

from app.backend.models import Conversation, Message


def export_markdown(conversation: Conversation, messages: list[Message]) -> str:
    lines = [
        f"# {conversation.title}",
        "",
        f"- Created: {conversation.created_at.isoformat()}",
        f"- Conversation ID: {conversation.id}",
        "",
        "---",
        "",
    ]
    for m in messages:
        header = m.role.upper()
        if m.model_used:
            header += f" ({m.model_used})"
        lines.append(f"### {header}")
        if m.thinking_content:
            lines.append(f"<details><summary>Thinking</summary>\n\n{m.thinking_content}\n\n</details>\n")
        lines.append(m.content)
        lines.append("")
    return "\n".join(lines)


def export_json(conversation: Conversation, messages: list[Message]) -> str:
    payload: dict[str, Any] = {
        "id": conversation.id,
        "title": conversation.title,
        "created_at": conversation.created_at.isoformat(),
        "messages": [
            {
                "id": m.id,
                "parent_id": m.parent_id,
                "branch_name": m.branch_name,
                "role": m.role,
                "content": m.content,
                "thinking_content": m.thinking_content,
                "model_used": m.model_used,
                "citations": m.citations_json,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def export_pdf(conversation: Conversation, messages: list[Message]) -> bytes:
    """Generate a valid standalone PDF document using fpdf2."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=14)

    def _safe_latin(text: str) -> str:
        # Built-in Helvetica covers latin-1; replace unsupported codepoints cleanly so PDF generation never crashes
        return text.encode("latin-1", errors="replace").decode("latin-1")

    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 8, _safe_latin(f"HamtaChat Export: {conversation.title}"))
    pdf.set_font("Helvetica", size=10)
    pdf.ln(3)
    for m in messages:
        role_line = f"[{m.role.upper()}]" + (f" ({m.model_used})" if m.model_used else "")
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", style="B", size=10)
        pdf.multi_cell(pdf.epw, 6, _safe_latin(role_line))
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", size=10)
        pdf.multi_cell(pdf.epw, 5.5, _safe_latin(m.content))
        pdf.ln(2)
    return bytes(pdf.output())

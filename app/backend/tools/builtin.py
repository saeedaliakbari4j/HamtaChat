from __future__ import annotations

import ast
import math
import operator
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.rag.store import hybrid_search

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_SAFE_FUNCS = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "pi": math.pi,
    "e": math.e,
}


def safe_calculator(expression: str) -> dict[str, Any]:
    """Evaluate mathematical expressions safely using AST only (zero eval/exec)."""
    expr = expression.strip()
    if len(expr) > 256:
        raise ValueError("Expression too long")
    node = ast.parse(expr, mode="eval").body

    def _eval(n: ast.AST) -> float:
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name) and n.id in _SAFE_FUNCS and isinstance(_SAFE_FUNCS[n.id], float):
            return float(_SAFE_FUNCS[n.id])
        if isinstance(n, ast.UnaryOp) and type(n.op) in _SAFE_OPS:
            return _SAFE_OPS[type(n.op)](_eval(n.operand))
        if isinstance(n, ast.BinOp) and type(n.op) in _SAFE_OPS:
            right = _eval(n.right)
            if isinstance(n.op, ast.Pow) and abs(right) > 100:
                raise ValueError("Exponent too large")
            return _SAFE_OPS[type(n.op)](_eval(n.left), right)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _SAFE_FUNCS:
            fn = _SAFE_FUNCS[n.func.id]
            if callable(fn):
                args = [_eval(a) for a in n.args]
                return float(fn(*args))
        raise ValueError(f"Disallowed syntax in calculator expression: {ast.dump(n)}")

    result = _eval(node)
    if result.is_integer():
        return {"expression": expr, "result": int(result)}
    return {"expression": expr, "result": round(result, 10)}


_FORBIDDEN_AST_MODULES = {
    "os",
    "sys",
    "subprocess",
    "shutil",
    "socket",
    "http",
    "urllib",
    "requests",
    "httpx",
    "pathlib",
    "ctypes",
    "importlib",
    "builtins",
    "pty",
    "fcntl",
    "signal",
}
_FORBIDDEN_CALLS = {"open", "eval", "exec", "compile", "__import__", "input", "breakpoint"}


def validate_python_sandbox_ast(code: str) -> None:
    if len(code) > 8000:
        raise ValueError("Sandbox code exceeds 8000 characters")
    tree = ast.parse(code, mode="exec")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _FORBIDDEN_AST_MODULES or root not in {"math", "statistics", "json", "datetime", "re"}:
                    raise ValueError(f"Import of '{alias.name}' is blocked by sandbox policy")
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if mod in _FORBIDDEN_AST_MODULES or mod not in {"math", "statistics", "json", "datetime", "re"}:
                raise ValueError(f"Import from '{node.module}' is blocked by sandbox policy")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in _FORBIDDEN_CALLS:
                raise ValueError(f"Call to '{node.func.id}()' is blocked by sandbox policy")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise ValueError("Access to dunder attributes is blocked by sandbox policy")


def run_python_sandbox(code: str, timeout_sec: int = 3) -> dict[str, Any]:
    """Execute validated Python snippet inside an isolated subprocess & temporary directory."""
    validate_python_sandbox_ast(code)
    with tempfile.TemporaryDirectory(prefix="hc_sandbox_") as tmpdir:
        script_path = Path(tmpdir) / "snippet.py"
        script_path.write_text(code, encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-I", str(script_path)],
            cwd=tmpdir,
            env={"PYTHONIOENCODING": "utf-8", "PATH": ""},
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        return {
            "returncode": proc.returncode,
            "stdout": proc.stdout[:4000],
            "stderr": proc.stderr[:2000],
        }


BUILTIN_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "Safely evaluate a mathematical expression (supports +, -, *, /, sqrt, sin, cos, log, pi).",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "python_sandbox",
            "description": "Execute safe Python code (math, statistics, json, re, datetime only) in an isolated sandbox.",
            "parameters": {
                "type": "object",
                "properties": {"code": {"type": "string"}},
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "doc_search",
            "description": "Search uploaded offline RAG documents using hybrid BM25 + vector search.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "default": 4},
                },
                "required": ["query"],
            },
        },
    },
]


async def execute_builtin_tool(
    name: str,
    arguments: dict[str, Any],
    db: AsyncSession | None = None,
    user_id: int | None = None,
) -> dict[str, Any]:
    if name == "calculator":
        return safe_calculator(str(arguments.get("expression", "")))
    if name == "python_sandbox":
        return run_python_sandbox(str(arguments.get("code", "")))
    if name == "doc_search":
        if db is None or user_id is None:
            return {"results": []}
        hits = await hybrid_search(
            db,
            query=str(arguments.get("query", "")),
            user_id=user_id,
            top_k=int(arguments.get("top_k", 4)),
        )
        return {"results": hits}
    raise ValueError(f"Unknown built-in tool: {name}")

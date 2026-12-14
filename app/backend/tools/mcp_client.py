from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from app.backend.models import MCPServer
from app.backend.security import decrypt_secret


async def discover_mcp_tools(server: MCPServer) -> list[dict[str, Any]]:
    """Query tools/list from a configured HTTP or stdio MCP server."""
    rpc_req = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}

    if server.transport == "http":
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(server.command_or_url, json=rpc_req)
            resp.raise_for_status()
            data = resp.json()
            return data.get("result", {}).get("tools", [])

    # stdio transport
    env: dict[str, str] = {}
    if server.env_encrypted:
        raw = decrypt_secret(server.env_encrypted)
        if raw:
            env = json.loads(raw)

    proc = await asyncio.create_subprocess_exec(
        server.command_or_url,
        *(server.args_json or []),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env or None,
    )
    try:
        init_req = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "HamtaChat", "version": "1.0.0"}},
            }
        )
        payload = f"{init_req}\n{json.dumps(rpc_req)}\n".encode()
        stdout, _ = await asyncio.wait_for(proc.communicate(payload), timeout=8.0)
        for line in reversed(stdout.decode("utf-8", errors="replace").splitlines()):
            line = line.strip()
            if not line:
                continue
            msg = json.loads(line)
            if msg.get("id") == 1:
                return msg.get("result", {}).get("tools", [])
        return []
    finally:
        if proc.returncode is None:
            proc.kill()


async def call_mcp_tool(server: MCPServer, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute tools/call against an enabled MCP server."""
    rpc_req = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    }
    if server.transport == "http":
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(server.command_or_url, json=rpc_req)
            resp.raise_for_status()
            return resp.json().get("result", {})

    proc = await asyncio.create_subprocess_exec(
        server.command_or_url,
        *(server.args_json or []),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _ = await asyncio.wait_for(
            proc.communicate((json.dumps(rpc_req) + "\n").encode("utf-8")),
            timeout=15.0,
        )
        for line in reversed(stdout.decode("utf-8", errors="replace").splitlines()):
            if not line.strip():
                continue
            msg = json.loads(line)
            if msg.get("id") == 2:
                return msg.get("result", {})
        return {"error": "No response from MCP server"}
    finally:
        if proc.returncode is None:
            proc.kill()

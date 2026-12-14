from __future__ import annotations

import json

import pytest

from tests.conftest import login_user


@pytest.mark.asyncio
async def test_conversation_git_fork_diff_merge_and_replay(test_app):
    client, _ = test_app
    a_headers = await login_user(client, "admin", "Admin@123456")
    await client.post(
        "/api/auth/change-password",
        json={"current_password": "Admin@123456", "new_password": "AdminChanged@123"},
        headers=a_headers,
    )

    # First chat turn
    s1 = await client.post(
        "/api/chat/stream",
        json={"prompt": "Explain Python async generators", "use_rag": False},
        headers=a_headers,
    )
    assert s1.status_code == 200
    conv_id = None
    asst_id = None
    for line in s1.text.splitlines():
        if line.startswith("data: "):
            d = json.loads(line[6:])
            if "conversation_id" in d:
                conv_id = d["conversation_id"]
            if "assistant_message_id" in d:
                asst_id = d["assistant_message_id"]
    assert conv_id and asst_id

    # Fork from assistant message
    fork_resp = await client.post(
        f"/api/conversations/{conv_id}/fork",
        json={"message_id": asst_id, "branch_name": "alt-approach"},
        headers=a_headers,
    )
    assert fork_resp.status_code == 200
    fork_node_id = fork_resp.json()["fork_node"]["id"]

    # Send message on forked branch
    s2 = await client.post(
        "/api/chat/stream",
        json={
            "conversation_id": conv_id,
            "parent_message_id": fork_node_id,
            "branch_name": "alt-approach",
            "prompt": "Show asyncio.Queue example",
            "use_rag": False,
        },
        headers=a_headers,
    )
    assert s2.status_code == 200

    tree = (await client.get(f"/api/conversations/{conv_id}/tree")).json()
    assert len(tree["nodes"]) >= 4
    alt_leaf = tree["nodes"][-1]["id"]

    # Diff between original leaf and forked leaf
    diff = (
        await client.get(
            f"/api/conversations/{conv_id}/diff",
            params={"left_leaf_id": asst_id, "right_leaf_id": alt_leaf},
        )
    ).json()
    assert diff["common_ancestor_count"] >= 2
    assert len(diff["right_only"]) >= 1

    # Merge alt branch back into main leaf
    merge = await client.post(
        f"/api/conversations/{conv_id}/merge",
        json={"source_leaf_id": alt_leaf, "target_leaf_id": asst_id},
        headers=a_headers,
    )
    assert merge.status_code == 200
    assert "Merged Branch Summary" in merge.json()["merged_message"]["content"]

    # Time-Travel Replay with different model
    replay = await client.post(
        f"/api/conversations/{conv_id}/replay",
        json={"leaf_message_id": asst_id, "target_model": "hamta-offline-coder", "temperature": 0.1},
        headers=a_headers,
    )
    assert replay.status_code == 200
    assert len(replay.json()["turns"]) >= 1
    assert replay.json()["turns"][0]["target_model"] == "hamta-offline-coder"


@pytest.mark.asyncio
async def test_arena_evidence_context_budget_router_copilot_and_tools(test_app):
    client, _ = test_app
    a_headers = await login_user(client, "admin", "Admin@123456")
    await client.post(
        "/api/auth/change-password",
        json={"current_password": "Admin@123456", "new_password": "AdminChanged@123"},
        headers=a_headers,
    )

    # 1. Multi-Model Arena + Vote + Elo Leaderboard
    arena = await client.post(
        "/api/arena/run",
        json={
            "prompt": "Compare SQLite and PostgreSQL",
            "targets": [
                {"model": "hamta-offline-pro", "provider_name": "Offline Demo (Mock)"},
                {"model": "hamta-offline-fast", "provider_name": "Offline Demo (Mock)"},
            ],
        },
        headers=a_headers,
    )
    assert arena.status_code == 200
    match_id = arena.json()["match_id"]
    vote = await client.post(
        "/api/arena/vote",
        json={"match_id": match_id, "winner_model": "hamta-offline-pro"},
        headers=a_headers,
    )
    assert vote.status_code == 200
    lb = (await client.get("/api/arena/leaderboard")).json()
    pro_row = next(r for r in lb if r["model_key"] == "hamta-offline-pro")
    assert pro_row["elo_rating"] > 1200.0

    # 2. Adaptive Persona Router preview
    route = await client.post(
        "/api/chat/route-preview",
        json={"prompt": "Write a Python FastAPI function to parse JSON"},
        headers=a_headers,
    )
    assert route.status_code == 200
    assert route.json()["category"] == "code"
    assert route.json()["param_overrides"]["temperature"] == 0.15

    # 3. Context Budget & Self-Consistency
    budget = await client.post(
        "/api/chat/context-budget",
        json={"prompt": "Check budget utilization", "use_rag": False},
        headers=a_headers,
    )
    assert budget.status_code == 200
    assert "segments" in budget.json()

    sc = await client.post(
        "/api/chat/self-consistency",
        json={"prompt": "What is 2+2?", "samples": 2},
        headers=a_headers,
    )
    assert sc.status_code == 200
    assert 0.0 <= sc.json()["agreement_score"] <= 1.0

    # 4. Safe Calculator & Python Sandbox Security
    calc = await client.post(
        "/api/tools/test",
        json={"name": "calculator", "arguments": {"expression": "(12 + 8) * 3"}},
        headers=a_headers,
    )
    assert calc.status_code == 200
    assert calc.json()["result"] == 60

    blocked_py = await client.post(
        "/api/tools/test",
        json={"name": "python_sandbox", "arguments": {"code": "import os\nprint(os.listdir('.'))"}},
        headers=a_headers,
    )
    assert blocked_py.status_code == 400
    assert "blocked" in blocked_py.json()["detail"].lower()

    safe_py = await client.post(
        "/api/tools/test",
        json={"name": "python_sandbox", "arguments": {"code": "import math\nprint(int(math.sqrt(144)))"}},
        headers=a_headers,
    )
    assert safe_py.status_code == 200
    assert safe_py.json()["stdout"].strip() == "12"

    # 5. Admin Copilot (two-phase propose + execute + Audit Log)
    prop = await client.post(
        "/api/admin/copilot/propose",
        json={"instruction": "سهمیه سطح ۲ را ۲۰ کن و temperature را روی 0.35 بگذار"},
        headers=a_headers,
    )
    assert prop.status_code == 200
    assert prop.json()["understood"] is True
    proposal_id = prop.json()["proposal_id"]

    exec_res = await client.post(
        "/api/admin/copilot/execute",
        json={"proposal_id": proposal_id},
        headers=a_headers,
    )
    assert exec_res.status_code == 200
    roles = (await client.get("/api/admin/roles")).json()
    lvl2 = next(r for r in roles if r["name"] == "level2")
    assert lvl2["daily_message_limit"] == 20
    logs = (await client.get("/api/admin/audit-logs")).json()
    assert any(lg["action"] == "admin_copilot.execute" for lg in logs)

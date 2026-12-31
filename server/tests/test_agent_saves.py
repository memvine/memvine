"""What an agent saves on its own (MCP memory_remember) is judged before it is stored: a log is
refused with the reason, a rule inside a log is stored without it, and what is stored is the
agent's, waiting for review. Corrections, and what a person writes, are stored as given."""
from __future__ import annotations

import json

import pytest
from conftest import needs_db
from test_e2e import mcp_call

from memvine_server import agent_saves
from memvine_server.extraction.llm import LLMError, LLMNotConfigured

pytestmark = needs_db

LOG = "On 15 Oct 2026 report v0.4 was saved in output/draft with 9/12 replays matched, so never show the scores to reviewers."
RULE = "Never show the replay scores to reviewers."


def verdict(statement: str, quote: str, category: str = "rule", **extra) -> str:
    return json.dumps([{"statement": statement, "category": category, "quote": quote, "why": "it would bias the review", **extra}])


@pytest.fixture
def llm(client):
    from memvine_server.main import app

    app.state.llm.responses = {}
    app.state.llm.default = "[]"
    app.state.llm.calls.clear()
    return app.state.llm


async def save(client, statement: str, **arguments) -> str:
    r = await mcp_call(client, "tools/call", {"name": "memory_remember", "arguments": {"statement": statement, **arguments}})
    return r["result"]["content"][0]["text"]


async def stored(client, answer: str) -> dict:
    return (await client.get(f"/v1/memories/{json.loads(answer)['stored']}")).json()


@pytest.mark.asyncio
async def test_a_log_is_refused_with_the_reason_and_leaves_nothing(client, llm):
    llm.responses["<agent_save>"] = json.dumps({"items": [], "refused": "This is a progress log.\nKeep it in the report."})
    assert await save(client, LOG) == "Not stored: This is a progress log. Keep it in the report."
    assert (await client.get("/v1/memories")).json() == []
    assert (await client.get("/v1/episodes")).json() == []


@pytest.mark.asyncio
async def test_a_refusal_without_a_reason_still_gives_one(client, llm):
    assert await save(client, LOG) == f"Not stored: {agent_saves.NOT_LASTING}."


@pytest.mark.asyncio
async def test_the_word_gate_refuses_what_the_model_let_through(client, llm):
    llm.responses["<agent_save>"] = verdict("Report v0.4 passed 9/12 replays.", "9/12 replays matched", "fact")
    assert (await save(client, LOG)).startswith("Not stored:")


@pytest.mark.asyncio
async def test_only_the_rule_inside_a_log_is_stored_as_the_agents(client, llm):
    llm.responses["<agent_save>"] = verdict(RULE, "never show the scores to reviewers", standing=True, valid_until="2099-12-01")
    m = await stored(client, await save(client, LOG, subjects=["Reviews"]))
    assert m["statement"] == RULE
    assert (m["origin"], m["review"]) == ("agent", "new")
    assert (m["category"], m["kind"], m["standing"], m["subjects"]) == ("rule", "procedural", True, ["reviews"])
    assert m["why"] == "it would bias the review" and m["valid_to"].startswith("2099-12-01")
    [evidence] = m["evidence"]
    assert evidence["quote"] == "never show the scores to reviewers"
    assert (await client.get(f"/v1/episodes/{evidence['episode_id']}")).json()["content"] == LOG, "the source is what the agent sent"


@pytest.mark.asyncio
async def test_an_agent_repeating_a_persons_memory_changes_neither_owner_nor_review(client, llm):
    mine = (await client.post("/v1/memories", json={"statement": RULE, "kind": "procedural"})).json()["memory"]
    assert (mine["origin"], mine["review"]) == ("person", "kept")
    llm.responses["<agent_save>"] = verdict(RULE, RULE)
    answer = await save(client, RULE)
    assert json.loads(answer)["relation"] == "same"
    assert ((m := await stored(client, answer))["id"], m["origin"], m["review"]) == (mine["id"], "person", "kept")


@pytest.mark.asyncio
async def test_an_agent_repeating_its_own_memory_does_not_mark_it_kept(client, llm):
    llm.responses["<agent_save>"] = verdict(RULE, RULE)
    await save(client, RULE)
    assert (await stored(client, await save(client, RULE)))["review"] == "new"


@pytest.mark.asyncio
async def test_a_correction_is_not_judged(client, llm):
    old = (await client.post("/v1/memories", json={"statement": "Deploys go out on Tuesdays.", "kind": "procedural"})).json()["memory"]
    llm.calls.clear()
    m = await stored(client, await save(client, "Deploys go out on Thursdays.", supersedes=old["id"]))
    assert m["supersedes"] == old["id"] and (m["origin"], m["review"]) == ("agent", "new")
    assert not any("<agent_save>" in user for _, user in llm.calls)


@pytest.mark.asyncio
async def test_an_agent_cannot_save_again_what_a_person_forgot(client, llm):
    llm.responses["<agent_save>"] = verdict(RULE, RULE)
    first = await stored(client, await save(client, RULE))
    await client.patch(f"/v1/memories/{first['id']}", json={"status": "retired"})
    assert await save(client, RULE) == f"Not stored: {agent_saves.FORGOTTEN}."
    history = (await client.get(f"/v1/memories/{first['id']}/history")).json()
    assert "refused" in {e["kind"] for e in history}
    cases = (await client.get("/v1/memories", params={"status": "active"})).json()
    assert cases == []


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [LLMNotConfigured("no key"), LLMError("down"), TimeoutError()])
async def test_nothing_is_stored_when_the_model_cannot_be_asked(client, llm, monkeypatch, error):
    async def fail(system, user, *, max_tokens=4096):
        raise error

    monkeypatch.setattr(llm, "complete", fail)
    assert await save(client, RULE) == f"Not stored: {agent_saves.UNCHECKED}."
    assert (await client.get("/v1/memories")).json() == []


@pytest.mark.asyncio
async def test_a_persons_own_memory_is_stored_as_given(client, llm):
    m = (await client.post("/v1/memories", json={"statement": LOG})).json()["memory"]
    assert m["statement"] == LOG and (m["origin"], m["review"]) == ("person", "kept")
    assert not any("<agent_save>" in user for _, user in llm.calls)


@pytest.mark.asyncio
async def test_a_conversation_project_keeps_its_own_way(client, llm):
    await client.patch(f"/v1/projects/{client.project_slug}", json={"memory_mode": "conversation"},
                       headers={"Authorization": "Bearer mv_mk_test"})
    m = await stored(client, await save(client, "I moved to Lisbon in May."))
    assert m["statement"] == "I moved to Lisbon in May." and (m["origin"], m["review"]) == ("person", "kept")
    assert not any("<agent_save>" in user for _, user in llm.calls)


@pytest.mark.asyncio
async def test_the_projects_instructions_reach_the_judge(client, llm):
    await client.patch(f"/v1/projects/{client.project_slug}", json={"memory_instructions": "Never keep customer names."},
                       headers={"Authorization": "Bearer mv_mk_test"})
    await save(client, LOG)
    assert any("Never keep customer names." in user and "<agent_save>" in user for _, user in llm.calls)

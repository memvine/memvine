"""`memvine-server quickstart`: a server that has just started, set up to be tried."""
from __future__ import annotations

import uuid

import pytest

from memvine_server import quickstart as steps
from tests.conftest import needs_db

OPERATOR = "mv_mk_test"


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


@needs_db
@pytest.mark.asyncio
async def test_quickstart_leaves_a_sample_to_recall_from_and_an_empty_project_to_connect(client):
    name = f"Team {uuid.uuid4().hex[:8]}"
    setup = await steps.quickstart(client, OPERATOR, org_name=name, project_name=f"Mine {uuid.uuid4().hex[:6]}",
                                   sample_name=f"Sample {uuid.uuid4().hex[:6]}")

    # The organization key signs in and sees exactly the two projects.
    projects = (await client.get("/v1/projects", headers=bearer(setup.org_key))).json()
    assert sorted(p["name"] for p in projects) == sorted([setup.sample, setup.project])

    # The sample answered the question from memory, with no model call behind it.
    assert "launch" in setup.briefing.lower()

    # The person's own project starts empty: the sample is not in it, so an agent connected to it
    # is told nothing it did not learn there.
    own = (await client.post("/v1/recall", json={"query": steps.QUESTION}, headers=bearer(setup.project_key))).json()
    assert own["abstained"] is True and own["abstain_reason"] == "empty_store"


@needs_db
@pytest.mark.asyncio
async def test_quickstart_a_second_time_creates_nothing_and_says_it_ran_before(client):
    name = f"Team {uuid.uuid4().hex[:8]}"
    first = await steps.quickstart(client, OPERATOR, org_name=name, project_name=f"Mine {uuid.uuid4().hex[:6]}",
                                   sample_name=f"Sample {uuid.uuid4().hex[:6]}")
    with pytest.raises(steps.AlreadySetUp):
        await steps.quickstart(client, OPERATOR, org_name=name)
    assert len((await client.get("/v1/projects", headers=bearer(first.org_key))).json()) == 2


@needs_db
@pytest.mark.asyncio
async def test_quickstart_without_the_operator_key_says_what_the_server_refused(client):
    with pytest.raises(steps.QuickstartError) as refused:
        await steps.quickstart(client, "mv_mk_not_the_operator", org_name=f"Team {uuid.uuid4().hex[:8]}")
    assert "create the organization" in str(refused.value)


def test_what_it_prints_is_enough_to_sign_in_and_connect_an_agent():
    setup = steps.Setup(org="my-team", org_key="mv_mk_ORG", sample="Sample", question=steps.QUESTION,
                        briefing="Launch is on the 18th.\nIt moved from the 4th.", project="My project", project_key="mv_sk_MINE")
    text = steps.describe(setup, console_url="http://localhost:3000", api_url="http://localhost:8400",
                          email="you@example.com", ready=True)
    assert "http://localhost:3000" in text and "mv_mk_ORG" in text
    assert "     | Launch is on the 18th.\n     | It moved from the 4th." in text
    assert "/memvine:connect mv_sk_MINE you@example.com http://localhost:8400 --here" in text
    assert "No model key" not in text


def test_without_a_model_key_it_says_what_will_not_work_yet():
    setup = steps.Setup(org="my-team", org_key="mv_mk_ORG", sample="Sample", question=steps.QUESTION,
                        briefing="", project="My project", project_key="mv_sk_MINE")
    text = steps.describe(setup, console_url="http://localhost:3000", api_url="http://localhost:8400",
                          email="you@example.com", ready=False)
    assert "No model key is set" in text and "ANTHROPIC_API_KEY" in text
    assert "(recall served nothing)" in text

    # A setup with its own way to choose a model names it, and not the Docker setup's file.
    text = steps.describe(setup, console_url="http://localhost:3000", api_url="http://localhost:8400",
                          email="you@example.com", ready=False, model_step="choose one with npx memvine model")
    assert "becomes memory once you choose one with npx memvine model." in text and "deploy/.env" not in text


def test_model_ready_reads_the_backend_and_its_key(monkeypatch):
    from memvine_server.config import settings

    monkeypatch.setattr(settings, "llm_backend", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert steps.model_ready() is False
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-placeholder")
    assert steps.model_ready() is True
    monkeypatch.setattr(settings, "llm_backend", "openai")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "llm_base_url", "http://host.docker.internal:11434/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert steps.model_ready() is True
    monkeypatch.setattr(settings, "llm_backend", "fake")
    assert steps.model_ready() is False


@needs_db
@pytest.mark.asyncio
async def test_the_worker_cannot_touch_a_sample_while_it_is_being_written(client, monkeypatch):
    """With a model set, the worker took a sample source's job the moment it was queued and
    synthesized it while the sample's memories were still being written: it deleted the memory
    just inserted, and the project's creation failed (500). The project and its sample are now
    written in one transaction, so the worker sees nothing of them until they are whole."""
    from memvine_server import sample
    from memvine_server.main import app
    from memvine_server.worker import run_one

    seen = []
    insert = sample.insert_item

    async def insert_while_a_worker_looks(conn, project_id, *args, **kwargs):
        new_id = await insert(conn, project_id, *args, **kwargs)
        # Another connection, as the worker's is, right after a memory is written and before its
        # source's job is marked done: it must find no job of this half-written project.
        seen.append(await run_one(app.state.pool, app.state.llm, app.state.embedder, project_id))
        return new_id

    monkeypatch.setattr(sample, "insert_item", insert_while_a_worker_looks)
    setup = await steps.quickstart(client, OPERATOR, org_name=f"Team {uuid.uuid4().hex[:8]}",
                                   project_name=f"Mine {uuid.uuid4().hex[:6]}", sample_name=f"Sample {uuid.uuid4().hex[:6]}")
    assert seen and not any(seen), "the worker ran a job of a sample that was not finished"
    assert "launch" in setup.briefing.lower()


@needs_db
@pytest.mark.asyncio
async def test_what_an_unfinished_quickstart_left_is_replaced_unless_it_holds_work(client):
    """A quickstart that stopped partway leaves its organization behind and no keys with anyone;
    run again, it found the organization and refused. A caller that never got the keys may now
    have the leftover removed, but never an organization someone has put work in."""
    from memvine_server.main import app

    org, mine, sample = f"Team {uuid.uuid4().hex[:8]}", f"Mine {uuid.uuid4().hex[:6]}", f"Sample {uuid.uuid4().hex[:6]}"
    await steps.quickstart(client, OPERATOR, org_name=org, project_name=mine, sample_name=sample)
    with pytest.raises(steps.AlreadySetUp):
        await steps.quickstart(client, OPERATOR, org_name=org, project_name=mine, sample_name=sample)

    # Only the sample is in it: removed, and setup runs again under the same names.
    async with app.state.pool.connection() as conn:
        assert await steps.discard_unfinished(conn, org)
        assert not await steps.discard_unfinished(conn, org), "nothing left to remove"
    setup = await steps.quickstart(client, OPERATOR, org_name=org, project_name=mine, sample_name=sample)

    # A session of someone's own has arrived: it is theirs, and stays.
    sent = await client.post("/v1/ingest", headers=bearer(setup.project_key), json={"items": [
        {"id": "s1", "content": "## Dana\nNorthwind invoices are numbered per customer.", "timestamp": "2026-12-01T10:00:00Z"}]})
    assert sent.status_code == 202, sent.text
    async with app.state.pool.connection() as conn:
        assert not await steps.discard_unfinished(conn, org)
    projects = (await client.get("/v1/projects", headers=bearer(setup.org_key))).json()
    assert sorted(p["name"] for p in projects) == sorted([sample, mine])


def test_setup_can_be_handed_to_a_caller_as_json_with_its_keys():
    """`quickstart --json`: `npx memvine` keeps the keys in a file and never prints them."""
    import dataclasses
    import json

    setup = steps.Setup(org="dana-s-workspace", org_key="mv_mk_ORG", sample="Sample", question=steps.QUESTION,
                        briefing="The launch moved to 31 Dec.", project="My project", project_key="mv_sk_MINE")
    made = json.loads(json.dumps(dataclasses.asdict(setup)))
    assert made["org_key"] == "mv_mk_ORG" and made["project_key"] == "mv_sk_MINE" and made["briefing"]

"""The anthropic backend: a caller's max_tokens is the room its answer needs, and the model's
thinking, which counts toward the same limit, gets room of its own."""
from types import SimpleNamespace

import pytest
from conftest import needs_db

from memvine_server.config import settings
from memvine_server.extraction.llm import AnthropicLLM, LLMError, LLMNotConfigured


def thinking():
    return SimpleNamespace(type="thinking", thinking="", signature="sig")


def text(value):
    return SimpleNamespace(type="text", text=value)


def backend(monkeypatch, response):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")  # the client is replaced: nothing is sent
    llm, asked = AnthropicLLM("claude-haiku-5-5"), []

    async def create(**request):
        asked.append(request)
        return response

    llm._client = SimpleNamespace(messages=SimpleNamespace(create=create))
    return llm, asked


async def test_a_short_answer_still_leaves_the_model_room_to_think(monkeypatch):
    """The recall gate asks for 200 tokens, enough for its answer. Sent as the request's whole limit,
    the model's thinking used it up and half the gate's answers on the hosted service never began."""
    llm, asked = backend(monkeypatch, SimpleNamespace(stop_reason="end_turn", content=[thinking(), text('{"use": [2]}')]))
    assert await llm.complete("Choose.", "1. a\n2. b", max_tokens=200) == '{"use": [2]}'
    assert asked[0]["max_tokens"] == 200 + AnthropicLLM.THINKING_ROOM
    assert asked[0]["model"] == "claude-haiku-5-5" and asked[0]["output_config"] == {"effort": "low"}


@pytest.mark.parametrize("content, message", [
    ([thinking()], "before the answer began: thinking used the room"),
    ([thinking(), text('{"use": [1')], "response truncated at max_tokens$"),
])
async def test_a_cut_off_response_is_an_error_that_says_where_it_stopped(monkeypatch, content, message):
    llm, _ = backend(monkeypatch, SimpleNamespace(stop_reason="max_tokens", content=content))
    with pytest.raises(LLMError, match=message):
        await llm.complete("Choose.", "1. a", max_tokens=200)


@pytest.mark.asyncio
async def test_without_a_key_the_backend_says_so_and_sends_nothing(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    llm, sent = AnthropicLLM("claude-haiku-5-5"), []

    async def create(**kwargs):
        sent.append(kwargs)

    llm._create = create
    with pytest.raises(LLMNotConfigured, match="ANTHROPIC_API_KEY"):
        await llm.complete("system", "user", max_tokens=200)
    assert sent == []

    # A setup with its own way to choose a model (npx memvine) names that way instead.
    from memvine_server.config import settings

    monkeypatch.setattr(settings, "model_step", "choose one with npx memvine model")
    with pytest.raises(LLMNotConfigured, match="no model key is set: choose one with npx memvine model"):
        await llm.complete("system", "user", max_tokens=200)


def test_a_bracketed_ipv6_address_in_no_proxy_does_not_stop_a_client_being_made(monkeypatch):
    import httpx

    from memvine_server.config import tolerate_bracketed_no_proxy

    monkeypatch.setenv("NO_PROXY", "localhost, [::1],.northwind.example")
    with pytest.raises(httpx.InvalidURL):   # what httpx does with it as given
        httpx.AsyncClient()
    tolerate_bracketed_no_proxy()
    import os
    assert os.environ["NO_PROXY"] == "localhost,::1,.northwind.example"
    httpx.AsyncClient()


@needs_db
@pytest.mark.asyncio
async def test_a_server_without_a_model_says_so_everywhere_a_person_looks(client, monkeypatch):
    from memvine_server.main import app

    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(settings, "model_step", "choose one with npx memvine model")
    admin = {"Authorization": "Bearer mv_mk_test"}
    assert (await client.get("/v1/org", headers=admin)).json()["model"] == {"ready": True, "step": None}
    before, app.state.llm = app.state.llm, AnthropicLLM("claude-test")
    try:
        assert (await client.get("/v1/org", headers=admin)).json()["model"] == {
            "ready": False, "step": "choose one with npx memvine model"}
        # A memory a person writes needs no model, and neither does finding it.
        for text in ("We deploy orders-api with make deploy.", "The orders-api staging host is stage-2."):
            assert (await client.post("/v1/memories", json={"statement": text})).status_code == 201
        asked = (await client.post("/v1/ask", json={"query": "How do we deploy orders-api?"})).json()
        assert asked["reason"] == "no_model" and asked["recall"]["items"]
        pasted = (await client.post("/v1/ingest", json={"instant": True, "items": [
            {"id": "p1", "content": "User: we moved the launch to Tuesday.", "timestamp": "2026-10-20T10:00:00Z"}]})).json()["instant"]
        assert pasted["status"] == "queued" and "npx memvine model" in pasted["reason"]
    finally:
        app.state.llm = before

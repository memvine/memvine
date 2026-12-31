"""Codex support is opt-in. CI never invokes a real subscription."""
import asyncio
import json
from pathlib import Path

import pytest

from memvine_server.extraction.codex_cli import completion
from memvine_server.extraction.llm import LLMError, LLMRateLimited, make_llm


def events(*items):
    return b"\n".join(json.dumps(item).encode() for item in items)


MSG = {"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}
DONE = {"type": "turn.completed"}


def test_rejects_partial_turns_and_redacts_failures():
    for data, status in [(events(MSG), 0), (events(MSG, DONE), 1), (events(DONE), 0), (b"bad", 0)]:
        with pytest.raises(LLMError):
            completion(data, status)
    with pytest.raises(LLMRateLimited, match="Codex usage limit reached"):
        completion(events({"type": "turn.failed", "error": {"message": "usage limit"}}), 1)


async def test_codex_runs_isolated_and_takes_the_final_answer(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda cmd: "/bin/codex")
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-key")
    workdirs = []

    class Process:
        returncode = 0

        async def communicate(self, data):
            assert b"private input" in data and b"test instructions" in data
            return events(MSG, {"type": "item.completed", "item": {"type": "agent_message", "text": "final"}}, DONE), None

    async def spawn(*args, **kwargs):
        assert "--ephemeral" in args and "--ignore-user-config" in args
        assert "read-only" in args and "hooks" in args and "private input" not in str(args)
        assert "OPENAI_API_KEY" not in kwargs["env"]
        workdirs.append(Path(kwargs["cwd"]))
        assert not list(workdirs[-1].iterdir())
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    llm = make_llm("codex-cli")
    assert llm.fast is llm
    assert await llm.complete("test instructions", "private input") == "final"
    assert not workdirs[0].exists()

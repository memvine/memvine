"""An update retires the older memory, so a pair too far apart to be one fact is never an update,
whatever the model says (reconcile.py, the embedder's update_min_similarity)."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from memvine_server.embeddings import FastEmbedEmbedder
from memvine_server.extraction.extract import Candidate
from memvine_server.extraction.llm import FakeLLM, LLMError
from memvine_server.reconcile import _classify, _says, replaces, update_floor

NOW = datetime(2026, 10, 21, tzinfo=UTC)
RULE = Candidate(statement="Always deploy muse with `make deploy ENV=prod`, never with kubectl apply.", kind="procedural",
                 subjects=["muse"], assertion="stated", confidence="high", valid_from=None, quote="Always deploy muse", category="rule")


def existing(similarity: float) -> dict:
    return {"id": 1, "statement": "The muse production database is Postgres 16 running on port 5544.", "kind": "semantic",
            "category": "fact", "recorded_at": NOW, "similarity": similarity}


@pytest.mark.asyncio
async def test_an_update_needs_a_pair_similar_enough_to_be_one_fact():
    llm = FakeLLM(default=json.dumps({"match": 1, "relation": "update", "reason": "both about muse"}))
    floor = FastEmbedEmbedder.update_min_similarity
    # Two facts of one project (about 0.66 on BGE-small): both stay.
    assert await _classify(llm, RULE, NOW, [existing(0.66)], update_floor=floor) == ("different", None)
    # A changed value of one fact (about 0.87): the update stands.
    close = existing(0.87)
    assert await _classify(llm, RULE, NOW, [close], update_floor=floor) == ("update", close)
    # An embedder that declares no floor (the tests' fake one) leaves the model's word as it is.
    assert update_floor(object()) == 0.0
    assert (await _classify(llm, RULE, NOW, [existing(0.2)]))[0] == "update"
    # Only updates are held to it: a contradiction keeps both items anyway.
    llm.default = json.dumps({"match": 1, "relation": "contradiction", "reason": ""})
    assert (await _classify(llm, RULE, NOW, [existing(0.66)], update_floor=floor))[0] == "contradiction"


@pytest.mark.asyncio
async def test_an_update_needs_the_words_that_stopped_being_true():
    llm = FakeLLM(default=json.dumps({"match": 1, "relation": "update", "reason": "both about muse"}))
    old = existing(0.87)
    later = NOW + timedelta(days=1)
    assert await _classify(llm, RULE, later, [old]) == ("update", old)
    llm.confirms = False  # both can be true: both stay
    assert await _classify(llm, RULE, later, [old]) == ("different", None)
    for was, now, says, kept in (("port 5544", "port 6432", True, True), ("Port 5544.", "Port 6432", True, True),
                                 ("port 9999", "port 6432", True, False),  # not in the older memory
                                 ("port 5544", "port 7000", True, False),  # not in the newer one
                                 ("port 5544", None, True, False), ("", "port 6432", True, False),
                                 ("port 5544", "port 6432", False, False)):
        answer = json.dumps({"question": "Which port?", "no_longer_true": was, "now": now, "replaces": says})
        assert await replaces(Says(answer), old["statement"], NOW, "It moved to port 6432.", later) is kept
    # No answer at all is not a "no": the caller keeps both and consolidation asks again.
    assert await replaces(Says("sorry"), old["statement"], NOW, "It moved to port 6432.", later) is None
    assert await replaces(Says(LLMError("down")), old["statement"], NOW, "It moved to port 6432.", later) is None


@pytest.mark.asyncio
async def test_incomplete_or_inconsistent_confirmation_cannot_retire_a_memory():
    old = "The service has paid plans."
    new = "The service has paid plans for teams."
    answer = {"replaces": True, "no_longer_true": "has paid plans", "now": "has paid plans for teams"}
    for extra in ({}, {"question": None}, {"question": "  "}, {"question": 1}):
        assert await replaces(Says(json.dumps(answer | extra)), old, NOW, new, NOW) is None
    answer["question"] = "Does the service have paid plans?"
    for now in ("Has paid plans!", "has no paid plans"):
        assert await replaces(Says(json.dumps(answer | {"now": now})), old, NOW, new, NOW) is False


class Says:
    def __init__(self, answer):
        self.answer = answer

    async def complete(self, system, user, *, max_tokens=4096):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_a_quote_may_change_a_verb_but_never_a_number():
    old = "The orders database is Postgres 16 running on port 5544"
    assert _says(old, "runs on port 5544")
    assert _says(old, "is Postgres 16 running on port 5544")
    assert not _says(old, "runs on port 6432")
    assert _says("Dependency upgrades are approved by the platform team.", "approves dependency upgrades")
    assert not _says(old, "one person maintains it")
    assert not _says(old, "") and not _says(old, None)


@pytest.mark.asyncio
async def test_both_judges_see_the_change_but_a_quote_alone_cannot_supply_the_answer():
    from dataclasses import replace

    source = "The nightly job moved from 02:00 to 05:00 instead of adding a second run."
    cand = replace(RULE, statement="The nightly job runs at 05:00.", quote=source)
    old = dict(existing(0.89), statement="The nightly job runs at 02:00.")
    llm = FakeLLM(default=json.dumps({"match": 1, "relation": "update"}))
    later = NOW + timedelta(days=1)
    assert await _classify(llm, cand, later, [old]) == ("update", old)
    assert len(llm.calls) == 2 and all(source in user for _, user in llm.calls)
    verdict = {"question": "When does it run?", "replaces": True, "no_longer_true": "02:00", "now": "05:00"}
    assert await replaces(Says(json.dumps(verdict)), old["statement"], NOW, "The job has moved.", later, quote=source) is False

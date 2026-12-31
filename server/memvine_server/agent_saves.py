"""What an agent saves on its own (MCP `memory_remember`) passes the same rules as what synthesis keeps.

An agent asked to remember something tends to save a log of its work: which draft was finished,
what a run scored, where a file went. Stored as given, those lines read as memories and are recalled
like them. So the text is judged first, by the rules sessions are judged by (KNOWLEDGE_SYSTEM and
the gate in extract.py): nothing lasting in it, and it is refused with the reason; a rule or decision
inside a log, and only that is stored, with the agent's words as its source.

Not judged:
- a correction (`supersedes`): a person said a memory is wrong, and refusing it would leave the
  wrong one in place;
- a project in conversation mode, whose memory has rules of its own;
- what a person writes themselves (the console, POST /v1/memories).

When the model cannot be asked (no key, an error, too slow), nothing is stored and the agent is told:
a missed memory costs less than a log kept for good, and the session itself still reaches synthesis.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from uuid import UUID

from . import events
from .billing import charge_ingest
from .config import settings
from .embeddings import Embedder
from .extraction.extract import Candidate, extract_agent_save
from .extraction.llm import LLM, LLMError
from .reconcile import Decision
from .remember import remember
from .review import has_forgotten, matches_forgotten
from .synthesis import project_categories, project_profile

log = logging.getLogger("memvine.agent_saves")

NOT_LASTING = "it records work done or a state of the moment, not something a later task would need"
FORGOTTEN = "a person forgot this memory. Only they can bring it back, in the console"
UNCHECKED = "it could not be checked just now. Try again later, or the person can add it in the console"


class Refused(Exception):
    """Not stored; the message says why, for the agent."""


async def save(pool, llm: LLM, embedder: Embedder, project_id: UUID, *, statement: str, kind: str, subjects: list[str],
               assertion: str, supersedes: UUID | None, given: set[str], actor: str) -> Decision:
    """Store what an agent asked to remember, or raise Refused. No transaction is open while the
    model judges the text."""
    statement = statement.strip()
    async with pool.connection() as conn:
        project = await (await conn.execute(
            "SELECT id, name, description, memory_instructions, memory_mode FROM projects WHERE id = %s", (project_id,))).fetchone()
        categories = await project_categories(conn, project_id)
    conversation = project["memory_mode"] == "conversation"
    if conversation or supersedes is not None:
        async with pool.connection() as conn, conn.transaction():
            return await remember(conn, llm, embedder, project_id, statement=statement, kind=kind, subjects=subjects,
                                  assertion=assertion, source="mcp", supersedes=supersedes, readable=["project"], given=given,
                                  actor=actor, origin="person" if conversation else "agent")

    async with pool.connection() as conn, conn.transaction():
        await charge_ingest(conn, project_id, "ingest", len(statement))  # refused or not, the model reads it
    cand = await _judge(llm, project, statement, categories)
    vector = (await embedder.embed([cand.statement]))[0]
    async with pool.connection() as conn, conn.transaction():
        match = await matches_forgotten(conn, project_id, cand.statement, vector) if await has_forgotten(conn, project_id) else None
        if match is None:
            return await remember(
                conn, llm, embedder, project_id, statement=cand.statement, kind=kind if "kind" in given else cand.kind,
                subjects=subjects or cand.subjects, assertion=assertion, source="mcp", standing=cand.standing,
                category=cand.category, why=cand.why, valid_until=cand.valid_until, actor=actor, origin="agent",
                source_text=statement, source_quote=cand.quote, charge=False)
        await events.record(conn, project_id, "refused", memory_id=match, actor=actor, detail={"reason": "forgotten"})
    raise Refused(FORGOTTEN)  # after the transaction, so the event is kept


async def _judge(llm: LLM, project, statement: str, categories: list[tuple[str, str, str]]) -> Candidate:
    """The one lasting statement in what the agent sent, or Refused."""
    try:
        result = await asyncio.wait_for(extract_agent_save(
            llm, occurred_at=datetime.now(UTC), content=statement, project=project_profile(project),
            instructions=(project["memory_instructions"] or "").strip() or None, categories=categories),
            settings.agent_save_timeout)
    except (LLMError, ValueError, TimeoutError) as exc:
        log.warning("an agent's save could not be judged: %s: %s", type(exc).__name__, exc)
        raise Refused(UNCHECKED) from exc
    if not result.items:
        raise Refused(result.refused or NOT_LASTING)
    return result.items[0]

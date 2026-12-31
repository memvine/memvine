"""`memvine-server quickstart`: from a server that has just started to a recall you can read.

It talks to the running server over HTTP, the way a person following deploy/README.md would, so
what it leaves behind is exactly what those steps leave: an organization and its key, a project
filled with the sample memory, one recall against it, and an empty project of your own with the
key an agent connects with. Nothing here calls a model: the sample is written without one, and
recall falls back to similarity when no model answers.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

from .config import settings

QUESTION = "When is the launch?"


class QuickstartError(Exception):
    """A step the server refused, in words for the person at the terminal."""


class AlreadySetUp(QuickstartError):
    """The organization exists: quickstart ran here before, and its keys were shown then."""


async def discard_unfinished(conn, org_name: str) -> bool:
    """Remove what an earlier quickstart left when it stopped partway: the organization it made and
    whatever of the sample it had written. For a caller that knows the keys were never shown (it
    never got them), so nobody can be using that organization. It is removed only when it holds
    nothing a person put there: no member, and no source that is not the sample's. Otherwise it
    stays and False is returned."""
    from .sample import SAMPLE_SOURCE

    org = await (await conn.execute("SELECT id FROM organizations WHERE lower(name) = lower(%s)", (org_name,))).fetchone()
    if not org:
        return False
    used = await (await conn.execute(
        "SELECT EXISTS (SELECT 1 FROM memberships WHERE org_id = %(o)s) "
        "OR EXISTS (SELECT 1 FROM episodes e JOIN projects p ON p.id = e.project_id "
        "           WHERE p.org_id = %(o)s AND e.metadata->>'source' IS DISTINCT FROM %(s)s) AS used",
        {"o": org["id"], "s": SAMPLE_SOURCE})).fetchone()
    if used["used"]:
        return False
    await conn.execute("DELETE FROM organizations WHERE id = %s", (org["id"],))
    return True


@dataclass
class Setup:
    org: str            # the organization's slug
    org_key: str        # signs in to the console
    sample: str         # the name of the project that holds the sample memory
    question: str
    briefing: str       # what recall answered from the sample
    project: str        # the name of the person's own, empty project
    project_key: str    # what an agent connects with
    project_slug: str = ""   # the project the console opens first for a caller that signs the person in


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _body(response: httpx.Response, doing: str) -> dict:
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
            message = detail.get("message") if isinstance(detail, dict) else detail
        except ValueError:
            message = response.text[:200]
        raise QuickstartError(f"could not {doing}: {response.status_code} {message}")
    return response.json()


async def _project(http: httpx.AsyncClient, org_key: str, name: str, *, sample: bool = False) -> tuple[str, str, str]:
    """A project and a key for it: (name, key, slug)."""
    made = _body(await http.post("/v1/projects", json={"name": name, "sample": sample}, headers=_bearer(org_key)),
                 f"create the project {name!r}")
    key = _body(await http.post(f"/v1/projects/{made['slug']}/keys", json={"name": "quickstart"}, headers=_bearer(org_key)),
                f"create a key for {name!r}")
    return made["name"], key["key"], made["slug"]


async def quickstart(http: httpx.AsyncClient, operator_key: str, *, org_name: str = "My team",
                     project_name: str = "My project", sample_name: str = "Sample") -> Setup:
    created = await http.post("/v1/orgs", json={"name": org_name}, headers=_bearer(operator_key))
    if created.status_code == 409:
        raise AlreadySetUp(f"the organization {org_name!r} already exists: quickstart has run here before")
    org = _body(created, "create the organization")
    sample, sample_key, _ = await _project(http, org["key"], sample_name, sample=True)
    recalled = _body(await http.post("/v1/recall", json={"query": QUESTION}, headers=_bearer(sample_key)),
                     "recall from the sample memory")
    project, project_key, project_slug = await _project(http, org["key"], project_name)
    return Setup(org=org["slug"], org_key=org["key"], sample=sample, question=QUESTION,
                 briefing=recalled.get("briefing") or "", project=project, project_key=project_key,
                 project_slug=project_slug)


def model_ready() -> bool:
    """Whether the server has what it needs to call its model, as far as its settings show."""
    backend = settings.llm_backend
    if backend == "anthropic":
        return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    if backend == "openai":
        # A model server on your own machine (Ollama) takes no key; its address is enough.
        return bool(settings.llm_api_key or os.environ.get("OPENAI_API_KEY") or settings.llm_base_url)
    return backend in {"claude-cli", "codex-cli"}


DOCKER_MODEL_STEP = "put ANTHROPIC_API_KEY in deploy/.env and run `docker compose up -d` in deploy/"


def describe(setup: Setup, *, console_url: str, api_url: str, email: str, ready: bool,
             model_step: str = DOCKER_MODEL_STEP) -> str:
    briefing = "\n".join(f"     | {line}".rstrip() for line in (setup.briefing.strip() or "(recall served nothing)").splitlines())
    lines = [
        "Memvine is running.",
        "",
        "1. Look around",
        f"   Console: {console_url}",
        "   Sign in with this organization key. It is shown once: keep it private.",
        f"   {setup.org_key}",
        "",
        "2. See recall work",
        f"   The project \"{setup.sample}\" holds a small sample memory. Asked \"{setup.question}\", recall answers:",
        "",
        briefing,
        "",
        "3. Connect your own agent",
        "   In Claude Code, in the repository you work in (use your own address):",
        "",
        "     /plugin marketplace add memvine/memvine",
        "     /plugin install memvine@memvine",
        f"     /memvine:connect {setup.project_key} {email} {api_url} --here",
        "",
        f"   Its sessions go to the project \"{setup.project}\", which starts empty.",
        "   Codex and other agents: README.md, \"Connect an agent\".",
    ]
    if not ready:
        lines += [
            "",
            "   No model key is set. The sample works without one. A session of your own is stored and",
            f"   waits: it becomes memory once you {model_step}.",
        ]
    return "\n".join(lines) + "\n"

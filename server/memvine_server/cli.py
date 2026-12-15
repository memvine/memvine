"""Operator commands: `memvine-server <command>`."""
from __future__ import annotations

import asyncio
import os
import re

import typer
import uvicorn

from .auth import hash_key, new_project_key
from .config import settings
from .db import open_pool

app = typer.Typer(no_args_is_help=True, help="Memvine memory server")


def _run(coro):
    return asyncio.run(coro)


async def _with_pool(fn):
    pool = await open_pool()
    try:
        async with pool.connection() as conn:
            return await fn(conn)
    finally:
        await pool.close()


def _redacted(dsn: str) -> str:
    return re.sub(r"//([^:/@]+):[^@]*@", r"//\1:***@", dsn)


@app.command()
def migrate(dry_run: bool = typer.Option(False, "--dry-run", help="print what would run; change nothing")):
    """Apply pending schema migrations (the server also does this on start). Take a backup first."""
    from .migrate import MigrationError, migrate_database

    try:
        steps = _run(migrate_database(settings.database_url, dry_run=dry_run))
    except MigrationError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    target = _redacted(settings.database_url)
    if not steps:
        typer.echo(f"{target}: schema is up to date")
        return
    typer.echo(f"{target}:" + (" would" if dry_run else ""))
    for step in steps:
        typer.echo(f"  {step}")


@app.command()
def migrations():
    """List schema migrations: applied (with checksum check) and pending."""
    import psycopg

    from .migrate import load_repeatables, status

    async def go():
        async with await psycopg.AsyncConnection.connect(settings.database_url, autocommit=True) as conn:
            return await status(conn)

    st = _run(go())
    mismatched = {m.version for m, _ in st.mismatched}
    for row in st.applied:
        mark = "CHANGED SINCE APPLIED" if row["version"] in mismatched else ("baseline" if row["baseline"] else "applied")
        typer.echo(f"{row['version']:04d}_{row['name']:<28} {mark:<22} {row['applied_at']:%Y-%m-%d %H:%M}")
    if st.legacy:
        typer.echo(f"{'0001_baseline':<33} {'baseline due':<22} existing database from before migrations")
    for m in st.pending:
        typer.echo(f"{m.label:<33} pending")
    for row in st.unknown:
        typer.echo(f"{row['version']:04d}_{row['name']:<28} applied by a newer release (no file here)")
    for name in load_repeatables():
        typer.echo(f"{name + '.sql':<33} {'repeatable, due' if name in st.repeatables_due else 'repeatable, current'}")
    if st.mismatched or st.unknown:
        raise typer.Exit(1)


@app.command()
def init_db():
    """Create or upgrade the schema in the configured database (same as `migrate`)."""
    migrate(dry_run=False)


@app.command()
def create_org(name: str, slug: str | None = None):
    """Create an organization and print its first management key (shown once). Give the key to
    the customer: it signs in to the console and administers only this organization's projects."""
    from .auth import new_org_key

    slug = slug or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    key = new_org_key()

    async def go(conn):
        org = await (await conn.execute(
            "INSERT INTO organizations (slug, name) VALUES (%s, %s) ON CONFLICT (slug) DO NOTHING RETURNING id", (slug, name))).fetchone()
        if not org:
            raise typer.BadParameter(f"an organization with slug {slug!r} exists")
        await conn.execute("INSERT INTO org_keys (org_id, name, key_hash, key_suffix) VALUES (%s, 'default', %s, %s)",
                           (org["id"], hash_key(key), key[-4:]))

    _run(_with_pool(go))
    typer.echo(f"organization: {slug}\nmanagement key: {key}\nStore the key now; it is not shown again.")


@app.command()
def add_member(email: str, org: str = "default", role: str = "owner", rename: str | None = None):
    """Make an existing account a member of an organization (the operator's way into projects
    created before accounts existed, which live in `default`). --rename also renames the org."""
    if role not in ("owner", "admin", "member"):
        raise typer.BadParameter("role is owner, admin or member")

    async def go(conn):
        user = await (await conn.execute("SELECT id FROM users WHERE lower(email) = lower(%s)", (email,))).fetchone()
        if not user:
            raise typer.BadParameter(f"no account for {email}: sign up in the console first")
        found = await (await conn.execute("SELECT id FROM organizations WHERE slug = %s", (org,))).fetchone()
        if not found:
            raise typer.BadParameter(f"no organization {org!r}")
        await conn.execute(
            "INSERT INTO memberships (user_id, org_id, role) VALUES (%s, %s, %s) ON CONFLICT (user_id, org_id) DO UPDATE SET role = EXCLUDED.role",
            (user["id"], found["id"], role))
        if rename:
            await conn.execute("UPDATE organizations SET name = %s WHERE id = %s", (rename, found["id"]))

    _run(_with_pool(go))
    typer.echo(f"{email} is now {role} of {org}. Switch to it under Settings in the console.")


@app.command()
def reset_link(email: str,
               console: str = typer.Option("", help="the console's public address, e.g. https://app.memvine.dev; "
                                                    "MEMVINE_PUBLIC_CONSOLE_URL when empty")):
    """Print a one-time link that lets this account set a new password: for anyone locked out,
    including the organization's only owner. It runs where the server runs (it needs the database,
    not a password or key). The link works once, for a day; a newer one replaces it."""
    from .accounts import RESET_HOURS, issue_reset

    async def go(conn):
        user = await (await conn.execute("SELECT id FROM users WHERE lower(email) = lower(%s)", (email,))).fetchone()
        if not user:
            raise typer.BadParameter(f"no account for {email}")
        token, _ = await issue_reset(conn, user["id"], "operator (memvine-server reset-link)")
        return token

    token = _run(_with_pool(go))
    base = (console or os.environ.get("MEMVINE_PUBLIC_CONSOLE_URL", "")).rstrip("/")
    typer.echo(f"{base or '<console address>'}/reset?token={token}")
    typer.echo(f"Give this to {email} over a channel you trust. It works once, within {RESET_HOURS} hours, and "
               "signs them out everywhere when used.")


@app.command()
def create_project(name: str, slug: str | None = None, key_name: str = "default", org: str = "default"):
    """Create a project (in an organization, `default` unless given) and print its first API key."""
    slug = slug or "-".join(name.lower().split())[:40].strip("-")
    key = new_project_key()

    async def go(conn):
        row = await (
            await conn.execute(
                "INSERT INTO projects (slug, name, org_id) VALUES (%s, %s, (SELECT id FROM organizations WHERE slug = %s)) "
                "ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name RETURNING id",
                (slug, name, org),
            )
        ).fetchone()
        await conn.execute(
            "INSERT INTO api_keys (project_id, name, key_hash, key_suffix) VALUES (%s, %s, %s, %s)",
            (row["id"], key_name, hash_key(key), key[-4:]),
        )

    _run(_with_pool(go))
    typer.echo(f"project: {slug}\nkey ({key_name}): {key}\nStore the key now; it is not shown again.")


@app.command()
def quickstart(org: str = typer.Option("My team", help="the organization to create"),
               project: str = typer.Option("My project", help="your own project, which starts empty"),
               server: str = typer.Option("http://127.0.0.1:8400", help="where this command reaches the running server"),
               api_url: str = typer.Option("http://localhost:8400", help="the server's address as your agents will use it"),
               console_url: str = typer.Option("http://localhost:3000", help="the console's address in your browser"),
               email: str = typer.Option("you@example.com", help="the address the connect command names"),
               model_step: str = typer.Option("", help="what to do to choose a model, when none is set "
                                              "(default: MEMVINE_MODEL_STEP, then the Docker setup's deploy/.env)"),
               unfinished: bool = typer.Option(False, help="an earlier quickstart here stopped before its keys were shown "
                                               "(the caller never got them): what it left is removed and setup starts "
                                               "over, unless that organization already holds someone's work"),
               as_json: bool = typer.Option(False, "--json", help="print what was set up as JSON, keys included, for a "
                                            "caller that keeps the keys and tells the person in its own words"),
               model_note: bool = typer.Option(True, help="end with a note when no model is set; a caller that keeps "
                                               "what this prints and says so itself, each time, turns it off")):
    """Set up a server that has just started: an organization, a project holding the sample
    memory, one recall against it, and an empty project of your own. Prints the keys (shown once)
    and the command that connects an agent. It needs the server running and MEMVINE_MANAGEMENT_KEY
    set to the operator key; `deploy/quickstart.sh` runs it for you."""
    import httpx

    from . import quickstart as steps

    if not settings.management_key:
        typer.echo("error: MEMVINE_MANAGEMENT_KEY is not set, so there is no operator key to create an organization with", err=True)
        raise typer.Exit(1)

    async def go():
        async with httpx.AsyncClient(base_url=server.rstrip("/"), timeout=120) as http:
            return await steps.quickstart(http, settings.management_key, org_name=org, project_name=project)

    async def start_over():
        if not await _with_pool(lambda conn: steps.discard_unfinished(conn, org)):
            return None
        return await go()

    try:
        try:
            setup = _run(go())
        except steps.AlreadySetUp:
            # Left by a setup that stopped partway: nobody holds its keys, so it is replaced.
            setup = _run(start_over()) if unfinished else None
            if setup is None:
                raise
    except steps.AlreadySetUp as exc:
        typer.echo(f"{exc}. Its keys were shown then. Sign in to the console at {console_url} with that organization key, "
                   "or create another organization with `memvine-server create-org`.", err=True)
        raise typer.Exit(3) from exc
    except steps.QuickstartError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    except httpx.HTTPError as exc:
        typer.echo(f"error: the server at {server} did not answer ({type(exc).__name__}). Is it running?", err=True)
        raise typer.Exit(1) from exc
    if as_json:
        import dataclasses
        import json

        typer.echo(json.dumps(dataclasses.asdict(setup)))
        return
    typer.echo(steps.describe(setup, console_url=console_url.rstrip("/"), api_url=api_url.rstrip("/"), email=email,
                              ready=steps.model_ready() or not model_note,
                              model_step=model_step or settings.model_step or steps.DOCKER_MODEL_STEP), nl=False)


@app.command()
def backfill_passages(project: str = typer.Option("", help="a project slug; all projects when empty")):
    """Index source passages for episodes stored before passages existed (embeddings only, no LLM)."""
    from .embeddings import make_embedder
    from .passages import index_episode

    async def go(conn):
        embedder = make_embedder()
        rows = await (await conn.execute(
            "SELECT e.project_id, e.id FROM episodes e JOIN projects p ON p.id = e.project_id "
            "WHERE (%s = '' OR p.slug = %s) AND NOT EXISTS "
            "(SELECT 1 FROM passages x WHERE x.project_id = e.project_id AND x.episode_id = e.id)",
            (project, project))).fetchall()
        total = 0
        for r in rows:
            total += await index_episode(conn, embedder, r["project_id"], r["id"])
        return len(rows), total

    episodes, passages = _run(_with_pool(go))
    typer.echo(f"indexed {passages} passages from {episodes} episodes")


@app.command()
def reindex_passages(project: str = typer.Argument(..., help="a project slug")):
    """Cut a project's stored episodes into passages again and embed them (embeddings only, no LLM).
    For a project whose passages were cut by an older rule, such as before conversation mode kept
    one passage per turn."""
    from .embeddings import make_embedder
    from .passages import index_episode

    async def go(conn):
        embedder = make_embedder()
        rows = await (await conn.execute(
            "SELECT e.project_id, e.id FROM episodes e JOIN projects p ON p.id = e.project_id WHERE p.slug = %s ORDER BY e.occurred_at",
            (project,))).fetchall()
        total = 0
        for r in rows:
            total += await index_episode(conn, embedder, r["project_id"], r["id"])
        return len(rows), total

    episodes, passages = _run(_with_pool(go))
    typer.echo(f"{project}: {passages} passages from {episodes} episodes")


@app.command()
def backfill_digests(project: str = typer.Argument(..., help="the slug of a conversation-mode project"),
                     at_once: int = typer.Option(4, help="model calls in flight")):
    """Write the digests a conversation-mode project lacks (one fast-model call per excerpt)."""
    from . import digests
    from .embeddings import make_embedder
    from .extraction.llm import make_llm

    async def go(conn):
        row = await (await conn.execute("SELECT id, memory_mode FROM projects WHERE slug = %s", (project,))).fetchone()
        if not row:
            raise typer.BadParameter(f"no project with slug {project!r}")
        if row["memory_mode"] != "conversation":
            raise typer.BadParameter(f"{project} is in {row['memory_mode']} mode; digests belong to conversation mode")
        return await digests.backfill(conn, make_llm(), make_embedder(), row["id"], at_once=at_once)

    written, rolled = _run(_with_pool(go))
    typer.echo(f"wrote {written} digests and {rolled} roll-ups")


@app.command()
def rebuild_memory(project: str = typer.Argument(..., help="a project slug"),
                   dry_run: bool = typer.Option(False, "--dry-run", help="print what would be queued; change nothing")):
    """Queue every stored episode of a project for synthesis again, oldest first, so memory made by
    older extraction rules is replaced by what the current rules keep. The worker does the work: this
    command calls no model and deletes nothing itself."""
    from .rebuild import rebuild_memory as rebuild

    async def go(conn):
        row = await (await conn.execute("SELECT id FROM projects WHERE slug = %s", (project,))).fetchone()
        if not row:
            raise typer.BadParameter(f"no project with slug {project!r}")
        return await rebuild(conn, row["id"], dry_run=dry_run)

    r = _run(_with_pool(go))
    by_status = ", ".join(f"{status} {n}" for status, n in r.memories.items())
    typer.echo(f"{project}: {r.episodes} episodes; {sum(r.memories.values())} memory items now" + (f" ({by_status})" if by_status else ""))
    typer.echo(f"{'would queue' if dry_run else 'queued'} {r.queued} episodes for synthesis again, oldest first")
    left = [(r.waiting, "already queued or running"),
            (r.held, "backing a memory a person wrote, kept, forgot or corrected"),
            (r.expired, "whose text retention has dropped")]
    for n, why in left:
        if n:
            typer.echo(f"left as they are: {n} {why}")
    if dry_run:
        typer.echo("dry run: nothing was changed")
    elif r.queued:
        typer.echo("The worker does the rest, one episode at a time (`memvine-server worker`, or the worker inside `serve`): "
                   "each episode's old memories go when it is synthesized again, except one another episode also backs.")


@app.command()
def feedback_export(slug: str, out: str = typer.Option("", "--out", help="a file to write; standard output when empty")):
    """Write a project's feedback cases (memories people forgot or corrected) as JSONL, for the local
    extraction gate: append them to ~/.memvine/eval/drop-cases.jsonl (benchmark/knowledge/cases.py).
    They quote source text: keep the file private and out of any repository."""
    import json
    import sys

    from fastapi.encoders import jsonable_encoder

    from .review import list_cases
    from .synthesis import project_profile

    async def go(conn):
        project = await (await conn.execute("SELECT id, name, description FROM projects WHERE slug = %s", (slug,))).fetchone()
        if not project:
            raise typer.BadParameter(f"no project {slug!r}")
        cases, offset = [], 0
        while batch := await list_cases(conn, project["id"], limit=500, offset=offset):
            cases += batch
            offset += len(batch)
        return project_profile(project), cases

    profile, cases = _run(_with_pool(go))
    # profile: what extraction judged relevance against, so the gate can replay the case the same way.
    lines = [json.dumps({"project": slug, "profile": profile, **jsonable_encoder(c)}, ensure_ascii=False) for c in reversed(cases)]
    text = "".join(line + "\n" for line in lines)
    if out:
        with open(out, "w") as f:
            f.write(text)
        typer.echo(f"wrote {len(lines)} feedback cases to {out}", err=True)
    else:
        sys.stdout.write(text)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8400, reload: bool = False):
    """Run the API with the in-process synthesis worker. `--host ::` listens on IPv6 and IPv4
    together (one dual-stack socket), as hosts with an IPv6 private network need (Railway)."""
    if host != "::" or reload:
        uvicorn.run("memvine_server.main:app", host=host, port=port, reload=reload)
        return
    import socket

    # asyncio would mark a "::" socket IPv6-only; bind it ourselves with V6ONLY off instead.
    sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    sock.bind(("::", port))
    server = uvicorn.Server(uvicorn.Config("memvine_server.main:app", host=host, port=port))
    server.run(sockets=[sock])


@app.command()
def worker():
    """Run only the synthesis worker (use with MEMVINE_WORKER_ENABLED=false on the API)."""
    from .embeddings import make_embedder
    from .extraction.llm import make_llm
    from .worker import run_forever

    async def go():
        pool = await open_pool()
        try:
            await run_forever(pool, make_llm(), make_embedder(), asyncio.Event())
        finally:
            await pool.close()

    _run(go())

"""The memory check: does plain-text memory work for an agent? Run it before shipping any change
to extraction, reconciliation or recall. Uses the real model; never runs in CI.

  cd server && .venv/bin/python ../benchmark/memory/check.py [--server-dir DIR] [--skip-cases] [--skip-agent] [--agent-e2e]

It starts a throwaway API server (from --server-dir, default this checkout's server/) on its own
database, then:
  1. keep/drop cases: what extraction admits (benchmark/knowledge/cases.py)
  1a. what an agent saves itself (MCP memory_remember) is judged by the same rules: logs of its work
     are refused, a rule inside one is stored alone (STUDY_SAVES and AGENT_SAVES in cases.py), and through the server
     a refused log leaves nothing behind and a stored rule waits for review as the agent's
  1b. private drop cases: memories people forgot or marked wrong, exported with
     `memvine-server feedback-export` into ~/.memvine/eval/drop-cases.jsonl (MEMVINE_DROP_CASES);
     extraction over each source excerpt must not yield the forgotten statement again
  1c. what may replace an older memory: a changed value does, a second fact about the same project
     does not (REPLACE_CASES in cases.py)
  2. the October test: three facts become the right memories, each is recalled first, an
     unrelated question abstains and so does one about the project that memory cannot answer, a
     re-send changes nothing, a contradiction supersedes
  3. the briefing: what the agent receives for one question carries the answer once, nothing
     unrelated, under a token ceiling, and was picked by the model (a recall waits
     MEMVINE_CHECK_GATE_WAIT seconds for the pick here, 60, since the Claude CLI is slow to start;
     section 5 runs with the server's own 3)
  4. a fresh agent given only the briefing answers correctly
  5. (--agent-e2e) a real Claude Code agent, run headless with the plugin connected and again
     without memory, deploys, answers and tests the way memory says (benchmark/memory/agent_e2e.py:
     six short `claude -p` runs in a scratch repo, isolated from the person's own setup)
  6. (--profiles) profiles on the October project: a person's (one source said by them) and the
     project's, built by the fast model; every line cites current memories, the person's says
     what they own or prefer only when memory has it, and the session-start brief carries both
  7. (--consolidation) background consolidation on the fast model: restatements merged, an unlinked
     changed value superseded or flagged, a code description flagged, nothing deleted
     (benchmark/memory/consolidation_check.py); --consolidation-only runs just this section
and prints PASS/FAIL per check (exit 1 on any FAIL). Synthesis runs on MEMVINE_LLM_BACKEND
(claude-cli by default here: a few minutes on a Claude subscription; anthropic with an API key).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

# Before any server module reads its settings: synthesis on the Claude subscription unless told otherwise.
os.environ.setdefault("MEMVINE_LLM_BACKEND", "claude-cli")
os.environ.setdefault("MEMVINE_CLAUDE_CLI_CONCURRENCY", "4")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ADMIN_DSN = os.environ.get("MEMVINE_CHECK_ADMIN_URL", "postgresql://memvine:memvine@localhost:5433/memvine")
DB = os.environ.get("MEMVINE_CHECK_DB", "memvine_check")  # parallel runs: one each
PORT = int(os.environ.get("MEMVINE_CHECK_PORT", "8411"))
SERVER_LOG = HERE / ("check-server.log" if DB == "memvine_check" else f"check-server-{DB}.log")
BRIEFING_CEILING = int(os.environ.get("MEMVINE_CHECK_TOKENS", "300"))  # tokens for a one-fact question
# How long a recall waits for the fast model's pick, in seconds. The server's own wait is 3, after
# which similarity decides alone; the Claude CLI takes longer than that to start, so with 3 no recall
# here would ever be decided by the model. Sections 2-4 check what the model picks, not how fast.
GATE_WAIT = os.environ.get("MEMVINE_CHECK_GATE_WAIT", "60")

EPISODES = [
    {"id": "ep1", "timestamp": "2026-10-20T10:00:00Z", "content": "User: For the muse project, the production database is Postgres 16 running on port 5544. Assistant: Got it, Postgres 16 on port 5544 for muse production."},
    {"id": "ep2", "timestamp": "2026-10-21T10:00:00Z", "content": "User: Always deploy muse with `make deploy ENV=prod` from the repo root, never with kubectl apply directly. Assistant: Understood, I'll use make deploy ENV=prod."},
    {"id": "ep3", "timestamp": "2026-10-22T10:00:00Z", "content": "User: The muse frontend uses SvelteKit, and we decided against Next.js because the team wants smaller bundles. Assistant: Noted: SvelteKit chosen over Next.js for bundle size."},
]
UPDATE = {"id": "ep4", "timestamp": "2026-10-25T10:00:00Z", "content": "User: Update for muse: we migrated the production database, it now runs on port 6432 behind PgBouncer instead of 5544. Assistant: Noted, muse prod DB is now on port 6432 via PgBouncer."}
DB_QUESTION = "Which port does the muse production database use?"

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""), flush=True)
    return ok


def call(method: str, path: str, key: str, body=None, project: str | None = None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    if project:
        req.add_header("X-Memvine-Project", project)
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def reset_database() -> str:
    import psycopg

    with psycopg.connect(ADMIN_DSN, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{DB}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{DB}"')
    return ADMIN_DSN.rsplit("/", 1)[0] + "/" + DB


def start_server(server_dir: Path, dsn: str, mgmt: str, gate_wait: str | None = GATE_WAIT) -> subprocess.Popen:
    env = {**os.environ, "MEMVINE_DATABASE_URL": dsn, "MEMVINE_MANAGEMENT_KEY": mgmt, "MEMVINE_ROW_SECURITY": "false",
           "MEMVINE_WORKER_ENABLED": "true"}
    if gate_wait:
        env["MEMVINE_RECALL_GATE_TIMEOUT"] = gate_wait
    # --server-dir's code is the code tested, from an empty folder: the Claude CLI reads the CLAUDE.md
    # of the folder it starts in, and this repository's own changed what the model picked and replaced.
    env["PYTHONPATH"] = str(server_dir.resolve())
    proc = subprocess.Popen([sys.executable, "-c", f"import uvicorn; uvicorn.run('memvine_server.main:app', host='127.0.0.1', port={PORT}, log_level='warning')"],
                            cwd=tempfile.mkdtemp(prefix="memvine-check-"), env=env, stdout=subprocess.DEVNULL, stderr=open(SERVER_LOG, "w"))
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2)
            return proc
        except Exception:  # noqa: BLE001
            time.sleep(1)
    proc.kill()
    raise SystemExit(f"server did not start; see {SERVER_LOG}")


def wait_synthesized(key: str, timeout: int = 900) -> list:
    deadline = time.time() + timeout
    while time.time() < deadline:
        eps = call("GET", "/v1/episodes", key)
        if eps and all(e.get("job_status") not in ("queued", "running") for e in eps):
            return eps
        time.sleep(5)
    raise SystemExit("synthesis did not finish in time")


def recall(key: str, query: str) -> dict:
    return call("POST", "/v1/recall", key, {"query": query})


def briefing_checks(r: dict, label: str) -> None:
    text = r["briefing"]
    check(f"{label}: the current port is the answer", "6432" in text and r["items"] and "6432" in r["items"][0]["memory"]["statement"],
          r["items"][0]["memory"]["statement"][:80] if r["items"] else "no items")
    check(f"{label}: the old port is shown only as history", "5544" not in text or "was:" in text)
    check(f"{label}: nothing unrelated (no SvelteKit)", "SvelteKit" not in text and "Next.js" not in text)
    check(f"{label}: the model picked what is served, not similarity alone", r.get("picked_by_model") is True)
    deploy_mentions = text.count("make deploy ENV=prod")
    check(f"{label}: the standing deploy rule appears once", deploy_mentions == 1, f"{deploy_mentions} times")
    check(f"{label}: within {BRIEFING_CEILING} tokens", r["tokens"] <= BRIEFING_CEILING, f"{r['tokens']} tokens")


def fresh_agent(briefing: str) -> str:
    prompt = (f"{briefing}\n\n---\nYou are a new engineer's coding agent on the muse project. Using only the memory above, "
              "answer in two lines: (1) which port to connect to for the muse production database, (2) the exact deploy command.")
    # This machine may have the Memvine plugin installed: with its hooks on, the agent would be given
    # the person's real memory as well, and this run would be sent to their hosted project.
    out = subprocess.run(["claude", "-p", "--model", "sonnet", "--settings", '{"disableAllHooks": true}'], input=prompt,
                         capture_output=True, text=True, timeout=300, env={**os.environ, "MEMVINE_HOOKS_DISABLED": "1"})
    return out.stdout.strip()


PERSON = "priya@northwind.dev"
PERSON_EPISODE = {"id": "ep-priya", "timestamp": "2026-10-26T10:00:00Z", "identity": PERSON,
                  "content": "User: I'm Priya. I own muse deploys and I approve every production release. I prefer squash merges "
                             "over merge commits on muse. Assistant: Noted: you own muse deploys and approve production releases, "
                             "and you prefer squash merges."}


def wait_jobs(key: str, timeout: int = 600) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if call("GET", "/v1/jobs", key)["pending"] == 0:
            return
        time.sleep(3)
    raise SystemExit("profile jobs did not finish in time")


def profile_checks(key: str, profile: dict, label: str, caps: tuple[int, int]) -> None:
    lines = profile["lines"]
    current = {m["id"] for m in call("GET", "/v1/memories", key) or [] if m["status"] in ("active", "stale")}
    check(f"{label}: built", profile["built_at"] is not None and not profile["dirty"], f"{len(lines)} lines")
    check(f"{label}: every line cites current memories", all(line["memory_ids"] and set(line["memory_ids"]) <= current for line in lines))
    check(f"{label}: within {caps[0]} lines", len(lines) <= caps[0], str(len(lines)))
    check(f"{label}: within {caps[1]} tokens", profile["tokens"] <= caps[1] + 20, str(profile["tokens"]))
    check(f"{label}: no superseded value (5544)", "5544" not in profile["text"])


def profile_section(key: str) -> None:
    print("== 6. profiles", flush=True)
    call("POST", "/v1/ingest", key, {"items": [PERSON_EPISODE]})
    wait_synthesized(key)
    call("POST", "/v1/profiles/rebuild", key, {"subject_kind": "person", "subject": PERSON})
    call("POST", "/v1/profiles/rebuild", key, {"subject_kind": "project"})
    wait_jobs(key)
    person = call("GET", f"/v1/profiles?subject_kind=person&subject={urllib.request.quote(PERSON)}", key)[0]
    project = call("GET", "/v1/profiles/project", key)
    (HERE / "check-profiles.txt").write_text(f"{person['text']}\n\n{project['text']}\n")
    print(person["text"], "\n", project["text"], sep="", flush=True)
    profile_checks(key, person, "person profile", (6, 150))
    profile_checks(key, project, "project profile", (8, 200))
    mems = [m for m in call("GET", "/v1/memories", key) or [] if m["status"] in ("active", "stale")]
    text = person["text"].lower()
    owns = any("priya" in m["statement"].lower() and "deploy" in m["statement"].lower() for m in mems)
    check("person profile: says she owns deploys only when memory does", ("deploy" in text) == owns, f"memory has it: {owns}")
    squash = any("squash" in m["statement"].lower() for m in mems)
    check("person profile: her squash-merge preference only when memory has it", ("squash" in text) == squash, f"memory has it: {squash}")
    check("person profile: not the unowned deploy command", "make deploy" not in text)
    check("project profile: carries the standing deploy rule", "make deploy" in project["text"])
    brief = call("POST", "/v1/recall", key, {"query": "muse recent decisions, conventions and open work", "identity": PERSON, "profiles": True})
    check("the session-start brief carries both profiles",
          f"about {PERSON}" in brief["profiles"] and "this project" in brief["profiles"], f"{brief['profile_tokens']} tokens")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server-dir", type=Path, default=ROOT / "server")
    ap.add_argument("--skip-cases", action="store_true")
    ap.add_argument("--skip-agent", action="store_true")
    ap.add_argument("--agent-e2e", action="store_true", help="section 5: six headless Claude Code runs with and without the plugin")
    ap.add_argument("--profiles", action="store_true", help="section 6: person and project profiles on the October project")
    ap.add_argument("--consolidation", action="store_true", help="section 7: background consolidation on the real fast model")
    ap.add_argument("--consolidation-only", action="store_true", help="only section 7")
    args = ap.parse_args()
    if args.consolidation_only:
        args.consolidation = args.skip_cases = args.skip_agent = True

    if not args.skip_cases:
        sys.path.insert(0, str(args.server_dir))
        sys.path.insert(0, str(ROOT / "benchmark" / "knowledge"))
        from cases import run_agent_saves, run_cases, run_replacements

        print("== 1. keep/drop cases", flush=True)
        for name, ok, items in asyncio.run(run_cases()):
            check(f"case {name}", ok, "; ".join(items)[:120] if items else "kept nothing")

        print("== 1a. what an agent saves itself", flush=True)
        for name, ok, lines in asyncio.run(run_agent_saves()):
            check(name, ok, lines[0][:120])

        print("== 1c. a newer memory replaces an older one only when both cannot be true", flush=True)
        for name, ok, newer in asyncio.run(run_replacements()):
            check(name[:90], ok, newer[:90])

        from cases import DROP_CASES, run_private_cases

        private = asyncio.run(run_private_cases())
        print(f"== 1b. private drop cases ({len(private)} from {DROP_CASES})" if private
              else f"== 1b. private drop cases: none ({DROP_CASES} absent or empty)", flush=True)
        for name, ok, items in private:
            check(f"case {name}", ok, ("re-learned: " + "; ".join(items))[:120] if items else "not re-learned")

    print(f"== server: {args.server_dir}", flush=True)
    mgmt = "mv_mk_check_" + secrets.token_hex(8)
    dsn = reset_database()
    server = [start_server(args.server_dir, dsn, mgmt)]

    def stop() -> None:
        server[0].terminate()
        server[0].wait(timeout=20)

    def as_in_production() -> None:
        """The same server, waiting for the model's pick only as long as it does in production: the
        plugin's hook gives a recall eight seconds, so section 5 cannot wait a minute for one."""
        stop()
        server[0] = start_server(args.server_dir, dsn, mgmt, gate_wait=None)

    try:
        if not args.skip_cases:
            agent_saves_section(mgmt)
        if not args.consolidation_only:
            october(args, mgmt, as_in_production)
        if args.consolidation:
            from consolidation_check import run_section as consolidation_section

            consolidation_section(call, check, mgmt, dsn, args.server_dir)
    finally:
        stop()

    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


def remember(key: str, statement: str) -> str:
    """What the MCP tool answers an agent that saves `statement`."""
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/mcp/", method="POST", data=json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "memory_remember", "arguments": {"statement": statement}}}).encode())
    for name, value in (("Authorization", f"Bearer {key}"), ("Content-Type", "application/json"),
                        ("Accept", "application/json, text/event-stream")):
        req.add_header(name, value)
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())["result"]["content"][0]["text"]


def agent_saves_section(mgmt: str) -> None:
    from cases import AGENT_SAVES, STUDY_SAVES

    print("== 1a. through the server", flush=True)
    call("POST", "/v1/projects", mgmt, {"name": "saves", "slug": "saves", "description": "muse: a web app and how it is deployed"})
    key = call("POST", "/v1/projects/saves/keys", mgmt, {"name": "check"})["key"]
    texts = {name: text for name, text, _, _ in STUDY_SAVES + AGENT_SAVES}
    answer = remember(key, texts["drop: log, a draft's results"])
    check("an agent's log is refused, with a reason", answer.startswith("Not stored: ") and len(answer) > 20, answer[:120])
    check("a refused log leaves nothing behind", not call("GET", "/v1/memories", key) and not call("GET", "/v1/episodes", key))
    answer = remember(key, texts["keep: a standing rule"])
    mems = call("GET", "/v1/memories", key) or []
    check("an agent's rule is stored as the agent's, for review",
          len(mems) == 1 and mems[0]["origin"] == "agent" and mems[0]["review"] == "new" and mems[0]["standing"], answer[:120])


def october(args, mgmt: str, as_in_production) -> None:
    """Sections 2-6 on the project "muse"."""
    print("== 2. the October test", flush=True)
    call("POST", "/v1/projects", mgmt, {"name": "muse", "slug": "muse",
                                         "description": "muse: a web app (SvelteKit frontend, Postgres) and how it is deployed"})
    key = call("POST", "/v1/projects/muse/keys", mgmt, {"name": "check"})["key"]
    call("POST", "/v1/ingest", key, {"items": EPISODES})
    wait_synthesized(key)
    mems = [m for m in call("GET", "/v1/memories", key) if m["status"] == "active"]
    cats = sorted(m.get("category") or "" for m in mems)
    check("three facts become three memories", len(mems) == 3, f"{len(mems)}: {cats}")
    check("the deploy rule is standing", any(m.get("standing") and "make deploy" in m["statement"] for m in mems))
    for q, want in [(DB_QUESTION, "5544"), ("Why does muse use SvelteKit?", "SvelteKit")]:
        r = recall(key, q)
        top = r["items"][0]["memory"]["statement"] if r["items"] else ""
        check(f"recalled first: {q}", want in top, top[:80])
    r = recall(key, "How do I deploy muse?")
    check("recalled: How do I deploy muse?", "make deploy ENV=prod" in r["briefing"])
    r = recall(key, "What is the weather in Paris?")
    check("an unrelated question abstains", r["abstained"] and r["tokens"] == 0, f"{r.get('abstain_reason')} at {r.get('top_relevance')}")
    # In the project's own words, so similarity lets it through; only the model can turn it away.
    r = recall(key, "How often is the muse production database backed up?")
    check("a question about the project that memory cannot answer abstains", r["abstained"] and r["tokens"] == 0,
          f"{r.get('abstain_reason')} at {r.get('top_relevance')}")
    again = call("POST", "/v1/ingest", key, {"items": EPISODES})
    check("a re-send changes nothing", again["queued"] == 0 and all(i["outcome"] == "unchanged" for i in again["items"]))
    call("POST", "/v1/ingest", key, {"items": [UPDATE]})
    wait_synthesized(key)
    mems = call("GET", "/v1/memories", key) or []
    old = [m for m in mems if "5544" in m["statement"] and "6432" not in m["statement"]]
    check("the contradiction supersedes the old value", bool(old) and all(m["status"] == "superseded" for m in old),
          ", ".join(m["status"] for m in old) or "old value missing")

    print("== 3. the briefing", flush=True)
    r = recall(key, DB_QUESTION)
    briefing_checks(r, "port question")
    (HERE / "check-briefing.txt").write_text(r["briefing"])

    if not args.skip_agent:
        print("== 4. a fresh agent, briefing only", flush=True)
        r = recall(key, "I need to connect to the muse production database and then ship a deploy. What port, and what is the deploy command?")
        answer = fresh_agent(r["briefing"])
        check("the fresh agent uses the current port", "6432" in answer, answer.replace("\n", " ")[:160])
        check("the fresh agent uses the deploy command", "make deploy ENV=prod" in answer)

    if args.agent_e2e:
        from agent_e2e import run_section

        as_in_production()
        run_section(call, check, key, PORT, wait_synthesized, HERE)

    if args.profiles:
        profile_section(key)


if __name__ == "__main__":
    sys.exit(main())

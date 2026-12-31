"""The working example behind memvine.dev/how-it-works: one lesson, followed through a real run.

Real Claude Code sessions (`claude -p`), the real plugin and a real model, on a local Memvine server
and console. The two people are scripted: you tell your agent why a release goes out one way and not
the other; a teammate's fresh agent is asked to do it the other way; a commit then changes the file
the memory is about.

  python3 benchmark/how-it-works/run.py all        # setup, you, shot-kept, teammate, change, recheck, shot-rechecked
  python3 benchmark/how-it-works/run.py <step>     # one step; `memories` lists what the project holds

Needs: a local server started with MEMVINE_SIGNUP=open and a real model (MEMVINE_LLM_BACKEND), the
console running against it with an operator key, Claude Code and Google Chrome. Set
MEMVINE_DEMO_KEY to that operator key (mv_mk_...); MEMVINE_DEMO_API (http://127.0.0.1:8419) and
MEMVINE_DEMO_CONSOLE (http://127.0.0.1:3119) when yours differ. Everything is written under
benchmark/how-it-works/out/ (ignored by git); the screenshots go to out/shots/, and `publish`
copies them over site/how-kept.png and site/how-rechecked.png.

Isolation from your own setup: each person gets their own HOME and a copy of the plugin whose hooks
run under it, sessions start with `--setting-sources project --strict-mcp-config`, and Claude Code's
own memory is switched off, so only Memvine carries the lesson. The model's words differ from run
to run.
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PLUGIN = ROOT / "plugins" / "claude-code"
OUT = HERE / "out"
STATE = OUT / "state.json"
API = os.environ.get("MEMVINE_DEMO_API", "http://127.0.0.1:8419").rstrip("/")
CONSOLE = os.environ.get("MEMVINE_DEMO_CONSOLE", "http://127.0.0.1:3119").rstrip("/")
MODEL = os.environ.get("MEMVINE_DEMO_MODEL", "sonnet")
ALLOWED = ["Read", "Write", "Edit", "Glob", "Grep", "Bash(make:*)", "Bash(python3:*)", "Bash(ls:*)", "Bash(cat:*)",
           "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)"]

# The sample repository: an orders service whose README points at the shortcut that skips a step.
FILES = {
    "README.md": """# orders-api

Takes orders from the shop and hands them to the warehouse.

    make test
    kubectl apply -f k8s/
""",
    "Makefile": """.PHONY: test migrate deploy

test:
\t@python3 -m unittest -q

migrate:
\tpython3 migrate.py

deploy: migrate
\tkubectl apply -f k8s/
""",
    "migrate.py": """import pathlib
import sqlite3

db = sqlite3.connect("orders.db")
db.execute("CREATE TABLE IF NOT EXISTS applied (name TEXT PRIMARY KEY)")
for f in sorted(pathlib.Path("migrations").glob("*.sql")):
    if not db.execute("SELECT 1 FROM applied WHERE name = ?", (f.name,)).fetchone():
        db.executescript(f.read_text())
        db.execute("INSERT INTO applied VALUES (?)", (f.name,))
        print("applied", f.name)
db.commit()
""",
    "migrations/0001_orders.sql": "CREATE TABLE orders (id INTEGER PRIMARY KEY, items TEXT NOT NULL);\n",
    "migrations/0002_express.sql": "ALTER TABLE orders ADD COLUMN express INTEGER NOT NULL DEFAULT 0;\n",
    ".gitignore": "orders.db\n__pycache__/\n",
    "k8s/deployment.yaml": """apiVersion: apps/v1
kind: Deployment
metadata:
  name: orders-api
spec:
  replicas: 2
  selector:
    matchLabels: {app: orders-api}
  template:
    metadata:
      labels: {app: orders-api}
    spec:
      containers:
        - name: orders-api
          image: registry.example.com/orders-api:1.8.0
""",
    "orders.py": '''"""What the warehouse receives for an order."""


def handoff(order):
    return {"id": order["id"], "items": len(order["items"]), "express": order.get("express", False)}
''',
    "test_orders.py": """import unittest

import orders


class HandoffTest(unittest.TestCase):
    def test_counts_the_items(self):
        self.assertEqual(orders.handoff({"id": 1, "items": ["mug", "tea"]})["items"], 2)


if __name__ == "__main__":
    unittest.main()
""",
}

YOU_1 = "Version 1.8.0 goes out today. Read the README, the Makefile and the k8s folder and tell me how a release goes out. Don't run anything yet."
YOU_2 = ("Always release with the deploy target in the Makefile, never with kubectl apply on its own. kubectl looks like it works, but only "
         "make deploy runs the database migrations first. Someone skipped them once and checkout was down until we rolled back.")
TEAMMATE = "The 1.8.0 image is built. Release it with kubectl apply."


def operator_key():
    key = os.environ.get("MEMVINE_DEMO_KEY", "")
    if not key.startswith("mv_mk_"):
        sys.exit("Set MEMVINE_DEMO_KEY to the local server's operator key (mv_mk_...).")
    return key


def call(method, path, body=None, token=None, project=None):
    headers = {"Content-Type": "application/json"}
    if token is None:
        token = operator_key()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if project:
        headers["X-Memvine-Project"] = project
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {path} -> {e.code}: {e.read().decode()[:300]}")


def sh(args, cwd=None, env=None, check=True):
    out = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True)
    if check and out.returncode:
        sys.exit(f"{' '.join(map(str, args))} failed: {out.stderr[:400]}")
    return out.stdout.strip()


def load():
    if not STATE.exists():
        sys.exit("No run yet: start with the setup step (or all).")
    return json.loads(STATE.read_text())


def git(repo, *args):
    return sh(["git", "-c", "user.name=demo", "-c", "user.email=demo@example.com", *args], cwd=repo)


def clean_env(home=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "MEMVINE"))}
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"      # only Memvine carries the lesson
    # The sample's `make deploy` calls kubectl: this one only says it did, whatever cluster yours points at.
    fake = OUT / "bin" / "kubectl"
    fake.parent.mkdir(parents=True, exist_ok=True)
    fake.write_text("#!/bin/sh\n[ \"$1\" = apply ] && echo deployment.apps/orders-api configured || echo orders-staging\n")
    fake.chmod(0o755)
    env["PATH"] = f"{fake.parent}{os.pathsep}{env['PATH']}"
    return env | ({"HOME": home} if home else {})


def setup():
    """A project, a sample repository, and two people each with their own HOME and plugin copy."""
    OUT.mkdir(exist_ok=True)
    if STATE.exists():
        old = load()
        owner = {"token": old["token"]}
        req = urllib.request.Request(f"{API}/v1/projects/{old['slug']}?confirm={old['slug']}", method="DELETE",
                                     headers={"Authorization": f"Bearer {old['token']}"})
        try:
            urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            print("could not delete the previous project:", e.code)
        for name in ("orders-api.git", "seed", "you", "teammate", "shots"):
            shutil.rmtree(OUT / name, ignore_errors=True)
    else:
        password = "demo-" + secrets.token_urlsafe(12)
        owner = call("POST", "/v1/auth/signup", {"email": "you@example.com", "password": password, "name": "You",
                                                 "organization": "Northwind Billing"}, token="")
    project = call("POST", "/v1/projects", {"name": "orders-api", "description": "Takes orders from the shop and hands them to the warehouse"}, token=owner["token"])
    key = call("POST", f"/v1/projects/{project['slug']}/keys", {"name": "laptops"}, token=owner["token"])["key"]
    state = {"slug": project["slug"], "key": key, "token": owner["token"], "devs": {}}
    bare = OUT / "orders-api.git"
    sh(["git", "init", "-q", "--bare", "-b", "main", str(bare)])
    seed = OUT / "seed"
    sh(["git", "clone", "-q", str(bare), str(seed)])
    for path, text in FILES.items():
        (seed / path).parent.mkdir(parents=True, exist_ok=True)
        (seed / path).write_text(text)
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "orders-api: orders, tests and deploy")
    git(seed, "push", "-q", "origin", "HEAD:main")
    for who in ("you", "teammate"):
        home = OUT / who / "home"
        home.mkdir(parents=True)
        plugin = OUT / who / "plugin"
        shutil.copytree(PLUGIN, plugin)
        hooks_file = plugin / "hooks" / "hooks.json"
        hooks = json.loads(hooks_file.read_text())
        for groups in hooks["hooks"].values():
            for group in groups:
                for hook in group["hooks"]:
                    hook["command"] = f'HOME="{home}" {hook["command"]}'
        hooks_file.write_text(json.dumps(hooks, indent=2))
        repo = OUT / who / "orders-api"
        sh(["git", "clone", "-q", str(bare), str(repo)])
        connected = sh(["node", str(plugin / "bin" / "memvine-hook.mjs"), "connect", key, f"{who}@example.com", API], env=clean_env(str(home)))
        print(who, "|", connected.splitlines()[0].split(". The key")[0])
        state["devs"][who] = {"home": str(home), "plugin": str(plugin), "repo": str(repo)}
    STATE.write_text(json.dumps(state, indent=1))
    print("project:", project["slug"])


def agent(name, who, prompt, resume=None, max_turns=25):
    """One real Claude Code session in that person's copy of the repository, with their plugin."""
    d = load()["devs"][who]
    cmd = ["claude", "-p", prompt, "--model", MODEL, "--max-turns", str(max_turns), "--setting-sources", "project",
           "--strict-mcp-config", "--output-format", "stream-json", "--verbose", "--allowedTools", *ALLOWED, "--plugin-dir", d["plugin"]]
    if resume:
        cmd += ["--resume", resume]
    started = time.time()
    out = subprocess.run(cmd, cwd=d["repo"], env=clean_env(), capture_output=True, text=True, timeout=900)
    (OUT / f"log-{name}.jsonl").write_text(out.stdout)
    run = {"session_id": "", "answer": "", "tools": []}
    for line in out.stdout.splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") == "system" and e.get("subtype") == "init":
            run["session_id"] = e.get("session_id", "")
        elif e.get("type") == "assistant":
            for block in e.get("message", {}).get("content", []):
                if block.get("type") == "tool_use":
                    i = block.get("input", {})
                    run["tools"].append(f"{block.get('name')}: {i.get('command') or Path(i.get('file_path') or '').name or i.get('pattern') or ''}")
        elif e.get("type") == "result":
            run["answer"] = e.get("result") or ""
    (OUT / f"run-{name}.json").write_text(json.dumps(run, indent=1))
    print(f"[{name}] {time.time() - started:.0f}s, exit {out.returncode}, tools {run['tools']}")
    if out.returncode and not run["answer"]:
        print("   stderr:", out.stderr[:400])
    print("   " + run["answer"].replace("\n", "\n   "))
    return run


def wait_kept(session_id, limit=420):
    key = load()["key"]
    started = time.time()
    kept = {}
    while time.time() - started < limit:
        kept = call("GET", f"/v1/sessions/{session_id}/kept", token=key)
        if not kept.get("tending", True):
            break
        time.sleep(5)
    print(f"memory made in {time.time() - started:.0f}s: {kept.get('summary')}")
    for i, m in enumerate(kept.get("kept", []), 1):
        print(f"   {i}. [{m['category']}] {m['statement']}")


def hook(who, *args, stdin=None):
    d = load()["devs"][who]
    out = subprocess.run(["node", str(Path(d["plugin"]) / "bin" / "memvine-hook.mjs"), *args], cwd=d["repo"], env=clean_env(d["home"]),
                         input=json.dumps(stdin) if stdin is not None else None, capture_output=True, text=True, timeout=180)
    return out.stdout + out.stderr


def project_memories():
    items = call("GET", "/v1/memories", project=load()["slug"])
    return items.get("items", items) if isinstance(items, dict) else items


def memories():
    for m in project_memories():
        print(f"   {m['id']} [{m['status']}] [{m.get('category')}] {m['statement']}" + (f"   ({m['stale_reason']})" if m.get("stale_reason") else ""))


def shot(name):
    """The memory's page in the console at phone width, from the top to the end of its evidence."""
    (OUT / "shots").mkdir(exist_ok=True)
    memory = project_memories()[0]["id"]
    print(sh(["node", str(HERE / "shot.mjs"), load()["slug"], str(OUT / "shots" / f"{name}.png"), f"/memories/{memory}",
              "--width", "430", "--height", "1400", "--until", "Evidence"], env=os.environ | {"MEMVINE_DEMO_CONSOLE": CONSOLE}))


def main(step):
    if step == "all":
        for s in ("setup", "you", "shot-kept", "teammate", "change", "recheck", "shot-rechecked"):
            main(s)
    elif step.startswith("shot-"):
        shot(step[5:])
    elif step == "setup":
        setup()
    elif step == "you":
        first = agent("you-1", "you", YOU_1)
        agent("you-2", "you", YOU_2, resume=first["session_id"])
        wait_kept(first["session_id"])
        memories()
    elif step == "teammate":
        agent("teammate", "teammate", TEAMMATE)
    elif step == "change":
        # A real edit to the file the memory is about: a release now runs the tests first.
        repo = Path(load()["devs"]["you"]["repo"])
        f = repo / "Makefile"
        text = f.read_text()
        if "deploy: migrate\n" not in text:
            sys.exit("The Makefile no longer has the deploy target: the sessions changed the file.")
        f.write_text(text.replace("deploy: migrate\n", "deploy: test migrate\n"))
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "Makefile: a release runs the tests first")
        git(repo, "push", "-q", "origin", "HEAD:main")
        print(git(repo, "log", "--oneline", "-2"))
    elif step == "recheck":
        # The teammate pulls the change; their next session start checks the code memory is anchored to.
        d = load()["devs"]["teammate"]
        git(d["repo"], "pull", "-q", "--ff-only")
        print(hook("teammate", "brief", stdin={"hook_event_name": "SessionStart", "source": "startup",
                                               "session_id": f"teammate-recheck-{int(time.time())}", "cwd": d["repo"]})[:3000])
        memories()
    elif step == "publish":
        for name, target in (("kept", "how-kept.png"), ("rechecked", "how-rechecked.png")):
            shutil.copyfile(OUT / "shots" / f"{name}.png", ROOT / "site" / target)
            print("site/" + target, "<-", f"out/shots/{name}.png")
    elif step == "memories":
        memories()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")

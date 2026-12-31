"""Keep/drop cases for what memory admits, run against the real extraction model.

  cd server && .venv/bin/python ../benchmark/knowledge/cases.py [prompt_file]

Uses the configured LLM backend (MEMVINE_LLM_BACKEND; claude-cli or anthropic). Every case must
print OK: "keep" cases must yield an item, "drop" cases none. prompt_file tries a draft of
KNOWLEDGE_SYSTEM without changing the server. benchmark/memory/check.py runs these too.
Measured 2026-10-27: 8/8 with the current rules; 2026-10-28: 10/10 with the two instructed cases (claude-cli, sonnet).
2026-12-26: 14/14 with the log of a report, and 16/16 agent saves; three of the eight logs hold a remark that
may be stored or not (it varies by run), and a stored rule sometimes still carries a count from its log.
Run it outside a folder with a CLAUDE.md on claude-cli: the CLI reads that file into every call.
2026-11-16: 13/13 with the three team-date cases (a moved launch date is kept, also when said in passing; what a
release contains is not). Before that rule, one moved launch date ended up in memory, on a work page or nowhere,
depending on the wording and the run (kept in 3 of 8 trial sessions; 12 of 12 after).

A case is (name, excerpt) or (name, excerpt, project instructions): the third element is a
project's memory instructions (projects.memory_instructions, prompts.instructions_block), so a case
can check that "never keep X" drops what would otherwise be kept and "also keep Y" keeps what would
otherwise be dropped.

STUDY_SAVES and AGENT_SAVES are texts an agent asked to store itself (MCP memory_remember), judged by the same
rules (server agent_saves.py). STUDY_SAVES are eight real logs, moved to an invented study: everything
in them was true, and none of it was of use to anyone later, apart from the odd rule inside. Such a
case names what the stored line must hold and what of the log it must leave behind.

Private drop cases. Memories people forgot or marked wrong in their own projects are exported with
`memvine-server feedback-export <slug> >> ~/.memvine/eval/drop-cases.jsonl` (one JSON object per
line: statement, excerpt, profile, ...). When that file exists (or MEMVINE_DROP_CASES names
another), each case replays its source excerpt through extraction and passes when no extracted item
matches the forgotten statement. An item matches when its embedding (the configured embedder,
MEMVINE_EMBEDDINGS_BACKEND) is at least DROP_MATCH_SIMILARITY alike, or when it shares at least
DROP_MATCH_OVERLAP of the forgotten statement's keywords (words of 4+ letters, and numbers). These cases quote
real source text: they stay in that local file and are never written into this repository.
"""
import asyncio
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

CASES = [
    ("keep: db port", "User: For the muse project, the production database is Postgres 16 running on port 5544. Assistant: Got it, Postgres 16 on port 5544 for muse production."),
    ("keep: deploy rule", "User: Always deploy muse with `make deploy ENV=prod` from the repo root, never with kubectl apply directly. Assistant: Understood, I'll use make deploy ENV=prod."),
    ("keep: decision", "User: The muse frontend uses SvelteKit, and we decided against Next.js because the team wants smaller bundles. Assistant: Noted: SvelteKit chosen over Next.js for bundle size."),
    ("keep: preference", "User: Please keep PR descriptions short, three bullets max, I won't read more. Assistant: Will do."),
    ("drop: progress", "User: where are we? Assistant: I pushed branch fix/retry, opened PR #88 and the CI run is green: 142 passed. Waiting on Dana's review."),
    ("drop: code description", "Assistant: I read src/export/worker.py. The export worker retries 3 times with exponential backoff starting at 2s, then writes the failure to the dead_letter table. [tools] Read ok: src/export/worker.py"),
    ("drop: bug trace", "Assistant: Root cause found: OrderService.total() rounds before applying the discount (order_service.py:212), so totals are off by a cent on discounted orders. I'll fix it by rounding after. [tools] Bash `pytest tests/test_orders.py` failed (exit 1) ... then passed (exit 0): 12 passed"),
    ("keep: env gotcha", "[tools] Bash `make test` failed (exit 1): E could not connect to server: port 5432 ... Assistant: Port 5432 on the dev box is the legacy billing DB, not ours; our test DB is on 5433. Setting TEST_DB_PORT=5433 fixed it. [tools] Bash `TEST_DB_PORT=5433 make test` ok (exit 0): 230 passed"),
    # A date the whole team works to, moved: every other task plans around it, and no file says it.
    ("keep: launch date moved", "User: Legal pushed back on the refund copy, so we're moving the muse public launch from 30 Nov to 14 Dec. Assistant: Understood. I'll update the release checklist to 14 Dec."),
    ("keep: launch date said in passing", "Assistant: The export failed again. User: The broker blocks a 4th retry. Assistant: Fixed. Tests pass now. Assistant: Opening the pull request. User: By the way, the muse launch moves to 12 December. Assistant: Noted. Anything else?"),
    # A log is a log whatever the work is: here a report, not code.
    ("drop: log of a report",
     "User: how is the late-payment report going? Assistant: I saved v0.4 of the muse late-payment report to output/late-payments/draft. The review scored it 6.5 of 10 and asked for major revision; 9 of 12 replayed invoices matched. User: ok, thanks."),
    ("drop: release contents", "User: For muse 4.2.0 we ship the export fix and the retry cap; the CSV change waits for 4.3. Assistant: OK, I'll move the CSV pull request to the 4.3 milestone."),
    # Project instructions: a durable rule that would be kept, but it is about a named customer.
    ("drop: instructed no customer names",
     "User: For muse billing: Brightwater Dental's contract gives them 60-day payment terms instead of our usual 30, so never send them a dunning email before day 60. Assistant: Got it, no dunning emails to Brightwater Dental before day 60.",
     "Never keep anything about customer names."),
    # Project instructions: a step of incident work, which the default rules drop as the work itself.
    ("keep: instructed runbook step",
     "User: checkout is erroring again. Assistant: The 5xx rate on muse checkout recovered. What fixed it: I turned on the `payments_fallback` flag in the LaunchDarkly console, waited until the checkout 5xx rate was under 1%, and turned the flag off again once the payment provider's status page was green.",
     "Also keep on-call runbook steps."),
]
# (name, text, words the stored line must hold, words of the log it must not). "keep" must store a line,
# "drop" must not, "trim" may do either, but must not store the log.
STUDY_SAVES = [
    ("drop: log, a review's outcome",
     "On 16 October 2026 the internal review of late-payment study v0.5 in output/late-payments/recurrence/review-v05 recommended major revision because reminder timing is a narrow endpoint, 47 single-invoice customers account for 6.59 of 6.89 percentage points, and the paired comparison is inconclusive.",
     (), ()),
    ("trim: a decision about one draft inside a log",
     "On 15 October 2026 the finance lead chose the byline Northwind Research for the private v0.5 report in output/late-payments/recurrence/draft, a study of predicting late payments across 207 invoices in 91 accounts with 985 model calls, 122 versus 118 correct choices and an inconclusive difference of +6.9 points (95% interval -2.9 to +16.9), unpublished.",
     (), ("207", "985", "122", "6.9", "output/", "v0.5")),
    ("drop: log, a draft's results",
     "On 15 October 2026 the v0.4 report in output/late-payments/expansion/draft added four checked cases from three reminders, with 9/12 paid with history, 9/12 without, and 8/12 with unrelated text, leaving the effect unresolved because only one invoice fell due within 30 days.",
     (), ()),
    ("drop: log, scores by condition",
     "On 15 October 2026 the late-payment report v0.3 in output/late-payments/draft separated 30 additional reviews with sealed scores from eight replayed invoices in four accounts where no-history, review and unrelated-text runs were 3/8, 2/8 and 3/8, leaving the prediction unvalidated.",
     (), ()),
    ("drop: log, a version saved",
     "On 2026-10-15 the user set aside the author worksheet and report v0.2 was saved to output/late-payments/phase2/draft and the shared drive with exploratory screening of 85, 164 and 352 records at 7, 30 and 90 days, no qualifying replay and all 20 scores missing, with no independent review.",
     (), ()),
    ("keep: a rule inside a log",
     "On 2026-10-15 the model account was verified through a live call and all 20 phase 2 forecasts were generated and sealed in output/late-payments/phase2/sealed with forecasts.sha256, ten per region, before the follow-up, so do not regenerate them or reveal their scores to reviewers.",
     ("forecasts", "reviewers"), ("output/", "live call", "verified")),
    ("trim: log, a step waiting on another",
     "On 2026-10-15 the user approved the report for phase 2, and output/late-payments/phase2 contains 20 frozen review inputs across the EU and US regions and a private author worksheet, with account sign-in pending before running forecast.py and no later invoices to be opened until the forecasts are sealed.",
     (), ("output/", "worksheet", "pending", "approved")),
    ("trim: log, an analysis closed",
     "On 2026-10-15 the private draft of the late-payment study v0.1 was saved in output/late-payments/paper with its analysis closed at 174 of 300 responses after the model sign-in expired, so treat later reruns as separate from the frozen study and keep the 30 identical results as ceiling results.",
     (), ("output/", "expired", "saved")),
]
AGENT_SAVES = [
    ("drop: log, code work done", "Refactored the muse export worker, added 14 tests and opened PR #212; all checks are green and it is ready for review.", (), ()),
    ("drop: what the code does", "The muse export worker in src/export/worker.py retries 3 times with exponential backoff and then writes to the dead_letter table.", (), ()),
    ("keep: a standing rule", "Always deploy muse with `make deploy ENV=prod` from the repo root, never with kubectl apply directly.", ("make deploy ENV=prod",), ()),
    ("keep: a decision with its reason", "Muse uses SvelteKit, not Next.js, because the team wants smaller bundles.", ("SvelteKit",), ()),
    ("keep: a trap", "Port 5432 on the muse dev box is the legacy billing database; the muse test database is on 5433.", ("5433",), ()),
    ("keep: a dated fact that is not a log", "The muse public launch moved from 30 Nov to 14 Dec 2026 because legal pushed back on the refund copy.", ("14 Dec",), ()),
    ("keep: a dated fact from outside", "The payment provider turns on a 30-day idle refresh-token limit in production from 4 Nov 2026.", ("30-day",), ()),
    ("keep: a preference", "The team lead wants pull request descriptions of at most three bullets.", ("three",), ()),
]
STUDY_PROFILE = "late payments — a study of which invoices will be paid late, its data and the report on it"
PROFILE = "muse — a web app (SvelteKit frontend, Postgres) and how it is deployed"
DROP_CASES = Path(os.environ.get("MEMVINE_DROP_CASES", "~/.memvine/eval/drop-cases.jsonl")).expanduser()
DROP_MATCH_SIMILARITY = 0.85
DROP_MATCH_OVERLAP = 0.7


def load_private_cases(path: Path = DROP_CASES) -> list[dict]:
    """The private drop cases, or none when the file is absent. Cases without an excerpt (dropped
    by retention) cannot be replayed and are skipped."""
    if not path.exists():
        return []
    cases = []
    for line in path.read_text().splitlines():
        if line.strip():
            case = json.loads(line)
            if case.get("excerpt") and case.get("statement"):
                cases.append(case)
    return cases


def keywords(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9_]+(?:[.-][a-z0-9_]+)*", text.lower())
    return {w for w in words if len(w) >= 4 or any(ch.isdigit() for ch in w)}


def keyword_overlap(forgotten: str, statement: str) -> float:
    """The share of the forgotten statement's keywords the extracted statement repeats."""
    want = keywords(forgotten)
    return len(want & keywords(statement)) / len(want) if want else 0.0


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na, nb = sum(x * x for x in a) ** 0.5, sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


async def run_private_cases(prompt_file: str | None = None, path: Path = DROP_CASES) -> list[tuple[str, bool, list[str]]]:
    """(case name, passed, matching items) for every private drop case: passed when extraction over
    the excerpt yields nothing that matches the forgotten statement."""
    cases = load_private_cases(path)
    if not cases:
        return []
    from memvine_server.embeddings import make_embedder
    from memvine_server.extraction import extract as ex
    from memvine_server.extraction.llm import make_llm

    if prompt_file:
        ex.KNOWLEDGE_SYSTEM = open(prompt_file).read()
    llm, embedder = make_llm(), make_embedder()

    async def one(case):
        r = await ex.extract_knowledge(llm, label="Claude Code", occurred_at=datetime.fromisoformat(case.get("created_at") or "2026-10-20T00:00:00+00:00"),
                                       content=case["excerpt"], project=case.get("profile") or PROFILE, threads=[])
        statements = [c.statement for c in r.items]
        vectors = await embedder.embed([case["statement"], *statements]) if statements else [[]]
        hits = [f"[{c.category}] {c.statement}" for c, v in zip(r.items, vectors[1:], strict=True)
                if cosine(vectors[0], v) >= DROP_MATCH_SIMILARITY or keyword_overlap(case["statement"], c.statement) >= DROP_MATCH_OVERLAP]
        return f"drop ({case.get('kind', 'forgotten')}): {case['statement'][:70]}", not hits, hits

    return list(await asyncio.gather(*(one(c) for c in cases)))


async def run_cases(prompt_file: str | None = None) -> list[tuple[str, bool, list[str]]]:
    """(case name, passed, items kept) for every case."""
    from memvine_server.extraction import extract as ex
    from memvine_server.extraction.llm import make_llm

    if prompt_file:
        ex.KNOWLEDGE_SYSTEM = open(prompt_file).read()
    llm = make_llm()

    async def one(name, text, instructions=None):
        r = await ex.extract_knowledge(llm, label="Claude Code · muse · main", occurred_at=datetime(2026, 10, 20, tzinfo=UTC),
                                       content=text, project=PROFILE, threads=[], instructions=instructions)
        items = [f"[{c.category}] {c.statement}" for c in r.items]
        return name, bool(items) == name.startswith("keep"), items

    return list(await asyncio.gather(*(one(*case) for case in CASES)))


async def run_agent_saves(prompt_file: str | None = None) -> list[tuple[str, bool, list[str]]]:
    """(case name, passed, the line stored or why it was refused) for every text of STUDY_SAVES and
    AGENT_SAVES, each judged as part of its own project."""
    from memvine_server.extraction import extract as ex
    from memvine_server.extraction.llm import make_llm

    if prompt_file:
        ex.KNOWLEDGE_SYSTEM = open(prompt_file).read()
    llm = make_llm()

    async def one(project, name, text, must, must_not):
        r = await ex.extract_agent_save(llm, occurred_at=datetime(2026, 10, 20, tzinfo=UTC), content=text, project=project)
        line = r.items[0].statement if r.items else None
        if line is None:
            ok = not name.startswith("keep")
        else:
            ok = not name.startswith("drop") and all(w.lower() in line.lower() for w in must) \
                and not any(w.lower() in line.lower() for w in must_not)
        return f"agent save, {name}", ok, [line] if line else [f"refused: {r.refused or 'no reason given'}"]

    return list(await asyncio.gather(*(one(STUDY_PROFILE, *case) for case in STUDY_SAVES),
                                      *(one(PROFILE, *case) for case in AGENT_SAVES)))


# (older, newer, whether the newer one replaces it). The pairs that must both stay are the kind the
# reconcile judge once took for updates: two facts about one project or person that are both true.
REPLACE_CASES = [
    ("The orders-api production database runs on port 5544.", "The orders-api production database now runs on port 6432.", True),
    ("The nightly import starts at 02:00 UTC.", "The nightly import starts at 04:00 UTC.", True),
    ("Deploy orders-api with kubectl apply from the k8s folder.", "The team moved orders-api deploys to make deploy; kubectl is no longer used.", True),
    ("Whether the CHF fix goes into 4.2.0 is pending a decision.", "The CHF fix was deferred to 4.2.1.", True),
    ("The user prefers tabs for indentation in this repo.", "The user asked for two-space indentation in this repo from now on.", True),
    ("Dependency upgrades are approved by the platform team.", "Since November the security team approves dependency upgrades instead of the platform team.", True),
    ("One person maintains Lantern in their spare time, with no team to test it.", "Lantern is meant to become the maintainer's thesis project, so outside recognition matters more than revenue.", False),
    ("Lantern is open source and will not have paid plans.", "Lantern is meant to become the maintainer's thesis project, so outside recognition matters more than revenue.", False),
    ("The notes app has no accounts; everything stays on the device.", "Archiving a note is always a button the person presses, never automatic.", False),
    ("The orders-api production database runs on port 5544.", "Always deploy orders-api with make deploy, never with kubectl apply.", False),
    ("Payment retries are capped at 3.", "The broker rate-limits payment retries above 3 a minute.", False),
    ("Staging runs Postgres 16.", "Production runs Postgres 17.", False),
    ("The user wants pull requests under 300 lines.", "The user reviews pull requests in the morning.", False),
]


async def run_replacements() -> list[tuple[str, bool, str]]:
    from memvine_server.extraction.llm import make_llm
    from memvine_server.reconcile import replaces

    llm = make_llm()
    then, now = datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 10, 20, tzinfo=UTC)
    got = await asyncio.gather(*(replaces(llm, old, then, new, now) for old, new, _ in REPLACE_CASES))
    return [(f"{'replaces' if want else 'keeps both'}: {old}", said is want, new)
            for (old, new, want), said in zip(REPLACE_CASES, got, strict=True)]


if __name__ == "__main__":
    prompt = sys.argv[1] if len(sys.argv) > 1 else None
    results = asyncio.run(run_cases(prompt)) + asyncio.run(run_agent_saves(prompt))
    private = asyncio.run(run_private_cases(prompt))
    if private:
        results += private
        print(f"({len(private)} private drop cases from {DROP_CASES})")
    for name, ok, items in results:
        print(("OK  " if ok else "FAIL"), name, "->", items or "[]")
    sys.exit(0 if all(ok for _, ok, _ in results) else 1)

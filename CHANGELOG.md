# Changelog

The memory service: server, console, plugins and client libraries. (The earlier git-native CLI has
its own changelog in `legacy/cli/`.)

## Unreleased

**Added**
- `deploy/quickstart.sh`: from a fresh clone to a running Memvine with one command and no file to
  edit. It generates the secrets, starts the stack, and runs the new `memvine-server quickstart`,
  which creates an organization, a project holding the sample memory and an empty project of your
  own, shows one recall from the sample, and prints the command that connects an agent. A model
  key is asked for once and can be skipped: the sample needs none.
- Console: `MEMVINE_SANDBOX=1` (with no `MEMVINE_API_URL`) runs it as a public sandbox, for
  looking around without installing anything. It holds the sample project, is read-only, needs no
  sign-in, server or database, and says on every page what it is (`console/README.md`).
- A server with no model key holds a session's job until it has one. The job used to fail three
  times and stay failed; the log now says that the key is missing.

**Fixed**
- Anthropic backend: a request leaves the model room to think on top of the room its answer needs.
  Thinking counts toward `max_tokens`, so a short cap was spent before the answer began: on the
  hosted service recall lost about half of the fast model's picks that way and similarity decided
  instead. The reconcile judge could fail the same way without a sign; it now says so in the log.
- Recall without the model's pick (late, or no usable answer) serves no memory below the relevance
  threshold. A pending message or the branch's page that made the question a hit used to bring the
  closest memories with it, relevant or not.
- A pending message shares a word with the question only when one of its words starts with it:
  "port" is no longer found in "report".
- Claude Code and Codex plugins (0.8.2): a session with more than 500 unsent turns is sent in
  several requests. It was refused whole, and so was every later attempt, so the session stopped
  reaching memory.
- The server refuses a database that is not UTF8 and says why, instead of reporting changed
  migrations. `scripts/dev-setup.sh` creates its cluster as UTF-8 and works when run as root.

- A newer memory replaces an older one only when both cannot be true. One verdict used to be enough,
  and two true facts about the same project could retire each other ("one person maintains it"
  replaced by "it is their thesis project"). A second check now has to name the question both
  memories answer and quote each one's answer to it; without them both memories stay.
- `npx memvine` checks its three ports before it makes anything. One that is taken is replaced by the
  next free one, said on screen and kept for later runs (`ports.json`); a database made on another
  port moves with it. It also notices a program that listens on every address, such as another Next.js app.
- A server with no model says so before a person asks or adds, in place of "the model could not be
  reached": the memories found come first, and a memory can be written by hand. The example
  questions show only where the sample they are about is loaded.

**Changed**
- What an agent saves on its own (MCP `memory_remember`) passes the same rules as what Memvine
  learns from sessions. A log of its work is refused and the agent is told why; a rule inside a log
  is stored without the log. These memories are marked as saved by an agent (`origin: agent`), no
  longer as a person's, and wait for review. What a person writes in the console is stored as before.
- The rules name logs outright: what was done, reviewed or scored, in which version, and where its
  files are is never memory, whatever kind of work it is.
- The memory check starts its server in an empty folder. The Claude CLI reads the `CLAUDE.md` of the
  folder it starts in, and this repository's own had been changing the results.
- The memory check waits for the model's pick on every recall (on the Claude CLI it never arrived
  within the server's three seconds, so similarity had been deciding) and checks two more things:
  a question about the project that memory cannot answer abstains, and the briefing was picked by
  the model.

## 0.1.0 (first public release)

**Memory**
- Two modes, chosen per project. `coding` keeps only what passes three tests (an agent on another
  task would act differently, the code cannot tell it, it stays true). `conversation` stores the
  conversation whole, searches it word for word, and keeps a small profile of the person.
- Each memory keeps its source: the quoted words, who said them and when.
- Memories about code are tied to the files they name and are marked as possibly outdated when
  those files change.
- A newer value replaces an older one and keeps the old one as history; two that disagree are both
  shown until someone settles it.
- Recall gives an agent a short briefing for its task, with standing rules always on, and says
  nothing when the question is unrelated.

**Teams**
- Each person's sessions go to a project only they can open. A team space holds only the memories
  people chose to share, and every agent on the team is briefed from both.
- Review in the console (keep, wrong, forget); forgotten memories are never learned again.
- A forgotten password is reset with a one-time link: an owner or admin makes it in Settings, or
  the server's operator with `memvine-server reset-link` (also for a locked-out owner).

**Agents**
- Claude Code plugin (0.8.1) and Codex plugin, each installed from its marketplace.
- An MCP endpoint for any MCP client, a REST API, and TypeScript and Python libraries.

**Running it**
- Self-host with Docker: Postgres with pgvector, the API and the console (`deploy/README.md`).
- Anthropic models by default; any OpenAI-compatible server can be used, unmeasured.

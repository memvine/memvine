# memvine

Memvine on your machine in one step: team memory for coding agents.

```bash
npx memvine
```

It asks which model Memvine should use, starts the server, the console and their database, makes
a workspace named after you with a project of your own, and connects the agents you choose (Claude
Code, Codex) to it, so the next session you start is remembered. The console opens in your browser
signed in; you never paste a key. You need Node 18 or later, on macOS
(Apple silicon or Intel, 13 or later) or Linux (x64 or arm64, glibc 2.35 or later: Ubuntu 22.04,
Debian 12 and newer).

Nothing is installed system-wide and nothing asks for your password. Postgres with pgvector comes
in a package for your platform; the server's Python and the embedding model that search uses
(about 65 MB) are fetched on the first run; the console is prebuilt. Everything Memvine keeps or
fetches is in `~/.memvine/local`.

The first run adds the `memvine` command (a launcher in `~/.local/bin`), so each of these also works
without `npx`:

| Command | |
|---|---|
| `npx memvine` | set up and start (after a restart, too) |
| `npx memvine model` | choose the model again |
| `npx memvine connect` | connect your agents (Claude Code, Codex) to your project |
| `npx memvine open` | open the console, signed in |
| `npx memvine status` | what is running, and where |
| `npx memvine stop` | stop Memvine; your memory stays |

If port 3000, 8400 or 54329 is taken, Memvine uses the next free one and tells you
(`npx memvine status` shows them). It takes about 800 MB of disk.

The model: your Claude subscription (through the Claude Code you are signed in to), an Anthropic
API key, an OpenAI API key or an OpenRouter API key. The text of your sessions is sent to that model
and nowhere else; search runs on your machine.

A server for a team, with Docker: https://github.com/memvine/memvine/tree/main/deploy

Earlier versions of this package (0.3 and before) were the git-native Memvine CLI, now in
`legacy/cli` of the repository.

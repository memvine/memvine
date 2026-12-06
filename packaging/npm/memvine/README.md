# memvine

Memvine on your machine in one step: team memory for coding agents.

```bash
npx memvine
```

It asks which model Memvine should use, then starts the server, the console and their database,
and prints the command that connects Claude Code or Codex. You need Node 18 or later, on macOS
(Apple silicon or Intel, 13 or later) or Linux (x64 or arm64, glibc 2.35 or later: Ubuntu 22.04,
Debian 12 and newer).

Nothing is installed system-wide and nothing asks for your password. Postgres with pgvector comes
in a package for your platform; the server's Python is fetched by uv on the first run; the console
is prebuilt. Everything Memvine keeps is in `~/.memvine/local`.

| Command | |
|---|---|
| `npx memvine` | set up and start (after a restart, too) |
| `npx memvine model` | choose the model again |
| `npx memvine status` | what is running, and where |
| `npx memvine stop` | stop Memvine; your memory stays |

The model: your Claude subscription (through the Claude Code you are signed in to), an Anthropic
API key, an OpenAI API key or an OpenRouter API key. Model calls are the only thing that leaves
your machine; embeddings run locally.

A server for a team, with Docker: https://github.com/memvine/memvine/tree/main/deploy

Earlier versions of this package (0.3 and before) were the git-native Memvine CLI, now in
`legacy/cli` of the repository.

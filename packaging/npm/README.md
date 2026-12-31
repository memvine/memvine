# The `npx memvine` packages

`npx memvine` sets up and starts Memvine on one machine with nothing else installed but Node. It
is five npm packages:

| Package | What it holds | Built by |
|---|---|---|
| `memvine` | the CLI (`memvine/bin/memvine.mjs`), the server as a wheel with its locked requirements, the console prebuilt (Next.js standalone), the agent plugins' two scripts (`agents/`) | `build.sh` |
| `memvine-runtime-darwin-arm64`, `-darwin-x64`, `-linux-x64`, `-linux-arm64` | Postgres with pgvector and pgcrypto (OpenSSL linked in statically), and uv | `runtime/build.sh <platform>` |

`memvine` lists the four runtimes as optional dependencies; npm installs only the one whose `os`
and `cpu` match the machine. On first run the CLI copies this version's files to
`~/.memvine/local/app/<version>` (so they outlive npm's cache), has uv fetch Python 3.12 and install
the server into a virtualenv there, creates the database, asks for the model, and starts the server
and the console. The server's first start downloads the embedding model that search uses (about
65 MB) into `~/.memvine/local/models`. Nothing goes outside `~/.memvine/local`: not uv's cache, not
the embedding model (which would otherwise go to the system's temp folder and be fetched again
whenever the system empties it).

The first run also keeps a copy of the CLI in `~/.memvine/local/app/<version>/cli` and writes
`~/.local/bin/memvine` to start it, so `memvine status` works without npx (npm's cache, where npx
ran it from, is emptied without notice). Only the install in the usual folder takes the name; a
file of that name it did not write is left alone; `MEMVINE_NO_COMMAND=1` skips it.

The three ports (database 54329, server 8400, console 3000) are checked before anything is made. One
that another program has is replaced by the next free one, and the choice is kept in
`~/.memvine/local/ports.json`. `MEMVINE_PG_PORT`, `MEMVINE_API_PORT` and `MEMVINE_CONSOLE_PORT` choose
one by name; a named port that is taken stops the run instead of moving. So does the server's port
once the workspace exists, because agents keep its address: move it with `npx memvine connect --replace`.

Nobody pastes a key. The keys setup makes are kept in `~/.memvine/local/setup.json` (mode 600) and
never printed. To open the console the CLI writes a one-use code beside it (`signin.json`, good
for ten minutes) and opens `/local-signin?code=...`; the console, started with
`MEMVINE_LOCAL_SIGNIN` naming that file, checks the code, sets the sign-in cookie and removes the
file (`console/app/local-signin/route.ts`). Nothing but this CLI sets that variable, so on a team's
server or the hosted one the address only leads to the sign-in page.

The one thing it does outside that folder is connect the agents the person chooses, on the first
run or with `npx memvine connect`: it saves the connection in `~/.memvine/config.json` (the file the
plugins read), installs the Claude Code plugin with `claude plugin install`, and runs the Codex
installer shipped in `agents/`, which edits `~/.codex`. It asks first, connects nothing when there
is no terminal to ask in, and leaves a machine-wide connection to another server alone. To test
it, give the run a `HOME` of its own (and `CLAUDE_CONFIG_DIR`, `CODEX_HOME` inside it), or it
changes your own agents' settings.

## Building

```bash
packaging/npm/build.sh                       # server wheel + console, into packaging/npm/memvine
packaging/npm/runtime/build.sh darwin-arm64  # on an Apple silicon Mac
packaging/npm/runtime/build.sh darwin-x64    # same Mac, cross-compiled (needs Rosetta)
packaging/npm/runtime/build.sh linux-arm64   # in Docker
packaging/npm/runtime/build.sh linux-x64     # in Docker (emulated on Apple silicon: slow)
```

The runtimes land in `packaging/npm/out/`. The CLI can reuse an existing runtime release.
For a CLI-only release keep the four runtime pins unchanged. Check that each pinned version
exists on npm. For a new runtime, set `VERSION` when building and update the four pins in
`memvine/package.json` to that version.

The packages are public and a published version cannot be taken back, so nothing in one may name
the machine that built it. Next.js writes the absolute path of the folder it builds in all through
its output, so `build.sh` builds the console from a copy in `/tmp/memvine-build`
(`MEMVINE_BUILD_DIR`). Both build scripts end with `check-clean.sh`, which fails the build if a
package holds the builder's home folder, the repository's folder, the user name or the host name.

Linux runtimes are built on Ubuntu 22.04, so they need glibc 2.35 or later. Mac runtimes target
macOS 13 and later.

## Experimental Codex model

For an isolated development install, sign in to Codex with ChatGPT, then run
`MEMVINE_EXPERIMENTAL_CODEX=1 memvine model` and pick 6. This selects the model that
processes sessions on this server. It is separate from connecting the Codex plugin.
Session text and queued work go to OpenAI under your account. Switch back with `memvine model`.

## Testing without publishing

Run a local registry (Verdaccio), publish the five packages to it, and run
`npm_config_registry=http://localhost:4873/ npx --yes memvine@<version>` with `MEMVINE_LOCAL_DIR`
and the `MEMVINE_*_PORT` variables pointing somewhere unused. Point npm at the local registry with
its own config file (`npm_config_userconfig`), so a token in `~/.npmrc` can never publish for real.
A machine with the old `memvine` CLI installed globally runs that one for a bare `npx memvine`;
name the version.

## Publishing

Only the maintainer publishes, by hand. If the four pinned runtimes are already on npm,
publish only the exact CLI tarball that passed the local installation test. If a runtime
changed, check and publish the new runtimes first.

From the repository root, prepare and inspect the CLI without publishing it.

```bash
packaging/npm/build.sh
(cd packaging/npm/memvine && npm pack)
version=$(node -p "require('./packaging/npm/memvine/package.json').version")
npm publish --dry-run "./packaging/npm/memvine/memvine-$version.tgz"
```

Install that tarball with npm in an empty test
directory and run its local binary with an isolated home. Keep the tested archive and
its SHA-256 checksum for the maintainer.

`memvine` 0.3 and earlier on npm are the old git-native CLI (`legacy/cli`); 0.4 replaces it.

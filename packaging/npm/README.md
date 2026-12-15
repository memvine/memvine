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

The runtimes land in `packaging/npm/out/`. All five packages carry the version in
`memvine/package.json`; bump it there (and in `optionalDependencies`) before building a release.

The packages are public and a published version cannot be taken back, so nothing in one may name
the machine that built it. Next.js writes the absolute path of the folder it builds in all through
its output, so `build.sh` builds the console from a copy in `/tmp/memvine-build`
(`MEMVINE_BUILD_DIR`). Both build scripts end with `check-clean.sh`, which fails the build if a
package holds the builder's home folder, the repository's folder, the user name or the host name.

Linux runtimes are built on Ubuntu 22.04, so they need glibc 2.35 or later. Mac runtimes target
macOS 13 and later.

## Testing without publishing

Run a local registry (Verdaccio), publish the five packages to it, and run
`npm_config_registry=http://localhost:4873/ npx --yes memvine@<version>` with `MEMVINE_LOCAL_DIR`
and the `MEMVINE_*_PORT` variables pointing somewhere unused. Point npm at the local registry with
its own config file (`npm_config_userconfig`), so a token in `~/.npmrc` can never publish for real.
A machine with the old `memvine` CLI installed globally runs that one for a bare `npx memvine`;
name the version.

## Publishing

Only the maintainer publishes, by hand. Runtimes first, then `memvine`, so its optional
dependencies exist when people install it:

```bash
packaging/npm/check-clean.sh packaging/npm/memvine packaging/npm/out/memvine-runtime-*
for p in packaging/npm/out/memvine-runtime-*; do (cd "$p" && npm publish); done
cd packaging/npm/memvine && npm publish
```

`memvine` 0.3 and earlier on npm are the old git-native CLI (`legacy/cli`); 0.4 replaces it.

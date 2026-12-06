# The `npx memvine` packages

`npx memvine` sets up and starts Memvine on one machine with nothing else installed but Node. It
is five npm packages:

| Package | What it holds | Built by |
|---|---|---|
| `memvine` | the CLI (`memvine/bin/memvine.mjs`), the server as a wheel with its locked requirements, the console prebuilt (Next.js standalone) | `build.sh` |
| `memvine-runtime-darwin-arm64`, `-darwin-x64`, `-linux-x64`, `-linux-arm64` | Postgres with pgvector and pgcrypto (OpenSSL linked in statically), and uv | `runtime/build.sh <platform>` |

`memvine` lists the four runtimes as optional dependencies; npm installs only the one whose `os`
and `cpu` match the machine. On first run the CLI copies this version's files to
`~/.memvine/local/app/<version>` (so they outlive npm's cache), has uv fetch Python 3.12 and install
the server into a virtualenv there, creates the database, asks for the model, and starts the server
and the console. Nothing goes outside `~/.memvine/local`.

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
for p in packaging/npm/out/memvine-runtime-*; do (cd "$p" && npm publish); done
cd packaging/npm/memvine && npm publish
```

`memvine` 0.3 and earlier on npm are the old git-native CLI (`legacy/cli`); 0.4 replaces it.

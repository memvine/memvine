#!/bin/sh
# From a fresh clone to a Memvine you can try: one command, no file to edit.
#
#   ./deploy/quickstart.sh
#
# It writes deploy/.env with generated secrets (asking once for a model key, which you can skip),
# starts the stack with Docker, and sets up an organization, a project holding a sample memory and
# an empty project of your own. What it prints (the addresses, the keys, the command that connects
# an agent) is also kept in deploy/quickstart.txt. Running it again starts the stack and shows that
# file: nothing is created twice. deploy/README.md has the same steps by hand.
set -eu
cd "$(dirname "$0")"

say() { printf '%s\n' "$*"; }
die() { printf 'quickstart: %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 || die "Docker is needed: https://docs.docker.com/get-docker/"
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is needed (the 'docker compose' command)."
docker info >/dev/null 2>&1 || die "Docker is installed but not running. Start it and run this again."

secret() {    # 48 hex characters
  if command -v openssl >/dev/null 2>&1; then openssl rand -hex 24
  else od -An -N24 -tx1 /dev/urandom | tr -d ' \n'
  fi
}

if [ ! -f .env ]; then
  model_key=""
  if [ -t 0 ]; then
    say "Memvine uses a model to turn a session into memory (Anthropic's by default)."
    say "Paste an Anthropic API key, or press Enter to try the sample memory first."
    printf 'ANTHROPIC_API_KEY (what you type is hidden): '
    trap 'stty echo 2>/dev/null || true' EXIT INT TERM
    stty -echo 2>/dev/null || true
    IFS= read -r model_key || true
    stty echo 2>/dev/null || true
    trap - EXIT INT TERM
    printf '\n'
  fi
  (
    umask 077
    {
      say "# Written by deploy/quickstart.sh. Never commit this file. Every setting: .env.example."
      say "POSTGRES_PASSWORD=$(secret)"
      say "MEMVINE_OPERATOR_KEY=mv_mk_$(secret)"
      say "ANTHROPIC_API_KEY=$model_key"
    } > .env
  )
  say "Wrote deploy/.env with new secrets."
fi

# A port set in the shell wins, then one in .env, then the default (as Docker Compose reads them).
setting() { sed -n "s/^$1=//p" .env | tail -1; }
api_port=${MEMVINE_API_PORT:-$(setting MEMVINE_API_PORT)}
console_port=${MEMVINE_CONSOLE_PORT:-$(setting MEMVINE_CONSOLE_PORT)}
api_url="http://localhost:${api_port:-8400}"
console_url="http://localhost:${console_port:-3000}"

say "Starting Memvine. The first run builds its images, which takes a few minutes."
docker compose up -d --build --wait

if [ -f quickstart.txt ]; then
  say ""
  cat quickstart.txt
  exit 0
fi

set +e
out=$(docker compose exec -T api memvine-server quickstart --api-url "$api_url" --console-url "$console_url")
code=$?
set -e
[ "$code" -eq 0 ] || exit "$code"    # the command has said why, on standard error

( umask 077; printf '%s\n' "$out" > quickstart.txt )
say ""
say "$out"
say ""
say "This is kept in deploy/quickstart.txt (it holds keys: keep it private). Stop Memvine with"
say "\`docker compose down\` in deploy/; your data stays in its volume."

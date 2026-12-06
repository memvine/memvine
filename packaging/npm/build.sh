#!/bin/sh
# Fills the memvine npm package with what it ships prebuilt: the server (a wheel and its locked
# requirements) and the console (a Next.js standalone build). The Postgres/pgvector/uv runtimes
# are separate packages, one per platform: runtime/build.sh.
#
#   packaging/npm/build.sh          then: cd packaging/npm/memvine && npm pack
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
PKG=$HERE/memvine

echo "== Server"
rm -rf "$PKG/server" && mkdir -p "$PKG/server"
uv build -q --wheel "$ROOT/server" -o "$PKG/server"
cp "$ROOT/server/requirements.lock" "$PKG/server/requirements.txt"
rm -f "$PKG/server/.gitignore"   # uv writes one (`*`), which would keep the wheel out of the package

echo "== Console"
# Built for http://localhost: no Strict-Transport-Security header, which a browser would then
# apply to every localhost port.
(cd "$ROOT/console" && npm ci --silent --no-audit --no-fund \
  && MEMVINE_STANDALONE=1 MEMVINE_INSECURE_COOKIES=1 npx next build >/dev/null)
rm -rf "$PKG/console"
cp -R "$ROOT/console/.next/standalone" "$PKG/console"
mkdir -p "$PKG/console/.next"
cp -R "$ROOT/console/.next/static" "$PKG/console/.next/static"
[ ! -d "$ROOT/console/public" ] || cp -R "$ROOT/console/public" "$PKG/console/public"
# Image resizing (sharp) is not used and is native to the build machine; TypeScript was only for
# the build. What is left is plain JavaScript, the same on every platform.
rm -rf "$PKG/console/node_modules/sharp" "$PKG/console/node_modules/@img" "$PKG/console/node_modules/typescript"
if find "$PKG/console/node_modules" -name '*.node' | grep -q .; then
  echo "the console still has a native module; it would not run on other platforms" >&2; exit 1
fi
# npm drops any directory named node_modules from a package; ship it under another name, and the
# CLI renames it back when it copies the console out on first run.
mv "$PKG/console/node_modules" "$PKG/console/_modules"

cp "$ROOT/LICENSE" "$PKG/LICENSE"
echo "Package contents: $(du -sh "$PKG" | cut -f1)"

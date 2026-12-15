#!/bin/sh
# Builds one platform's runtime package for `npx memvine`: Postgres with pgvector and pgcrypto
# (OpenSSL linked in statically), and uv (which brings the server's Python). Everything is relocatable, so npm can unpack it anywhere.
#
#   packaging/npm/runtime/build.sh darwin-arm64     on a Mac with that CPU
#   packaging/npm/runtime/build.sh linux-x64        in Docker (Ubuntu 22.04, glibc 2.35)
#   packaging/npm/runtime/build.sh linux-arm64      in Docker
#
# Output: packaging/npm/out/memvine-runtime-<platform>/ (a package directory, ready for npm pack).
# Sources are downloaded from postgresql.org and GitHub (OpenSSL, pgvector, uv) and checked:
# Postgres, OpenSSL and uv against their published SHA-256, pgvector against the hash pinned below.
set -eu
PG_VERSION=18.7
PGVECTOR_VERSION=0.8.7
UV_VERSION=0.13.13
OPENSSL_VERSION=3.5.10
PGVECTOR_SHA256=cac0b10c360f05b2d521200105ba3697e773d4cd3731f5a915a7e37ebe0bea85

HERE=$(cd "$(dirname "$0")" && pwd)
OUT_ROOT=$(cd "$HERE/.." && pwd)/out
target=${1:?usage: build.sh darwin-arm64|darwin-x64|linux-x64|linux-arm64}
pkg=memvine-runtime-$target
out=$OUT_ROOT/$pkg
version=${VERSION:-$(node -p "require('$HERE/../memvine/package.json').version")}

case "$target" in
  darwin-arm64) uv_triple=aarch64-apple-darwin; ssl_target=darwin64-arm64-cc ;;
  darwin-x64)   uv_triple=x86_64-apple-darwin; ssl_target=darwin64-x86_64-cc ;;
  linux-x64)    uv_triple=x86_64-unknown-linux-musl; ssl_target=linux-x86_64; docker_platform=linux/amd64 ;;
  linux-arm64)  uv_triple=aarch64-unknown-linux-musl; ssl_target=linux-aarch64; docker_platform=linux/arm64 ;;
  *) echo "unknown platform $target" >&2; exit 1 ;;
esac

# Linux builds run in Ubuntu 22.04, so the binaries work on any glibc from 2.35 on (Ubuntu 22.04+, Debian 12+).
# Where Docker runs arm64 (Apple silicon), the x64 build is cross-compiled in an arm64 container:
# compilers crash under x86 emulation.
if [ "${target%%-*}" = linux ] && [ "${MEMVINE_IN_BUILDER:-}" != 1 ]; then
  mkdir -p "$OUT_ROOT"
  cross=""; cross_pkgs=""
  if [ "$target" = linux-x64 ] && [ "$(docker info --format '{{.Architecture}}')" = aarch64 ]; then
    docker_platform=linux/arm64; cross=x86_64-linux-gnu; cross_pkgs="gcc-x86-64-linux-gnu libc6-dev-amd64-cross"
  fi
  exec docker run --rm --platform "$docker_platform" \
    -v "$HERE/..:/work" -w /work -e MEMVINE_IN_BUILDER=1 -e MEMVINE_CROSS="$cross" -e JOBS="${JOBS:-}" -e VERSION="$version" -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
    ubuntu:22.04 sh -c '
      apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends build-essential curl ca-certificates patchelf xz-utils bzip2 bison flex '"$cross_pkgs"' >/dev/null &&
      runtime/build.sh '"$target"' && chown -R "$HOST_UID:$HOST_GID" out'
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
stage=$work/stage   # installed here, then copied into the package
fetch() { curl -fsSL --retry 3 -o "$2" "$1"; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
verify() { [ "$(sha256 "$1")" = "$2" ] || { echo "checksum mismatch for $1" >&2; exit 1; }; }
# Macs: runs on macOS 13 and later, whatever this Mac runs. An Intel build on Apple silicon is
# cross-compiled (its configure tests run under Rosetta).
host_flag=""
if [ "${target%%-*}" = darwin ]; then
  export MACOSX_DEPLOYMENT_TARGET=13.0
  if [ "$target" = darwin-x64 ] && [ "$(uname -m)" = arm64 ]; then
    export CC="clang -arch x86_64"; host_flag=--host=x86_64-apple-darwin
  fi
fi
cross=${MEMVINE_CROSS:-}
ssl_cross=""
if [ -n "$cross" ]; then export CC="$cross-gcc"; host_flag="--host=$cross"; ssl_cross="--cross-compile-prefix=$cross-"; fi
jobs=${JOBS:-$( (nproc || sysctl -n hw.ncpu) 2>/dev/null || echo 4)}

echo "== OpenSSL $OPENSSL_VERSION (static; pgcrypto needs it)"
ssl=$work/ssl
cd "$work"
fetch "https://github.com/openssl/openssl/releases/download/openssl-$OPENSSL_VERSION/openssl-$OPENSSL_VERSION.tar.gz" ssl.tar.gz
fetch "https://github.com/openssl/openssl/releases/download/openssl-$OPENSSL_VERSION/openssl-$OPENSSL_VERSION.tar.gz.sha256" ssl.sha256
verify ssl.tar.gz "$(tr -s ' ' '\n' < ssl.sha256 | grep -E '^[0-9a-f]{64}$' | head -1)"
tar xzf ssl.tar.gz
cd "openssl-$OPENSSL_VERSION"
# (OpenSSL's own build adds the prefix to the compiler name, so CC is not passed to it.)
env -u CC PATH=/usr/bin:/bin:/usr/sbin:/sbin ./Configure "$ssl_target" $ssl_cross no-shared no-tests no-docs no-apps \
  --prefix="$ssl" --libdir=lib --openssldir="$ssl/etc" >/dev/null
make -s -j"$jobs" >/dev/null 2>&1 || make -j"$jobs"
make -s install_sw >/dev/null

echo "== Postgres $PG_VERSION"
cd "$work"
fetch "https://ftp.postgresql.org/pub/source/v$PG_VERSION/postgresql-$PG_VERSION.tar.bz2" pg.tar.bz2
fetch "https://ftp.postgresql.org/pub/source/v$PG_VERSION/postgresql-$PG_VERSION.tar.bz2.sha256" pg.sha256
verify pg.tar.bz2 "$(cut -d' ' -f1 pg.sha256)"
tar xjf pg.tar.bz2
# A cross build makes a pg_config that cannot run here; pgvector's build needs one, so make a
# native pg_config first, configured for the same place.
pg_config="$stage/bin/pg_config"
if [ -n "$cross" ]; then
  mkdir native && (cd native && env -u CC "../postgresql-$PG_VERSION/configure" --prefix="$stage" --without-icu \
    --without-readline --without-zlib --without-openssl >/dev/null && make -s -C src/bin/pg_config >/dev/null)
  pg_config="$stage/bin/pg_config.native"
fi
cd "postgresql-$PG_VERSION"
# Nothing optional but OpenSSL (static, above): no ICU, readline or zlib, so the binaries need
# only the C library. Homebrew is kept off the path so nothing from it gets linked in.
ssl_libs=""; [ "${target%%-*}" = linux ] && ssl_libs="-ldl -lpthread"
# A cross build cannot run configure's linker tests and would assume "no"; the answers for this
# toolchain. Without --export-dynamic the server's own modules cannot find its symbols.
cross_answers=""
[ -z "$cross" ] || cross_answers="pgac_cv_prog_cc_LDFLAGS_EX_BE__Wl___export_dynamic=yes pgac_cv_prog_cc_LDFLAGS__Wl___as_needed=yes"
# shellcheck disable=SC2086   # one word per answer
env $cross_answers PATH=/usr/bin:/bin:/usr/sbin:/sbin PKG_CONFIG_PATH= PKG_CONFIG_LIBDIR=/nonexistent \
  CPPFLAGS="-I$ssl/include" LDFLAGS="-L$ssl/lib" LIBS="$ssl_libs" \
  ./configure --prefix="$stage" --without-icu --without-readline --without-zlib --with-openssl \
  --without-ldap --without-gssapi --disable-rpath $host_flag >/dev/null
# libpq's build refuses a library that references exit(); OpenSSL linked in statically brings
# pthread_exit and atexit, neither of which ends the program from inside libpq. Let those through.
sed 's/| grep exit; then/| grep -v -e pthread_exit -e atexit | grep exit; then/' src/interfaces/libpq/Makefile > libpq.mk \
  && mv libpq.mk src/interfaces/libpq/Makefile
grep -q 'grep -v -e pthread_exit' src/interfaces/libpq/Makefile || { echo "libpq's exit check changed; update build.sh" >&2; exit 1; }
make -s -j"$jobs" >/dev/null 2>&1 || make -j"$jobs"
make -s install >/dev/null
make -s -C contrib/pgcrypto install >/dev/null
[ -z "$cross" ] || cp "$work/native/src/bin/pg_config/pg_config" "$pg_config"

echo "== pgvector $PGVECTOR_VERSION"
cd "$work"
fetch "https://github.com/pgvector/pgvector/archive/refs/tags/v$PGVECTOR_VERSION.tar.gz" pgvector.tar.gz
verify pgvector.tar.gz "$PGVECTOR_SHA256"
tar xzf pgvector.tar.gz
cd "pgvector-$PGVECTOR_VERSION"
# OPTFLAGS= : no -march=native, so the build runs on any CPU of this architecture.
make -s OPTFLAGS= PG_CONFIG="$pg_config" >/dev/null
make -s install PG_CONFIG="$pg_config" >/dev/null

echo "== uv $UV_VERSION"
cd "$work"
fetch "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$uv_triple.tar.gz" uv.tar.gz
fetch "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$uv_triple.tar.gz.sha256" uv.sha256
verify uv.tar.gz "$(cut -d' ' -f1 uv.sha256)"
tar xzf uv.tar.gz

echo "== Package $pkg"
rm -rf "$out"
mkdir -p "$out/pg/bin" "$out/pg/lib" "$out/bin"
for b in postgres initdb pg_ctl psql createdb pg_isready; do cp "$stage/bin/$b" "$out/pg/bin/"; done
cp -R "$stage/share" "$out/pg/share"
rm -rf "$out/pg/share/doc" "$out/pg/share/man"
cp -R "$stage/lib/postgresql" "$out/pg/lib/postgresql"
rm -rf "$out/pg/lib/postgresql/pgxs"
find "$out/pg/lib/postgresql" -name '*.a' -delete
# Only the libpq the binaries load, as a real file: npm leaves symlinks out of a package.
if [ "${target%%-*}" = darwin ]; then libpq=libpq.5.dylib; else libpq=libpq.so.5; fi
cp -L "$stage/lib/$libpq" "$out/pg/lib/$libpq"
cp "uv-$uv_triple/uv" "$out/bin/uv"

# Debug symbols out (they are most of the size); before signing, which stripping would undo.
if [ "${target%%-*}" = darwin ]; then
  strip -x "$out"/pg/bin/* "$out/pg/lib/$libpq" "$out"/pg/lib/postgresql/*.dylib
else
  ${cross:+$cross-}strip --strip-unneeded "$out"/pg/bin/* "$out/pg/lib/$libpq" "$out"/pg/lib/postgresql/*.so
fi

# Make the libpq references relative to the binary, so the tree runs wherever npm puts it.
if [ "${target%%-*}" = darwin ]; then
  install_name_tool -id "@rpath/$libpq" "$out/pg/lib/$libpq"
  for f in "$out"/pg/bin/* "$out"/pg/lib/postgresql/*.dylib; do
    [ -f "$f" ] || continue
    old=$(otool -L "$f" | awk '/libpq\..*dylib/ {print $1}' | head -1)
    [ -n "$old" ] && install_name_tool -change "$old" "@loader_path/../lib/$libpq" "$f" 2>/dev/null || true
  done
  # Editing a binary voids its signature; Apple silicon refuses to run unsigned code.
  for f in "$out"/pg/bin/* "$out"/pg/lib/*.dylib "$out"/pg/lib/postgresql/*.dylib "$out"/bin/uv; do
    [ -L "$f" ] || codesign -f -s - "$f" 2>/dev/null
  done
  if otool -L "$out"/pg/bin/* "$out"/pg/lib/postgresql/*.dylib | grep -E '/opt/homebrew|/usr/local|'"$stage"; then
    echo "a binary still points outside the package" >&2; exit 1
  fi
else
  for f in "$out"/pg/bin/*; do patchelf --set-rpath '$ORIGIN/../lib' "$f"; done
fi

# Extension modules resolve their symbols in the server binary, so it must export them.
if [ "${target%%-*}" = linux ] && ! ${cross:+$cross-}nm -D "$out/pg/bin/postgres" | grep -q ' CurrentMemoryContext$'; then
  echo "postgres does not export its symbols; extensions would not load" >&2; exit 1
fi
# The binaries must run from the package (a cross build cannot be run here).
if [ -z "$cross" ]; then
  "$out/pg/bin/psql" --version >/dev/null && "$out/pg/bin/postgres" --version >/dev/null \
    || { echo "the packaged binaries do not run" >&2; exit 1; }
fi
if [ -n "$(find "$out" -type l)" ]; then echo "symlinks in the package (npm would drop them):" >&2; find "$out" -type l >&2; exit 1; fi

os=${target%%-*}; cpu=${target#*-}
cat > "$out/package.json" <<EOF
{
  "name": "$pkg",
  "version": "$version",
  "description": "Postgres $PG_VERSION with pgvector $PGVECTOR_VERSION and pgcrypto (OpenSSL $OPENSSL_VERSION), and uv $UV_VERSION, for npx memvine on $target.",
  "license": "PostgreSQL AND Apache-2.0 AND (MIT OR Apache-2.0)",
  "repository": { "type": "git", "url": "git+https://github.com/memvine/memvine.git" },
  "os": ["$os"],
  "cpu": ["$cpu"],
  "files": ["pg", "bin", "LICENSES"]
}
EOF
mkdir -p "$out/LICENSES"
cp "$work/postgresql-$PG_VERSION/COPYRIGHT" "$out/LICENSES/postgresql.txt"
cp "$work/pgvector-$PGVECTOR_VERSION/LICENSE" "$out/LICENSES/pgvector.txt"
cp "$work/openssl-$OPENSSL_VERSION/LICENSE.txt" "$out/LICENSES/openssl.txt"
cp "$work"/uv-"$uv_triple"/LICENSE* "$out/LICENSES/" 2>/dev/null || \
  echo "uv $UV_VERSION is dual-licensed MIT or Apache-2.0: https://github.com/astral-sh/uv" > "$out/LICENSES/uv.txt"
"$HERE/../check-clean.sh" "$out"
echo "Built $out ($(du -sh "$out" | cut -f1))"

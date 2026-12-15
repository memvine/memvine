#!/bin/sh
# The npm packages are public and a published version cannot be taken back. Nothing in one may name
# the machine or the person that built it: the home folder, the folder the repository is in, the
# user name or the host name. A build tool that writes absolute paths into its output (Next.js
# does) is how they get in. Both build scripts end with this; run it by hand before publishing too.
#
#   packaging/npm/check-clean.sh <package folder>...
set -eu
[ $# -gt 0 ] || { echo "usage: check-clean.sh <package folder>..." >&2; exit 2; }
ROOT=$(cd "$(dirname "$0")/../.." && pwd)

# A name too short or too common to search for would match ordinary text (root, /src, node).
long_enough() { [ "${#1}" -ge "$2" ] && printf '%s' "$1" || true; }
home=$(long_enough "${HOME:-}" 8); [ "$home" != "/root" ] || home=
root=$(long_enough "$ROOT" 12)
user=$(long_enough "$(id -un)" 6)
case "$user" in runner|ubuntu|vagrant|jenkins|circleci) user= ;; esac
host=$(long_enough "$(hostname -s 2>/dev/null || true)" 6)
case "$host" in localhost) host= ;; esac

# A wheel is a zip, and what is in a zip is compressed: a search of the folder would not see inside
# it. Each one is unpacked beside the others and searched as well.
inside=$(mktemp -d); trap 'rm -rf "$inside"' EXIT
n=0
for dir in "$@"; do
  [ -d "$dir" ] || { echo "check-clean: $dir is not a folder" >&2; exit 2; }
  for archive in $(find "$dir" -type f \( -name '*.whl' -o -name '*.zip' \)); do
    n=$((n + 1)); mkdir -p "$inside/$n-$(basename "$archive")"
    unzip -qq "$archive" -d "$inside/$n-$(basename "$archive")" \
      || { echo "check-clean: could not open $archive to look inside it" >&2; exit 1; }
  done
done

bad=0
for dir in "$@" "$inside"; do
  for what in "home folder:$home" "repository folder:$root" "user name:$user" "host name:$host"; do
    needle=${what#*:}
    [ -n "$needle" ] || continue
    # -a: binaries too. -i: a path can be written in another case, or percent-encoded in part.
    found=$(grep -rlaiF -- "$needle" "$dir" 2>/dev/null | head -3 || true)
    [ -z "$found" ] || {
      bad=1; count=$(grep -rlaiF -- "$needle" "$dir" | wc -l | tr -d ' ')
      [ "$dir" != "$inside" ] || dir="a wheel or zip in the package"
      echo "check-clean: $(basename "$dir") carries this machine's ${what%%:*} ($count files), for example:" >&2
      echo "$found" | sed 's/^/  /' >&2
    }
  done
done
[ "$bad" -eq 0 ] || { echo "check-clean: do not publish. Build in a folder whose path names nothing (build.sh does)." >&2; exit 1; }
echo "check-clean: nothing from this machine in $*"

#!/usr/bin/env bash
# Set up a pbbsbench checkout that builds against this parlaylib fork.
#
#   sandbox/pbbs/setup_pbbs.sh [DEST]      (DEST defaults to ../pbbsbench, next to parlaylib)
#
# 1. clones pbbsbench at the revision the patches were made against, plus the PAM submodule
# 2. replaces its parlaylib submodule with a symlink to this checkout, so every
#    benchmark, checker and data generator includes the instrumented scheduler
# 3. applies pbbs_tracing.patch (per-round non-greediness rows from common/time_loop.h,
#    input labels and PBBS_INPUT_FILTER in runTests.py, no -mcx16 off x86, and the
#    relocation API of newer parlaylib in sampleSort) and pam_clang_fix.patch
# 4. builds the data generators, so no compiler output reaches runTests (which aborts
#    a test on any stderr output)
#
# Safe to re-run: existing clones, symlinks and applied patches are left as they are.
set -euo pipefail

PBBS_URL="https://github.com/cmuparlay/pbbsbench.git"
PBBS_REV="3932578095bb73a2b5dbf8102ed5ebe3f5041b19"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PARLAY_ROOT="$(cd "$HERE/../.." && pwd)"
DEST="${1:-$PARLAY_ROOT/../pbbsbench}"

if [ ! -d "$DEST/.git" ]; then
  echo "cloning pbbsbench into $DEST"
  git clone --quiet "$PBBS_URL" "$DEST"
  git -C "$DEST" checkout --quiet "$PBBS_REV"
fi
DEST="$(cd "$DEST" && pwd)"
echo "pbbsbench: $DEST ($(git -C "$DEST" rev-parse --short HEAD))"

git -C "$DEST" submodule update --init --quiet PAM

# parlaylib submodule -> this fork (relative link when possible, so the pair can be moved together)
target="$(python3 -c 'import os,sys; print(os.path.relpath(sys.argv[1], sys.argv[2]))' "$PARLAY_ROOT" "$DEST")"
if [ -L "$DEST/parlaylib" ]; then
  echo "parlaylib -> $(readlink "$DEST/parlaylib") (already linked)"
else
  rm -rf "$DEST/parlaylib"
  ln -s "$target" "$DEST/parlaylib"
  echo "parlaylib -> $target"
fi
[ -f "$DEST/parlay/scheduler.h" ] || { echo "error: $DEST/parlay does not resolve to parlay headers" >&2; exit 1; }

apply_patch() {  # repo patch
  if git -C "$1" apply --check "$2" 2>/dev/null; then
    git -C "$1" apply "$2"
    echo "applied $(basename "$2")"
  elif git -C "$1" apply --reverse --check "$2" 2>/dev/null; then
    echo "$(basename "$2") already applied"
  else
    echo "error: $(basename "$2") does not apply to $1" >&2
    exit 1
  fi
}
apply_patch "$DEST" "$HERE/pbbs_tracing.patch"
apply_patch "$DEST/PAM" "$HERE/pam_clang_fix.patch"

echo "building data generators (log: $DEST/testData/build_generators.log)"
log="$DEST/testData/build_generators.log"
: > "$log"
for d in sequenceData graphData geometryData; do
  make -C "$DEST/testData/$d" -s -j 8 >> "$log" 2>&1
done
make -C "$DEST/testData/geometryData" -s addRays >> "$log" 2>&1
echo "done. next: $PARLAY_ROOT/sandbox/pbbs/run_nongreedy.py -small -scale 8,16,32,64 -pbbs \"$DEST\""

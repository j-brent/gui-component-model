#!/bin/sh
# Regenerate the committed version-diff examples (compare pages and changelogs).
# Run from the repository root: sh tools/diff-examples.sh [OUT_DIR]   (default viz/diff)
# Needs the git history of the commits named below (not a shallow clone).
# To compare any other pair of versions, call the same command yourself, e.g.
#   python3 -m rcm diff specs/NAME/NAME.yaml --from REV [--to REV] --html out.html
set -e
out=${1:-viz/diff}
mkdir -p "$out"
# HMI: Safety.Stopped split into EStop / LinkLost / FaultStop
python3 -m rcm diff specs/hmi/hmi.yaml --from 83722b2^ --to 83722b2 \
    --title "HMI safety fix" --html "$out/hmi-safety-fix.html" --changelog "$out/hmi-safety-fix.md"

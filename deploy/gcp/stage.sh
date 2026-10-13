#!/usr/bin/env bash
# Assemble the mutiny board's build context: the app, the mutiny package (for
# the badge renderer), and this pipeline's run baked into data/.
#
#   deploy/gcp/stage.sh <findings.json> [repair.json] [report.html] > path-of-stage-dir
#
# The score history is fetched from the live service first (if
# MUTINY_BOARD_URL is set), then this run is appended, so the history survives
# redeploys without any storage service.
set -euo pipefail
FINDINGS=${1:?findings.json}
REPAIRS=${2:-}
REPORT=${3:-}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
STAGE=$(mktemp -d)
cp "$ROOT/deploy/service/app.py" "$ROOT/deploy/service/Dockerfile" "$STAGE/"
mkdir -p "$STAGE/mutiny" "$STAGE/data"
cp "$ROOT/mutiny/__init__.py" "$ROOT/mutiny/gitlab.py" "$STAGE/mutiny/"

python3 - "$FINDINGS" "$STAGE/data/latest.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for s in d.get("survivors", []):
    s.pop("source", None)            # the board shows where, not whole files
json.dump(d, open(sys.argv[2], "w"), indent=1)
PY

if [ -n "${MUTINY_BOARD_URL:-}" ]; then
  curl -fsS "$MUTINY_BOARD_URL/api/history.json" -o "$STAGE/data/history.json" || echo '[]' > "$STAGE/data/history.json"
else
  echo '[]' > "$STAGE/data/history.json"
fi
PYTHONPATH="$ROOT" python3 -m mutiny.gitlab history "$FINDINGS" "$STAGE/data/history.json" \
  --ref "${CI_COMMIT_SHORT_SHA:-local}" >&2

[ -n "$REPAIRS" ] && [ -f "$REPAIRS" ] && cp "$REPAIRS" "$STAGE/data/repairs.json"
[ -n "$REPORT" ] && [ -f "$REPORT" ] && cp "$REPORT" "$STAGE/data/report.html"
python3 - "$STAGE/data/meta.json" <<'PY'
import json, os, sys
json.dump({"project": os.getenv("CI_PROJECT_PATH", "mutiny"),
           "ref": os.getenv("CI_COMMIT_SHORT_SHA", ""),
           "pipeline_url": os.getenv("CI_PIPELINE_URL", "")}, open(sys.argv[1], "w"))
PY
echo "$STAGE"

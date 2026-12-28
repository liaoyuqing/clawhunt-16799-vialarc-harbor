#!/usr/bin/env bash
# Harbor verifier entry point. Runs as the task verifier in /tests.
set -uo pipefail

mkdir -p /logs/verifier
SUMMARY=/logs/verifier/grade.json

cd /app || exit 0
if ! MIX_ENV=prod mix escript.build > /logs/verifier/build.log 2>&1; then
  echo "BUILD_FAILED" >> /logs/verifier/build.log
  python3 - <<'PY'
import json
json.dump({"total": 12, "passed": 0, "groups": [], "build_failed": True}, open("/logs/verifier/grade.json", "w"))
PY
  echo 0 > /logs/verifier/reward.txt
  exit 0
fi

python3 /tests/grade.py --json "$SUMMARY" 2>&1 | tee /logs/verifier/grade.log
PASSED=$(python3 -c "import json; print(json.load(open('$SUMMARY')).get('passed', 0))" 2>/dev/null || echo 0)
TOTAL=$(python3 -c "import json; print(json.load(open('$SUMMARY')).get('total', 12))" 2>/dev/null || echo 12)
python3 - "$PASSED" "$TOTAL" <<'PY'
import json, sys
passed, total = int(sys.argv[1]), int(sys.argv[2])
reward = round(passed / total, 4) if total else 0.0
open("/logs/verifier/reward.txt", "w").write(str(reward) + "\n")
json.dump({"reward": reward, "passed": passed, "total": total}, open("/logs/verifier/reward.json", "w"))
PY
exit 0

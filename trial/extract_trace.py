#!/usr/bin/env python3
"""Build evidence/ac5/trial-trace.md from the harness subagent session log.
Requires Node to decompress the zstd session (the helper is invoked with node).
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / "evidence" / "ac5"

NODE_READ = r"""
const zlib = require("node:zlib");
const fs = require("node:fs");
const out = zlib.zstdDecompressSync(fs.readFileSync(process.argv[1])).toString("utf8");
process.stdout.write(out);
"""


def load(path):
    if path.endswith(".zstd"):
        p = subprocess.run(["node", "-e", NODE_READ, path], capture_output=True)
        if p.returncode != 0:
            raise RuntimeError(p.stderr.decode("utf-8", "replace")[:500])
        text = p.stdout.decode("utf-8", "replace")
    else:
        text = Path(path).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def clip(s, n=400):
    s = re.sub(r"\s+", " ", str(s)).strip()
    return s if len(s) <= n else s[: n - 3] + "..."


def main():
    session_path = sys.argv[1]
    records = load(session_path)
    usage = {"inputTokens": 0, "outputTokens": 0, "cacheReadTokens": 0, "totalTokens": 0}
    for rec in records:
        data = rec.get("data") or {}
        u = data.get("usage") or (data.get("message") or {}).get("usage")
        if u:
            for key in usage:
                usage[key] += int(u.get(key) or 0)

    lines = []
    lines.append("# Model trial trace")
    lines.append("")
    lines.append("- Session log: harness session 989c5674-d696-4728-b361-597cdd044482 (export of the zstd session JSONL; %s events)." % len(records))
    lines.append("- Model: harness default (deepseek-v4.1-flash per the agent preset; recorded in trial.jsonl).")
    lines.append("- Conditions: container `varctrial-main-1` built from `environment/app` skeleton only, `trial/app` bind-mounted at /app; no reference solution, no tests, no evidence directory. Prompt is `trial/prompt.md`; hash in trial.jsonl.")
    lines.append("- The trial solver is a harness subagent with host file tools; it was instructed to touch only `trial/app` and the trial container. This trace is the de-noised session record: reasoning is omitted, tool payloads are clipped.")
    lines.append("")
    lines.append("## Token usage (sum of harness usage records)")
    lines.append("")
    lines.append("- inputTokens: %d" % usage["inputTokens"])
    lines.append("- outputTokens: %d" % usage["outputTokens"])
    lines.append("- cacheReadTokens: %d" % usage["cacheReadTokens"])
    lines.append("- totalTokens: %d" % usage["totalTokens"])
    lines.append("")
    lines.append("## Trajectory")
    lines.append("")

    steps = 0
    for rec in records:
        rtype = rec.get("type")
        data = rec.get("data") or {}
        if rtype == "assistant/message":
            steps += 1
            msg = data.get("message") or {}
            for item in msg.get("content") or []:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "text" and item.get("text"):
                    lines.append("- **assistant step %s**: %s" % (data.get("step"), clip(item["text"], 700)))
                elif item.get("type") == "tool-call":
                    name = item.get("name")
                    try:
                        args = json.loads(item.get("arguments") or "{}")
                    except Exception:
                        args = {}
                    if name in ("write", "edit", "read"):
                        detail = args.get("file_path", "")
                    elif name in ("pwsh",):
                        detail = clip(args.get("command", ""), 260)
                    elif name in ("run_code",):
                        detail = clip(args.get("code", ""), 260)
                    else:
                        detail = clip(json.dumps(args), 200)
                    lines.append("  - tool `%s`: %s" % (name, detail))
        elif rtype == "tool/result":
            msg = data.get("message") or {}
            texts = " ".join(x.get("text", "") for x in msg.get("content", []) if isinstance(x, dict))
            lines.append("  - result (isError=%s): %s" % (msg.get("isError"), clip(texts, 300)))
        elif rtype == "user/message":
            msg = data.get("message") or {}
            texts = msg.get("content")
            if isinstance(texts, str):
                lines.append("- **user**: %s" % clip(texts, 500))
            elif isinstance(texts, list):
                joined = " ".join(x.get("text", "") for x in texts if isinstance(x, dict))
                lines.append("- **user**: %s" % clip(joined, 500))

    final = None
    for rec in records:
        if rec.get("type") == "assistant/message":
            msg = (rec.get("data") or {}).get("message") or {}
            texts = [x.get("text") for x in msg.get("content") or [] if isinstance(x, dict) and x.get("type") == "text" and x.get("text")]
            if texts:
                final = "\n\n".join(texts)
    lines.append("")
    lines.append("## Final assistant message")
    lines.append("")
    lines.append(final or "(none recorded)")
    lines.append("")
    lines.append("- Events: %d; assistant steps: %d" % (len(records), steps))

    EVID.mkdir(parents=True, exist_ok=True)
    (EVID / "trial-trace.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (EVID / "trial-usage.json").write_text(json.dumps(usage, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(usage))


if __name__ == "__main__":
    main()

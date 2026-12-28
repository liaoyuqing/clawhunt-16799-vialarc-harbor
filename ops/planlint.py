#!/usr/bin/env python3
"""Validate the milestone plan: six nodes, a DAG, six complete checkpoints
with matching artifact SHA-256 digests. Prints PLAN_OK nodes=6 checks=6/6 cycles=0.
"""

import hashlib
import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPS = ROOT / "plan" / "deps.mmd"
CHECKPOINTS = ROOT / "plan" / "checkpoints.jsonl"
EVIDENCE = ROOT / "evidence" / "ac4" / "plan.json"

EXPECTED_NODES = {"M0", "M1A", "M1B", "M1C", "M2", "M3"}
REQUIRED = ["id", "title", "start_utc", "end_utc", "wait_ms", "tokens", "exit", "artifact", "sha256", "evidence"]


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    errors = []
    edges = []
    nodes = set()
    if not DEPS.is_file():
        errors.append("missing plan/deps.mmd")
    else:
        for line in DEPS.read_text(encoding="utf-8").splitlines():
            if "-->" not in line:
                continue
            left, right = line.split("-->", 1)
            left = left.strip().split()[0] if left.strip() else ""
            right = right.strip().split()[0] if right.strip() else ""
            if re.fullmatch(r"[A-Za-z0-9]+", left) and re.fullmatch(r"[A-Za-z0-9]+", right):
                edges.append((left, right))
                nodes.add(left)
                nodes.add(right)

    adjacency = defaultdict(list)
    for a, b in edges:
        adjacency[a].append(b)

    state = {}

    def dfs(node):
        state[node] = 1
        for nxt in adjacency[node]:
            if state.get(nxt) == 1:
                return True
            if state.get(nxt, 0) == 0 and dfs(nxt):
                return True
        state[node] = 2
        return False

    cycles = 0
    for n in list(nodes):
        if state.get(n, 0) == 0 and dfs(n):
            cycles += 1

    checks = []
    lines = []
    if not CHECKPOINTS.is_file():
        errors.append("missing plan/checkpoints.jsonl")
    else:
        lines = [json.loads(line) for line in CHECKPOINTS.read_text(encoding="utf-8").splitlines() if line.strip()]

    ids = set()
    good = 0
    for row in lines:
        item = {"id": row.get("id"), "ok": True, "reasons": []}
        for key in REQUIRED:
            if key not in row:
                item["ok"] = False
                item["reasons"].append("missing " + key)
        if row.get("id") in ids:
            item["ok"] = False
            item["reasons"].append("duplicate id")
        ids.add(row.get("id"))
        try:
            start = parse_time(row["start_utc"])
            end = parse_time(row["end_utc"])
            if end < start:
                item["ok"] = False
                item["reasons"].append("end before start")
        except Exception as exc:  # noqa: BLE001
            item["ok"] = False
            item["reasons"].append("bad timestamp: %s" % exc)
        if not isinstance(row.get("wait_ms"), int) or row["wait_ms"] < 0:
            item["ok"] = False
            item["reasons"].append("bad wait_ms")
        if not isinstance(row.get("exit"), int):
            item["ok"] = False
            item["reasons"].append("bad exit")
        artifact = ROOT / str(row.get("artifact", ""))
        if not artifact.is_file():
            item["ok"] = False
            item["reasons"].append("artifact missing: %s" % artifact)
        else:
            actual = sha256_file(artifact)
            if actual != row.get("sha256"):
                item["ok"] = False
                item["reasons"].append("sha256 mismatch")
            item["actual_sha256"] = actual
        if item["ok"]:
            good += 1
        checks.append(item)

    if ids != EXPECTED_NODES:
        errors.append("node ids %s != expected %s" % (sorted(ids), sorted(EXPECTED_NODES)))
    if nodes != EXPECTED_NODES:
        errors.append("dependency nodes %s != expected %s" % (sorted(nodes), sorted(EXPECTED_NODES)))
    if len(lines) != 6:
        errors.append("checkpoint count %d != 6" % len(lines))
    if cycles:
        errors.append("%d cycle(s) in dependency graph" % cycles)
    if good != 6:
        errors.append("%d/6 checkpoints valid" % good)

    result = {
        "ok": not errors and cycles == 0 and good == 6,
        "nodes": len(ids),
        "checks_ok": good,
        "checks_total": len(lines),
        "cycles": cycles,
        "edges": [{"from": a, "to": b} for a, b in edges],
        "checks": checks,
        "errors": errors,
    }
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(result, indent=2), encoding="utf-8")

    for item in checks:
        print("checkpoint %s ok=%s %s" % (item.get("id"), item["ok"], "; ".join(item["reasons"])))
    for err in errors:
        print("ERROR " + err)
    if result["ok"]:
        print("PLAN_OK nodes=6 checks=6/6 cycles=0")
        return 0
    print("PLAN_FAIL nodes=%d checks=%d/6 cycles=%d" % (len(ids), good, cycles))
    return 1


if __name__ == "__main__":
    sys.exit(main())

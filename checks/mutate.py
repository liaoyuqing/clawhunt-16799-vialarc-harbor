#!/usr/bin/env python3
"""Mutation testing harness (32 single-point mutants, target-group scoring).

Builds the reference image once, starts a stack, then for every mutant copies
the mutated source file into the running main container, rebuilds the escript
offline and runs the mutant's target acceptance group. A mutant is killed when
that group fails; a group timeout counts as a timeout. Logs every mutant.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "environment" / "docker-compose.yaml"
APP_SRC = ROOT / "environment" / "app"
DOCKERFILE = ROOT / "environment" / "Dockerfile"
REF_PATCH = ROOT / "solution" / "reference.patch"
TESTS = ROOT / "tests"
MUTANTS = ROOT / "mutants"

sys.path.insert(0, str(ROOT / "checks"))


def sh(args, cwd=ROOT, env=None, timeout=2400, check=False):
    merged = dict(os.environ)
    merged.update(env or {})
    proc = subprocess.run(args, cwd=str(cwd), env=merged, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError("command failed (%s): %s\n%s\n%s" % (proc.returncode, " ".join(args), proc.stdout[-1500:], proc.stderr[-1500:]))
    return proc


def compose(project, *args, env=None, timeout=900, check=False):
    return sh(["docker", "compose", "-f", str(COMPOSE), "-p", project, *args], env=env, timeout=timeout, check=check)


def prepare_tree(apply_ref, apply_mutant=None):
    tmp = Path(tempfile.mkdtemp(prefix="varc-mut-"))
    shutil.copy2(DOCKERFILE, tmp / "Dockerfile")
    shutil.copytree(APP_SRC, tmp / "app")
    if apply_ref:
        r = sh(["git", "apply", "--whitespace=nowarn", str(REF_PATCH)], cwd=tmp / "app")
        if r.returncode != 0:
            raise RuntimeError("reference.patch failed: " + r.stderr)
    if apply_mutant:
        r = sh(["git", "apply", "--whitespace=nowarn", str(apply_mutant)], cwd=tmp / "app")
        if r.returncode != 0:
            raise RuntimeError("mutant patch failed: " + r.stderr)
    return tmp


def build_ref_image(tag):
    tmp = prepare_tree(True)
    try:
        r = sh(["docker", "build", "-t", tag, str(tmp)], timeout=2400)
        if r.returncode != 0:
            raise RuntimeError("docker build failed: " + r.stderr[-2000:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="comma separated mutant ids")
    parser.add_argument("--timeout", type=int, default=450)
    parser.add_argument("--merge", action="store_true", help="merge into an existing --json summary instead of replacing it")
    parser.add_argument("--json", default=str(ROOT / "evidence" / "ac3" / "mutate.json"))
    args = parser.parse_args()

    mutants = json.loads((MUTANTS / "mutants.json").read_text(encoding="utf-8"))
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        mutants = [m for m in mutants if m["id"] in wanted]

    suffix = uuid.uuid4().hex[:8]
    project = "varcmut-" + suffix
    ref_tag = "vialarc-main:mutref-" + suffix
    evidence_dir = ROOT / "evidence" / "ac3"
    logs_dir = evidence_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    started = time.time()
    build_ref_image(ref_tag)
    r = compose(project, "up", "-d", "--wait", env={"VIALARC_MAIN_IMAGE": ref_tag}, timeout=900)
    if r.returncode != 0:
        print(r.stdout[-2000:])
        print(r.stderr[-2000:])
        return 2
    cid = compose(project, "ps", "-q", "main").stdout.strip().splitlines()[0]
    sh(["docker", "cp", str(TESTS), cid + ":/tests"], timeout=120)

    ref_trees = {}
    results = []
    valid = killed = survived = timeouts = 0
    try:
        for m in mutants:
            mid = m["id"]
            t0 = time.time()
            log_lines = []
            record = {"id": mid, "group": m["group"], "file": m["file"], "description": m["description"], "patch": m["patch"], "valid": False, "killed": False, "survived": False, "timeout": False}
            tmp = None
            try:
                tmp = prepare_tree(True, ROOT / m["patch"])
                mutated = tmp / "app" / m["file"]
                if not mutated.is_file():
                    raise RuntimeError("mutated file missing: " + m["file"])
                if m["file"] not in ref_trees:
                    # pristine copy: never modify the checked-in app
                    base = Path(tempfile.mkdtemp(prefix="varc-ref-"))
                    shutil.copytree(APP_SRC, base / "app")
                    sh(["git", "apply", "--whitespace=nowarn", str(REF_PATCH)], cwd=base / "app", check=True)
                    ref_trees[m["file"]] = base
                restore_src = ref_trees[m["file"]] / "app" / m["file"]

                sh(["docker", "cp", str(mutated), cid + ":/app/" + m["file"]], timeout=60, check=True)
                build = sh(["docker", "exec", cid, "sh", "-c", "MIX_ENV=prod mix compile && MIX_ENV=prod mix escript.build"], timeout=240)
                log_lines.append("BUILD rc=%s" % build.returncode)
                log_lines.append(build.stdout[-3000:])
                log_lines.append(build.stderr[-2000:])
                record["build_rc"] = build.returncode
                if build.returncode != 0:
                    record["error"] = "build failed"
                    results.append(record)
                    (logs_dir / (mid + ".log")).write_text("\n".join(log_lines), encoding="utf-8")
                    sh(["docker", "cp", str(restore_src), cid + ":/app/" + m["file"]], timeout=60)
                    continue
                record["valid"] = True
                valid += 1

                try:
                    run = sh(["docker", "exec", cid, "python3", "/tests/grade.py", "--groups", m["group"], "--json", "/tmp/grade.json"], timeout=args.timeout)
                    log_lines.append("GRADE rc=%s" % run.returncode)
                    log_lines.append(run.stdout[-4000:])
                    log_lines.append(run.stderr[-1500:])
                    out_tmp = Path(tempfile.mkdtemp(prefix="varc-mutout-"))
                    sh(["docker", "cp", cid + ":/tmp/grade.json", str(out_tmp / "grade.json")], timeout=60)
                    data = json.loads((out_tmp / "grade.json").read_text(encoding="utf-8"))
                    shutil.rmtree(out_tmp, ignore_errors=True)
                    record["checks_total"] = sum(len(x["checks"]) for x in data.get("groups", []))
                    record["checks_failed"] = sum(1 for x in data.get("groups", []) for c in x["checks"] if not c["passed"])
                    record["failed"] = [
                        {"group": x["id"], "name": c["name"], "error": c["error"]}
                        for x in data.get("groups", [])
                        for c in x["checks"]
                        if not c["passed"]
                    ]
                    group_failed = any(not x["passed"] for x in data.get("groups", [])) or data.get("passed") == 0
                    if group_failed:
                        record["killed"] = True
                        killed += 1
                    else:
                        record["survived"] = True
                        survived += 1
                except subprocess.TimeoutExpired:
                    record["timeout"] = True
                    timeouts += 1
                    log_lines.append("TIMEOUT after %ss" % args.timeout)
            except Exception as exc:  # noqa: BLE001
                record["error"] = "%s: %s" % (type(exc).__name__, exc)
                log_lines.append("ERROR " + record["error"])
            finally:
                if tmp is not None:
                    shutil.rmtree(tmp, ignore_errors=True)
                try:
                    if m["file"] in ref_trees:
                        sh(["docker", "cp", str(ref_trees[m["file"]] / "app" / m["file"]), cid + ":/app/" + m["file"]], timeout=60)
                except Exception:
                    pass
            record["elapsed_ms"] = int((time.time() - t0) * 1000)
            results.append(record)
            (logs_dir / (mid + ".log")).write_text("\n".join(log_lines), encoding="utf-8")
            status = "killed" if record["killed"] else ("survived" if record["survived"] else ("timeout" if record["timeout"] else "invalid"))
            print("%-40s group=%-3s %s (%sms)" % (mid, m["group"], status, record["elapsed_ms"]), flush=True)
    finally:
        compose(project, "down", "-v", "--remove-orphans", timeout=300)

    all_mutants = json.loads((MUTANTS / "mutants.json").read_text(encoding="utf-8"))
    merged = {}
    old_path = Path(args.json)
    if args.merge and old_path.is_file():
        old = json.loads(old_path.read_text(encoding="utf-8"))
        for r in old.get("mutants", []):
            merged[r["id"]] = r
    for r in results:
        merged[r["id"]] = r
    ordered = [merged[m["id"]] for m in all_mutants if m["id"] in merged]
    valid = sum(1 for r in ordered if r.get("valid"))
    killed = sum(1 for r in ordered if r.get("killed"))
    survived = sum(1 for r in ordered if r.get("survived"))
    timeouts = sum(1 for r in ordered if r.get("timeout"))
    summary = {
        "total": len(all_mutants),
        "valid": valid,
        "killed": killed,
        "survived": survived,
        "timeout": timeouts,
        "invalid": len(all_mutants) - valid,
        "elapsed_ms": int((time.time() - started) * 1000),
        "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mutants": ordered,
    }
    evidence_dir.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"id": r["id"], "group": r["group"], "valid": r["valid"], "killed": r["killed"], "survived": r["survived"], "timeout": r["timeout"], "elapsed_ms": r["elapsed_ms"], "checks_total": r.get("checks_total"), "failed": r.get("failed", [])[:3]}) for r in ordered]
    (evidence_dir / "kill.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    old_path.parent.mkdir(parents=True, exist_ok=True)
    old_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("MUTANTS valid=%d killed=%d survived=%d timeout=%d" % (valid, killed, survived, timeouts))
    return 0 if valid == len(all_mutants) and killed == len(all_mutants) and survived == 0 and timeouts == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

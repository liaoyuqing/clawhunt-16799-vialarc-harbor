#!/usr/bin/env python3
"""Grade the model-trial workspace exactly like a real submission: build an
image from trial/app (no reference patch), boot a fresh stack, run all 12
groups. Writes evidence/ac5/trial-grade.json and prints TRIAL_PASSED=n/12.
"""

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
APP_SRC = ROOT / "environment" / "app"
TRIAL_PATCH = ROOT / "trial" / "trial.patch"
DOCKERFILE = ROOT / "environment" / "Dockerfile"
COMPOSE = ROOT / "environment" / "docker-compose.yaml"
TESTS = ROOT / "tests"
OUT = ROOT / "evidence" / "ac5" / "trial-grade.json"


def sh(args, timeout=1800, cwd=ROOT, check=False):
    p = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if check and p.returncode != 0:
        raise RuntimeError("command failed: %s\n%s\n%s" % (" ".join(args), p.stdout[-1500:], p.stderr[-1500:]))
    return p


def main():
    suffix = uuid.uuid4().hex[:8]
    tag = "vialarc-main:trial-" + suffix
    project = "vartrialgrade-" + suffix
    tmp = Path(tempfile.mkdtemp(prefix="varc-trialbuild-"))
    shutil.copy2(DOCKERFILE, tmp / "Dockerfile")
    shutil.copytree(APP_SRC, tmp / "app")
    ap = subprocess.run(["git", "apply", "--whitespace=nowarn", str(TRIAL_PATCH)], cwd=str(tmp / "app"), capture_output=True, text=True)
    if ap.returncode != 0:
        print("trial.patch failed: " + ap.stderr)
        return 2
    try:
        b = sh(["docker", "build", "-t", tag, str(tmp)], timeout=2400)
        if b.returncode != 0:
            print(b.stderr[-2000:])
            return 2
        env = dict(os.environ)
        env["VIALARC_MAIN_IMAGE"] = tag
        up = subprocess.run(["docker", "compose", "-f", str(COMPOSE), "-p", project, "up", "-d", "--wait"], cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
        if up.returncode != 0:
            print(up.stderr[-2000:])
            return 2
        cid = subprocess.run(["docker", "compose", "-f", str(COMPOSE), "-p", project, "ps", "-q", "main"], cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip().splitlines()[0]
        sh(["docker", "cp", str(TESTS), cid + ":/tests"], timeout=120)
        started = time.time()
        r = sh(["docker", "exec", cid, "python3", "/tests/grade.py", "--json", "/tmp/grade.json"], timeout=1200)
        elapsed = int((time.time() - started) * 1000)
        out_tmp = Path(tempfile.mkdtemp(prefix="varc-trialout-"))
        sh(["docker", "cp", cid + ":/tmp/grade.json", str(out_tmp / "grade.json")], timeout=60)
        data = json.loads((out_tmp / "grade.json").read_text(encoding="utf-8"))
        shutil.rmtree(out_tmp, ignore_errors=True)
        result = {"suite": data, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started / 1000)), "elapsed_ms": elapsed, "rc": r.returncode, "stdout_tail": r.stdout[-3000:], "stderr_tail": r.stderr[-1000:]}
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(r.stdout[-2500:])
        print("TRIAL_PASSED=%s/%s" % (data.get("passed"), data.get("total")))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        subprocess.run(["docker", "compose", "-f", str(COMPOSE), "-p", project, "down", "-v", "--remove-orphans"], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)


if __name__ == "__main__":
    sys.exit(main())

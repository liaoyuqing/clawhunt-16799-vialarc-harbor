#!/usr/bin/env python3
"""Host-side harness: proves the reference patch passes and the skeleton fails.

Boots two independent Docker Compose projects (cold volumes) and runs
tests/grade.py inside each main container. Prints the two summary lines and
GRADE ref=<n>/12 empty=<m>/12.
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


def sh(args, cwd=ROOT, env=None, timeout=1800, check=False):
    merged = dict(os.environ)
    merged.update(env or {})
    proc = subprocess.run(args, cwd=str(cwd), env=merged, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError("command failed (%s): %s\n%s\n%s" % (proc.returncode, " ".join(args), proc.stdout[-2000:], proc.stderr[-2000:]))
    return proc


def compose(project, *args, env=None, timeout=900, check=True):
    return sh(["docker", "compose", "-f", str(COMPOSE), "-p", project, *args], env=env, timeout=timeout, check=check)


def build_image(tag, apply_ref, apply_patch=None):
    tmp = Path(tempfile.mkdtemp(prefix="varc-build-"))
    try:
        shutil.copy2(DOCKERFILE, tmp / "Dockerfile")
        shutil.copytree(APP_SRC, tmp / "app")
        if apply_ref:
            r = sh(["git", "apply", "--whitespace=nowarn", str(REF_PATCH)], cwd=tmp / "app")
            if r.returncode != 0:
                raise RuntimeError("reference.patch failed: %s %s" % (r.stdout, r.stderr))
        if apply_patch:
            r = sh(["git", "apply", "--whitespace=nowarn", str(apply_patch)], cwd=tmp / "app")
            if r.returncode != 0:
                raise RuntimeError("mutant patch failed: %s %s" % (r.stdout, r.stderr))
        r = sh(["docker", "build", "-t", tag, str(tmp)], timeout=2400)
        if r.returncode != 0:
            raise RuntimeError("docker build failed: %s" % r.stderr[-3000:])
        ident = sh(["docker", "image", "inspect", tag, "--format", "{{.Id}}"], timeout=60).stdout.strip()
        return ident
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def stack_up(project, tag, timeout=900):
    r = compose(project, "up", "-d", "--wait", env={"VIALARC_MAIN_IMAGE": tag}, timeout=timeout, check=False)
    if r.returncode != 0:
        raise RuntimeError("compose up failed: %s\n%s" % (r.stdout[-2000:], r.stderr[-2000:]))
    cid = compose(project, "ps", "-q", "main").stdout.strip().splitlines()[0]
    return cid


def stack_down(project):
    compose(project, "down", "-v", "--remove-orphans", timeout=300, check=False)


def run_suite(project, cid, groups="", timeout=900, label=""):
    sh(["docker", "exec", cid, "rm", "-rf", "/tests"], timeout=60)
    r = sh(["docker", "cp", str(TESTS), cid + ":/tests"], timeout=120)
    if r.returncode != 0:
        raise RuntimeError("docker cp tests failed: %s" % r.stderr)
    cmd = ["docker", "exec", cid, "python3", "/tests/grade.py", "--json", "/tmp/grade.json"]
    if groups:
        cmd += ["--groups", groups]
    started = time.time()
    try:
        r = sh(cmd, timeout=timeout)
        timed_out = False
        out = r.stdout
        err = r.stderr
        rc = r.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        out = (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = (exc.stderr or b"").decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        rc = -9
    elapsed = int((time.time() - started) * 1000)
    data = None
    try:
        tmp = Path(tempfile.mkdtemp(prefix="varc-out-"))
        sh(["docker", "cp", cid + ":/tmp/grade.json", str(tmp / "grade.json")], timeout=60)
        data = json.loads((tmp / "grade.json").read_text(encoding="utf-8"))
        shutil.rmtree(tmp, ignore_errors=True)
    except Exception:
        data = None
    if label:
        print("--- %s rc=%s timed_out=%s elapsed_ms=%s ---" % (label, rc, timed_out, elapsed))
        print(out[-4000:])
        if err.strip():
            print("[stderr] " + err[-1500:])
    return {"data": data, "rc": rc, "timed_out": timed_out, "ms": elapsed, "stdout": out, "stderr": err}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ref-only", action="store_true")
    parser.add_argument("--empty-only", action="store_true")
    parser.add_argument("--json", default="")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--groups", default="")
    args = parser.parse_args()

    suffix = uuid.uuid4().hex[:8]
    result = {"started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "groups_filter": args.groups}

    try:
        if not args.empty_only:
            ref_tag = "vialarc-main:ref-" + suffix
            ref_id = build_image(ref_tag, True)
            project = "varcgrade-ref-" + suffix
            cid = stack_up(project, ref_tag)
            run = run_suite(project, cid, args.groups, label="reference")
            result["ref"] = run["data"]
            result["ref_image_id"] = ref_id
            result["ref_run"] = {"rc": run["rc"], "timed_out": run["timed_out"], "ms": run["ms"]}
            if not args.keep:
                stack_down(project)

        if not args.ref_only:
            empty_tag = "vialarc-main:empty-" + suffix
            empty_id = build_image(empty_tag, False)
            project = "varcgrade-empty-" + suffix
            cid = stack_up(project, empty_tag)
            run = run_suite(project, cid, args.groups, label="empty")
            result["empty"] = run["data"]
            result["empty_image_id"] = empty_id
            result["empty_run"] = {"rc": run["rc"], "timed_out": run["timed_out"], "ms": run["ms"]}
            if not args.keep:
                stack_down(project)
    finally:
        if not args.keep:
            for project in ["varcgrade-ref-" + suffix, "varcgrade-empty-" + suffix]:
                stack_down(project)

    ref_passed = (result.get("ref") or {}).get("passed")
    empty_passed = (result.get("empty") or {}).get("passed")
    ref_total = (result.get("ref") or {}).get("total")
    empty_total = (result.get("empty") or {}).get("total")
    if ref_passed is not None:
        print("REF_PASSED=%s/%s" % (ref_passed, ref_total))
    if empty_passed is not None:
        print("EMPTY_PASSED=%s/%s" % (empty_passed, empty_total))
    if ref_passed is not None and empty_passed is not None:
        print("GRADE ref=%s/%s empty=%s/%s" % (ref_passed, ref_total, empty_passed, empty_total))
    result["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(result, indent=2), encoding="utf-8")

    ok = True
    if ref_passed is not None and ref_total is not None:
        ok = ok and ref_passed == ref_total and ref_total == 12
    if empty_passed is not None:
        ok = ok and empty_passed == 0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

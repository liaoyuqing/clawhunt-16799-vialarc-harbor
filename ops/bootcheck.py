#!/usr/bin/env python3
"""Cold-boot the environment three times and verify it is offline, non-root,
pinned and complete. Prints ENV_READY boots=3 net=off digest=stable on success.
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "environment" / "docker-compose.yaml"
DOCKERFILE = ROOT / "environment" / "Dockerfile"
PROJECT = "varcboot"
EVIDENCE = ROOT / "evidence" / "ac1" / "boot.json"

REQUIRED_FILES = [
    "/app/mix.exs",
    "/app/mix.lock",
    "/app/priv/schema.sql",
    "/app/priv/seed.sql",
    "/app/bin/vialarc",
    "/app/vialarc",
    "/app/docs/API.md",
]

IN_MAIN_CHECK = r'''
import json, os, socket, urllib.request
out = {}
out["uid"] = os.getuid()
out["files"] = all(os.path.isfile(p) for p in %s)
out["docker_sock"] = os.path.exists("/var/run/docker.sock")
try:
    socket.create_connection(("pypi.org", 443), 3).close()
    out["egress"] = "open"
except Exception:
    out["egress"] = "blocked"
try:
    with urllib.request.urlopen(os.environ["VIALARC_LEGACY_URL"] + "/health", timeout=10) as r:
        out["legacy"] = json.loads(r.read().decode())
except Exception as exc:
    out["legacy"] = {"error": str(exc)}
print("BOOTCHECK_JSON " + json.dumps(out))
''' % (REQUIRED_FILES,)


def sh(args, timeout=1800, env=None, check=False):
    merged = dict(os.environ)
    merged.update(env or {})
    proc = subprocess.run(args, cwd=str(ROOT), env=merged, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError("command failed (%s): %s\n%s\n%s" % (proc.returncode, " ".join(args), proc.stdout[-1500:], proc.stderr[-1500:]))
    return proc


def compose(*args, timeout=1200, check=False):
    return sh(["docker", "compose", "-f", str(COMPOSE), "-p", PROJECT, *args], timeout=timeout, check=check)


def image_id(ref):
    return sh(["docker", "image", "inspect", ref, "--format", "{{.Id}}"], timeout=60).stdout.strip()


def image_digest(ref):
    out = sh(["docker", "image", "inspect", ref, "--format", "{{json .RepoDigests}}"], timeout=60).stdout.strip()
    try:
        digests = json.loads(out)
    except Exception:
        return ""
    for d in digests:
        if "@sha256:" in d and "sha256:" in d:
            return d.split("@", 1)[1]
    return ""


def main():
    started = time.time()
    result = {"boots": [], "pins": {}, "ok": False}
    pins_ok = True

    compose_text = COMPOSE.read_text(encoding="utf-8")
    dockerfile_text = DOCKERFILE.read_text(encoding="utf-8")
    legacy_dockerfile = (ROOT / "environment" / "legacy" / "Dockerfile").read_text(encoding="utf-8")
    for label, text in [("compose", compose_text), ("main Dockerfile", dockerfile_text), ("legacy Dockerfile", legacy_dockerfile)]:
        if "@sha256:" not in text:
            pins_ok = False
            result["pins"][label] = "missing digest"
        else:
            result["pins"][label] = re.findall(r"@sha256:([0-9a-f]{64})", text)

    compose("build", "main", "legacy", timeout=2400, check=True)
    before_main = image_id("vialarc-main:local")
    before_legacy = image_id("vialarc-legacy:local")
    result["image_ids"] = {"main": before_main, "legacy": before_legacy}
    result["base_digests"] = {
        "elixir": image_digest("elixir:1.17.3"),
        "php": image_digest("php:8.1-cli"),
        "mysql": image_digest("mysql:8.0.40"),
        "postgres": image_digest("postgres:16.10-bookworm"),
    }

    for i in range(1, 4):
        boot_started = time.time()
        compose("down", "-v", "--remove-orphans", timeout=300)
        up = compose("up", "-d", "--wait", timeout=900)
        boot = {"boot": i, "up_rc": up.returncode}
        try:
            if up.returncode != 0:
                boot["error"] = up.stderr[-1500:]
                result["boots"].append(boot)
                result["ok"] = False
                break

            main_out = compose("exec", "-T", "main", "python3", "-c", IN_MAIN_CHECK, timeout=120).stdout
            payload = {}
            for line in main_out.splitlines():
                if line.startswith("BOOTCHECK_JSON "):
                    payload = json.loads(line.split(" ", 1)[1])
            boot.update(
                uid=payload.get("uid"),
                files_present=payload.get("files"),
                docker_sock_present=payload.get("docker_sock"),
                egress=payload.get("egress"),
                legacy=payload.get("legacy"),
            )
            boot["elixir"] = compose("exec", "-T", "main", "sh", "-c", "elixir --version | tail -1 | tr -d '\r'", timeout=120).stdout.strip()
            boot["python"] = compose("exec", "-T", "main", "python3", "--version", timeout=60).stdout.strip()
            boot["psql"] = compose("exec", "-T", "main", "psql", "--version", timeout=60).stdout.strip()
            boot["mysql"] = compose("exec", "-T", "main", "mysql", "--version", timeout=60).stdout.strip()
            boot["pg_server"] = compose("exec", "-T", "pg", "psql", "-U", "vialarc", "-d", "vialarc", "-tAc", "SHOW server_version", timeout=60).stdout.strip()
            boot["mysql_server"] = compose(
                "exec", "-T", "-e", "MYSQL_PWD=root_synthetic_pw", "mysql", "mysql", "-uroot", "-N", "-e", "SELECT VERSION()", timeout=60
            ).stdout.strip()
            boot["main_image_id"] = image_id("vialarc-main:local")
            boot["legacy_image_id"] = image_id("vialarc-legacy:local")
            boot["containers"] = compose("ps", "--format", "{{.Service}}={{.State}}", timeout=60).stdout.strip().splitlines()
            boot["ms"] = int((time.time() - boot_started) * 1000)

            checks = [
                boot["up_rc"] == 0,
                boot.get("uid") == 1000,
                boot.get("files_present") is True,
                boot.get("docker_sock_present") is False,
                boot.get("egress") == "blocked",
                isinstance(boot.get("legacy"), dict) and boot["legacy"].get("status") == "ok",
                boot["legacy"].get("orders") == 6 and boot["legacy"].get("results") == 10,
                boot["legacy"].get("php", "").startswith("8.1"),
                "Elixir 1.17.3" in boot["elixir"],
                boot["python"].startswith("Python 3."),
                boot["psql"].startswith("psql (PostgreSQL)"),
                "MariaDB" in boot["mysql"] or "mysql" in boot["mysql"].lower(),
                boot["pg_server"].startswith("16."),
                boot["mysql_server"].startswith("8.0."),
                boot["main_image_id"] == before_main,
                boot["legacy_image_id"] == before_legacy,
            ]
            boot["ok"] = all(checks)
            boot["failed_checks"] = [j for j, c in enumerate(checks) if not c]
        except Exception as exc:  # noqa: BLE001
            boot["ok"] = False
            boot["error"] = "%s: %s" % (type(exc).__name__, exc)
            compose("down", "-v", "--remove-orphans", timeout=300)
        result["boots"].append(boot)

    compose("down", "-v", "--remove-orphans", timeout=300)
    boots = result["boots"]
    digest_stable = len(boots) == 3 and all(b.get("main_image_id") == before_main and b.get("legacy_image_id") == before_legacy for b in boots)
    net_off = len(boots) == 3 and all(b.get("egress") == "blocked" and b.get("docker_sock_present") is False for b in boots)
    ok = len(boots) == 3 and all(b.get("ok") for b in boots) and digest_stable and pins_ok and net_off
    result["digest_stable"] = digest_stable
    result["net_off"] = net_off
    result["ok"] = ok
    result["elapsed_ms"] = int((time.time() - started) * 1000)
    result["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(result, indent=2), encoding="utf-8")

    for b in boots:
        print("boot %s ok=%s uid=%s files=%s egress=%s main=%s" % (b.get("boot"), b.get("ok"), b.get("uid"), b.get("files_present"), b.get("egress"), b.get("main_image_id", "")[:19]))
    if ok:
        print("ENV_READY boots=3 net=off digest=stable")
        return 0
    print("ENV_FAILED boots=%d net=%s digest=%s pins=%s" % (len(boots), net_off, digest_stable, pins_ok))
    return 1


if __name__ == "__main__":
    sys.exit(main())

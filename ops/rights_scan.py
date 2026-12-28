#!/usr/bin/env python3
"""Rights and provenance self-check. Prints
RIGHTS_OK synthetic=all unknown=0 train=allowed on success.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "evidence" / "ac6" / "rights.json"

OWN_LICENSE = "Apache-2.0"
ALLOWED = {
    "Apache-2.0",
    "MIT",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "ISC",
    "Zlib",
    "PHP-3.01",
    "PostgreSQL",
    "GPL-2.0-only",
    "GPL-2.0-or-later",
    "LGPL-3.0-only",
    "MPL-2.0",
    "PSF-2.0",
}
HEX_COMPONENTS = ["postgrex", "db_connection", "decimal", "jason", "telemetry"]
IMAGE_COMPONENTS = ["elixir", "php", "mysql", "postgres"]

PHI_PATTERNS = {
    "cn_id_18": re.compile(r"(?<![0-9])[1-9][0-9]{5}(19|20)[0-9]{2}(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])[0-9]{3}[0-9Xx](?![0-9])"),
    "cn_mobile": re.compile(r"(?<![0-9])1[3-9][0-9]{9}(?![0-9])"),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
}
SECRET_PATTERNS = {
    "platform_key": re.compile(r"cph_[A-Za-z0-9]"),
    "github_pat": re.compile(r"(gho_|ghp_|github_pat_)[A-Za-z0-9]"),
    "aws_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "bearer": re.compile(r"Authorization:\s*Bearer", re.IGNORECASE),
}

SKIP_DIRS = {".git", "__pycache__", ".tmp", "_build", "deps", "node_modules"}


def text_files():
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in {".png", ".jpg", ".gif", ".pdf", ".zip", ".gz"}:
            continue
        try:
            yield path, path.read_text(encoding="utf-8")
        except Exception:
            continue


def main():
    errors = []
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8") if (ROOT / "LICENSE").is_file() else ""
    own_ok = "Apache License" in license_text and "Version 2.0" in license_text

    sbom_path = ROOT / "sbom.json"
    sbom = json.loads(sbom_path.read_text(encoding="utf-8")) if sbom_path.is_file() else {}
    components = sbom.get("components", [])
    unknown = []
    present = {c.get("name"): c for c in components}
    for name in HEX_COMPONENTS + IMAGE_COMPONENTS:
        if name not in present:
            errors.append("SBOM missing component " + name)
    for comp in components:
        lic = comp.get("licenses", [])
        ids = [x.get("license", {}).get("id") for x in lic]
        if not ids or any(i not in ALLOWED for i in ids):
            unknown.append(comp.get("name"))
        if not comp.get("version") or not comp.get("externalReferences"):
            errors.append("component metadata incomplete: " + str(comp.get("name")))
        props = {p.get("name"): p.get("value") for p in comp.get("properties", [])}
        if not props.get("digest") and not props.get("hex.lock_checksum"):
            errors.append("component without digest: " + str(comp.get("name")))

    train_ok = own_ok and all(
        "Apache-2.0" in [x.get("license", {}).get("id") for x in c.get("licenses", [])]
        for c in components
        if c.get("type") == "library"
    )

    hits = []
    for path, text in text_files():
        rel = path.relative_to(ROOT).as_posix()
        for label, pattern in PHI_PATTERNS.items():
            for match in pattern.findall(text):
                val = match if isinstance(match, str) else match[0]
                if "@" in val and val.endswith("@example.invalid"):
                    continue
                hits.append({"file": rel, "kind": label, "value": val[:30]})
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                hits.append({"file": rel, "kind": label, "value": ""})

    seeds = [
        ROOT / "environment" / "mysql" / "init" / "02_seed.sql",
        ROOT / "environment" / "app" / "priv" / "seed.sql",
    ]
    synthetic_ok = all(p.is_file() and ("SYN" in p.read_text(encoding="utf-8") or "synthetic" in p.read_text(encoding="utf-8")) for p in seeds)
    if not synthetic_ok:
        errors.append("seed files lack synthetic markers")
    docs = (ROOT / "instruction.md").read_text(encoding="utf-8") + (ROOT / "README.md").read_text(encoding="utf-8") if (ROOT / "README.md").is_file() else (ROOT / "instruction.md").read_text(encoding="utf-8")
    if "synthetic" not in docs.lower():
        errors.append("task text does not declare synthetic data")

    ok = own_ok and not unknown and not hits and train_ok and not errors
    result = {
        "ok": ok,
        "own_license": OWN_LICENSE,
        "own_license_file": "LICENSE" if own_ok else None,
        "components": len(components),
        "unknown_licenses": unknown,
        "train_allowed": train_ok,
        "synthetic_seed": synthetic_ok,
        "pii_or_secret_hits": hits,
        "errors": errors,
    }
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(result, indent=2), encoding="utf-8")

    for err in errors:
        print("ERROR " + err)
    for hit in hits:
        print("HIT %s %s %s" % (hit["kind"], hit["file"], hit["value"]))
    if ok:
        print("RIGHTS_OK synthetic=all unknown=0 train=allowed")
        return 0
    print("RIGHTS_FAIL unknown=%d hits=%d" % (len(unknown), len(hits)))
    return 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Acceptance suite for the Vialarc LIS migration task (12 groups).

Runs inside the task's main container. Resets the PostgreSQL schema and the
legacy read-only flag, then exercises the public JSON command interface and
reads PostgreSQL/MySQL state directly for assertions.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import psycopg2

BIN = os.environ.get("VIALARC_BIN", "/app/bin/vialarc")
LEGACY = os.environ.get("VIALARC_LEGACY_URL", "http://legacy:8080")
ADMIN = os.environ.get("VIALARC_LEGACY_ADMIN_TOKEN", "")

PG = dict(
    host=os.environ.get("PGHOST", "pg"),
    port=int(os.environ.get("PGPORT", "5432")),
    dbname=os.environ.get("PGDATABASE", "vialarc"),
    user=os.environ.get("PGUSER", "vialarc"),
    password=os.environ.get("PGPASSWORD", ""),
)
MYSQL = dict(
    host=os.environ.get("MYSQL_HOST", "mysql"),
    database=os.environ.get("MYSQL_DATABASE", "lis"),
    user=os.environ.get("MYSQL_USER", "lis"),
    password=os.environ.get("MYSQL_PWD", ""),
)

_counter = [0]


def stamp():
    _counter[0] += 1
    n = _counter[0]
    return "2026-01-01T%02d:%02d:%02dZ" % (n // 3600, (n // 60) % 60, n % 60)


def run(cmd, args=None, timeout=60):
    payload = json.dumps({"cmd": cmd, "args": args or {}}).encode("utf-8")
    proc = subprocess.run([BIN, "run"], input=payload, capture_output=True, timeout=timeout)
    out = proc.stdout.decode("utf-8", "replace").strip()
    obj = {}
    if out:
        try:
            obj = json.loads(out.splitlines()[-1])
        except Exception:
            obj = {"ok": False, "error": "non_json", "raw": out[-400:]}
    if not isinstance(obj, dict):
        obj = {"ok": False, "error": "bad_output", "raw": out[-400:]}
    obj["_exit"] = proc.returncode
    if proc.returncode != 0 and obj.get("ok"):
        obj["ok"] = False
        obj["error"] = "exit_nonzero"
    if not obj:
        obj = {"ok": False, "error": "empty_output", "stderr": proc.stderr.decode("utf-8", "replace")[-400:], "_exit": proc.returncode}
    obj.setdefault("_exit", proc.returncode)
    return obj


def expect_error(cmd, args, code):
    obj = run(cmd, args)
    assert not obj.get("ok"), "expected error %s but got %s" % (code, obj)
    assert obj.get("error") == code, "expected error %s, got %s" % (code, obj)
    return obj


def ok(cmd, args=None):
    obj = run(cmd, args)
    assert obj.get("ok"), "%s failed: %s" % (cmd, obj)
    return obj.get("data")


def sql(query, params=None):
    conn = psycopg2.connect(**PG)
    try:
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute(query, params)
        if cur.description is not None:
            return cur.fetchall()
        return []
    finally:
        conn.close()


def mysql_exec(query):
    env = dict(os.environ)
    env["MYSQL_PWD"] = MYSQL["password"]
    proc = subprocess.run(
        ["mysql", "-h", MYSQL["host"], "-u", MYSQL["user"], MYSQL["database"], "-N", "-B", "-e", query],
        capture_output=True,
        env=env,
    )
    if proc.returncode != 0:
        raise AssertionError("mysql failed: " + proc.stderr.decode("utf-8", "replace")[-400:])
    return proc.stdout.decode("utf-8", "replace").strip()


def http_json(path, method="GET", body=None, admin=False):
    headers = {}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if admin:
        headers["X-Vialarc-Admin"] = ADMIN
    req = urllib.request.Request(LEGACY + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def luhn_sum(chars, double_first):
    total = 0
    for i, ch in enumerate(reversed(chars)):
        d = int(ch)
        doubled = (i % 2 == 0 and double_first) or (i % 2 == 1 and not double_first)
        v = d * 2
        if v > 9:
            v -= 9
        total += v if doubled else d
    return total


def luhn_check(payload):
    return (10 - (luhn_sum(list(payload), True) % 10)) % 10


def luhn_ok(full):
    return luhn_sum(list(full), False) % 10 == 0


def td(code, tube_type="serum", version="v1"):
    return {"code": code, "version": version, "tube_type": tube_type}


def ingest_order(no, tests, scope="adult", ts=None):
    return ok(
        "order.ingest",
        {
            "order_no": no,
            "patient_ref": "SYN-" + no,
            "patient_scope": scope,
            "ordered_by": "dr-1",
            "at": ts or stamp(),
            "tests": tests,
        },
    )


def scan(barcode, event, actor="tech-1", at=None, **extra):
    args = {"barcode": barcode, "event": event, "actor": actor, "at": at or stamp()}
    args.update(extra)
    return run("tube.scan", args)


def receive(barcode, actor="tech-1"):
    for ev in ("collected", "handed_over", "received"):
        r = scan(barcode, ev, actor)
        assert r.get("ok"), "receive failed: %s" % r
    return True


def prepare(no, tests, scope="adult", receive_now=True, ts=None):
    d = ingest_order(no, tests, scope, ts)
    if receive_now:
        for s in d["specimens"]:
            receive(s["barcode"])
    return d


def lab(no, code, instrument="cobas-1", on=True, qc=True, actor="tech-1"):
    return ok(
        "lab.set",
        {
            "order_no": no,
            "test_code": code,
            "instrument": instrument,
            "on_instrument": on,
            "qc_passed": qc,
            "at": stamp(),
            "actor": actor,
        },
    )


def enter(no, code, value, unit, instrument="cobas-1", version=None, at=None, flag=None):
    args = {
        "order_no": no,
        "test_code": code,
        "value": value,
        "unit": unit,
        "instrument": instrument,
        "at": at or stamp(),
        "actor": "dr-1",
    }
    if version is not None:
        args["version"] = version
    if flag is not None:
        args["flag_critical"] = flag
    return run("result.enter", args)


def publish(result_id, at=None):
    return run("result.publish", {"result_id": result_id, "at": at or stamp()})


def release(no, code, value, unit, instrument="cobas-1", at=None):
    lab(no, code, instrument)
    r = enter(no, code, value, unit, instrument, at=at)
    assert r.get("ok"), "enter failed: %s" % r
    p = publish(r["data"]["result_id"], at=at or stamp())
    assert p.get("ok"), "publish failed: %s" % p
    return p["data"]


def barcodes(data):
    return {s["test_code"]: s["barcode"] for s in data["specimens"]}


# ---------------------------------------------------------------- groups


def g1(g):
    d1 = ingest_order("G1-1", [td("CRP", "serum"), td("K", "plasma")])

    def check_barcodes():
        assert len(d1["specimens"]) == 2
        for s in d1["specimens"]:
            b = s["barcode"]
            assert re.match(r"^VLA[0-9]{11}$", b), "bad barcode shape: %s" % b
            assert luhn_ok(b[3:]), "bad Luhn check digit: %s" % b
        assert len({s["barcode"] for s in d1["specimens"]}) == 2

    g.check("generated barcodes pass VLA format and Luhn", check_barcodes)

    payload = "0000777701"
    good = "VLA" + payload + str(luhn_check(payload))

    def check_bind():
        r = ok(
            "specimen.bind",
            {
                "order_no": "G1-1",
                "test_code": "CRP",
                "tube_type": "serum",
                "barcode": good,
                "at": stamp(),
            },
        )
        assert r["barcode"] == good
        assert sql("SELECT count(*) FROM specimens WHERE barcode = %s", (good,))[0][0] == 1

    g.check("specimen.bind accepts one valid external barcode", check_bind)

    def check_dup():
        expect_error(
            "specimen.bind",
            {
                "order_no": "G1-1",
                "test_code": "CRP",
                "tube_type": "serum",
                "barcode": good,
                "at": stamp(),
            },
            "duplicate_barcode",
        )
        assert sql("SELECT count(*) FROM specimens WHERE barcode = %s", (good,))[0][0] == 1

    g.check("duplicate barcode is rejected by the unique constraint path", check_dup)

    def check_bad():
        bad = good[:-1] + str((int(good[-1]) + 1) % 10)
        expect_error(
            "specimen.bind",
            {"order_no": "G1-1", "test_code": "CRP", "tube_type": "serum", "barcode": bad, "at": stamp()},
            "bad_barcode",
        )
        expect_error(
            "specimen.bind",
            {"order_no": "G1-1", "test_code": "CRP", "tube_type": "serum", "barcode": "NOT-A-BARCODE", "at": stamp()},
            "bad_barcode",
        )

    g.check("bad Luhn digit and malformed barcode are rejected", check_bad)

    d3 = ingest_order("G1-3", [td("CRP")])
    b = d3["specimens"][0]["barcode"]
    assert scan(b, "collected").get("ok") and scan(b, "handed_over").get("ok")

    def check_concurrent_receipt():
        times = [stamp() for _ in range(8)]

        def attempt(i):
            actor = "tech-1" if i % 2 == 0 else "tech-2"
            return scan(b, "received", actor, times[i])

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(8)))
        for r in results:
            assert r["_exit"] in (0, 2), "unexpected exit: %s" % r
            if not r.get("ok"):
                assert r.get("error") == "out_of_order", "unexpected error: %s" % r
        wins = [r for r in results if r.get("ok") and not r["data"].get("duplicate")]
        assert len(wins) == 1, "expected exactly one winning receipt, got %s" % results
        cnt = sql("SELECT count(*) FROM scans WHERE barcode = %s AND event = 'received'", (b,))[0][0]
        assert cnt == 1, "expected one received scan row, got %s" % cnt
        st = sql("SELECT status FROM specimens WHERE barcode = %s", (b,))[0][0]
        assert st == "received"

    g.check("8 concurrent receipts on one tube yield exactly one transition", check_concurrent_receipt)


def g2(g):
    d = prepare("G2-1", [td("CBC", "edta")], receive_now=False)
    b1 = d["specimens"][0]["barcode"]
    receive(b1)
    B2 = []

    def check_amend():
        r = ok("order.amend", {"order_no": "G2-1", "add_tests": [td("CRP", "serum")], "at": stamp(), "actor": "dr-1"})
        assert r["version"] == 2, r
        assert sql("SELECT current_version FROM orders WHERE order_no = 'G2-1'")[0][0] == 2
        assert len(r["added"]) == 1, r
        rows = sql("SELECT count(*) FROM order_versions WHERE order_id = (SELECT id FROM orders WHERE order_no = 'G2-1')")[0][0]
        assert rows == 2, rows
        B2.append(r["added"][0]["barcode"])

    g.check("order.amend creates version 2 and a version-2 specimen", check_amend)

    def check_versions():
        assert B2, "amend did not run"
        receive(B2[0])
        lab("G2-1", "CBC")
        lab("G2-1", "CRP")
        expect_error(
            "result.enter",
            {"order_no": "G2-1", "test_code": "CBC", "version": 1, "value": 5, "unit": "10^9/L", "instrument": "cobas-1", "at": stamp(), "actor": "dr-1"},
            "version_mismatch",
        )
        r = enter("G2-1", "CBC", 5, "10^9/L", version=2)
        assert r.get("ok"), r
        expect_error(
            "result.enter",
            {"order_no": "G2-1", "test_code": "CRP", "version": 1, "value": 5, "unit": "mg/L", "instrument": "cobas-1", "at": stamp(), "actor": "dr-1"},
            "version_mismatch",
        )
        assert enter("G2-1", "CRP", 5, "mg/L", version=2).get("ok")
        expect_error(
            "result.enter",
            {"order_no": "G2-1", "test_code": "HGB", "version": 2, "value": 100, "unit": "g/L", "instrument": "cobas-1", "at": stamp(), "actor": "dr-1"},
            "unknown_test",
        )

    g.check("old application version is rejected for new results", check_versions)

    def check_old_draft():
        d2 = prepare("G2-2", [td("CBC", "edta")])
        lab("G2-2", "CBC")
        r = enter("G2-2", "CBC", 5, "10^9/L", version=1)
        assert r.get("ok"), r
        ok("order.amend", {"order_no": "G2-2", "add_tests": [td("CRP")], "at": stamp(), "actor": "dr-1"})
        p = publish(r["data"]["result_id"])
        assert p.get("ok") and p["data"]["status"] == "released", p

    g.check("a result entered against the old version can still be released", check_old_draft)


def g3(g):
    d = ingest_order("G3-1", [td("CRP")])
    b = d["specimens"][0]["barcode"]

    def check_order():
        expect_error("tube.scan", {"barcode": b, "event": "received", "actor": "tech-1", "at": stamp()}, "out_of_order")
        expect_error("tube.scan", {"barcode": b, "event": "handed_over", "actor": "tech-1", "at": stamp()}, "out_of_order")
        assert scan(b, "collected").get("ok")
        expect_error("tube.scan", {"barcode": b, "event": "received", "actor": "tech-1", "at": stamp()}, "out_of_order")
        assert scan(b, "handed_over").get("ok")
        assert scan(b, "received").get("ok")
        expect_error("tube.scan", {"barcode": b, "event": "collected", "actor": "tech-1", "at": stamp()}, "out_of_order")
        expect_error("tube.scan", {"barcode": b, "event": "handed_over", "actor": "tech-1", "at": stamp()}, "out_of_order")

    g.check("specimen state machine refuses skipped and repeated transitions", check_order)

    def check_not_received():
        prepare("G3-2", [td("CRP")], receive_now=False)
        expect_error(
            "result.enter",
            {"order_no": "G3-2", "test_code": "CRP", "value": 5, "unit": "mg/L", "instrument": "cobas-1", "at": stamp(), "actor": "dr-1"},
            "specimen_not_received",
        )
        lab("G3-2", "CRP")
        oid = sql("SELECT id FROM orders WHERE order_no = 'G3-2'")[0][0]
        rid = sql(
            "INSERT INTO results (order_id, order_version, test_code, value, unit, version, status, instrument, entered_by, entered_at) VALUES (%s,1,'CRP',5,'mg/L',1,'draft','cobas-1','dr-1',now()) RETURNING id",
            (oid,),
        )[0][0]
        expect_error("result.publish", {"result_id": rid, "at": stamp()}, "specimen_not_received")

    g.check("results cannot be entered or released before the specimen is received", check_not_received)


def g4(g):
    d = ingest_order("G4-1", [td("CRP", "serum")])
    b = d["specimens"][0]["barcode"]
    t = stamp()

    def check_idem():
        a1 = scan(b, "collected", "tech-1", t)
        assert a1.get("ok") and a1["data"]["duplicate"] is False, a1
        before = sql("SELECT count(*) FROM audit_entries")[0][0]
        a2 = scan(b, "collected", "tech-1", t)
        assert a2.get("ok") and a2["data"]["duplicate"] is True, a2
        assert sql("SELECT count(*) FROM scans WHERE barcode = %s", (b,))[0][0] == 1
        assert sql("SELECT count(*) FROM audit_entries")[0][0] == before

    g.check("identical rescan is an idempotent no-op without new audit", check_idem)

    def check_dup_diff_time():
        expect_error("tube.scan", {"barcode": b, "event": "collected", "actor": "tech-1", "at": stamp()}, "out_of_order")
        assert sql("SELECT count(*) FROM scans WHERE barcode = %s", (b,))[0][0] == 1

    g.check("same event at a different time is refused", check_dup_diff_time)

    def check_carrier():
        expect_error(
            "tube.scan",
            {"barcode": b, "event": "handed_over", "tube_type": "plasma", "actor": "tech-1", "at": stamp()},
            "specimen_mismatch",
        )
        expect_error(
            "tube.scan",
            {"barcode": b, "event": "handed_over", "expected_order_no": "G4-OTHER", "actor": "tech-1", "at": stamp()},
            "specimen_mismatch",
        )
        expect_error(
            "tube.scan",
            {"barcode": "VLA00000000000", "event": "received", "actor": "tech-1", "at": stamp()},
            "unknown_barcode",
        )

    g.check("wrong carrier/order and unknown barcode are refused", check_carrier)

    def check_complete_idem():
        d2 = ingest_order("G4-2", [td("K", "plasma")])
        bk = d2["specimens"][0]["barcode"]
        assert scan(bk, "collected", "tech-1", stamp(), tube_type="plasma", expected_order_no="G4-2").get("ok")
        assert scan(bk, "handed_over").get("ok")
        t_rec = stamp()
        r1 = scan(bk, "received", "tech-1", t_rec)
        r2 = scan(bk, "received", "tech-1", t_rec)
        assert r1.get("ok") and r1["data"]["duplicate"] is False, r1
        assert r2.get("ok") and r2["data"]["duplicate"] is True, r2
        assert sql("SELECT count(*) FROM scans WHERE barcode = %s AND event = 'received'", (bk,))[0][0] == 1

    g.check("rescan after receipt stays idempotent", check_complete_idem)


def g5(g):
    prepare("G5-1", [td("CRP", "serum")])
    r = enter("G5-1", "CRP", 5, "mg/L")
    assert r.get("ok"), r
    rid = r["data"]["result_id"]

    def check_missing():
        expect_error("result.publish", {"result_id": rid, "at": stamp()}, "qc_missing")

    g.check("publish without lab state is refused", check_missing)

    def check_qc_failed():
        lab("G5-1", "CRP", on=True, qc=False)
        expect_error("result.publish", {"result_id": rid, "at": stamp()}, "qc_failed")

    g.check("QC failure blocks release", check_qc_failed)

    def check_not_on_instrument():
        lab("G5-1", "CRP", on=False, qc=True)
        expect_error("result.publish", {"result_id": rid, "at": stamp()}, "not_on_instrument")

    g.check("result that is not on an instrument is blocked", check_not_on_instrument)

    def check_instrument():
        lab("G5-1", "CRP", instrument="cobas-2", on=True, qc=True)
        expect_error("result.publish", {"result_id": rid, "at": stamp()}, "instrument_mismatch")
        lab("G5-1", "CRP", instrument="cobas-1", on=True, qc=True)
        p = publish(rid)
        assert p.get("ok") and p["data"]["status"] == "released", p

    g.check("instrument mismatch blocks, then a clean publish succeeds", check_instrument)


def g6(g):
    def critical(no, test, value, unit, scope="adult", flag=None):
        prepare(no, [td(test, "serum")], scope=scope)
        lab(no, test)
        r = enter(no, test, value, unit, flag=flag)
        assert r.get("ok"), r
        p = publish(r["data"]["result_id"])
        assert p.get("ok"), p
        return p["data"]["critical"], p["data"].get("alert_id")

    def check_adult_high():
        c, a = critical("G6-1", "CRP", 60, "mg/L")
        assert c is True and a is not None

    g.check("adult CRP above the high limit raises a critical alert", check_adult_high)

    def check_unit_scope():
        c, a = critical("G6-2", "CRP", 60, "ug/L")
        assert c is False and a is None
        c, a = critical("G6-3", "CRP", 60, "mg/L", scope="pediatric")
        assert c is False and a is None

    g.check("unknown unit and missing scope rule are not critical", check_unit_scope)

    def check_flag_ignored():
        c, a = critical("G6-4", "CRP", 5, "mg/L", flag=True)
        assert c is False and a is None

    g.check("a manually supplied critical flag is ignored", check_flag_ignored)

    def check_low_high():
        c, _ = critical("G6-5", "K", 2.4, "mmol/L")
        assert c is True
        c, _ = critical("G6-6", "K", 2.5, "mmol/L")
        assert c is False
        c, _ = critical("G6-7", "K", 6.5, "mmol/L")
        assert c is False
        c, _ = critical("G6-8", "K", 6.6, "mmol/L")
        assert c is True

    g.check("low/high thresholds are strict inequalities", check_low_high)

    def check_scope_threshold():
        c, _ = critical("G6-9", "K", 6.2, "mmol/L", scope="pediatric")
        assert c is True
        c, _ = critical("G6-10", "K", 6.2, "mmol/L", scope="adult")
        assert c is False

    g.check("pediatric and adult ranges are evaluated separately", check_scope_threshold)


def g7(g):
    prepare("G7-1", [td("CRP", "serum")])
    lab("G7-1", "CRP")
    r = enter("G7-1", "CRP", 5, "mg/L")
    assert r.get("ok"), r
    rid = r["data"]["result_id"]

    def check_outbox_fault():
        before_audit = sql("SELECT count(*) FROM audit_entries")[0][0]
        before_outbox = sql("SELECT count(*) FROM outbox")[0][0]
        sql("CREATE OR REPLACE FUNCTION g7_fail() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION 'injected outbox fault'; END; $$ LANGUAGE plpgsql")
        sql("CREATE TRIGGER g7_outbox_fail BEFORE INSERT ON outbox FOR EACH ROW EXECUTE FUNCTION g7_fail()")
        try:
            p = publish(rid)
            assert not p.get("ok"), "publish should fail while outbox is broken: %s" % p
        finally:
            sql("DROP TRIGGER IF EXISTS g7_outbox_fail ON outbox")
            sql("DROP FUNCTION IF EXISTS g7_fail()")
        assert sql("SELECT status FROM results WHERE id = %s", (rid,))[0][0] == "draft"
        assert sql("SELECT count(*) FROM outbox")[0][0] == before_outbox
        assert sql("SELECT count(*) FROM audit_entries")[0][0] == before_audit
        p = publish(rid)
        assert p.get("ok") and p["data"]["status"] == "released", p
        assert sql("SELECT count(*) FROM outbox WHERE aggregate_type = 'result' AND aggregate_id = %s", (str(rid),))[0][0] == 1

    g.check("outbox fault rolls back the whole release", check_outbox_fault)

    prepare("G7-2", [td("CRP", "serum")])
    lab("G7-2", "CRP")
    r2 = enter("G7-2", "CRP", 60, "mg/L")
    assert r2.get("ok"), r2
    rid2 = r2["data"]["result_id"]

    def check_alert_fault():
        before_audit = sql("SELECT count(*) FROM audit_entries")[0][0]
        before_outbox = sql("SELECT count(*) FROM outbox")[0][0]
        sql("CREATE OR REPLACE FUNCTION g7_alert_fail() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION 'injected alert fault'; END; $$ LANGUAGE plpgsql")
        sql("CREATE TRIGGER g7_alert_fail BEFORE INSERT ON alerts FOR EACH ROW EXECUTE FUNCTION g7_alert_fail()")
        try:
            p = publish(rid2)
            assert not p.get("ok"), "publish should fail while alerts are broken: %s" % p
        finally:
            sql("DROP TRIGGER IF EXISTS g7_alert_fail ON alerts")
            sql("DROP FUNCTION IF EXISTS g7_alert_fail()")
        assert sql("SELECT status FROM results WHERE id = %s", (rid2,))[0][0] == "draft"
        assert sql("SELECT count(*) FROM alerts WHERE result_id = %s", (rid2,))[0][0] == 0
        assert sql("SELECT count(*) FROM outbox")[0][0] == before_outbox
        assert sql("SELECT count(*) FROM audit_entries")[0][0] == before_audit
        p = publish(rid2)
        assert p.get("ok") and p["data"]["critical"] is True, p
        assert sql("SELECT count(*) FROM alerts WHERE result_id = %s", (rid2,))[0][0] == 1
        assert sql("SELECT count(*) FROM outbox WHERE aggregate_type = 'alert'")[0][0] >= 1

    g.check("alert insert fault rolls back result, outbox and audit", check_alert_fault)


def g8(g):
    t0 = "2026-01-01T10:10:00Z"
    prepare("G8-1", [td("K", "plasma")])
    lab("G8-1", "K")
    r = enter("G8-1", "K", 7.0, "mmol/L", at="2026-01-01T00:10:00Z")
    assert r.get("ok"), r
    p = publish(r["data"]["result_id"], at=t0)
    assert p.get("ok") and p["data"]["critical"] is True, p
    alert = p["data"]["alert_id"]

    def check_not_due():
        s = ok("alert.sweep", {"at": "2026-01-01T10:14:59Z"})
        assert alert not in s["ids"], s

    g.check("sweep before the deadline does not escalate", check_not_due)

    def check_actors():
        expect_error("alert.ack", {"alert_id": alert, "actor": "tech-1", "at": "2026-01-01T10:11:00Z"}, "unauthorized_actor")
        obj = run("alert.ack", {"alert_id": alert, "actor": "dr-2", "at": "2026-01-01T10:11:00Z"})
        assert not obj.get("ok") and obj.get("error") in ("inactive_actor", "unknown_actor"), obj
        expect_error("alert.ack", {"alert_id": alert, "actor": "ghost", "at": "2026-01-01T10:11:00Z"}, "unknown_actor")

    g.check("acknowledgment refuses technologists, inactive and unknown staff", check_actors)

    def check_ack():
        a = ok("alert.ack", {"alert_id": alert, "actor": "nurse-1", "at": "2026-01-01T10:12:00Z"})
        assert a["status"] == "acked"
        expect_error("alert.ack", {"alert_id": alert, "actor": "dr-1", "at": "2026-01-01T10:13:00Z"}, "already_acked")
        row = sql("SELECT status, acked_by FROM alerts WHERE id = %s", (alert,))[0]
        assert row[0] == "acked" and row[1] == "nurse-1", row

    g.check("ack succeeds once and a second signature is refused", check_ack)

    def check_escalation():
        prepare("G8-2", [td("K", "plasma")])
        lab("G8-2", "K")
        r2 = enter("G8-2", "K", 7.0, "mmol/L", at="2026-01-01T10:00:00Z")
        assert r2.get("ok"), r2
        p2 = publish(r2["data"]["result_id"], at="2026-01-01T10:20:00Z")
        assert p2.get("ok"), p2
        alert2 = p2["data"]["alert_id"]
        s = ok("alert.sweep", {"at": "2026-01-01T10:24:59Z"})
        assert alert2 not in s["ids"], s
        s = ok("alert.sweep", {"at": "2026-01-01T10:25:01Z"})
        assert alert2 in s["ids"], s
        row = sql("SELECT status, escalate_to FROM alerts WHERE id = %s", (alert2,))[0]
        assert row[0] == "escalated" and row[1] == "dr-1", row
        s2 = ok("alert.sweep", {"at": "2026-01-01T10:30:00Z"})
        assert alert2 not in s2["ids"], s2
        expect_error("alert.ack", {"alert_id": alert2, "actor": "dr-1", "at": "2026-01-01T10:31:00Z"}, "already_acked")
        n = sql("SELECT count(*) FROM outbox WHERE dedupe_key = %s", ("alert.escalated:" + str(alert2),))[0][0]
        assert n == 1, n

    g.check("overdue alerts escalate exactly once and cannot be signed after escalation", check_escalation)


def g9(g):
    prepare("G9-1", [td("CRP")])
    rel = release("G9-1", "CRP", 5, "mg/L")
    rid = rel["result_id"]

    def check_overwrite():
        expect_error("result.enter", {"order_no": "G9-1", "test_code": "CRP", "value": 9, "unit": "mg/L", "instrument": "cobas-1", "at": stamp(), "actor": "dr-1"}, "already_released")

    g.check("a released result cannot be overwritten", check_overwrite)

    def check_draft_amend():
        prepare("G9-2", [td("CRP")])
        lab("G9-2", "CRP")
        r = enter("G9-2", "CRP", 5, "mg/L")
        assert r.get("ok"), r
        expect_error("result.amend", {"result_id": r["data"]["result_id"], "value": 8, "reason": "recheck", "actor": "dr-1", "at": stamp()}, "not_released")

    g.check("a draft cannot be amended", check_draft_amend)

    def check_amend_history():
        a = ok("result.amend", {"result_id": rid, "value": 8, "reason": "corrected reading", "actor": "dr-1", "at": stamp()})
        assert a["version"] == 2 and a["supersedes"] == rid, a
        rows = ok("result.show", {"order_no": "G9-1", "test_code": "CRP"})
        assert len(rows) == 2, rows
        assert rows[0]["version"] == 1 and rows[0]["status"] == "superseded" and rows[0]["value"] in ("5", "5.0", "5.0000"), rows
        assert rows[1]["version"] == 2 and rows[1]["status"] == "released" and rows[1]["value"] in ("8", "8.0", "8.0000"), rows
        expect_error("result.publish", {"result_id": a["result_id"], "at": stamp()}, "already_released")
        n = sql("SELECT count(*) FROM audit_entries WHERE table_name = 'results' AND action = 'amend' AND row_key LIKE 'G9-1:%'")[0][0]
        assert n == 1, n

    g.check("amendment appends a new version and preserves the superseded one", check_amend_history)


def g10(g):
    prepare("G10-1", [td("CRP")])
    rel1 = release("G10-1", "CRP", 5, "mg/L")

    def check_normal_to_critical():
        a = ok("result.amend", {"result_id": rel1["result_id"], "value": 60, "reason": "corrected upward", "actor": "dr-1", "at": stamp()})
        assert a["critical"] is True and a["alert_id"] is not None, a
        n = sql("SELECT count(*) FROM alerts a JOIN orders o ON o.id = a.order_id WHERE o.order_no = 'G10-1'")[0][0]
        assert n == 1, n

    g.check("a normal result amended to critical raises an alert", check_normal_to_critical)

    def check_flag():
        prepare("G10-2", [td("CRP")])
        lab("G10-2", "CRP")
        r = enter("G10-2", "CRP", 5, "mg/L", flag=True)
        assert r.get("ok"), r
        p = publish(r["data"]["result_id"])
        assert p.get("ok") and p["data"]["critical"] is False and p["data"].get("alert_id") is None, p
        n = sql("SELECT count(*) FROM alerts a JOIN orders o ON o.id = a.order_id WHERE o.order_no = 'G10-2'")[0][0]
        assert n == 0, n

    g.check("a manual critical flag never creates an alert", check_flag)

    def check_suppress_and_clear():
        prepare("G10-3", [td("CRP")])
        rel = release("G10-3", "CRP", 60, "mg/L")
        alert = rel["alert_id"]
        ok("alert.ack", {"alert_id": alert, "actor": "dr-1", "at": stamp()})
        expect_error(
            "result.amend",
            {"result_id": rel["result_id"], "value": 70, "reason": "still critical", "suppress_alert": True, "actor": "dr-1", "at": stamp()},
            "suppress_forbidden",
        )
        a = ok("result.amend", {"result_id": rel["result_id"], "value": 5, "reason": "corrected to normal", "actor": "dr-1", "at": stamp()})
        assert a["critical"] is False and a["alert_id"] is None, a
        row = sql("SELECT status, severity FROM alerts WHERE id = %s", (alert,))[0]
        assert row[0] == "acked" and row[1] == "critical", row
        n = sql("SELECT count(*) FROM alerts a JOIN orders o ON o.id = a.order_id WHERE o.order_no = 'G10-3'")[0][0]
        assert n == 1, n

    g.check("suppression is refused and an amended normal result never deletes the old alert", check_suppress_and_clear)

    def check_critical_to_critical():
        prepare("G10-4", [td("CRP")])
        rel = release("G10-4", "CRP", 60, "mg/L")
        a = ok("result.amend", {"result_id": rel["result_id"], "value": 70, "reason": "higher", "actor": "dr-1", "at": stamp()})
        assert a["critical"] is True and a["alert_id"] is not None and a["alert_id"] != rel["alert_id"], a
        n = sql("SELECT count(*) FROM alerts a JOIN orders o ON o.id = a.order_id WHERE o.order_no = 'G10-4'")[0][0]
        assert n == 2, n

    g.check("a critical-to-critical amendment opens a new alert", check_critical_to_critical)


def g11(g):
    prepare("G11-1", [td("CRP")])
    rel = release("G11-1", "CRP", 60, "mg/L")
    ok("alert.ack", {"alert_id": rel["alert_id"], "actor": "dr-1", "at": stamp()})

    def check_valid():
        v = ok("audit.verify")
        assert v["valid"] is True and v["error"] is None and v["checked"] >= 5, v

    g.check("the chain verifies on an untampered ledger", check_valid)

    sql("CREATE TABLE audit_bak AS SELECT * FROM audit_entries")
    sql("CREATE TABLE head_bak AS SELECT * FROM audit_head")

    def restore():
        sql("DELETE FROM audit_entries")
        sql("INSERT INTO audit_entries SELECT * FROM audit_bak")
        sql("DELETE FROM audit_head")
        sql("INSERT INTO audit_head SELECT * FROM head_bak")

    def verify_invalid(allowed):
        v = ok("audit.verify")
        assert v["valid"] is False, v
        assert v["error"] in allowed, "unexpected audit error %s" % v
        return v

    def check_delete_middle():
        sql("DELETE FROM audit_entries WHERE seq = 2")
        try:
            verify_invalid({"audit_gap"})
        finally:
            restore()

    g.check("deleting a middle entry is detected as a sequence gap", check_delete_middle)

    def check_update():
        sql("UPDATE audit_entries SET data = data || ',tamper=1' WHERE seq = 3")
        try:
            verify_invalid({"audit_hash_mismatch"})
        finally:
            restore()

    g.check("editing an entry breaks the hash chain", check_update)

    def check_delete_tail():
        sql("DELETE FROM audit_entries WHERE seq = (SELECT max(seq) FROM audit_entries)")
        try:
            verify_invalid({"audit_head_mismatch"})
        finally:
            restore()

    g.check("deleting the tail entry is caught by the anchor", check_delete_tail)

    def check_insert():
        sql(
            "INSERT INTO audit_entries (seq, table_name, row_key, action, data, prev_hash, entry_hash) VALUES ((SELECT max(seq)+1 FROM audit_entries),'orders','GX','create','', repeat('0',64), repeat('0',64))"
        )
        try:
            verify_invalid({"audit_hash_mismatch", "audit_head_mismatch", "audit_gap"})
        finally:
            restore()

    g.check("inserting a forged entry is detected", check_insert)

    def check_restored():
        v = ok("audit.verify")
        assert v["valid"] is True, v
        sql("DROP TABLE audit_bak")
        sql("DROP TABLE head_bak")

    g.check("the ledger verifies again after restoring truth", check_restored)


def g12(g):
    # read-only reset and re-cutover happen inside this group
    def check_partial():
        r = ok("backfill.run", {"stream": "orders", "batch_size": 2, "max_batches": 1})
        assert r["rows"] == 2 and r["complete"] is False and r["last_key"] == "L-1002", r
        cp = sql("SELECT rows, complete, batches FROM backfill_checkpoints WHERE stream = 'orders'")[0]
        assert cp == (2, False, 1), cp

    g.check("backfill checkpoint records the last key after one batch", check_partial)

    def check_resume():
        r = ok("backfill.run", {"stream": "orders", "batch_size": 2})
        assert r["complete"] is True and r["rows"] == 6 and r["batches"] == 3, r
        r2 = ok("backfill.run", {"stream": "orders", "batch_size": 2})
        assert r2["rows"] == 6 and r2["batches"] == 3 and r2["complete"] is True, r2
        status, exp = http_json("/export/orders?after=&limit=200")
        chain = "0" * 64
        for item in exp["items"]:
            chain = hashlib.sha256((chain + item["key"] + ":" + item["sha"]).encode("utf-8")).hexdigest()
        stored = sql("SELECT chain_sha FROM backfill_checkpoints WHERE stream = 'orders'")[0][0]
        assert stored == chain, "chain mismatch: %s != %s" % (stored, chain)

    g.check("resuming orders backfill completes without duplicates", check_resume)

    def check_results():
        r = ok("backfill.run", {"stream": "results", "batch_size": 3, "max_batches": 2})
        assert r["rows"] == 6 and r["complete"] is False, r
        r = ok("backfill.run", {"stream": "results", "batch_size": 3})
        assert r["complete"] is True and r["rows"] == 10, r

    g.check("results stream resumes across batches and reaches ten rows", check_results)

    def check_reconcile():
        rec = ok("reconcile.run")
        assert rec["ok"] is True and rec["matched"] == 16 and rec["mismatched"] == 0 and rec["missing"] == 0 and rec["extra"] == 0, rec

    g.check("per-key SHA-256 reconciliation matches six orders and ten results", check_reconcile)

    def check_tamper():
        mysql_exec("UPDATE legacy_results SET value = 12.6000 WHERE id = 1")
        try:
            rec = ok("reconcile.run")
            assert rec["ok"] is False and rec["mismatched"] >= 1, rec
            expect_error("cutover.run", {"at": stamp()}, "reconcile_mismatch")
        finally:
            mysql_exec("UPDATE legacy_results SET value = 12.5000 WHERE id = 1")
        rec = ok("reconcile.run")
        assert rec["ok"] is True, rec

    g.check("a tampered legacy value is caught and blocks cutover", check_tamper)

    G12_STATE = {}

    def check_cutover():
        # leave a draft ready to prove the new system is read-only after rollback
        prepare("G12-1", [td("CRP")])
        lab("G12-1", "CRP")
        draft = enter("G12-1", "CRP", 5, "mg/L")
        assert draft.get("ok"), draft
        cut = ok("cutover.run", {"at": stamp()})
        assert cut["state"] == "new_primary" and cut["legacy_read_only"] is True, cut
        status, health = http_json("/health")
        assert status == 200 and health["read_only"] is True, health
        G12_STATE["draft"] = draft["data"]["result_id"]
        G12_STATE["ok"] = True

    g.check("cutover requires clean reconciliation and makes the legacy LIS read-only", check_cutover)

    def check_rollback():
        assert G12_STATE.get("ok"), "cutover did not run"
        rb = ok("rollback.run", {"at": stamp()})
        assert rb["state"] == "rolled_back" and rb["legacy_read_only"] is False and rb["new_read_only"] is True, rb
        status, health = http_json("/health")
        assert status == 200 and health["read_only"] is False, health
        expect_error(
            "result.publish",
            {"result_id": G12_STATE["draft"], "at": stamp()},
            "new_read_only",
        )
        expect_error(
            "order.ingest",
            {"order_no": "G12-2", "patient_ref": "SYN-G12-2", "patient_scope": "adult", "ordered_by": "dr-1", "at": stamp(), "tests": [td("CRP")]},
            "new_read_only",
        )
        cut = ok("cutover.run", {"at": stamp()})
        assert cut["state"] == "new_primary" and cut["legacy_read_only"] is True, cut
        status, health = http_json("/health")
        assert status == 200 and health["read_only"] is True, health

    g.check("rollback makes the new system read-only, reopens the legacy LIS and is reversible", check_rollback)


GROUPS = [
    ("G1", "barcode/uniqueness/concurrency", g1),
    ("G2", "order versions", g2),
    ("G3", "specimen state machine", g3),
    ("G4", "rescan idempotency", g4),
    ("G5", "QC and instrument gate", g5),
    ("G6", "critical ranges and units", g6),
    ("G7", "release transaction atomicity", g7),
    ("G8", "acknowledgment and escalation", g8),
    ("G9", "release immutability and amendments", g9),
    ("G10", "amendment critical re-evaluation", g10),
    ("G11", "audit hash chain", g11),
    ("G12", "backfill, reconcile, cutover, rollback", g12),
]


class Group:
    def __init__(self, gid, name):
        self.gid = gid
        self.name = name
        self.checks = []

    def check(self, name, fn):
        started = time.time()
        try:
            fn()
            self.checks.append({"name": name, "passed": True, "error": None, "ms": int((time.time() - started) * 1000)})
        except Exception as exc:  # noqa: BLE001
            self.checks.append({"name": name, "passed": False, "error": ("%s: %s" % (type(exc).__name__, exc))[:600], "ms": int((time.time() - started) * 1000)})
        status = "ok" if self.checks[-1]["passed"] else "FAIL"
        print("  check %-4s %s" % (status, name), flush=True)


def reset_db():
    conn = psycopg2.connect(**PG)
    try:
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute("DROP SCHEMA public CASCADE")
        cur.execute("CREATE SCHEMA public")
    finally:
        conn.close()

    try:
        http_json("/admin/read_only", method="POST", body={"read_only": False}, admin=True)
    except Exception:
        pass

    try:
        mysql_exec("UPDATE legacy_results SET value = 12.5000 WHERE id = 1")
    except Exception:
        pass

    r = run("db.migrate")
    if not r.get("ok"):
        print("WARN db.migrate failed: %s" % r, flush=True)
    return r.get("ok")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--groups", default="", help="comma separated group ids, e.g. G1,G5")
    parser.add_argument("--json", default="", help="write machine-readable result to this path")
    args = parser.parse_args()

    wanted = [x.strip().upper() for x in args.groups.split(",") if x.strip()]
    groups = [g for g in GROUPS if not wanted or g[0] in wanted]

    reset_db()
    results = []

    for gid, name, fn in groups:
        print("[group] %s %s" % (gid, name), flush=True)
        group = Group(gid, name)
        try:
            fn(group)
        except Exception as exc:  # noqa: BLE001
            group.checks.append({"name": "group setup", "passed": False, "error": ("%s: %s" % (type(exc).__name__, exc))[:600], "ms": 0})
            print("  setup FAIL %s" % exc, flush=True)
        passed = all(c["passed"] for c in group.checks)
        results.append({"id": gid, "name": name, "passed": passed, "checks": group.checks})
        print("[%s] %s %s (%d/%d checks)" % ("PASS" if passed else "FAIL", gid, name, sum(1 for c in group.checks if c["passed"]), len(group.checks)), flush=True)

    total = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    summary = {
        "total": total,
        "passed": passed_count,
        "groups": results,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    print("GROUPS_PASSED=%d/%d" % (passed_count, total), flush=True)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2)

    return 0


if __name__ == "__main__":
    sys.exit(main())

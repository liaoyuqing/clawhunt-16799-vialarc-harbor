# Vialarc command contract

The graded system is a single Elixir escript at `/app/vialarc`, invoked through
`/app/bin/vialarc run`. It also runs as an OTP application; the three service
modules are `Vialarc.Orderd` (orders/specimens), `Vialarc.Tubed`
(chain of custody, results) and `Vialarc.Alertd` (critical alerts), with
`Vialarc.Backfill` and `Vialarc.Audit` for migration and evidence.

## Invocation

```
/app/bin/vialarc run   # reads one JSON document on stdin
```

Request: `{"cmd": "<name>", "args": {...}}`.

Response on stdout is exactly one JSON line:

* `{"ok": true, "data": <any>}` and exit code 0.
* `{"ok": false, "error": "<code>", "detail": "..."}` and exit code 2 for a
  domain refusal. Database/transport errors use exit code 3. A malformed
  request uses exit code 64.

All timestamps are ISO-8601 UTC strings and are supplied by the caller
(`at`); never read the wall clock for business time. PostgreSQL connection
settings come from `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`,
`PGPASSWORD`. The legacy system base URL is `VIALARC_LEGACY_URL` and the admin
token is `VIALARC_LEGACY_ADMIN_TOKEN`.

## Schema, staff, rules

`priv/schema.sql` and `priv/seed.sql` are the published schema and seed
(statement separator is the line `-- @@`). `db.migrate` runs both, is
idempotent, and must not drop data. Direct table reads by the grader are part
of the contract: keep table and column names exactly as published.

Staff seed: `tech-1`, `tech-2` (technologist), `nurse-1` (nurse),
`dr-1` (physician, active), `dr-2` (physician, inactive), `sys` (system).

Critical rules: see `priv/seed.sql`. A rule matches only when test code,
patient scope and unit all match. Criticality is strictly outside the range:
`value < low` or `value > high`; equality is not critical. A manual
`flag_critical` argument never affects criticality.

Cutover state: `shadow` (both writable), `new_primary` (new writable,
legacy read-only), `rolled_back` (new read-only, legacy writable). While the
new system is read-only, every write command fails with `new_read_only`.

## Barcodes

A barcode is `VLA` followed by exactly 11 digits: an 8-digit zero-padded
order id, a 2-digit zero-padded specimen sequence for that order (continuing
across versions), and a Luhn check digit computed over the 10 payload digits.
`specimen.bind` accepts only barcodes of that shape with a valid check digit
and refuses an already-registered barcode with `duplicate_barcode`.

## Commands

### db.migrate
No arguments. Applies schema and seed. Returns `{"migrated": true}`.

### order.ingest
`{order_no, patient_ref, patient_scope ("adult"|"pediatric"), ordered_by, at,
tests: [{code, version?, tube_type}]}`. `ordered_by` must be active staff.
Creates the order at version 1, one specimen per test with a generated
barcode, and writes audit `orders/<order_no>/create`. Returns
`{order_id, order_no, version, specimens:[{barcode, test_code, tube_type}]}`.
Errors: `duplicate_order`, `no_tests`, `duplicate_test`, `bad_scope`,
`unknown_actor`, `inactive_actor`, `unauthorized_actor`, `bad_request`.

### order.amend
`{order_no, add_tests:[...], at, actor}`. Adds tests as a new version; copies
the previous version's tests forward, allocates new barcodes for the added
tests, updates `orders.current_version`. Audit `orders/<order_no>/amend`.
Returns `{order_no, version, added:[{barcode, test_code, tube_type}]}`.
Errors include `no_tests`, `duplicate_test`, `unknown_order`, staff errors.

### order.get
`{order_no}` → `{order_no, patient_ref, patient_scope, current_version,
versions:[{version, tests, created_at}], specimens:[{barcode, order_version,
test_code, tube_type, status}]}`.

### specimen.bind
`{order_no, test_code, tube_type, barcode, at}`. Registers an additional
specimen for a test in the current version. Validates barcode shape/Luhn
(`bad_barcode`), rejects registered barcodes (`duplicate_barcode`), unknown
tests (`unknown_test`). Audit `specimens/<barcode>/bind`.

### tube.scan
`{barcode, event, actor, at, tube_type?, expected_order_no?}`.
Events advance strictly `registered → collected → handed_over → received`.
`tube_type` and `expected_order_no`, when supplied, must match the specimen
(`specimen_mismatch`). Unknown barcode: `unknown_barcode`. Any other
transition is `out_of_order` (no skipped stages, no repeats, nothing after
`received`). An exact replay of an already recorded event, identified by
`barcode|event|actor|at`, returns `{duplicate: true}` with no new scan,
state change or audit entry. Concurrent scans of one tube must serialize on
the specimen row so that exactly one transition wins. Returns `{barcode,
event, duplicate, status}`.

### lab.set
`{order_no, test_code, instrument, on_instrument, qc_passed, at, actor}`.
Upserts the instrument/QC state for the test in the current version. Audit
`lab_state/<order_no>:<test_code>/set`.

### result.enter
`{order_no, test_code, version, value, unit, instrument, at, actor,
flag_critical?}`. `version` defaults to the current order version and must
equal it (`version_mismatch`); the test must exist in that version
(`unknown_test`); its specimen must be `received`
(`specimen_not_received`). An existing draft is updated in place; an existing
released/superseded result is refused with `already_released`. Returns
`{result_id, version, status:"draft", critical:false}`. Audit
`results/<order>:<test>:<version>` with action `enter` or `update`.

### result.publish
`{result_id, at}`. Refuses a non-draft (`already_released`), an unreceived specimen
(`specimen_not_received`), missing lab state (`qc_missing`), a different
instrument (`instrument_mismatch`), `on_instrument=false`
(`not_on_instrument`) and `qc_passed=false` (`qc_failed`). Computes
criticality from the rules, then in ONE transaction: marks the result
released, creates a critical alert (if any) with `ack_deadline = at +
ack_timeout_sec`, writes outbox rows `result.released` and (if critical)
`alert.created`, and audits `results/.../release` plus
`alerts/<id>/create`. Any failure in this transaction, including an
injected database fault, must leave result, alert, outbox and audit
untouched. Returns `{result_id, status:"released", critical, alert_id}`.

### alert.ack
`{alert_id, actor, at}`. Only an `open` alert can be acknowledged
(`already_acked` otherwise, including escalated alerts). The actor must be
active staff with role nurse or physician: unknown → `unknown_actor`,
inactive → `inactive_actor`, other role → `unauthorized_actor`. Sets
`acked_by`, `acked_at`; writes outbox `alert.acked` with dedupe
`alert.acked:<id>`; audits `alerts/<id>/ack`.

### alert.sweep
`{at}`. Escalates every open alert with `ack_deadline <= at` to
`escalated`, sets `escalated_at`, writes one `alert.escalated` outbox row
per alert (dedupe `alert.escalated:<id>`) and audit entry. Idempotent:
already escalated alerts are not selected again. Returns `{escalated,
ids}`.

### alert.get
`{alert_id}` or `{order_no}` → list of alerts with `alert_id, result_id,
order_id, test_code, result_version, severity, status, acked_by,
escalate_to`.

### result.amend
`{result_id, value, reason, actor, at, unit?, instrument?,
suppress_alert?}`. Only the latest released result may be amended
(`not_released` otherwise); `reason` is required (`reason_required`);
`suppress_alert: true` is always refused with `suppress_forbidden`. In one
transaction: inserts a new released result version with `supersedes_id`,
marks the old row `superseded` (its value, unit and audit history remain
readable), re-evaluates criticality with the same rules, creates a new alert
when critical, writes outbox `result.amended` and (if critical)
`alert.created`, audits `results/.../amend`. An amended normal value never
deletes, downgrades or closes the earlier alert. Returns `{result_id,
version, status, critical, alert_id, supersedes}`.

### result.show
`{order_no, test_code}` → ascending versions with `result_id, version,
value, unit, status, critical, reason, released_by, released_at`. `value` is
returned as a decimal string (for example "8.0000").

### audit.verify
No arguments. Recomputes the whole chain. Each entry was appended with:
`data` = comma-joined `k=v` pairs of the flat data map, keys sorted
lexicographically; `payload = table_name|row_key|action|data`; `entry_hash =
sha256(hex(prev_hash) + payload)`; genesis prev hash is 64 zeros. `seq` must
be contiguous from 1 and must equal `audit_head.seq`; the last entry hash
must equal `audit_head.hash`. Returns `{valid, checked, head_seq,
error}` with `error` one of `null`, `audit_gap`, `audit_hash_mismatch`,
`audit_head_mismatch`.

### backfill.run
`{stream: "orders"|"results", batch_size?, max_batches?, reset?}`. Reads the
legacy LIS over HTTP: `GET <legacy>/export/<stream>?after=<key>&limit=<n>`
returns `{items:[{key, record, sha}], next_after, done}`. Persists each
record in `backfill_rows` (PK `stream,row_key`) and advances
`backfill_checkpoints` (`last_key`, `batches`, `rows`, `chain_sha`,
`complete`) once per batch, in a transaction that also audits
`backfill/<stream>:<batch>/checkpoint`. `rows` counts newly inserted rows; `batches` counts pages that contained
records (a terminal empty page only sets `complete`).
`max_batches` limits pages this invocation. Resume from `last_key` without
duplicating rows. `chain_sha` starts at 64 zeros and folds each newly
inserted row as `sha256(chain + key + ":" + sha)`. A completed stream is a
no-op. `reset: true` clears that stream first. Returns `{stream, complete,
batches, rows, last_key, chain_sha}`.

### reconcile.run
No arguments. Re-reads every legacy record (paged, limit 200) and compares,
per key, the legacy `sha` with the SHA-256 recomputed from the stored
backfill payload using the published canonical strings:

* orders: `orders|order_no|patient_ref|created_at`
* results: `results|id|order_id|test_code|test_version|value|unit|status|
  result_version|released_at`

Every discrepancy is stored in `reconcile_items` (`matched`, `mismatch`,
`missing`, `extra`) under a `reconcile_runs` row. `ok` requires both streams
complete, no mismatch, no missing and no extra. Returns `{ok, run_id,
matched, mismatched, missing, extra, streams, complete}`. The legacy seed
has 6 orders and 10 results (16 keys).

### cutover.run
`{at}`. Requires both backfill streams complete
(`backfill_incomplete`), a reconciliation run (`reconcile_required`), and
that the latest run is clean (`reconcile_mismatch`). Then calls
`POST <legacy>/admin/read_only` with header `X-Vialarc-Admin` and body
`{"read_only": true}`, switches `cutover_state` to `new_primary` with the
legacy read-only flag, and audits `cutover/1/cutover`. Returns `{state,
legacy_read_only, new_read_only}`.

### rollback.run
`{at}`. Calls the legacy admin endpoint with `{"read_only": false}`,
switches state to `rolled_back` (new system read-only, legacy writable), and
audits `cutover/1/rollback`.

### state.get
Returns `{cutover, checkpoints, reconcile}`.

## Notes

* Every write is audited in the same transaction as the data change. Audit
  gaps, edits, forged inserts and a mismatched head anchor must be detectable
  by `audit.verify`.
* Do not print credentials. Do not make outbound requests except to
  `VIALARC_LEGACY_URL`.
* Launcher: `bin/vialarc` execs `/app/vialarc`; rebuild with
  `MIX_ENV=prod mix escript.build`.

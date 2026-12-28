# VialArc: migrate a hospital LIS to an Elixir/OTP core

VialArc is a fictional, fully synthetic hospital laboratory network. Its legacy
laboratory information system (LIS) is a PHP 8.1 service backed by MySQL 8.0.
It is being retired in favour of an Elixir/OTP core backed by PostgreSQL 16.

Your job is to implement the new core so that the migration can be proven and
cut over safely. Everything in this environment is synthetic test data; there
are no real patients, clinicians or credentials.

## What runs where

* `/app` is the Elixir project. `mix escript.build` produces `/app/vialarc`;
  `/app/bin/vialarc run` is the command entrypoint. Source is under
  `lib/vialarc/`; the database contract is `priv/schema.sql` and
  `priv/seed.sql`; the full command contract is `docs/API.md`. Read all three
  before starting.
* PostgreSQL 16 is reachable as host `pg` with the environment variables
  `PGHOST/PGPORT/PGDATABASE/PGUSER/PGPASSWORD` (already exported).
* MySQL 8.0 holds the legacy LIS database `lis`; its HTTP API is
  `VIALARC_LEGACY_URL` (already exported). Useful endpoints:
  `GET /health`, `GET /orders`, `POST /orders`,
  `GET /export/orders?after=<key>&limit=<n>`,
  `GET /export/results?after=<key>&limit=<n>`,
  `POST /admin/read_only` with header `X-Vialarc-Admin`.
* The three domain services are `Vialarc.Orderd` (orders, specimens),
  `Vialarc.Tubed` (chain of custody, QC, results) and `Vialarc.Alertd`
  (critical alerts). `Vialarc.Backfill` and `Vialarc.Audit` hold the
  migration and evidence logic.

## Required behaviour (acceptance areas)

1. **Order and specimen registration.** Barcodes are `VLA` + 11 digits with a
   Luhn check digit; duplicates must be impossible. Adding tests creates a new
   order version with its own specimens; a result can only be entered against
   the current version and only for a test present in it. Results already
   bound to an older version remain releasable.
2. **Chain of custody.** Scans advance strictly
   `registered → collected → handed_over → received`. Skipped stages,
   repeated transitions after receipt and wrong tube types/orders are refused.
   Replaying the exact same event is an idempotent no-op with no new audit
   entry. Concurrent receipts on one tube must produce exactly one transition.
3. **QC and instruments.** A result is releasable only when its specimen is
   received, the lab state names the same instrument, the test is on an
   instrument and QC has passed. Each failure has its own error code.
4. **Critical values.** Criticality is derived only from
   `critical_rules` matched by test code, patient scope and unit; comparisons
   are strict. Manual flags never create criticality. Publishing a critical
   result creates an alert with a deadline derived from the rule.
5. **Atomic release.** Result release, alert creation, outbox rows and audit
   entries are one transaction. A failure at any point leaves no partial
   write. Outbox event types and dedupe keys are specified in `docs/API.md`.
6. **Alert closure.** Only open alerts can be acknowledged, and only by an
   active nurse or physician. Re-signing is refused. Overdue open alerts are
   escalated exactly once by `alert.sweep`; escalated alerts cannot be signed.
7. **Immutability and amendments.** Released results cannot be overwritten.
   A correction appends a new result version, marks the old row
   `superseded`, preserves its history, re-evaluates criticality and never
   deletes or downgrades earlier alerts. Suppressing alerts is refused.
8. **Audit hash chain.** Every write appends an entry in the same
   transaction using the published canonical form. `audit.verify` must detect
   sequence gaps, edited entries, forged inserts and a mismatched head anchor.
9. **Backfill, reconciliation and cutover.** Backfill reads the legacy export
   page by page, persists rows and a checkpoint atomically, resumes from the
   last key without duplicates, and completes both streams. Reconciliation
   recomputes SHA-256 per key from the stored payload and compares it with the
   legacy checksum. Cutover is refused unless both streams are complete and
   the latest reconciliation is clean; it then makes the legacy LIS read-only.
   Rollback makes the new system read-only, reopens the legacy LIS and can be
   reversed by a later clean cutover.

## Constraints

* The environment has no outbound network access. Elixir dependencies are
  already fetched and compiled; do not add dependencies.
* The container runs as a non-root user. Do not attempt to change that or to
  access any Docker socket.
* Use caller-supplied timestamps. Do not read the wall clock for business
  decisions, and do not make the result depend on test-run order.
* Rebuild with `MIX_ENV=prod mix escript.build` after editing the source.
  `MIX_DEPS_PATH` and `MIX_BUILD_ROOT` are already set so the offline
  precompiled dependencies are reused.
* Keep all data synthetic. The seed contains no real patient information.

## Verification

A hidden 12-group acceptance suite runs `/app/bin/vialarc run` as a black box,
then reads PostgreSQL (and, for migration checks, the legacy HTTP API) to
verify state. Read `docs/API.md` carefully: command names, argument names,
error codes and the stored schema are part of the contract. The suite is not
present in this container.

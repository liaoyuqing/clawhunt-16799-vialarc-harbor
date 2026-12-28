# Milestone breakdown

Six nodes, one dependency graph, one checkpoint per node. The execution order
is M0 → {M1A, M1B, M1C} → M2 → M3. The three M1 branches are independent of
each other and all consume the M0 corpus.

## M0 — Synthetic corpus and legacy LIS
* Author the MySQL 8.0 legacy schema and 16 synthetic records (6 orders, 10 results) with no real identifiers.
* Author the PHP 8.1 legacy API: health, order list/write, paged signed export, admin read-only switch.
* Pin container images and write the offline compose topology (main, pg, mysql, legacy).
* Checkpoint: `environment/mysql/init/02_seed.sql`; legacy health reports 6/10; PHP 8.1 image builds.

## M1A — Orders, barcodes and specimens
* Implement `Vialarc.Orderd`: order ingest, versioned amendments, Luhn barcodes, specimen bind.
* Implement the specimen state machine and idempotent scan path in `Vialarc.Tubed`.
* Checkpoint: `solution/reference/lib/vialarc/orderd.ex`.

## M1B — Results, QC, critical alerts and audit
* Implement lab state, result entry, atomic release with outbox and critical alerts, acknowledgment and sweep.
* Implement result amendments without deleting history, and the SHA-256 audit chain in `Vialarc.Audit`.
* Checkpoint: `solution/reference/lib/vialarc/alertd.ex`.

## M1C — Backfill, reconciliation and cutover
* Implement resumable paged backfill with checkpoints, chain digest and per-key SHA-256 reconciliation.
* Implement cutover/rollback with the legacy admin switch and new-system read-only mode.
* Checkpoint: `solution/reference/lib/vialarc/backfill.ex`.

## M2 — Grading suite and mutation testing
* Implement the 12-group black-box acceptance suite (`tests/grade.py`) and the host harness proving reference 12/12 and empty 0/12.
* Author 32 single-point mutants across all groups and run them to killed status.
* Checkpoint: `tests/grade.py`; evidence `evidence/ac2/grade.json`, `evidence/ac3/kill.jsonl`.

## M3 — Trial, red-team, rights and package
* Run one model trial on the stripped skeleton, run the 9-class anti-cheat audit, produce rights/SBOM evidence.
* Package README, task.toml, instruction, plan, licence and third-party notices; publish public repository.
* Checkpoint: `THIRD_PARTY.md`; evidence `evidence/ac4/plan.json`, `evidence/ac5/audit.json`, `evidence/ac6/rights.json`.

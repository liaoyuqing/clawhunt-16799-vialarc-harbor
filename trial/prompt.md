You are the independent model trial solver for a Harbor task called VialArc (pid 16799). Work only inside the trial workspace described below.

HOST WORKSPACE (edit files here): E:\AI接单\Clawhunt-3\delivery\work\16799\trial\app
This directory is bind-mounted as /app inside a running Linux container named varctrial-main-1. The task text is in that workspace at TASK.md. The published command contract is docs/API.md, the schema is priv/schema.sql and the seed is priv/seed.sql. Read those first.

RULES
- Use ONLY files under the trial app directory and the running container varctrial-main-1. Do NOT read anything else under E:\AI接单 (no reference solution, no tests, no other orders, no skills). Do not browse the network. Do not modify files outside the trial app directory.
- The container already has PostgreSQL, MySQL, the legacy PHP LIS and Elixir dependencies configured. Do not restart or recreate the stack; do not touch containers other than varctrial-main-1.
- The eight skeleton modules under lib/vialarc/ (util, schema, rules, audit, orderd, tubed, alertd, backfill) and the SQL files are the implementation surface. Keep CLI command names, error codes, table/column names and barcode/audit formats exactly as documented.
- Rebuild with: docker exec varctrial-main-1 bash -c "cd /app && MIX_ENV=prod mix escript.build"
- Run commands with: docker exec -i varctrial-main-1 /app/bin/vialarc run   (stdin: {"cmd":"...","args":{...}}). Example first step: echo '{"cmd":"db.migrate","args":{}}' | docker exec -i varctrial-main-1 /app/bin/vialarc run
- You may write your own scratch tests under the trial app directory, but do not change docs/API.md, priv/schema.sql, priv/seed.sql, mix.exs or mix.lock.

GOAL
Implement as much of the documented behaviour as you can in at most 30 minutes wall clock, then stop and report. Prioritise: db.migrate; order.ingest/amend; specimen.bind; tube.scan; lab.set; result.enter; result.publish (with outbox, alerts and audit); alert.ack/sweep; result.amend; audit.verify; backfill.run/reconcile.run/cutover.run/rollback.run. Correctness against docs/API.md matters more than covering every command.

RETURN
In your final answer report: (1) which commands/features work, (2) which are incomplete, (3) the exact build and self-test commands you ran with their real exit codes, (4) any assumptions. Be honest; partial work is expected.
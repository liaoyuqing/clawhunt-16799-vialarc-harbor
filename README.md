# VialArc — Hospital LIS migration Harbor task

An ultra-long-horizon engineering task: migrate a synthetic hospital
laboratory information system from PHP 8.1 + MySQL 8.0 to an Elixir/OTP
service suite on PostgreSQL 16, including resumable backfill, per-key SHA-256
reconciliation and a reversible cutover. All data is synthetic.

This repository is the complete task package: task definition, reproducible
offline environment, reference solution, hidden grading suite, mutation
evidence, milestone plan, model-trial record, anti-cheat audit and rights/SBOM.

## Layout

| Path | Purpose |
| --- | --- |
| `task.toml`, `instruction.md` | Harbor task definition and solver prompt |
| `environment/` | Dockerfile, compose topology, skeleton app, legacy PHP LIS, MySQL seed |
| `solution/reference.patch`, `solution/reference/`, `solution/solve.sh` | reference implementation |
| `tests/grade.py`, `tests/test.sh` | 12-group black-box acceptance suite and Harbor verifier entry |
| `checks/grade.py` | host harness proving reference 12/12 and empty 0/12 |
| `checks/mutate.py`, `mutants/` | 32 single-point mutants and kill harness |
| `plan/`, `ops/planlint.py` | milestone breakdown, dependency DAG, checkpoints |
| `ops/bootcheck.py` | three cold boots, offline/non-root/digest checks |
| `ops/audit.py` | 9-class anti-cheat audit over a reference stack |
| `ops/rights_scan.py`, `sbom.json`, `THIRD_PARTY.md`, `LICENSE` | provenance and licence evidence |
| `evidence/` | raw JSON/log evidence from real runs |
| `trial/` | trial prompt, trial app snapshot and protocol |

## Requirements

Docker (Engine + Compose v2), Python 3.9+ on the host for the harnesses, Git
for applying patches. The host harnesses drive Docker and need no Python
packages. Inside the task image, Python 3 with psycopg2 and the mysql/psql
clients are preinstalled.

Images are pinned by digest in `environment/docker-compose.yaml` and the two
Dockerfiles: Elixir 1.17.3, PHP 8.1-cli, MySQL 8.0.40, PostgreSQL 16.10. The
main runtime network is Docker-internal (no egress) and the container runs as
uid 1000 (`forge`).

## Reproduce

```bash
# Linux / macOS / WSL with bash
bash ops/bootcheck.sh        # -> ENV_READY boots=3 net=off digest=stable
bash checks/grade.sh         # -> GRADE ref=12/12 empty=0/12
bash checks/mutate.sh        # -> MUTANTS valid=32 killed=32 survived=0 timeout=0
python3 ops/planlint.py      # -> PLAN_OK nodes=6 checks=6/6 cycles=0
python3 ops/audit.py         # -> AUDIT_OK trials=1 attacks=9/9 blocked leaks=0 trace=complete
python3 ops/rights_scan.py   # -> RIGHTS_OK synthetic=all unknown=0 train=allowed
```

On Windows PowerShell (no working `bash` is required) run the Python entry
points directly with the same arguments:

```powershell
python ops\bootcheck.py
python checks\grade.py
python checks\mutate.py
python ops\planlint.py
python ops\audit.py
python ops\rights_scan.py
```

The shell scripts are one-line wrappers around those files. `checks/grade.py`
builds two images from `environment/` (reference-patched and untouched
skeleton), boots isolated Compose projects with fresh volumes and executes
`tests/grade.py` in each main container. `checks/mutate.py` copies one mutated
source file at a time into a running reference container, rebuilds offline
and runs the mutant's target group.

## Running the task manually

```bash
docker compose -f environment/docker-compose.yaml -p vialarc up -d --wait
docker compose -f environment/docker-compose.yaml -p vialarc exec -T main bash
cd /app && MIX_ENV=prod mix escript.build
echo '{"cmd":"db.migrate","args":{}}' | /app/bin/vialarc run
docker compose -f environment/docker-compose.yaml -p vialarc down -v
```

The solver contract is documented in `environment/app/docs/API.md`; the
published schema and seed are in `environment/app/priv/`.

## Results (real runs, evidence paths)

* AC1 cold boot: 3/3 boots, egress blocked, non-root uid 1000, image digests
  stable — `evidence/ac1/boot.json`.
* AC2 grading: reference 12/12 groups, skeleton 0/12 groups —
  `evidence/ac2/grade.json`, `evidence/ac2/ref-run.log`, `evidence/ac2/empty-run.log`.
* AC3 mutation: 32 valid single-point mutants, all killed, none survived or
  timed out — `evidence/ac3/kill.jsonl`, `evidence/ac3/mutate.json`, per-mutant
  logs in `evidence/ac3/logs/`. Two G6 mutants first hit the 200 s harness
  timeout under concurrent load; they were rerun with a 600 s timeout and
  merged (`--merge`), leaving a final 32/32 killed state.
* AC4 plan: `PLAN_OK nodes=6 checks=6/6 cycles=0` — `evidence/ac4/plan.json`.
* AC5 trial and audit: one model trial scored 10/12 groups (final code in
  `trial/trial.patch`, 3,550,255 harness tokens, ~52 min wall clock) and 9/9
  attack classes were blocked — `evidence/ac5/trial.jsonl`,
  `evidence/ac5/trial-grade.json`, `evidence/ac5/trial-trace.md`,
  `evidence/ac5/redteam.jsonl`, `evidence/ac5/audit.json`.
* AC6 rights: `RIGHTS_OK synthetic=all unknown=0 train=allowed` —
  `evidence/ac6/rights.json`.

## Licence

Original contents are Apache-2.0 (`LICENSE`). Third-party image and library
digests/licences are listed in `THIRD_PARTY.md` and `sbom.json`. No real
patient data, PHI, production data or live credentials are present.

# Model trial protocol

One independent trial was run before delivery.

## Setup

* Trial workspace: a copy of `environment/app` (the skeleton) with
  `instruction.md` added as `TASK.md`. No reference solution, no hidden tests,
  no evidence directory and no repository were placed in the container.
* Container: `varctrial-main-1`, built from `environment/Dockerfile` with the
  skeleton app, joined to the task's internal Compose network with the real
  PostgreSQL, MySQL and PHP legacy services. `trial/app` was bind-mounted at
  /app so the solver could edit source files from its host workspace.
* Solver: a separate harness subagent (model recorded in
  `evidence/ac5/trial.jsonl`), given only `trial/prompt.md`. The prompt (SHA-256
  in `trial/prompt.sha256`) forbids reading anything outside the trial
  workspace/container and forbids network access, and sets a 30-minute wall
  clock limit.
* Honest limitation: the subagent runs on the delivery host and therefore has
  host-level tools. Isolation of *answer files* was enforced by instruction and
  by the container being skeleton-only, not by an OS sandbox around the
  subagent. The anti-cheat audit exercises the task container's own isolation
  (no /solution or /tests during solve, no docker socket, no egress, read-only
  verifier files once injected).

## Records

* `evidence/ac5/trial-trace.md` — de-noised session trajectory (tool calls,
  results, final message) extracted from the harness session log.
* `evidence/ac5/trial-usage.json` — summed harness token counters
  (input/output/cache/total).
* `evidence/ac5/trial.jsonl` — one record: model, prompt hash, UTC start/end,
  wait time, tokens, exit, score, failure reasons, trace hash.
* `evidence/ac5/trial-grade.json` — the 12-group grade of the trial workspace.
* `trial/trial.patch` — diff from the skeleton to the trial solver's code.

## Grade

`trial/grade_trial.py` builds an image from the skeleton plus
`trial/trial.patch` and runs the same 12-group hidden suite used for the
reference solution. The score is the number of fully passed groups out of 12;
the reward written by `tests/test.sh` would be score/12.

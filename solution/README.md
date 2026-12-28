# Reference solution

`reference.patch` is a unified diff against `environment/app`; it replaces
the eight skeleton modules (`util`, `schema`, `rules`, `audit`, `orderd`,
`tubed`, `alertd`, `backfill`) and keeps `cli`, `commands`, `db`, `error`,
the schema, the seed and the mix lock unchanged.

`solve.sh` applies the patch inside the task container and rebuilds the
escript. `solution/reference/lib/` holds the same files in readable form so
plan checkpoint hashes and code review can target individual modules.

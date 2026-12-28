CREATE TABLE IF NOT EXISTS orders (
  id bigserial PRIMARY KEY,
  order_no text UNIQUE NOT NULL,
  patient_ref text NOT NULL,
  patient_scope text NOT NULL,
  ordered_by text NOT NULL,
  current_version int NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL
);
-- @@
CREATE TABLE IF NOT EXISTS order_versions (
  order_id bigint NOT NULL REFERENCES orders(id),
  version int NOT NULL,
  tests jsonb NOT NULL,
  created_at timestamptz NOT NULL,
  PRIMARY KEY (order_id, version)
);
-- @@
CREATE TABLE IF NOT EXISTS specimens (
  id bigserial PRIMARY KEY,
  barcode text UNIQUE NOT NULL,
  order_id bigint NOT NULL REFERENCES orders(id),
  order_version int NOT NULL,
  test_code text NOT NULL,
  tube_type text NOT NULL,
  status text NOT NULL DEFAULT 'registered',
  created_at timestamptz NOT NULL
);
-- @@
CREATE TABLE IF NOT EXISTS scans (
  id bigserial PRIMARY KEY,
  barcode text NOT NULL,
  event text NOT NULL,
  actor text NOT NULL,
  occurred_at timestamptz NOT NULL,
  dedupe_key text UNIQUE NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
-- @@
CREATE TABLE IF NOT EXISTS lab_state (
  order_id bigint NOT NULL,
  test_code text NOT NULL,
  instrument text NOT NULL DEFAULT '',
  on_instrument boolean NOT NULL DEFAULT false,
  qc_passed boolean NOT NULL DEFAULT false,
  updated_at timestamptz NOT NULL,
  PRIMARY KEY (order_id, test_code)
);
-- @@
CREATE TABLE IF NOT EXISTS results (
  id bigserial PRIMARY KEY,
  order_id bigint NOT NULL REFERENCES orders(id),
  order_version int NOT NULL,
  test_code text NOT NULL,
  value numeric NOT NULL,
  unit text NOT NULL,
  version int NOT NULL,
  status text NOT NULL DEFAULT 'draft',
  instrument text NOT NULL DEFAULT '',
  critical boolean NOT NULL DEFAULT false,
  supersedes_id bigint,
  reason text,
  entered_by text NOT NULL,
  entered_at timestamptz NOT NULL,
  released_by text,
  released_at timestamptz,
  UNIQUE (order_id, test_code, version)
);
-- @@
CREATE TABLE IF NOT EXISTS critical_rules (
  id bigserial PRIMARY KEY,
  test_code text NOT NULL,
  scope text NOT NULL,
  unit text NOT NULL,
  low numeric,
  high numeric,
  ack_timeout_sec int NOT NULL,
  escalate_to text NOT NULL,
  UNIQUE (test_code, scope, unit)
);
-- @@
CREATE TABLE IF NOT EXISTS alerts (
  id bigserial PRIMARY KEY,
  result_id bigint NOT NULL REFERENCES results(id),
  order_id bigint NOT NULL,
  test_code text NOT NULL,
  result_version int NOT NULL,
  severity text NOT NULL DEFAULT 'critical',
  status text NOT NULL DEFAULT 'open',
  created_at timestamptz NOT NULL,
  ack_deadline timestamptz NOT NULL,
  acked_by text,
  acked_at timestamptz,
  escalated_at timestamptz,
  escalate_to text
);
-- @@
CREATE TABLE IF NOT EXISTS outbox (
  id bigserial PRIMARY KEY,
  aggregate_type text NOT NULL,
  aggregate_id text NOT NULL,
  event_type text NOT NULL,
  dedupe_key text UNIQUE NOT NULL,
  payload jsonb NOT NULL,
  created_at timestamptz NOT NULL
);
-- @@
CREATE TABLE IF NOT EXISTS audit_entries (
  seq bigint PRIMARY KEY,
  table_name text NOT NULL,
  row_key text NOT NULL,
  action text NOT NULL,
  data text NOT NULL DEFAULT '',
  prev_hash text NOT NULL,
  entry_hash text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
-- @@
CREATE TABLE IF NOT EXISTS audit_head (
  id int PRIMARY KEY,
  seq bigint NOT NULL,
  hash text NOT NULL
);
-- @@
CREATE TABLE IF NOT EXISTS staff (
  id text PRIMARY KEY,
  role text NOT NULL,
  active boolean NOT NULL DEFAULT true
);
-- @@
CREATE TABLE IF NOT EXISTS backfill_checkpoints (
  stream text PRIMARY KEY,
  last_key text,
  batches int NOT NULL DEFAULT 0,
  rows int NOT NULL DEFAULT 0,
  chain_sha text NOT NULL,
  complete boolean NOT NULL DEFAULT false,
  updated_at timestamptz NOT NULL DEFAULT now()
);
-- @@
CREATE TABLE IF NOT EXISTS backfill_rows (
  stream text NOT NULL,
  row_key text NOT NULL,
  record_sha text NOT NULL,
  payload jsonb NOT NULL,
  PRIMARY KEY (stream, row_key)
);
-- @@
CREATE TABLE IF NOT EXISTS reconcile_runs (
  id bigserial PRIMARY KEY,
  ran_at timestamptz NOT NULL,
  streams int NOT NULL,
  matched int NOT NULL,
  mismatched int NOT NULL,
  missing int NOT NULL,
  extra int NOT NULL DEFAULT 0,
  ok boolean NOT NULL
);
-- @@
CREATE TABLE IF NOT EXISTS reconcile_items (
  run_id bigint NOT NULL,
  stream text NOT NULL,
  row_key text NOT NULL,
  legacy_sha text,
  new_sha text,
  status text NOT NULL
);
-- @@
CREATE TABLE IF NOT EXISTS cutover_state (
  id int PRIMARY KEY,
  state text NOT NULL,
  legacy_read_only boolean NOT NULL DEFAULT false,
  new_read_only boolean NOT NULL DEFAULT false,
  changed_at timestamptz NOT NULL
);

-- The cost ledger's schema before #1131 (painted-porch/marcus develop at 33929938),
-- frozen so a test can open a ledger written by an earlier Marcus.

CREATE TABLE IF NOT EXISTS runs (
  run_id           TEXT PRIMARY KEY,
  project_id       TEXT NOT NULL,
  -- Entry point that produced this run. One of:
  --   'direct'     - human MCP user (e.g., Claude Code calling create_project)
  --   'marcus'     - the session launcher (run_experiment.py / the /marcus skill)
  --   'posidonius' - Posidonius automated research runner (sets options.path)
  --   'unknown'    - legacy rows from before the discriminator existed
  path             TEXT NOT NULL DEFAULT 'unknown',
  board_id         TEXT,
  project_name     TEXT,
  decomposer       TEXT,
  complexity       TEXT,
  provider         TEXT,
  model            TEXT,
  num_agents       INTEGER,
  started_at       TIMESTAMP NOT NULL,
  ended_at         TIMESTAMP,
  total_tasks      INTEGER,
  completed_tasks  INTEGER,
  blocked_tasks    INTEGER,
  budget_usd       REAL,
  notes            TEXT,
  -- Phase 0 columns (Marcus #546, ML forecasting umbrella #544).
  -- Persist already-captured signals so the ML forecasting layer can
  -- learn from cost / duration / completion outcomes directly via SQL
  -- instead of reconstructing them from event logs.  All columns are
  -- nullable so legacy rows survive without backfill.
  --
  -- intent_fidelity_score / coverage_before_fill / coverage_after_fill
  -- are written by the PLANNING_INTENT_FIDELITY subscriber (#449).
  -- did_complete / completion_pct_final / total_wall_time_seconds are
  -- denormalized at run-close time (#538). prd_length_chars /
  -- detected_tech_stack come from the planner's parse step. is_local_llm
  -- is derived from config.ai.provider at run-open. domain /
  -- structural_category come from the planner's structured output
  -- (extended in v0.3.7 — see src/ai/advanced/prd/).
  intent_fidelity_score    REAL,
  coverage_before_fill     REAL,
  coverage_after_fill      REAL,
  did_complete             INTEGER,
  completion_pct_final     REAL,
  total_wall_time_seconds  REAL,
  prd_length_chars         INTEGER,
  detected_tech_stack      TEXT,
  started_at_tz_offset_min INTEGER,
  is_local_llm             INTEGER,
  domain                   TEXT,
  structural_category      TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_project ON runs(project_id);
CREATE INDEX IF NOT EXISTS idx_runs_path    ON runs(path);

CREATE TABLE IF NOT EXISTS token_events (
  event_id              INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id                TEXT NOT NULL,
  project_id            TEXT NOT NULL,
  agent_id              TEXT NOT NULL,
  agent_role            TEXT NOT NULL,
  parent_agent_id       TEXT,
  task_id               TEXT,
  subtask_id            TEXT,
  operation             TEXT NOT NULL,
  -- ``tool_intent`` (Marcus #527 Phase 2): what kind of work the agent
  -- did on this call. The kernel does not work it out. A caller of
  -- ``ingest_usage_records`` may pass it (``UsageRecord.tool_intent``);
  -- the one caller that did, the reader of Claude Code's session logs,
  -- moved to the software-building extension in issue #958, and no
  -- kernel tool takes it, so it is NULL on every row written since
  -- and on planner rows. The values that reader wrote:
  -- worker_marcus_call / worker_mcp_call / worker_edit / worker_bash /
  -- worker_search / worker_read / worker_text / unknown.
  tool_intent           TEXT,
  provider              TEXT NOT NULL,
  model                 TEXT NOT NULL,
  input_tokens          INTEGER NOT NULL DEFAULT 0,
  cache_creation_tokens INTEGER NOT NULL DEFAULT 0,
  cache_read_tokens     INTEGER NOT NULL DEFAULT 0,
  output_tokens         INTEGER NOT NULL DEFAULT 0,
  total_tokens          INTEGER GENERATED ALWAYS AS
                          (input_tokens + cache_creation_tokens
                           + cache_read_tokens + output_tokens) STORED,
  latency_ms            INTEGER,
  session_id            TEXT,
  turn_index            INTEGER,
  request_id            TEXT,
  status                TEXT NOT NULL DEFAULT 'ok',
  error_type            TEXT,
  -- ISO-8601 with millisecond precision and trailing 'Z' so text
  -- comparison in v_event_cost matches Python datetime.isoformat() output
  -- used by record_price(). SQLite's bare CURRENT_TIMESTAMP produces
  -- 'YYYY-MM-DD HH:MM:SS' (space separator) which sorts BEFORE
  -- 'YYYY-MM-DDT...' and would silently drop same-day events from cost
  -- aggregations (Codex P2 on PR #497).
  timestamp             TIMESTAMP NOT NULL
                        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  -- Phase 0 columns (Marcus #546). ``was_retry`` is 1 when the call
  -- is a retry of a prior failed attempt (truncation, rate-limit,
  -- timeout, validation). ``retry_reason`` enumerates: 'truncation',
  -- 'rate_limit', 'timeout', 'validation_fail', or other free-form
  -- short labels passed by the call site. Both NULL on legacy rows
  -- and on first-attempt calls (the common case).
  was_retry             INTEGER,
  retry_reason          TEXT,
  -- Generic usage-ingestion columns (ADR-0013 K8 consequence 3,
  -- issue #742, shape agreed with the Minecraft harness). NULL for
  -- every pre-existing row and for any row written by a caller that
  -- doesn't supply this provenance.
  -- ``attribution``: 'held' (inside the agent's claimed task's
  -- window), 'between_tasks', or 'controller' (a planner/controller
  -- call, never a worker's). Distinct from ``task_id`` itself so a
  -- reader can tell "no task" from "not yet attributed".
  attribution           TEXT,
  -- ``reported_by``: who relayed this row -- 'harness', 'controller',
  -- or 'agent' (a worker's own self-report, the one case a dishonest
  -- model could in principle inflate or omit).
  reported_by           TEXT,
  -- ``basis``: 'attested' (unverified, worker/relay-reported) or
  -- 'vendor_usage_block' (relayed straight from the provider's own
  -- usage block, never touched by the model) or 'metered' (Marcus
  -- observed the call itself). Marcus's own calls, written by
  -- ``CostRecorder``, leave it NULL.
  basis                 TEXT,
  -- ``reported_usd``: the vendor- or relay-priced dollar figure, when
  -- the caller has one (e.g. pi's own per-call price). This is
  -- provenance only -- the canonical price Marcus computes is
  -- ``v_event_cost``'s token-count x model_prices calculation, which
  -- this column never overrides.
  reported_usd          REAL,
  -- ``priced_by``: whose table produced ``reported_usd`` (e.g.
  -- 'pi@0.82.0'), so two attested prices for the same call are never
  -- silently mixed with Marcus's own.
  priced_by             TEXT,
  -- ``reasoning_tokens``: billed as output by most providers but
  -- tracked separately where the caller's own ledger distinguishes
  -- it (pi does).
  reasoning_tokens      INTEGER,
  -- ``api``: the call's own API/endpoint label, when the caller's
  -- ledger carries one (e.g. 'anthropic-messages').
  api                   TEXT
);
CREATE INDEX IF NOT EXISTS idx_te_run       ON token_events(run_id);
CREATE INDEX IF NOT EXISTS idx_te_project   ON token_events(project_id);
CREATE INDEX IF NOT EXISTS idx_te_run_agent ON token_events(run_id, agent_id);
CREATE INDEX IF NOT EXISTS idx_te_task      ON token_events(task_id);
CREATE INDEX IF NOT EXISTS idx_te_op_model  ON token_events(operation, model);
CREATE INDEX IF NOT EXISTS idx_te_intent    ON token_events(tool_intent);
CREATE INDEX IF NOT EXISTS idx_te_timestamp ON token_events(timestamp);
-- Partial unique index for dedup. A reporter may send the same call
-- more than once: a report is retried, a batch is replayed after a
-- crash, a log is read again. Without DB-level dedup every repeat
-- inserts the call again and token counts double silently.
-- ``request_id`` is the reporter's id for one real model call (the
-- vendor's own request id, or a hash of the reporter's ``seq``).
-- Partial WHERE clause keeps the NULL case (older rows) unconstrained.
CREATE UNIQUE INDEX IF NOT EXISTS ux_te_request_id
    ON token_events(request_id) WHERE request_id IS NOT NULL;

-- Persistent project-name snapshot. Cost data outlives the Marcus
-- project registry — registries get deleted, but token_events
-- attributed to those projects stay. To keep the dashboard from
-- showing opaque hex IDs after a project is deleted, Marcus snapshots
-- the human-readable name into this table whenever a PlannerContext
-- is pushed or a project is created. Cato reads from here first, then
-- falls back to projects.json.
CREATE TABLE IF NOT EXISTS project_names (
  project_id    TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  first_seen    TIMESTAMP NOT NULL
                DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  last_seen     TIMESTAMP NOT NULL
                DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Per-task name snapshot (Marcus #530). Mirrors project_names. Marcus
-- writes the kanban task name here when the decomposer first creates
-- the task; Cato joins by task_id in by_task SQL so the dashboard
-- shows real names instead of opaque hex IDs. Idempotent UPSERT keeps
-- the most recent name when a task gets renamed mid-flight.
CREATE TABLE IF NOT EXISTS task_names (
  task_id       TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  first_seen    TIMESTAMP NOT NULL
                DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  last_seen     TIMESTAMP NOT NULL
                DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Project-level budget caps. Set by the dashboard so users can compare
-- spend against a target without needing MLflow experiments. Stored in
-- the cost DB (not ProjectRegistry) because the cap is a cost concept,
-- and keeps the write path under Cato's control without touching
-- Marcus's project metadata. One row per project_id; subsequent writes
-- update budget_usd in place.
CREATE TABLE IF NOT EXISTS project_budgets (
  project_id    TEXT PRIMARY KEY,
  budget_usd    REAL NOT NULL,
  set_at        TIMESTAMP NOT NULL
                DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  note          TEXT
);

CREATE TABLE IF NOT EXISTS model_prices (
  model                       TEXT NOT NULL,
  provider                    TEXT NOT NULL,
  effective_from              TIMESTAMP NOT NULL,
  input_per_million            REAL NOT NULL,
  cache_creation_per_million   REAL,
  cache_read_per_million       REAL,
  output_per_million           REAL NOT NULL,
  source                       TEXT,
  PRIMARY KEY (model, provider, effective_from)
);

CREATE VIEW IF NOT EXISTS v_event_cost AS
SELECT t.*,
       (t.input_tokens          * p.input_per_million          / 1e6
      + t.cache_creation_tokens * COALESCE(p.cache_creation_per_million, 0) / 1e6
      + t.cache_read_tokens     * COALESCE(p.cache_read_per_million, 0)     / 1e6
      + t.output_tokens         * p.output_per_million         / 1e6) AS cost_usd
FROM token_events t
JOIN model_prices p
  ON t.model = p.model AND t.provider = p.provider
 AND p.effective_from = (
       SELECT MAX(effective_from) FROM model_prices
       WHERE model = t.model AND provider = t.provider
         AND effective_from <= t.timestamp
     );

-- Same as v_event_cost but LEFT JOINs prices instead of INNER JOIN.
-- v_event_cost drops events whose (model, provider) has no matching
-- model_prices row (e.g., '<synthetic>' planner artifacts, local Qwen
-- models without a seed price). Aggregator queries that want true
-- event/token counts must read from this view; cost_usd is 0 for
-- unpriced rows so SUM still works (Codex P2 on PR #513).
CREATE VIEW IF NOT EXISTS v_event_cost_inclusive AS
SELECT t.*,
       COALESCE(
           t.input_tokens          * p.input_per_million          / 1e6
         + t.cache_creation_tokens * COALESCE(p.cache_creation_per_million, 0) / 1e6
         + t.cache_read_tokens     * COALESCE(p.cache_read_per_million, 0)     / 1e6
         + t.output_tokens         * p.output_per_million         / 1e6,
         0
       ) AS cost_usd
FROM token_events t
LEFT JOIN model_prices p
  ON t.model = p.model AND t.provider = p.provider
 AND p.effective_from = (
       SELECT MAX(effective_from) FROM model_prices
       WHERE model = t.model AND provider = t.provider
         AND effective_from <= t.timestamp
     );

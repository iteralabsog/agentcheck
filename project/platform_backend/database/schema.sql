-- SQLite persistence schema for AgentCheck platform backend.

CREATE TABLE IF NOT EXISTS targets (
  target_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  base_url TEXT NOT NULL,
  control_url TEXT,
  requirements_json TEXT NOT NULL,
  modes_json TEXT NOT NULL,
  authorized_source_path TEXT,
  mock INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS campaigns (
  campaign_id TEXT PRIMARY KEY,
  target_id TEXT NOT NULL,
  status TEXT NOT NULL,
  intelligence_mode TEXT NOT NULL,
  target_mode TEXT NOT NULL DEFAULT 'mock',
  repair_mode TEXT NOT NULL DEFAULT 'disabled',
  mock INTEGER NOT NULL DEFAULT 0,
  base_url TEXT NOT NULL DEFAULT '',
  time_budget_s INTEGER NOT NULL DEFAULT 120,
  max_parallel INTEGER NOT NULL DEFAULT 3,
  config_json TEXT NOT NULL,
  result_json TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY (target_id) REFERENCES targets (target_id)
);

CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY,
  campaign_id TEXT NOT NULL,
  timestamp TEXT NOT NULL,
  type TEXT NOT NULL,
  source TEXT NOT NULL,
  test_id TEXT,
  summary TEXT NOT NULL,
  evidence_refs_json TEXT NOT NULL,
  payload_json TEXT,
  FOREIGN KEY (campaign_id) REFERENCES campaigns (campaign_id)
);

CREATE TABLE IF NOT EXISTS findings (
  finding_id TEXT PRIMARY KEY,
  campaign_id TEXT NOT NULL,
  status TEXT NOT NULL,
  severity TEXT NOT NULL,
  body_json TEXT NOT NULL,
  FOREIGN KEY (campaign_id) REFERENCES campaigns (campaign_id)
);

CREATE TABLE IF NOT EXISTS repairs (
  repair_id TEXT PRIMARY KEY,
  finding_id TEXT NOT NULL,
  campaign_id TEXT,
  status TEXT NOT NULL,
  provider TEXT NOT NULL,
  attempt INTEGER NOT NULL,
  max_attempts INTEGER NOT NULL,
  diff_text TEXT,
  files_changed_json TEXT NOT NULL,
  summary TEXT NOT NULL,
  error TEXT,
  baseline_url TEXT,
  candidate_url TEXT,
  task_json TEXT NOT NULL,
  verification_json TEXT,
  created_at TEXT NOT NULL
);

-- Grok repair loop outcome per repair. Separate table so existing databases
-- need no ALTER TABLE: "verified" is only 1 after an independent verify verdict "passed".
CREATE TABLE IF NOT EXISTS repair_outcomes (
  repair_id TEXT PRIMARY KEY,
  verified INTEGER NOT NULL DEFAULT 0,
  verdict TEXT,
  attempts_json TEXT NOT NULL DEFAULT '[]'
);

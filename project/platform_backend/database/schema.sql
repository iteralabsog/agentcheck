-- Planned persistence for campaigns. The foundation mock keeps state in memory
-- and does not execute this script at runtime.

CREATE TABLE IF NOT EXISTS targets (
  target_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  base_url TEXT NOT NULL,
  requirements_json TEXT NOT NULL,
  modes_json TEXT NOT NULL,
  authorized_source_path TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS campaigns (
  campaign_id TEXT PRIMARY KEY,
  target_id TEXT NOT NULL,
  status TEXT NOT NULL,
  intelligence_mode TEXT NOT NULL,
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

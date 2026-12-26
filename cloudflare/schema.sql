CREATE TABLE IF NOT EXISTS delivery_claims (
  invoice_id INTEGER PRIMARY KEY,
  owner TEXT NOT NULL,
  expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS telegram_updates (
  update_id INTEGER PRIMARY KEY,
  owner TEXT NOT NULL,
  lease_until INTEGER NOT NULL,
  handled_at INTEGER
);
CREATE TABLE IF NOT EXISTS broadcast_jobs (
  message INTEGER PRIMARY KEY,
  owner INTEGER NOT NULL,
  created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS broadcast_recipients (
  message INTEGER NOT NULL,
  buyer INTEGER NOT NULL,
  PRIMARY KEY(message,buyer)
);
CREATE TABLE IF NOT EXISTS browser_sessions (
  token TEXT PRIMARY KEY,
  buyer INTEGER NOT NULL,
  expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS faust_keys (
  code TEXT PRIMARY KEY,
  owner INTEGER NOT NULL,
  created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS faust_keys_owner ON faust_keys(owner, created);
CREATE TABLE IF NOT EXISTS bot_icons (
  name TEXT PRIMARY KEY,
  id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS key_resets (
  code TEXT PRIMARY KEY,
  at INTEGER NOT NULL
);

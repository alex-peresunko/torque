-- Torque leaderboard (Cloudflare D1). Apply with:
--   npx wrangler d1 execute torque-leaderboard --remote --file=schema.sql

CREATE TABLE IF NOT EXISTS players (
  nickname_key   TEXT PRIMARY KEY,          -- lower-cased nickname
  nickname       TEXT NOT NULL,             -- as the player typed it
  token_hash     TEXT NOT NULL,             -- SHA-256 of the player's secret token (hex)
  last_submit_ms INTEGER NOT NULL DEFAULT 0,
  created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS results (
  seed         INTEGER NOT NULL,
  nickname_key TEXT NOT NULL,
  nickname     TEXT NOT NULL,
  distance_m   REAL NOT NULL,
  time_s       REAL NOT NULL,
  game_version TEXT NOT NULL,
  code         TEXT NOT NULL,               -- the TQC1 challenge code (replayable)
  created_at   TEXT NOT NULL,
  PRIMARY KEY (seed, nickname_key)
);

CREATE INDEX IF NOT EXISTS results_board ON results (seed, distance_m DESC);

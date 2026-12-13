// Storage behind the leaderboard: D1 in production, in memory in tests.

export interface Player {
  nicknameKey: string;
  nickname: string;
  tokenHash: string;
  lastSubmitMs: number;
  createdAt: string;
}

export interface ResultRow {
  seed: number;
  nicknameKey: string;
  nickname: string;
  distanceM: number;
  timeS: number;
  gameVersion: string;
  code: string;
  createdAt: string;
}

export interface Store {
  getPlayer(nicknameKey: string): Promise<Player | null>;
  putPlayer(player: Player): Promise<void>;
  getResult(seed: number, nicknameKey: string): Promise<ResultRow | null>;
  putResult(row: ResultRow): Promise<void>;
  /** 1 + the number of results on this seed that went further. */
  rank(seed: number, distanceM: number): Promise<number>;
  top(seed: number, limit: number): Promise<ResultRow[]>;
}

export class MemoryStore implements Store {
  players = new Map<string, Player>();
  results = new Map<string, ResultRow>();

  async getPlayer(key: string): Promise<Player | null> {
    return this.players.get(key) ?? null;
  }

  async putPlayer(player: Player): Promise<void> {
    this.players.set(player.nicknameKey, { ...player });
  }

  async getResult(seed: number, key: string): Promise<ResultRow | null> {
    return this.results.get(`${seed}/${key}`) ?? null;
  }

  async putResult(row: ResultRow): Promise<void> {
    this.results.set(`${row.seed}/${row.nicknameKey}`, { ...row });
  }

  async rank(seed: number, distanceM: number): Promise<number> {
    let better = 0;
    for (const r of this.results.values()) {
      if (r.seed === seed && r.distanceM > distanceM) better += 1;
    }
    return better + 1;
  }

  async top(seed: number, limit: number): Promise<ResultRow[]> {
    return [...this.results.values()]
      .filter((r) => r.seed === seed)
      .sort((a, b) => b.distanceM - a.distanceM || a.createdAt.localeCompare(b.createdAt))
      .slice(0, limit);
  }
}

// Minimal structural types for the D1 binding, so this file needs no Cloudflare packages.
interface D1Result<T> {
  results: T[];
}
interface D1PreparedStatement {
  bind(...values: unknown[]): D1PreparedStatement;
  first<T>(): Promise<T | null>;
  all<T>(): Promise<D1Result<T>>;
  run(): Promise<unknown>;
}
export interface D1Database {
  prepare(query: string): D1PreparedStatement;
}

interface PlayerSql {
  nickname_key: string;
  nickname: string;
  token_hash: string;
  last_submit_ms: number;
  created_at: string;
}

interface ResultSql {
  seed: number;
  nickname_key: string;
  nickname: string;
  distance_m: number;
  time_s: number;
  game_version: string;
  code: string;
  created_at: string;
}

function toResult(r: ResultSql): ResultRow {
  return {
    seed: r.seed,
    nicknameKey: r.nickname_key,
    nickname: r.nickname,
    distanceM: r.distance_m,
    timeS: r.time_s,
    gameVersion: r.game_version,
    code: r.code,
    createdAt: r.created_at,
  };
}

export class D1Store implements Store {
  private readonly db: D1Database;

  constructor(db: D1Database) {
    this.db = db;
  }

  async getPlayer(key: string): Promise<Player | null> {
    const r = await this.db
      .prepare("SELECT * FROM players WHERE nickname_key = ?")
      .bind(key)
      .first<PlayerSql>();
    if (r === null) return null;
    return {
      nicknameKey: r.nickname_key,
      nickname: r.nickname,
      tokenHash: r.token_hash,
      lastSubmitMs: r.last_submit_ms,
      createdAt: r.created_at,
    };
  }

  async putPlayer(p: Player): Promise<void> {
    await this.db
      .prepare(
        `INSERT INTO players (nickname_key, nickname, token_hash, last_submit_ms, created_at)
         VALUES (?, ?, ?, ?, ?)
         ON CONFLICT (nickname_key) DO UPDATE SET
           nickname = excluded.nickname, last_submit_ms = excluded.last_submit_ms`,
      )
      .bind(p.nicknameKey, p.nickname, p.tokenHash, p.lastSubmitMs, p.createdAt)
      .run();
  }

  async getResult(seed: number, key: string): Promise<ResultRow | null> {
    const r = await this.db
      .prepare("SELECT * FROM results WHERE seed = ? AND nickname_key = ?")
      .bind(seed, key)
      .first<ResultSql>();
    return r === null ? null : toResult(r);
  }

  async putResult(row: ResultRow): Promise<void> {
    await this.db
      .prepare(
        `INSERT OR REPLACE INTO results
           (seed, nickname_key, nickname, distance_m, time_s, game_version, code, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .bind(
        row.seed,
        row.nicknameKey,
        row.nickname,
        row.distanceM,
        row.timeS,
        row.gameVersion,
        row.code,
        row.createdAt,
      )
      .run();
  }

  async rank(seed: number, distanceM: number): Promise<number> {
    const r = await this.db
      .prepare("SELECT COUNT(*) AS n FROM results WHERE seed = ? AND distance_m > ?")
      .bind(seed, distanceM)
      .first<{ n: number }>();
    return (r?.n ?? 0) + 1;
  }

  async top(seed: number, limit: number): Promise<ResultRow[]> {
    const r = await this.db
      .prepare(
        `SELECT * FROM results WHERE seed = ?
         ORDER BY distance_m DESC, created_at ASC LIMIT ?`,
      )
      .bind(seed, limit)
      .all<ResultSql>();
    return r.results.map(toResult);
  }
}

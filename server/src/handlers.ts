// Leaderboard HTTP API, independent of the Workers runtime (tested under plain Node).
//
//   POST /v1/results                    {code}  Authorization: Bearer <token>
//   GET  /v1/leaderboard?seed=N&limit=K
//   GET  /v1/results/<seed>/<nickname>  -> {code}
//   GET  /v1/health

import type { ResultRow, Store } from "./store.ts";

export const CHALLENGE_PREFIX = "TQC1:";
export const MAX_BODY_BYTES = 300_000;
export const MAX_CODE_CHARS = 200_000;
export const MAX_JSON_BYTES = 256 * 1024;
export const MAX_SEED = 2 ** 31 - 1;
export const MAX_TIME_S = 1800;
export const MAX_AVG_SPEED_MPS = 100;
export const MAX_INPUTS = 50_000;
export const MIN_SUBMIT_INTERVAL_MS = 2_000;
export const DEFAULT_LIMIT = 20;
export const MAX_LIMIT = 100;
const NICKNAME = /^[\p{L}\p{N}_\-. ]{1,24}$/u;
const TOKEN = /^[A-Za-z0-9_\-]{16,128}$/;

export interface Deps {
  store: Store;
  now: () => number;
}

export class HttpError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

export async function handle(request: Request, deps: Deps): Promise<Response> {
  try {
    return await route(request, deps);
  } catch (err) {
    if (err instanceof HttpError) return json({ error: err.message }, err.status);
    console.error(err);
    return json({ error: "internal error" }, 500);
  }
}

async function route(request: Request, deps: Deps): Promise<Response> {
  const url = new URL(request.url);
  const parts = url.pathname.split("/").filter(Boolean);
  if (parts[0] !== "v1") throw new HttpError(404, "not found");

  if (parts.length === 2 && parts[1] === "health" && request.method === "GET") {
    return json({ ok: true });
  }
  if (parts.length === 2 && parts[1] === "results" && request.method === "POST") {
    return submit(request, deps);
  }
  if (parts.length === 2 && parts[1] === "leaderboard" && request.method === "GET") {
    return leaderboard(url, deps);
  }
  if (parts.length === 4 && parts[1] === "results" && request.method === "GET") {
    return fetchResult(parts[2], decodeURIComponent(parts[3]), deps);
  }
  throw new HttpError(404, "not found");
}

// ---- submit ---------------------------------------------------------------------------------

interface Claim {
  seed: number;
  nickname: string;
  distanceM: number;
  timeS: number;
  gameVersion: string;
}

async function submit(request: Request, deps: Deps): Promise<Response> {
  const token = bearer(request);
  const body = await readJson(request);
  const code = (body as { code?: unknown }).code;
  if (typeof code !== "string") throw new HttpError(400, "body must be {\"code\": \"TQC1:...\"}");
  const claim = checkClaim(await decodeChallenge(code));

  const store = deps.store;
  const now = deps.now();
  const key = claim.nickname.toLowerCase();
  const tokenHash = await sha256Hex(token);
  const player = await store.getPlayer(key);
  if (player !== null && player.tokenHash !== tokenHash) {
    throw new HttpError(403, `the nickname "${claim.nickname}" is taken`);
  }
  if (player !== null && now - player.lastSubmitMs < MIN_SUBMIT_INTERVAL_MS) {
    throw new HttpError(429, "too many submissions, wait a moment");
  }
  await store.putPlayer({
    nicknameKey: key,
    nickname: claim.nickname,
    tokenHash,
    lastSubmitMs: now,
    createdAt: player?.createdAt ?? new Date(now).toISOString(),
  });

  const previous = await store.getResult(claim.seed, key);
  const stored = previous === null || claim.distanceM > previous.distanceM;
  if (stored) {
    await store.putResult({
      seed: claim.seed,
      nicknameKey: key,
      nickname: claim.nickname,
      distanceM: claim.distanceM,
      timeS: claim.timeS,
      gameVersion: claim.gameVersion,
      code: code.replace(/\s+/g, ""),
      createdAt: new Date(now).toISOString(),
    });
  }
  const bestM = stored ? claim.distanceM : (previous as ResultRow).distanceM;
  return json({ stored, best_m: bestM, rank: await store.rank(claim.seed, bestM) });
}

function bearer(request: Request): string {
  const header = request.headers.get("authorization") ?? "";
  const match = /^Bearer\s+(\S+)$/i.exec(header);
  if (match === null || !TOKEN.test(match[1])) {
    throw new HttpError(401, "missing or malformed player token");
  }
  return match[1];
}

async function readJson(request: Request): Promise<unknown> {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > MAX_BODY_BYTES) throw new HttpError(413, "request too large");
  const text = await request.text();
  if (text.length > MAX_BODY_BYTES) throw new HttpError(413, "request too large");
  try {
    return JSON.parse(text);
  } catch {
    throw new HttpError(400, "body is not JSON");
  }
}

/** Decode a TQC1 code (base64url of zlib-compressed JSON), refusing oversized payloads. */
export async function decodeChallenge(code: string): Promise<unknown> {
  const compact = code.replace(/\s+/g, "");
  if (!compact.startsWith(CHALLENGE_PREFIX)) throw new HttpError(400, "not a TQC1 challenge code");
  const body = compact.slice(CHALLENGE_PREFIX.length);
  if (body.length > MAX_CODE_CHARS) throw new HttpError(413, "code too long");
  let bytes: Uint8Array<ArrayBuffer>;
  try {
    const b64 = body.replace(/-/g, "+").replace(/_/g, "/");
    const binary = atob(b64 + "=".repeat((4 - (b64.length % 4)) % 4));
    bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
  } catch {
    throw new HttpError(400, "code is damaged");
  }
  const text = await inflate(bytes);
  try {
    return JSON.parse(text);
  } catch {
    throw new HttpError(400, "code is damaged");
  }
}

async function inflate(bytes: Uint8Array<ArrayBuffer>): Promise<string> {
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate"));
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > MAX_JSON_BYTES) {
        await reader.cancel();
        throw new HttpError(413, "code is too large");
      }
      chunks.push(value);
    }
  } catch (err) {
    if (err instanceof HttpError) throw err;
    throw new HttpError(400, "code is damaged");
  }
  const out = new Uint8Array(total);
  let offset = 0;
  for (const c of chunks) {
    out.set(c, offset);
    offset += c.byteLength;
  }
  return new TextDecoder("utf-8", { fatal: true }).decode(out);
}

/** Format and plausibility checks. The server cannot replay runs; clients verify by replay. */
export function checkClaim(data: unknown): Claim {
  const c = data as Record<string, unknown>;
  if (typeof c !== "object" || c === null) throw new HttpError(400, "challenge is not an object");
  const { seed, nickname, distance_m, time_s, game_version, inputs, design } = c;
  if (!Number.isInteger(seed) || (seed as number) < 1 || (seed as number) > MAX_SEED) {
    throw new HttpError(400, "bad seed");
  }
  if (typeof nickname !== "string" || !NICKNAME.test(nickname) || nickname.trim() !== nickname) {
    throw new HttpError(400, "set a nickname (letters, digits, _ - . and spaces, up to 24)");
  }
  if (typeof time_s !== "number" || !(time_s > 0) || time_s > MAX_TIME_S) {
    throw new HttpError(400, "bad run time");
  }
  if (typeof distance_m !== "number" || !(distance_m >= 0)) {
    throw new HttpError(400, "bad distance");
  }
  if (distance_m > MAX_AVG_SPEED_MPS * time_s + 5) {
    throw new HttpError(422, "that run is faster than any vehicle can go");
  }
  if (!Array.isArray(inputs) || inputs.length > MAX_INPUTS) throw new HttpError(400, "bad inputs");
  if (typeof design !== "object" || design === null) throw new HttpError(400, "missing vehicle");
  const version = typeof game_version === "string" ? game_version.slice(0, 32) : "";
  return {
    seed: seed as number,
    nickname,
    distanceM: distance_m,
    timeS: time_s,
    gameVersion: version,
  };
}

async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// ---- reads ----------------------------------------------------------------------------------

function parseSeed(raw: string | null): number {
  const seed = Number(raw);
  if (raw === null || !Number.isInteger(seed) || seed < 1 || seed > MAX_SEED) {
    throw new HttpError(400, "bad seed");
  }
  return seed;
}

async function leaderboard(url: URL, deps: Deps): Promise<Response> {
  const seed = parseSeed(url.searchParams.get("seed"));
  const rawLimit = Number(url.searchParams.get("limit") ?? DEFAULT_LIMIT);
  const limit = Number.isInteger(rawLimit) ? Math.min(Math.max(rawLimit, 1), MAX_LIMIT) : DEFAULT_LIMIT;
  const rows = await deps.store.top(seed, limit);
  return json({
    seed,
    entries: rows.map((r, i) => ({
      rank: i + 1,
      nickname: r.nickname,
      distance_m: r.distanceM,
      time_s: r.timeS,
      game_version: r.gameVersion,
      created_at: r.createdAt,
    })),
  });
}

async function fetchResult(rawSeed: string, nickname: string, deps: Deps): Promise<Response> {
  const seed = parseSeed(rawSeed);
  const row = await deps.store.getResult(seed, nickname.toLowerCase());
  if (row === null) throw new HttpError(404, "no such result");
  return json({ code: row.code });
}

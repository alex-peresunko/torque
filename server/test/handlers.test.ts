import assert from "node:assert/strict";
import { test } from "node:test";

import { handle, MIN_SUBMIT_INTERVAL_MS, type Deps } from "../src/handlers.ts";
import { MemoryStore } from "../src/store.ts";

const BASE = "https://board.example";
const ALICE = "alice-token-0123456789abcdef";
const MALLORY = "mallory-token-0123456789abcd";

async function encode(data: unknown): Promise<string> {
  const stream = new Blob([JSON.stringify(data)]).stream().pipeThrough(
    new CompressionStream("deflate"),
  );
  const bytes = new Uint8Array(await new Response(stream).arrayBuffer());
  const b64 = btoa(String.fromCharCode(...bytes));
  return "TQC1:" + b64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function challenge(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    design: { name: "buggy", nodes: [], links: [] },
    seed: 77,
    nickname: "alice",
    distance_m: 120.5,
    time_s: 30,
    inputs: [{ step: 0, kind: "mode", value: 0 }],
    game_version: "0.1.0",
    created_at: "2026-12-13T10:00:00Z",
    ...over,
  };
}

function setup(): { deps: Deps; store: MemoryStore; clock: { t: number } } {
  const store = new MemoryStore();
  const clock = { t: 1_000_000 };
  return { deps: { store, now: () => clock.t }, store, clock };
}

async function post(deps: Deps, token: string | null, body: unknown): Promise<Response> {
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (token !== null) headers.authorization = `Bearer ${token}`;
  return handle(
    new Request(`${BASE}/v1/results`, { method: "POST", headers, body: JSON.stringify(body) }),
    deps,
  );
}

async function get(deps: Deps, path: string): Promise<Response> {
  return handle(new Request(`${BASE}${path}`), deps);
}

test("submit stores a first result and ranks it", async () => {
  const { deps } = setup();
  const res = await post(deps, ALICE, { code: await encode(challenge()) });
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), { stored: true, best_m: 120.5, rank: 1 });
});

test("only a better run replaces the stored one", async () => {
  const { deps, clock } = setup();
  await post(deps, ALICE, { code: await encode(challenge()) });
  clock.t += MIN_SUBMIT_INTERVAL_MS;
  const worse = await post(deps, ALICE, { code: await encode(challenge({ distance_m: 80 })) });
  assert.deepEqual(await worse.json(), { stored: false, best_m: 120.5, rank: 1 });
  clock.t += MIN_SUBMIT_INTERVAL_MS;
  const better = await post(deps, ALICE, { code: await encode(challenge({ distance_m: 200 })) });
  assert.deepEqual(await better.json(), { stored: true, best_m: 200, rank: 1 });
});

test("leaderboard lists the best per player, best first", async () => {
  const { deps } = setup();
  await post(deps, ALICE, { code: await encode(challenge()) });
  await post(deps, MALLORY, { code: await encode(challenge({ nickname: "Bob", distance_m: 300 })) });
  await post(deps, MALLORY + "x", {
    code: await encode(challenge({ nickname: "carol", seed: 78, distance_m: 999 })),
  });
  const res = await get(deps, "/v1/leaderboard?seed=77");
  const board = (await res.json()) as { seed: number; entries: { nickname: string; rank: number }[] };
  assert.equal(board.seed, 77);
  assert.deepEqual(
    board.entries.map((e) => [e.rank, e.nickname]),
    [
      [1, "Bob"],
      [2, "alice"],
    ],
  );
});

test("a result's code can be fetched for replay, case-insensitively", async () => {
  const { deps } = setup();
  const code = await encode(challenge());
  await post(deps, ALICE, { code });
  const res = await get(deps, "/v1/results/77/ALICE");
  assert.deepEqual(await res.json(), { code });
  assert.equal((await get(deps, "/v1/results/77/nobody")).status, 404);
});

test("a nickname belongs to the token that claimed it first", async () => {
  const { deps } = setup();
  await post(deps, ALICE, { code: await encode(challenge()) });
  const res = await post(deps, MALLORY, {
    code: await encode(challenge({ nickname: "Alice", distance_m: 5000, time_s: 600 })),
  });
  assert.equal(res.status, 403);
});

test("submissions are rate limited per player", async () => {
  const { deps } = setup();
  await post(deps, ALICE, { code: await encode(challenge()) });
  const res = await post(deps, ALICE, { code: await encode(challenge({ distance_m: 130 })) });
  assert.equal(res.status, 429);
});

test("bad requests are refused with a reason", async () => {
  const { deps } = setup();
  const cases: [string | null, unknown, number][] = [
    [null, { code: await encode(challenge()) }, 401],
    ["short", { code: await encode(challenge()) }, 401],
    [ALICE, { nope: 1 }, 400],
    [ALICE, { code: "TQV1:abc" }, 400],
    [ALICE, { code: "TQC1:!!!" }, 400],
    [ALICE, { code: await encode(challenge({ nickname: "" })) }, 400],
    [ALICE, { code: await encode(challenge({ nickname: "<script>" })) }, 400],
    [ALICE, { code: await encode(challenge({ seed: 0 })) }, 400],
    [ALICE, { code: await encode(challenge({ distance_m: 1e6, time_s: 10 })) }, 422],
  ];
  for (const [token, body, status] of cases) {
    const res = await post(deps, token, body);
    assert.equal(res.status, status, JSON.stringify(body).slice(0, 60));
    assert.equal(typeof ((await res.json()) as { error: string }).error, "string");
  }
});

test("a zip bomb is refused", async () => {
  const { deps } = setup();
  const huge = challenge({ design: { name: "x".repeat(2_000_000) } });
  const res = await post(deps, ALICE, { code: await encode(huge) });
  assert.equal(res.status, 413);
});

test("unknown routes and bad seeds", async () => {
  const { deps } = setup();
  assert.equal((await get(deps, "/v1/health")).status, 200);
  assert.equal((await get(deps, "/nope")).status, 404);
  assert.equal((await get(deps, "/v1/leaderboard?seed=abc")).status, 400);
  assert.equal((await get(deps, "/v1/leaderboard")).status, 400);
});

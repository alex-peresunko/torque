// Cloudflare Worker entry point for the Torque leaderboard.

import { handle } from "./handlers.ts";
import { D1Store, type D1Database } from "./store.ts";

interface Env {
  DB: D1Database;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    return handle(request, { store: new D1Store(env.DB), now: () => Date.now() });
  },
};

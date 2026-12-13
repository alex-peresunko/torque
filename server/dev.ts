// Local leaderboard for development and end-to-end tests: the real handlers, in-memory storage,
// on plain Node (no wrangler needed).  node dev.ts [port]

import { createServer } from "node:http";

import { handle } from "./src/handlers.ts";
import { MemoryStore } from "./src/store.ts";

const port = Number(process.argv[2] ?? 8787);
const store = new MemoryStore();

const server = createServer(async (req, res) => {
  const chunks: Buffer[] = [];
  for await (const chunk of req) chunks.push(chunk as Buffer);
  const body = chunks.length ? Buffer.concat(chunks) : undefined;
  const headers = new Headers();
  for (const [k, v] of Object.entries(req.headers)) {
    if (typeof v === "string") headers.set(k, v);
  }
  const request = new Request(`http://localhost:${port}${req.url}`, {
    method: req.method,
    headers,
    body: req.method === "GET" || req.method === "HEAD" ? undefined : body,
  });
  const response = await handle(request, { store, now: () => Date.now() });
  res.writeHead(response.status, Object.fromEntries(response.headers));
  res.end(Buffer.from(await response.arrayBuffer()));
});

server.listen(port, "127.0.0.1", () => {
  console.log(`torque leaderboard (in memory) on http://127.0.0.1:${port}`);
});

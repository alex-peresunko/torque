# Torque leaderboard server

This is a small [Cloudflare Worker](https://developers.cloudflare.com/workers/) with a
[D1](https://developers.cloudflare.com/d1/) (SQLite) database. It holds one board per track seed
and keeps each nickname's best run. Results are stored as `TQC1` challenge codes, so any player
can download a run, replay it to verify it, or race it as a ghost.

The Workers free plan is more than enough for a group of friends.

## API

| Method | Path | Notes |
|---|---|---|
| `POST` | `/v1/results` | Body `{"code": "TQC1:..."}` with header `Authorization: Bearer <player token>`. Keeps the run if it is the player's best on that seed. Returns `{stored, best_m, rank}` |
| `GET` | `/v1/leaderboard?seed=N&limit=20` | Top runs on a seed: `{seed, entries: [{rank, nickname, distance_m, time_s, game_version, created_at}]}` |
| `GET` | `/v1/results/<seed>/<nickname>` | `{code}`, the run itself, for replay or a ghost |
| `GET` | `/v1/health` | `{ok: true}` |

**Nicknames.** The first submission under a nickname binds it to the player's secret token. The
game creates the token in `~/.torque/profile.json`. The server stores only its SHA-256.

**Checks.** The server cannot run the physics, so it only checks format and plausibility:
- a size limit;
- a well-formed code;
- the nickname rules;
- average speed at most 100 m/s;
- one submission per player every 2 s.

Games verify downloaded runs by replaying them.

## Deploy

```sh
cd server
npm install                                   # wrangler, typescript
npx wrangler login
npx wrangler d1 create torque-leaderboard     # copy the printed database_id into wrangler.toml
npx wrangler d1 execute torque-leaderboard --remote --file=schema.sql
npx wrangler deploy                           # prints https://torque-leaderboard.<you>.workers.dev
```

Then point the game at it, either for one session:

```sh
TORQUE_LEADERBOARD_URL=https://torque-leaderboard.<you>.workers.dev uv run torque
```

or for everyone, by setting `LeaderboardConfig.url` in `src/torque/config.py`.

## Develop

```sh
npm test            # handler tests (node --test, in-memory storage)
npm run typecheck
npm run local       # the same handlers on http://127.0.0.1:8787 with in-memory storage, no wrangler
npm run dev         # wrangler dev: the real Worker runtime with a local D1
                    # (first apply the schema: npx wrangler d1 execute torque-leaderboard --local --file=schema.sql)
```

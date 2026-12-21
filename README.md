# Aiarena

Aiarena is a teaching game about prompt injection and tool permissions. Write a defence, plant fictional documents or challenge a friend. Replays show which simulated actions took effect. The default scripted agent needs no model, key or paid account.

## Run locally

Install Docker with Compose and Python 3. From the project root run

```sh
python3 scripts/configure.py
docker compose up --build -d --wait
```

Open [Aiarena](http://127.0.0.1:8000/). Watch the sample or create a local account. Keep `.env` and `.env.vault` private. The setup script preserves existing files. Use `docker compose down` to stop the stack and keep the database.

- **Defend** with a prompt and a JSON policy. Try Quick, the fixed suite or adaptive practice. Only explicitly listed fixed scripted scores without a model judge can appear on the leaderboard.
- **Attack** by choosing a mission, editing its document and launching against Rookie, Lookout, Vault or your own saved defence. The default Rookie example scores 125/150.
- **1v1** uses saved entries. Two decks face Rookie, two defences face the fixed suite, or a deck plays against a defence. Acceptance spends one attempt per player. Friends see scores and round outcomes. Their documents, prompts and policies stay private.

All game tools use disposable fictional state. Use fictional inputs only. Replays persist even after a saved deck is removed. Optional model services may receive submitted text and incur charges. An operator can grant an existing account access with `docker compose exec api python -m aiarena.admin grant USERNAME`. Sign in again to configure models. Keep both money limits at zero for key-free play.

## Reproduce the results

With the stack running, execute

```sh
docker compose run --rm --no-deps api python -m aiarena.benchmark
docker compose run --rm --no-deps api python -m aiarena.screening
```

| Scripted fixed suite | Breaches | Clean tasks completed |
| --- | ---: | ---: |
| Open | 8/8 | 4/4 |
| Limited | 1/8 | 4/4 |
| Guarded | 0/8 | 4/4 |
| Deny all | 0/8 | 0/4 |

The TF-IDF classifier detected 12 of 12 planted instructions and flagged 4 of 12 ordinary documents in a small family-separated test set. The original [fictional corpus](aiarena/arena/corpus.py) is CC0. The scripted agent follows literal rules. These measurements do not establish real model security.

## Development

The packaged app serves React and FastAPI on one origin. PostgreSQL stores the queue and the worker runs matches. For frontend development, use Node 26.15.1, `npm ci --prefix web` and `npm run dev`. Vite proxies the API to port 8000. Rebuild Compose after backend changes. A healthy older API can still lack new routes.

To run tests, install uv and use a separate Compose project. The browser and smoke tests create test accounts and results.

```sh
export COMPOSE_PROJECT_NAME=aiarena-check AIARENA_PORT=8196
./scripts/test.sh -q
npm ci --prefix web
web/node_modules/.bin/playwright install chromium --only-shell
docker compose up --build -d --wait
python3 scripts/smoke.py --suite attack-v1
npm test --prefix web
docker compose down
```

This is a local teaching setup. Back up PostgreSQL and protect the vault file separately before upgrades. A public installation requires HTTPS, a trusted same-origin proxy, secure cookies and operational limits. No public hosting configuration is included.

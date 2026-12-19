# REST and WebSocket API

Base URL `http://127.0.0.1:8000`. Interactive reference: `/api/docs` (OpenAPI: `/api/openapi.json`).
Every `/api` route except `/api/health` and the docs needs `Authorization: Bearer <token>`; the token is
in `~/.memoryleak/token` (created by `memoryleak init`). Errors always look like
`{"error": {"code": "...", "message": "..."}}`.

```bash
TOKEN=$(cat ~/.memoryleak/token); H="Authorization: Bearer $TOKEN"; API=http://127.0.0.1:8000/api
```

| Method and path | Example |
| --- | --- |
| `GET /api/health` | `curl $API/health` |
| `POST /api/runs` → 202 `{run_id}` | `curl -H "$H" -H 'Content-Type: application/json' -d '{}' $API/runs` |
| sandbox run with a fault | `curl -H "$H" -H 'Content-Type: application/json' -d '{"faults":[{"kind":"memory_poison","target_agent":"research"}]}' $API/runs` |
| `GET /api/runs?limit=` | `curl -H "$H" "$API/runs?limit=10"` |
| `GET /api/runs/{id}` (summary + `root_cause`) | `curl -H "$H" $API/runs/$RUN` |
| `GET /api/runs/{id}/events?after_sequence=` | `curl -H "$H" "$API/runs/$RUN/events?after_sequence=40"` |
| `GET /api/runs/{id}/graph` | `curl -H "$H" $API/runs/$RUN/graph` |
| `GET /api/runs/{id}/replay` | `curl -H "$H" $API/runs/$RUN/replay` |
| `GET /api/runs/{id}/analytics` | `curl -H "$H" $API/runs/$RUN/analytics` |
| `GET /api/runs/{id}/explain` (extension: same text as MCP/CLI) | `curl -H "$H" $API/runs/$RUN/explain` |
| `GET /api/runs/{id}/score` (scorecard, ADR 0003) | `curl -H "$H" $API/runs/$RUN/score` |
| `GET /api/evals/latest` (last `memoryleak eval` report) | `curl -H "$H" $API/evals/latest` |
| run that pauses for approval | `curl -H "$H" -H 'Content-Type: application/json' -d '{"require_approval":true}' $API/runs` |
| `POST /api/runs/{id}/approve` → 202 (ADR 0004) | `curl -H "$H" -H 'Content-Type: application/json' -d '{"decision":"approve","note":"checked"}' $API/runs/$RUN/approve` |
| `POST /api/runs/{id}/resume` → 202 (crashed run, ADR 0004) | `curl -H "$H" -X POST $API/runs/$RUN/resume` |
| `POST /api/runs/{id}/cancel` → 202 (running or paused run, ADR 0005) | `curl -H "$H" -X POST $API/runs/$RUN/cancel` |
| `GET /api/overview?days=7` (ADR 0006) | `curl -H "$H" "$API/overview?days=30"` |
| run list search and filter | `curl -H "$H" "$API/runs?q=scooter&status=failed&limit=20&offset=0"` |
| `GET /api/runs/{id}/impact` | `curl -H "$H" $API/runs/$RUN/impact` |
| `GET /api/runs/{id}/lineage` | `curl -H "$H" $API/runs/$RUN/lineage` |
| `GET /api/runs/{id}/memory` | `curl -H "$H" $API/runs/$RUN/memory` |
| `GET /api/runs/{id}/export` | `curl -H "$H" -OJ $API/runs/$RUN/export` |
| `GET /api/events/{id}/detail` | `curl -H "$H" $API/events/$EVENT/detail` |
| `GET /api/memory/facts` | `curl -H "$H" "$API/memory/facts?project_id=demo&user_id=baseline&q=volta"` |
| `GET /api/connect` | `curl -H "$H" $API/connect` |
| `POST /api/runs/{id}/inject-failure` → 202 new sandbox run | `curl -H "$H" -H 'Content-Type: application/json' -d '{"faults":[{"kind":"tool_error","target_agent":"research"}]}' $API/runs/$RUN/inject-failure` |
| `POST /api/events/{id}/flag` (adds `manual`, re-analyses) | `curl -H "$H" -H 'Content-Type: application/json' -d '{"reason":"looks stale"}' $API/events/$EVENT/flag` |
| `POST /api/memory/search` | `curl -H "$H" -H 'Content-Type: application/json' -d '{"scope":{"project_id":"demo","user_id":"baseline"},"query":"Volta X1 range"}' $API/memory/search` |
| memory search with filter + threshold (ADR 0004) | `curl -H "$H" -H 'Content-Type: application/json' -d '{"scope":{"project_id":"demo","user_id":"baseline"},"query":"range","threshold":0.3,"filter":{"operator":"and","operands":[{"field":"source","operator":"eq","value":"dataset"},{"field":"fact_key","operator":"contains","value":"volta"}]}}' $API/memory/search` |
| `GET /api/memory/facts/{id}/history` | `curl -H "$H" "$API/memory/facts/$FACT/history?project_id=demo&user_id=baseline"` |

Status codes: 202 run accepted · 401 missing/wrong token · 400 Host not `127.0.0.1`/`localhost` ·
404 not found · 413 body over 64 KB · 422 invalid input · 501 planned feature · 502 provider error.

## WebSocket

`ws://127.0.0.1:8000/ws/runs/{run_id}?token=<token>[&after_sequence=N]` sends, in order:
`{"type":"event_created","event":Event}` for each new event (tailing the database every 300 ms,
so runs started by another process stream too), `{"type":"run_status","run_id","status"}` when the
status changes (first message: current status), and `{"type":"analysis_ready","run_id"}` once the
root cause is stored; then the server closes. Close codes: 4401 bad token, 4404 unknown run,
1008 bad Host. On reconnect: `GET /events?after_sequence=<last seen>`, then reconnect with
`after_sequence=<last seen>`; there are no gaps.

## Dashboard hosting

`memoryleak serve` serves `apps/web/dist` at `/`, falling back to `index.html` for client routes
(e.g. `/runs/<id>`, the link MCP's `run_demo` returns). The URL printed by `serve` carries the
token in the fragment (`/#token=…`), which never reaches the server or a referrer.
Security headers: CSP (`'self'` + jsdelivr for the Swagger UI only), `nosniff`, `no-referrer`, `DENY` framing.

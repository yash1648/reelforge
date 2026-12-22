# Studio HTTP API

Base: `http://127.0.0.1:<port>/api/v1` (loopback only). All endpoints except
`/health` require `Authorization: Bearer <session-token>` (or
`X-ReelForge-Token`). Read-only streaming endpoints also accept `?token=` for
`<video>`/`EventSource`.

`Host` must be loopback; browser requests with a non-loopback `Origin` are rejected.
Responses carry `nosniff`, `DENY`, `no-referrer` and a strict CSP.

## Endpoints

| Method & path | Purpose |
|---|---|
| `GET /health` | Public minimal liveness |
| `GET /session` | Authenticated session info |
| `GET/POST /projects`, `GET/DELETE /projects/{id}` | Project CRUD (safe delete of managed copies) |
| `POST /projects/{id}/import` | Multipart upload (2 GiB limit, extension + FFprobe validated) |
| `POST /projects/{id}/import-local` | Copy a local file into managed storage |
| `GET /sources/{id}/stream` | HTTP Range media streaming |
| `GET /jobs`, `POST /jobs` | List / create generation jobs |
| `GET /jobs/{id}`, `POST /jobs/{id}/cancel`, `/recover` | Job control |
| `GET /jobs/{id}/events` | Server-sent stage events |
| `GET /jobs/{id}/reels` | Reel list with bundle, QA report and creative timeline |
| `GET /jobs/{id}/reels/{n}/video` | Range video stream (1-based reel index) |
| `GET /jobs/{id}/reels/{n}/artifact/{name}` | Allowlisted artifact (JSON/SRT/ASS) |
| `GET/PUT /jobs/{id}/reels/{n}/timeline` | Read / validated edit (revision history) |
| `POST /jobs/{id}/reels/{n}/rerender` | Re-render after an edit and re-run QA |
| `POST /jobs/{id}/reels/{n}/export` | Quality-gated export bundle |
| `GET /providers`, `GET /providers/{name}/models` | Provider status |
| `GET /models`, `POST /models/verify` | Model registry / integrity |
| `GET /hardware`, `GET /cache`, `POST /cache/prune` | Hardware and cache |
| `GET/POST /assets`, `GET /assets/{id}/file`, `DELETE /assets/{id}` | Asset library |
| `GET/POST /feedback`, `GET /feedback/export` | Editorial feedback |
| `GET/PUT /settings` | Non-secret settings |

Interactive schema: `/api/v1/docs` while the server runs.

## Errors

`400` invalid input or unsafe path, `401` missing/wrong token, `403` bad Host/Origin or
non-allowlisted artifact, `404` unknown project/job/reel, `409` export needs warning
acknowledgement, `413` upload too large, `416` unsatisfiable Range.

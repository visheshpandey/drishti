# Drishti project rules
- Every feature = engine (backend/app/engines, pure + unit-tested) + demo data (app/demo) + service/router endpoint + frontend types (types.ts/api.ts) + UI + tests + docs (METHODOLOGY.md, README table).
- Every API response carries a `provenance` block; UI shows LIVE/DEMO badge. Demo mode (DRISHTI_MODE=demo) must work fully offline.
- External APIs: backend only, 10-min+ caching, fallback response, keys in .env only. Test an API with one request before integrating.
- Never invent numbers: validation/model-card metrics must come from real runs. Cite sources for constants in METHODOLOGY.md.
- Before finishing: `cd backend && DRISHTI_MODE=demo python -m pytest -q` and `cd frontend && npm run build` must pass.
- Shared files (routers/api.py, main.py, App.tsx, types.ts, api.ts, docs): make small additive edits, re-read right before editing (other agents may be editing in parallel). Do not reformat them.
- Spec: BUILD_PROMPTS.md (phases). Windows + Git Bash; use `python`.

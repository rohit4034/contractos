# ContractOS

The contract layer for AI-native development. Write skills and specs as
contracts; agents implement; ContractOS proves every change against the
contract — evals, tests, traceability — before it merges.

## What it does
1. **Contract registry** — versioned Agent Skills (`SKILL.md`), `AGENTS.md`
   and specs, each with acceptance checks attached. Versions are immutable;
   every change is a new version with a content hash.
2. **Task compiler** — spec headings + MUST/never/always rules compile into
   tasks with written test cases.
3. **Proof gate** — one command (`contractos gate <slug>`) runs deterministic
   checks plus DeepEval/Promptfoo where configured. Verdict pass/fail with
   **failure attribution**: spec vs implementation vs eval.
4. **Traceability** — spec → task → proof → PR graph (`/graph`).
5. **Self-learning loop** — failures cluster by signature into candidate
   regression tests; repeated corrections in run transcripts become skill
   improvement proposals; grader calibration flags flaky checks. Proposals
   are versioned with an evidence trail. **Auto-apply only deterministic
   verified cases; everything else goes to the review queue.**
6. **Review queue** — UI (`/review-ui`) + API to approve / reject / edit
   candidate tests, skill improvements and threshold changes. Audit records
   who decided and when; approved items version into the contract.
7. **Agent-native** — MCP server (streamable HTTP `/mcp` + stdio) exposing
   contracts/tasks/proofs/learning; A2A Agent Card at
   `/.well-known/agent-card.json`.
8. **Company-grade basics** — PBKDF2 passwords, hashed sessions and API keys
   (shown once), RBAC (viewer/user/admin/super_admin), tenant isolation
   (tenant always from auth, never the request body), audit log.

## Spec versions pinned (verified 31 Dec 2026)
- MCP `2026-07-28` stateless revision, OAuth 2.1, Tasks extension; SDK `mcp==2.4.1`
- Agent Skills open standard (Agentic AI Foundation, Oct 2026)
- `AGENTS.md` convention (AAIF founding project)
- A2A `v1.0.1`, Agent Card `/.well-known/agent-card.json`
- DeepEval `4.3.7`, Promptfoo `0.128.0`, FastAPI `0.170.8`

## Storage choice
SQLite in WAL mode with append-only migrations for v1 single-host deploys:
transactional, zero-ops, tenant isolation in every query. Schema is portable
SQL; the Postgres path is a store-backend swap when multi-replica is needed.

## Run
```bash
pip install .            # core + API
contractos init
contractos import AGENTS.md contracts/contractos-gate/SKILL.md --checks contracts/checks.json
contractos compile agents-md
contractos gate agents-md          # dogfood: ContractOS proves itself
contractos learn                   # self-learning report + review queue
contractos serve --port 8080       # UI /, review /review-ui, MCP /mcp
contractos mcp-stdio               # MCP over stdio
python3 -m unittest discover -s tests -q
```
Docker / Dokploy: `docker compose up` (web:8080, named volume for the DB).

## Agentic system (v1.2)
Seven NIM-backed agents operate the loop — Architect (idea→draft contract,
human-gated), Compiler (spec→tasks+test cases), Builder (sandbox implement,
PR only after gate green, never pushes), Proof (gate + Nemotron attribution),
Reviewer (adversarial), Learning (clustering→review queue), Watcher (drift).
Orchestrator: `POST /agents/loop`, MCP `run_agent`/`run_agent_loop`, A2A
skills `agent-*`, CLI `contractos agents|agent|loop`. Runs persisted+audited;
NIM unavailable => deterministic fallback, reported honestly. See
docs/ARCHITECTURE.md.

## Weakest point
The learning loop's auto-apply path is deliberately conservative: candidate
regression tests still need a human-supplied executable spec, so today almost
everything lands in review. That is the safe default, but the deterministic
verification that would unlock true auto-apply is the next build. MCP OAuth
2.1 resource-server validation is stubbed behind bearer/API-key auth.

## v1.1 product layer (31 Dec 2026)
Landing `/`, signup `/signup` (Resend verification, login blocked until verified,
failure visible), login `/login` (httponly cookie session + Bearer/API key),
dashboard `/dashboard` (contracts, tasks, proof pass/fail, review pending,
traceability), admin `/admin` (user management; only super_admin grants/touches
super_admin), review queue `/review-ui`, forgot/reset password.
Super admin seeded from `CONTRACTOS_SUPERADMIN_EMAIL/PASSWORD` env at startup.
Health reports store, mailer last result, NIM decision availability and the
honest embedding backend. Tests: 22 (auth/RBAC/signup/superadmin/dashboard/mailer).

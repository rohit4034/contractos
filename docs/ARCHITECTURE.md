# ContractOS architecture — in words first

ContractOS is the contract layer above native coding harnesses (Claude Code,
Codex stay; we compete on evaluation, governance and domain workflow — the
open field). A team writes skills/specs as versioned contracts with
acceptance checks. The task compiler turns a contract into tasks with written
test cases. Coding agents implement via MCP/A2A. Before merge, the proof gate
runs deterministic checks plus DeepEval/Promptfoo and returns pass/fail with
failure attribution (spec vs implementation vs eval), advised — never decided —
by Nemotron 3.5 Decision classification. Every proof links spec -> task ->
code -> test -> PR. The self-learning loop clusters failures into candidate
regression tests and skill improvements; only deterministic verified cases
auto-apply, everything else waits in a human review queue with audit.

AI: NVIDIA NIM for all AI parts. Embeddings NIM-first with BGE-small fallback
(NIM embedding models probed 31 Dec 2026: degraded/EOL/not entitled — see
src/contractos/nim.py); classification Nemotron 3.5 Decision 8B (live, 200).

```mermaid
flowchart LR
  A[Skills / AGENTS.md / specs] --> B[Contract registry<br/>versioned, hashed]
  B --> C[Task compiler<br/>tasks + test cases]
  C --> D[Coding agents<br/>MCP 2026-07-28 / A2A v1.0.1]
  D --> E[Proof gate<br/>deterministic + DeepEval 4.3.7 + Promptfoo 0.128.0]
  E -->|pass| F[Merge]
  E -->|fail + attribution| G[Self-learning loop<br/>clusters, candidates, calibration]
  G --> H[Review queue<br/>approve / reject / edit, audit]
  H --> B
  E -. advisory .-> I[Nemotron 3.5 Decision 8B]
  B --> J[Traceability graph<br/>spec-task-proof-PR]
```

## Agentic system (31 Dec 2026, Rohit: "I need an agentic system around it. That uses NVIDIA NIM.")

Seven agents operate the loop above; an orchestrator runs them in order over
MCP tools (`list_agents`, `run_agent`, `run_agent_loop`) and A2A skills
(`agent-architect` … `agent-watcher` on the Agent Card). Human is final
approver: agent output that would change contracts lands in the review queue.

1. **Architect** — idea/brief → draft contract (spec + acceptance checks).
   Draft is enqueued for human review; only after approval does
   `POST /agents/apply/{review_id}` register it as a contract version.
2. **Compiler** — contract → tasks with written test cases (NIM-enriched when
   available, deterministic compiler otherwise).
3. **Builder** — implements inside a sandbox workdir only (path-contained
   writes). PR-ready only when the proof gate is green; the builder never
   pushes — a human opens the PR.
4. **Proof** — proof gate: deterministic checks + DeepEval/Promptfoo check
   kinds; failure attribution spec vs implementation vs eval, advised by
   Nemotron 3.5 Decision, decided deterministically.
5. **Reviewer** — adversarial: tenant-isolation/negative-rule/check gaps,
   security and complexity findings → review queue.
6. **Learning** — failure clustering → candidate regression tests and skill
   improvements → review queue (auto-apply only deterministic verified).
7. **Watcher** — drift: contracts without tasks/proofs, failing proofs,
   pending review, ecosystem/deploy health.

Loop: goal → Architect → **halt at human review** → (approve+apply) →
Compiler → Builder (sandbox) → Proof → Reviewer → Learning → Watcher.
Every run persists in `agent_runs` with steps/result/source and an audit
entry; tenant always from auth. AI layer is NVIDIA NIM: chat/tool-calling
`nvidia/nemotron-3.5-lightning-30b-a3b` (serving, checked 31 Dec 2026),
classification Nemotron 3.5 Decision 8B, embeddings NIM-first with honest
BGE-small fallback (NIM embeddings probed not entitled). If NIM is down or
unkeyed, agents run a deterministic planner and report
`source: deterministic_fallback` — never silently faked.

Spec check (live, 31 Dec 2026): MCP 2026-07-28 still current (next
2027-03-30); A2A 1.0 released, 1.0.1 patch, clients send `A2A-Version: 1.0`
(card now uses `supportedInterfaces`, protocolVersion `1.0`); A2A 1.1 is
release-candidate only, not built against.

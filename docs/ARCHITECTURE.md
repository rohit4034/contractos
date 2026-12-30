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

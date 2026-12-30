"""Agentic system around ContractOS (Rohit, 31 Dec 2026).

Seven agents operate the ContractOS loop; NVIDIA NIM is the LLM layer
(Nemotron 3.5 Lightning chat/tool-calling, Nemotron 3.5 Decision advisory
classification, NIM embeddings first with honest BGE fallback — see nim.py):

  architect  idea/brief -> draft spec/contract  (human review before it lands)
  compiler   contract -> tasks with written test cases
  builder    implement inside a sandbox workdir only; a PR may be opened
             only after the proof gate is green — the builder never pushes
  proof      proof gate: deterministic checks + DeepEval/Promptfoo kinds +
             Nemotron failure attribution (advisory, never deciding)
  reviewer   adversarial review: security, complexity, missing rules
  learning   failure clustering -> candidate tests/skill fixes -> review queue
  watcher    drift: contracts without tasks/proofs, stale failures, pending
             review, deploy/ecosystem health

Orchestrator runs them in loop order over MCP tools + A2A skills. Every run
is persisted (agent_runs), audited, tenant-scoped (tenant from auth, never
the request body), and human-gated: agent-authored contracts and learned
items land in the review queue; nothing auto-applies except the existing
deterministic-verified learning rule. If NIM is unavailable each agent falls
back to a deterministic planner and says so in `source` — never faked.
"""
import json, os, re, time, uuid

AGENTS = {
    "architect": {"role": "Turn an idea/brief into a draft contract (spec + acceptance checks). Draft goes to human review, never straight into the registry.",
                  "tools": ["draft_contract"]},
    "compiler": {"role": "Compile a contract into tasks, each with written test cases.",
                 "tools": ["compile_tasks"]},
    "builder": {"role": "Implement a task inside a sandbox workdir. Writes stay in the sandbox; PR only after proof gate green; never pushes.",
                "tools": ["write_sandbox_file", "run_proof_gate"]},
    "proof": {"role": "Run the proof gate and attribute failures: spec vs implementation vs eval (Nemotron advisory).",
              "tools": ["run_proof_gate"]},
    "reviewer": {"role": "Adversarial review of contract/tasks/proofs: security, complexity, missing MUST/never rules. Findings to review queue.",
                 "tools": ["review_contract"]},
    "learning": {"role": "Cluster failures, propose candidate regression tests and skill improvements into the review queue.",
                 "tools": ["learning_report"]},
    "watcher": {"role": "Watch for drift: contracts without tasks/proofs, repeated failures, stale review items, ecosystem/deploy health.",
                "tools": ["drift_report"]},
}
LOOP_ORDER = ["architect", "compiler", "builder", "proof", "reviewer", "learning", "watcher"]


def _ensure_table(store):
    store.db.execute("""CREATE TABLE IF NOT EXISTS agent_runs(
        id TEXT PRIMARY KEY, tenant_id TEXT, agent TEXT, goal TEXT,
        status TEXT, source TEXT, steps TEXT, result TEXT, actor TEXT, created REAL)""")
    store.db.commit()


def _record(store, tenant, agent, goal, source, steps, result, actor):
    _ensure_table(store)
    rid = uuid.uuid4().hex
    store.db.execute("INSERT INTO agent_runs VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (rid, tenant, agent, goal[:500], "completed", source,
                      json.dumps(steps, default=str)[:8000],
                      json.dumps(result, default=str)[:8000], actor, time.time()))
    store.db.commit()
    store.audit(tenant, actor, f"agent.{agent}", f"source={source} goal={goal[:120]}")
    return rid


def list_runs(store, tenant, limit=50):
    _ensure_table(store)
    return [dict(r, steps=json.loads(r["steps"]), result=json.loads(r["result"]))
            for r in store.db.execute(
                "SELECT * FROM agent_runs WHERE tenant_id=? ORDER BY created DESC LIMIT ?",
                (tenant, limit))]


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "agent-contract"


def _nim_text(system, user):
    """(text, source). NIM chat if available, else (None, reason)."""
    try:
        from .nim import chat
        out = chat([{"role": "system", "content": system},
                    {"role": "user", "content": user}])
        if out.get("content"):
            return out["content"], f"nim:{out.get('model')}"
        return None, out.get("source", "deterministic_fallback")
    except Exception as e:
        return None, f"deterministic_fallback ({type(e).__name__})"


# --- individual agents -------------------------------------------------------

def architect(store, tenant, goal, actor="agent:architect", slug=""):
    """Idea -> draft contract. Human review gate: enqueued, not registered."""
    text, source = _nim_text(
        "You are the ContractOS Architect. Write a contract spec in markdown: "
        "headings, MUST/never/always rules, acceptance criteria. Be concrete.",
        f"Idea: {goal}")
    if not text:
        text = (f"# {goal.strip()[:80]}\n\n## Rules\n"
                f"- MUST implement: {goal.strip()}\n"
                "- MUST include written test cases for every rule\n"
                "- never break tenant isolation (tenant from auth, never request body)\n"
                "- always attribute gate failures: spec vs implementation vs eval\n\n"
                "## Acceptance\n- MUST pass the proof gate before merge\n")
        source = "deterministic_fallback"
    draft = {"slug": slug or _slug(goal), "title": goal.strip()[:80],
             "kind": "spec", "body": text,
             "checks": [{"name": "acceptance: proof gate green", "kind": "file_exists",
                         "spec": {"file": "README.md"}}]}
    from .review import enqueue
    rid = enqueue(store, tenant, "skill_improvement",
                  {"proposal": text, "agent": "architect", "draft_contract": draft,
                   "goal": goal}, "", [f"agent:architect source={source}"])
    result = {"draft_contract": draft, "review_id": rid,
              "human_gate": "pending review — approve, then apply via /agents/apply/{review_id}"}
    run_id = _record(store, tenant, "architect", goal, source,
                     [{"tool": "draft_contract", "review_id": rid}], result, actor)
    return {"agent": "architect", "run_id": run_id, "source": source, **result}


def compiler(store, tenant, contract_id, actor="agent:compiler"):
    from .core import compile_tasks
    c = store.get_contract(tenant, contract_id)
    if not c:
        return {"agent": "compiler", "error": "contract not found"}
    tasks = compile_tasks(c)
    text, source = _nim_text(
        "You are the ContractOS Compiler. For each task add sharper written "
        "test cases. Reply JSON list of {title, test_cases}.",
        json.dumps({"contract": c["body"][:3000], "tasks": tasks}))
    if text:
        try:
            enriched = json.loads(text[text.index("["):text.rindex("]") + 1])
            if enriched and all("title" in t and "test_cases" in t for t in enriched):
                tasks = enriched
        except Exception:
            source = "deterministic_fallback (nim output unparsable)"
    else:
        source = "deterministic_fallback"
    ids = [store.add_task(tenant, contract_id, t["title"], t["test_cases"],
                          assignee="agent:builder") for t in tasks]
    result = {"contract_id": contract_id, "task_ids": ids, "tasks": tasks}
    run_id = _record(store, tenant, "compiler", c["slug"], source,
                     [{"tool": "compile_tasks", "tasks": len(ids)}], result, actor)
    return {"agent": "compiler", "run_id": run_id, "source": source, **result}


def _contained(workdir, rel):
    base = os.path.realpath(workdir)
    p = os.path.realpath(os.path.join(base, rel))
    return p if p == base or p.startswith(base + os.sep) else None


def builder(store, tenant, contract_id, workdir, files=None, actor="agent:builder"):
    """Implement in sandbox only. PR-ready only if proof gate green."""
    from .core import run_gate
    c = store.get_contract(tenant, contract_id)
    if not c:
        return {"agent": "builder", "error": "contract not found"}
    os.makedirs(workdir, exist_ok=True)
    written, steps = [], []
    for rel, content in (files or {}).items():
        p = _contained(workdir, rel)
        if p is None:
            steps.append({"tool": "write_sandbox_file", "file": rel, "error": "escapes sandbox"})
            continue
        os.makedirs(os.path.dirname(p) or workdir, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
        written.append(rel)
        steps.append({"tool": "write_sandbox_file", "file": rel})
    gate = run_gate(store, tenant, contract_id, workdir)
    steps.append({"tool": "run_proof_gate", "verdict": gate["verdict"]})
    result = {"contract_id": contract_id, "sandbox": workdir, "written": written,
              "gate": gate, "pr_ready": gate["verdict"] == "pass",
              "pr_rule": "PR only after gate green; builder never pushes — human opens PR"}
    run_id = _record(store, tenant, "builder", c["slug"], "deterministic",
                     steps, result, actor)
    return {"agent": "builder", "run_id": run_id, "source": "deterministic", **result}


def proof(store, tenant, contract_id, workdir=".", commit="", pr="", actor="agent:proof"):
    from .core import run_gate
    gate = run_gate(store, tenant, contract_id, workdir, commit=commit, pr=pr)
    source = "deterministic+nemotron-advisory" if gate.get("advisory_classification") else "deterministic"
    run_id = _record(store, tenant, "proof", contract_id, source,
                     [{"tool": "run_proof_gate", "verdict": gate["verdict"],
                       "attribution": gate["attribution"]}], gate, actor)
    return {"agent": "proof", "run_id": run_id, "source": source, "gate": gate}


def reviewer(store, tenant, contract_id, actor="agent:reviewer"):
    c = store.get_contract(tenant, contract_id)
    if not c:
        return {"agent": "reviewer", "error": "contract not found"}
    findings = []
    body = c["body"].lower()
    if "tenant" not in body:
        findings.append("No tenant-isolation rule in contract")
    if "never" not in body and "must not" not in body:
        findings.append("No negative (never/MUST NOT) rules — adversarial cases unspecified")
    if not c["checks"]:
        findings.append("No acceptance checks — proof gate cannot pass (spec failure)")
    if len(c["body"]) < 200:
        findings.append("Contract body very short — likely underspecified")
    text, source = _nim_text(
        "You are the ContractOS Reviewer: adversarial. List security, complexity "
        "and missing-rule findings as a JSON list of strings.",
        c["body"][:3000])
    if text:
        try:
            extra = json.loads(text[text.index("["):text.rindex("]") + 1])
            findings += [str(x) for x in extra if str(x) not in findings]
        except Exception:
            source = "deterministic_fallback (nim output unparsable)"
    else:
        source = "deterministic_fallback"
    review_id = None
    if findings:
        from .review import enqueue
        review_id = enqueue(store, tenant, "skill_improvement",
                            {"proposal": "Reviewer findings for " + c["slug"] + ": " +
                             "; ".join(findings), "agent": "reviewer",
                             "findings": findings},
                            contract_id, ["agent:reviewer"])
    result = {"contract_id": contract_id, "findings": findings, "review_id": review_id}
    run_id = _record(store, tenant, "reviewer", c["slug"], source,
                     [{"tool": "review_contract", "findings": len(findings)}], result, actor)
    return {"agent": "reviewer", "run_id": run_id, "source": source, **result}


def learning(store, tenant, transcripts=(), actor="agent:learning"):
    from .learning import LearningLoop
    report = LearningLoop(store).run(tenant, list(transcripts))
    result = {"clusters": len(report["clusters"]),
              "review_queue": len(report["review_queue"]),
              "auto_applied": len(report["learned"]),
              "grader_calibration": report["grader_calibration"],
              "policy": report["policy"]}
    run_id = _record(store, tenant, "learning", "failure clustering", "deterministic",
                     [{"tool": "learning_report", **result}], result, actor)
    return {"agent": "learning", "run_id": run_id, "source": "deterministic", **result}


def watcher(store, tenant, actor="agent:watcher"):
    contracts = store.list_contracts(tenant)
    tasks = store.list_tasks(tenant)
    proofs = store.list_proofs(tenant, limit=200)
    from .review import list_items
    pending = list_items(store, tenant, "pending")
    drift = []
    tasked = {t["contract_id"] for t in tasks}
    proven = {p["contract_id"] for p in proofs}
    for c in contracts:
        if c["id"] not in tasked:
            drift.append({"kind": "contract_without_tasks", "slug": c["slug"]})
        if c["id"] not in proven:
            drift.append({"kind": "contract_without_proof", "slug": c["slug"]})
    fails = [p for p in proofs if p["verdict"] == "fail"]
    if fails:
        drift.append({"kind": "failing_proofs", "count": len(fails)})
    if pending:
        drift.append({"kind": "pending_review", "count": len(pending)})
    try:
        from . import ecosystem
        eco = ecosystem.ecosystem_status()
    except Exception as e:
        eco = {"error": type(e).__name__}
    result = {"drift": drift, "contracts": len(contracts), "tasks": len(tasks),
              "proofs": len(proofs), "pending_review": len(pending), "ecosystem": eco}
    run_id = _record(store, tenant, "watcher", "drift check", "deterministic",
                     [{"tool": "drift_report", "drift": len(drift)}], result, actor)
    return {"agent": "watcher", "run_id": run_id, "source": "deterministic", **result}


RUNNERS = {"architect": architect, "compiler": compiler, "builder": builder,
           "proof": proof, "reviewer": reviewer, "learning": learning,
           "watcher": watcher}


def run_agent(store, tenant, name, actor="agent", **kw):
    if name not in RUNNERS:
        return {"error": f"unknown agent {name}", "agents": list(AGENTS)}
    return RUNNERS[name](store, tenant, actor=actor, **kw)


def run_loop(store, tenant, goal="", contract_id="", workdir=".", files=None,
             actor="orchestrator"):
    """Orchestrator: architect (if goal, human-gated) -> compiler -> builder ->
    proof -> reviewer -> learning -> watcher. Stops at human gates; a draft
    contract is NOT compiled/built until a human approves and applies it."""
    steps = []
    if goal and not contract_id:
        steps.append(architect(store, tenant, goal, actor=actor))
        steps.append({"agent": "orchestrator", "halted_at": "human_review",
                      "detail": "Draft contract pending review; approve + apply, "
                                "then run loop with contract_id."})
        return {"loop": steps, "halted_at": "human_review"}
    if not contract_id:
        return {"error": "goal or contract_id required"}
    steps.append(compiler(store, tenant, contract_id, actor=actor))
    steps.append(builder(store, tenant, contract_id, workdir, files=files, actor=actor))
    steps.append(proof(store, tenant, contract_id, workdir, actor=actor))
    steps.append(reviewer(store, tenant, contract_id, actor=actor))
    steps.append(learning(store, tenant, actor=actor))
    steps.append(watcher(store, tenant, actor=actor))
    gate = steps[2]["gate"]
    return {"loop": steps, "verdict": gate["verdict"],
            "attribution": gate["attribution"],
            "pr_ready": gate["verdict"] == "pass",
            "human_final_approver": True}

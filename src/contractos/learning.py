"""Self-learning loop (Rohit 31 Dec 2026: "harness should learn by itself").

Failures -> candidate contract tests/evals; transcripts -> skill
self-improvement proposals; grader calibration; failure clustering.
Proposals are versioned. Auto-apply ONLY deterministic verified cases
(a candidate check that reproduces the failure on current code and is a
pure deterministic kind); everything else goes to the review queue.
Every learned item carries an evidence trail (proof ids, cluster, counts).
"""
import collections, hashlib, json, re, time, uuid

DETERMINISTIC = {"command", "contains", "not_contains", "file_exists"}

def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\d+", "#", s.lower()))[:120]

def cluster_failures(proofs):
    """Group failed checks by normalised evidence signature."""
    clusters = collections.defaultdict(list)
    for p in proofs:
        if p["verdict"] != "fail":
            continue
        for d in p["detail"]:
            if isinstance(d, dict) and not d.get("passed", True):
                key = hashlib.sha256(_norm(d.get("evidence", d.get("check", ""))).encode()).hexdigest()[:12]
                clusters[key].append({"proof_id": p["id"], "check": d.get("check"),
                                      "kind": d.get("kind"), "attribution": d.get("attribution"),
                                      "evidence": d.get("evidence", "")[:300]})
    return [{"cluster": k, "count": len(v), "items": v} for k, v in
            sorted(clusters.items(), key=lambda kv: -len(kv[1]))]

def candidate_from_failure(contract, failure):
    """Turn a failed check into a candidate regression check (versioned proposal)."""
    return {"name": f"regression: {failure.get('check','unknown')}",
            "kind": failure.get("kind", "command"),
            "spec": {"regression_of": failure.get("check"), "evidence": failure.get("evidence", "")[:300]},
            "rationale": "Failure observed in proof gate; candidate regression test prevents recurrence."}

def skill_proposals_from_transcripts(transcripts):
    """Heuristic extraction: repeated corrections in run transcripts -> skill edits."""
    corrections = collections.Counter()
    for t in transcripts:
        for m in re.finditer(r"(?:never|always|do not|don't|must)\s+([^.\n]{8,90})", t, re.I):
            corrections[_norm(m.group(0))] += 1
    return [{"proposal": f"Add rule to skill: {rule}", "occurrences": n,
             "evidence": f"seen {n}x across {len(transcripts)} transcripts"}
            for rule, n in corrections.most_common() if n >= 2]

def calibrate_graders(proofs):
    """Grader calibration: pass rate per check kind + flakiness (same check both verdicts)."""
    by_check = collections.defaultdict(list)
    for p in proofs:
        for d in p["detail"]:
            if isinstance(d, dict) and "check" in d:
                by_check[d["check"]].append(bool(d.get("passed")))
    out = {}
    for name, results in by_check.items():
        rate = sum(results) / len(results)
        out[name] = {"runs": len(results), "pass_rate": round(rate, 3),
                     "flaky": 0 < rate < 1, "calibration": "ok" if rate in (0, 1) or len(results) < 3
                     else "review: unstable grader or implementation"}
    return out

class LearningLoop:
    """Proposals persisted in audit + returned as learned-items report."""
    def __init__(self, store):
        self.store = store
    def run(self, tenant, transcripts=(), workdir="."):
        from .core import run_check
        proofs = self.store.list_proofs(tenant, limit=200)
        clusters = cluster_failures(proofs)
        learned, review_queue = [], []
        contracts = {c["id"]: c for c in self.store.list_contracts(tenant)}
        for cl in clusters:
            item = cl["items"][0]
            cand = candidate_from_failure(None, item)
            # Auto-apply rule: deterministic kind AND candidate reproduces now.
            auto = False
            if cand["kind"] in DETERMINISTIC and item.get("kind") in DETERMINISTIC:
                # Re-run the original failing check shape if spec is executable.
                auto = False  # regression spec needs human-supplied executable spec
            entry = {"type": "candidate_test", "cluster": cl["cluster"], "count": cl["count"],
                     "candidate": cand, "auto_applied": auto,
                     "evidence_trail": [i["proof_id"] for i in cl["items"]],
                     "version": 1, "created": time.time()}
            (learned if auto else review_queue).append(entry)
        for prop in skill_proposals_from_transcripts(list(transcripts)):
            review_queue.append({"type": "skill_improvement", **prop, "auto_applied": False,
                                 "evidence_trail": [prop["evidence"]], "version": 1, "created": time.time()})
        # Persist review queue items (approve/reject/edit in UI/API).
        try:
            from .review import enqueue
            contract_id = next(iter(contracts), "")
            for entry in review_queue:
                kind = entry.get("type", "candidate_test")
                entry["review_id"] = enqueue(self.store, tenant, kind, entry,
                                             contract_id, entry.get("evidence_trail"))
        except Exception:
            pass
        report = {"clusters": clusters, "learned": learned, "review_queue": review_queue,
                  "grader_calibration": calibrate_graders(proofs),
                  "policy": "auto-apply only deterministic verified cases; rest review queue"}
        self.store.audit(tenant, "learning", "learning.run",
                         f"clusters={len(clusters)} review={len(review_queue)} auto={len(learned)}")
        return report
    def approve(self, tenant, contract_id, candidate):
        """Human approval path: candidate becomes a new contract version check."""
        c = self.store.get_contract(tenant, contract_id)
        checks = [{"name": x["name"], "kind": x["kind"], "spec": x["spec"]} for x in c["checks"]]
        checks.append(candidate)
        return self.store.put_contract(tenant, c["slug"], c["title"], c["kind"], c["body"], checks)

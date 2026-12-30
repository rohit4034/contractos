"""Review queue: approve / reject / edit learned items. Audit who/when.
Approved candidate tests version into the contract; skill improvements
version into the contract body; threshold changes update check thresholds.
"""
import json, time, uuid

def enqueue(store, tenant, kind, payload, contract_id="", evidence=None):
    rid = uuid.uuid4().hex
    store.db.execute("INSERT INTO review_items(id,tenant_id,kind,contract_id,payload,evidence,created)"
                     " VALUES(?,?,?,?,?,?,?)",
                     (rid, tenant, kind, contract_id, json.dumps(payload),
                      json.dumps(evidence or []), time.time()))
    store.db.commit()
    store.audit(tenant, "learning", "review.enqueue", kind)
    return rid

def list_items(store, tenant, status="pending"):
    rows = store.db.execute("SELECT * FROM review_items WHERE tenant_id=? AND status=? ORDER BY created",
                            (tenant, status)) if status else store.db.execute(
        "SELECT * FROM review_items WHERE tenant_id=? ORDER BY created DESC", (tenant,))
    return [dict(r, payload=json.loads(r["payload"]), evidence=json.loads(r["evidence"])) for r in rows]

def decide(store, tenant, item_id, decision, actor, note="", edited_payload=None):
    r = store.db.execute("SELECT * FROM review_items WHERE tenant_id=? AND id=?",
                         (tenant, item_id)).fetchone()
    if not r:
        return None
    if r["status"] != "pending":
        return {"error": f"already {r['status']}"}
    payload = edited_payload if (decision == "edit" and edited_payload) else json.loads(r["payload"])
    status = {"approve": "approved", "reject": "rejected", "edit": "edited"}[decision]
    store.db.execute("UPDATE review_items SET status=?,payload=?,decided_by=?,decided_at=?,"
                     "decision_note=?,version=version+1 WHERE id=?",
                     (status, json.dumps(payload), actor, time.time(), note, item_id))
    store.db.commit()
    store.audit(tenant, actor, f"review.{status}", f"{r['kind']} {item_id[:8]} {note}"[:200])
    applied = None
    if status in ("approved", "edited") and r["contract_id"]:
        c = store.get_contract(tenant, r["contract_id"])
        if c:
            checks = [{"name": x["name"], "kind": x["kind"], "spec": x["spec"],
                       "threshold": x["threshold"]} for x in c["checks"]]
            body = c["body"]
            if r["kind"] == "candidate_test":
                cand = payload.get("candidate", payload)
                checks.append({"name": cand["name"], "kind": cand["kind"],
                               "spec": cand.get("spec", {}), "threshold": cand.get("threshold", 1.0)})
            elif r["kind"] == "skill_improvement":
                body = body.rstrip() + "\n\n## Learned rule (review-approved)\n- " + \
                       payload.get("proposal", str(payload)) + "\n"
            elif r["kind"] == "threshold_change":
                for x in checks:
                    if x["name"] == payload.get("check"):
                        x["threshold"] = payload.get("threshold", x["threshold"])
            new = store.put_contract(tenant, c["slug"], c["title"], c["kind"], body, checks)
            applied = {"contract_slug": new["slug"], "new_version": new["version"]}
    return {"id": item_id, "status": status, "decided_by": actor, "applied": applied}

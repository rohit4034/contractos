import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.pop("NVIDIA_API_KEY", None)  # deterministic fallback path
from contractos import agents
from contractos.review import decide, list_items
from contractos.store import Store

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(os.path.join(self.tmp, "t.db"))
        self.tid, self.uid = self.store.create_tenant_user("acme", "a@x.io", "password-1234")
    def contract(self):
        return self.store.put_contract(self.tid, "demo", "Demo", "spec",
            "# Rules\n- MUST cite pages\n- never leak tenants\n",
            [{"name": "readme", "kind": "file_exists", "spec": {"file": "README.md"}}])

class TestAgents(Base):
    def test_catalog_seven_agents(self):
        self.assertEqual(list(agents.AGENTS), agents.LOOP_ORDER)
        self.assertEqual(len(agents.AGENTS), 7)

    def test_architect_draft_is_human_gated(self):
        out = agents.architect(self.store, self.tid, "Invoice approval flow")
        self.assertEqual(out["source"], "deterministic_fallback")
        self.assertEqual(self.store.list_contracts(self.tid), [])  # not registered
        pending = list_items(self.store, self.tid, "pending")
        self.assertEqual(pending[0]["payload"]["draft_contract"]["slug"],
                         "invoice-approval-flow")

    def test_loop_halts_at_human_review(self):
        out = agents.run_loop(self.store, self.tid, goal="New billing spec")
        self.assertEqual(out["halted_at"], "human_review")
        self.assertEqual(self.store.list_contracts(self.tid), [])

    def test_full_loop_gate_green_pr_ready(self):
        c = self.contract()
        out = agents.run_loop(self.store, self.tid, contract_id=c["id"],
                              workdir=self.tmp, files={"README.md": "hi"})
        self.assertEqual(out["verdict"], "pass")
        self.assertTrue(out["pr_ready"])
        self.assertTrue(self.store.list_tasks(self.tid))
        runs = agents.list_runs(self.store, self.tid)
        self.assertEqual({r["agent"] for r in runs},
                         {"compiler", "builder", "proof", "reviewer", "learning", "watcher"})

    def test_builder_sandbox_containment_and_pr_rule(self):
        c = self.contract()
        out = agents.builder(self.store, self.tid, c["id"], self.tmp,
                             files={"../escape.txt": "x"})
        self.assertEqual(out["written"], [])
        self.assertFalse(out["pr_ready"])  # README missing -> gate fail

    def test_reviewer_and_watcher_findings(self):
        c = self.store.put_contract(self.tid, "thin", "Thin", "spec", "# x", [])
        r = agents.reviewer(self.store, self.tid, c["id"])
        self.assertTrue(any("tenant" in f for f in r["findings"]))
        self.assertIsNotNone(r["review_id"])
        w = agents.watcher(self.store, self.tid)
        kinds = {d["kind"] for d in w["drift"]}
        self.assertIn("contract_without_tasks", kinds)
        self.assertIn("pending_review", kinds)

    def test_learning_enqueues_not_autoapplies(self):
        c = self.contract()
        agents.proof(self.store, self.tid, c["id"], self.tmp)  # fails: no README
        out = agents.learning(self.store, self.tid)
        self.assertEqual(out["auto_applied"], 0)
        self.assertGreaterEqual(out["review_queue"], 1)

    def test_tenant_isolation_and_audit(self):
        c = self.contract()
        other, _ = self.store.create_tenant_user("other", "b@x.io", "password-1234")
        self.assertEqual(agents.compiler(self.store, other, c["id"]).get("error"),
                         "contract not found")
        agents.watcher(self.store, self.tid)
        audit = self.store.db.execute(
            "SELECT action FROM audit WHERE tenant_id=?", (self.tid,)).fetchall()
        self.assertIn("agent.watcher", [a[0] for a in audit])
        self.assertEqual(agents.list_runs(self.store, other), [])

    def test_unknown_agent(self):
        self.assertIn("error", agents.run_agent(self.store, self.tid, "nope"))

if __name__ == "__main__":
    unittest.main()

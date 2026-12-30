import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from contractos.core import compile_tasks, import_contract_file, parse_skill_md, run_gate
from contractos.learning import LearningLoop, calibrate_graders, cluster_failures, skill_proposals_from_transcripts
from contractos.review import decide, enqueue, list_items
from contractos.store import Store

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(os.path.join(self.tmp, "t.db"))
        self.tid, self.uid = self.store.create_tenant_user("acme", "a@x.io", "password-1234")
    def contract(self, checks=None, body="# Rules\n- MUST cite pages\n- never leak tenants\n"):
        return self.store.put_contract(self.tid, "demo", "Demo", "spec", body, checks or [
            {"name": "readme", "kind": "file_exists", "spec": {"file": "README.md"}}])

class TestStore(Base):
    def test_login_and_rbac_roles(self):
        tok, user = self.store.login("a@x.io", "password-1234")
        self.assertEqual(user["role"], "admin")
        self.assertIsNone(self.store.login("a@x.io", "wrong-password"))
        self.assertEqual(self.store.user_for_token(tok)["email"], "a@x.io")
    def test_api_key_shown_once_hashed(self):
        key = self.store.create_api_key(self.tid, self.uid)
        self.assertEqual(self.store.user_for_api_key(key)["id"], self.uid)
        raw = self.store.db.execute("SELECT key_hash FROM api_keys").fetchone()[0]
        self.assertNotIn(key, raw)
    def test_tenant_isolation(self):
        c = self.contract()
        other, _ = self.store.create_tenant_user("other", "b@x.io", "password-1234")
        self.assertIsNone(self.store.get_contract(other, c["id"]))
        self.assertEqual(self.store.list_contracts(other), [])
    def test_contract_versioning(self):
        self.contract(); c2 = self.contract()
        self.assertEqual(c2["version"], 2)
        self.assertEqual(len(self.store.list_contracts(self.tid)), 1)

class TestCore(Base):
    def test_parse_skill(self):
        meta, body = parse_skill_md("---\nname: demo\ndescription: Does things\n---\n# Body")
        self.assertEqual(meta["name"], "demo")
    def test_compile_tasks(self):
        tasks = compile_tasks({"slug": "x", "body": "# Rules\n- MUST cite\n- always verify\n"})
        self.assertTrue(tasks[0]["test_cases"])
    def test_gate_pass_and_attribution(self):
        open(os.path.join(self.tmp, "README.md"), "w").write("x")
        r = run_gate(self.store, self.tid, self.contract()["id"], self.tmp)
        self.assertEqual(r["verdict"], "pass")
        c = self.store.put_contract(self.tid, "bad", "Bad", "spec", "# x", [
            {"name": "missing", "kind": "file_exists", "spec": {"file": "nope.txt"}}])
        r = run_gate(self.store, self.tid, c["id"], self.tmp)
        self.assertEqual((r["verdict"], r["attribution"]), ("fail", "implementation"))
    def test_gate_no_checks_is_spec_failure(self):
        c = self.store.put_contract(self.tid, "empty", "E", "spec", "# x", [])
        r = run_gate(self.store, self.tid, c["id"], self.tmp)
        self.assertEqual(r["attribution"], "spec")
    def test_command_check_blocked_hosted_and_traversal(self):
        os.environ.pop("CONTRACTOS_ALLOW_COMMAND_CHECKS", None)
        c = self.store.put_contract(self.tid, "rce", "R", "spec", "# x", [
            {"name": "cmd", "kind": "command", "spec": {"cmd": "echo pwned"}}])
        r = run_gate(self.store, self.tid, c["id"], self.tmp)
        self.assertEqual(r["verdict"], "fail")
        self.assertIn("disabled on hosted", r["detail"][0]["evidence"])
        c2 = self.store.put_contract(self.tid, "trav", "T", "spec", "# x", [
            {"name": "f", "kind": "contains", "spec": {"file": "/etc/hostname", "text": ""}}])
        r2 = run_gate(self.store, self.tid, c2["id"], self.tmp)
        self.assertEqual(r2["verdict"], "fail")
    def test_eval_missing_config_attribution(self):
        c = self.store.put_contract(self.tid, "ev", "Ev", "spec", "# x", [
            {"name": "pf", "kind": "promptfoo", "spec": {"config": "nope.yaml"}}])
        r = run_gate(self.store, self.tid, c["id"], self.tmp)
        self.assertEqual(r["attribution"], "eval")

class TestLearning(Base):
    def _fail_proofs(self):
        c = self.store.put_contract(self.tid, "f", "F", "spec", "# x", [
            {"name": "missing", "kind": "file_exists", "spec": {"file": "nope.txt"}}])
        for _ in range(3):
            run_gate(self.store, self.tid, c["id"], self.tmp)
        return c
    def test_clustering_and_review_queue(self):
        self._fail_proofs()
        report = LearningLoop(self.store).run(self.tid,
            transcripts=["never share tenant data. always cite pages.",
                         "never share tenant data please. always cite pages."])
        self.assertTrue(report["clusters"])
        self.assertEqual(report["clusters"][0]["count"], 3)
        self.assertTrue(report["review_queue"])
        self.assertTrue(all(not i["auto_applied"] for i in report["review_queue"]))
        self.assertTrue(list_items(self.store, self.tid))
    def test_skill_proposals_need_repetition(self):
        self.assertEqual(skill_proposals_from_transcripts(["never do x once only here"]), [])
    def test_calibration_flaky(self):
        proofs = [{"verdict": "pass", "detail": [{"check": "a", "passed": True}]},
                  {"verdict": "fail", "detail": [{"check": "a", "passed": False}]},
                  {"verdict": "pass", "detail": [{"check": "a", "passed": True}]}]
        self.assertTrue(calibrate_graders(proofs)["a"]["flaky"])

class TestReview(Base):
    def test_approve_versions_into_contract(self):
        c = self.contract()
        rid = enqueue(self.store, self.tid, "candidate_test",
                      {"candidate": {"name": "learned", "kind": "file_exists",
                                     "spec": {"file": "README.md"}}}, c["id"], ["proof-1"])
        r = decide(self.store, self.tid, rid, "approve", "a@x.io", "looks right")
        self.assertEqual(r["applied"]["new_version"], 2)
        audit = self.store.db.execute(
            "SELECT actor,action FROM audit WHERE action='review.approved'").fetchone()
        self.assertEqual(audit[0], "a@x.io")
    def test_reject_and_double_decide(self):
        rid = enqueue(self.store, self.tid, "threshold_change", {"check": "x", "threshold": 0.9})
        self.assertEqual(decide(self.store, self.tid, rid, "reject", "a@x.io")["status"], "rejected")
        self.assertIn("error", decide(self.store, self.tid, rid, "approve", "a@x.io"))
    def test_edit_skill_improvement(self):
        c = self.contract()
        rid = enqueue(self.store, self.tid, "skill_improvement",
                      {"proposal": "old"}, c["id"])
        r = decide(self.store, self.tid, rid, "edit", "a@x.io",
                   edited_payload={"proposal": "always cite the page"})
        self.assertEqual(r["status"], "edited")
        body = self.store.list_contracts(self.tid)[0]["body"]
        self.assertIn("always cite the page", body)
    def test_graph(self):
        c = self.contract()
        self.store.add_task(self.tid, c["id"], "t", ["verify"])
        g = self.store.graph(self.tid)
        self.assertTrue(g["nodes"] and g["edges"])

if __name__ == "__main__":
    unittest.main()

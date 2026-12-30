import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ["CONTRACTOS_DB"] = os.path.join(tempfile.mkdtemp(), "api.db")
os.environ["CONTRACTOS_SUPERADMIN_EMAIL"] = "root@contractos.test"
os.environ["CONTRACTOS_SUPERADMIN_PASSWORD"] = "super-secret-123"
os.environ.pop("RESEND_API_KEY", None)
from fastapi.testclient import TestClient
from contractos import mailer
from contractos.api import app, store

sent = []
mailer.send_email = lambda to, subject, text: (sent.append((to, subject, text)), (True, "mock"))[1]
# api module imported mailer module object; patching attribute works via module ref
import contractos.api as api
api.mailer.send_email = mailer.send_email

c = TestClient(app)

class TestProduct(unittest.TestCase):
    def test_pages_and_health(self):
        for path, needle in [("/", "ContractOS"), ("/signup", "Create your workspace"),
                             ("/login", "Welcome back"), ("/dashboard", "Dashboard"),
                             ("/admin", "Admin"), ("/review-ui", "Review queue")]:
            r = c.get(path); self.assertEqual(r.status_code, 200, path)
            self.assertIn(needle, r.text)
        h = c.get("/health").json()
        self.assertTrue(h["ok"]); self.assertEqual(h["store"], "sqlite-wal")
        self.assertIn("embedding_backend", h["ai"]); self.assertIn("mailer_available", h)
        self.assertIn("deepeval", h["specs"])

    def test_signup_verify_login_cookie_dashboard(self):
        r = c.post("/auth/register", json={"tenant": "acme2", "email": "signup@x.io",
                                           "password": "password-1234"})
        self.assertEqual(r.status_code, 200); self.assertEqual(r.json()["email_delivery"], "sent")
        # login blocked until verified
        r = c.post("/auth/login", json={"email": "signup@x.io", "password": "password-1234"})
        self.assertEqual(r.status_code, 403)
        # extract token from mock email, verify, login sets cookie
        text = [t for to, s, t in sent if to == "signup@x.io"][-1]
        token = text.split("token=")[1].split()[0]
        self.assertEqual(c.get(f"/auth/verify?token={token}").status_code, 200)
        r = c.post("/auth/login", json={"email": "signup@x.io", "password": "password-1234"})
        self.assertEqual(r.status_code, 200); self.assertIn("contractos_session", r.cookies)
        me = c.get("/auth/me").json(); self.assertEqual(me["role"], "admin"); self.assertTrue(me["verified"])
        d = c.get("/api/dashboard").json()
        self.assertIn("review_pending", d); self.assertEqual(d["users"], 1)
        c.post("/auth/logout")
        self.assertEqual(c.get("/auth/me").status_code, 401)

    def test_duplicate_and_weak_password(self):
        c.post("/auth/register", json={"tenant": "t", "email": "dup@x.io",
                                       "password": "password-1234"})
        self.assertEqual(c.post("/auth/register", json={
            "tenant": "t", "email": "dup@x.io", "password": "password-1234"}).status_code, 409)
        self.assertEqual(c.post("/auth/register", json={
            "tenant": "t", "email": "weak@x.io", "password": "short"}).status_code, 400)

    def test_superadmin_and_rbac(self):
        r = c.post("/auth/login", json={"email": "root@contractos.test",
                                        "password": "super-secret-123"})
        self.assertEqual(r.json()["role"], "super_admin")
        # super can add user + grant super_admin
        r = c.post("/admin/users", json={"email": "v@x.io", "password": "password-1234",
                                         "role": "viewer"})
        self.assertEqual(r.status_code, 200); vid = r.json()["user_id"]
        users = c.get("/admin/users").json()
        self.assertTrue(any(u["email"] == "root@contractos.test" for u in users))
        # viewer cannot write or admin
        vc = TestClient(app)
        vc.post("/auth/login", json={"email": "v@x.io", "password": "password-1234"})
        self.assertEqual(vc.get("/contracts").status_code, 200)
        self.assertEqual(vc.post("/contracts", json={"slug": "s", "body": "x"}).status_code, 403)
        self.assertEqual(vc.get("/admin/users").status_code, 403)
        # plain admin cannot grant super_admin
        ac = TestClient(app)
        if not store.user_by_email("admin2@x.io"):
            store.create_tenant_user("otherco", "admin2@x.io", "password-1234")
        ac.post("/auth/login", json={"email": "admin2@x.io", "password": "password-1234"})
        self.assertEqual(ac.post("/admin/users", json={
            "email": "evil@x.io", "password": "password-1234",
            "role": "super_admin"}).status_code, 403)
        # super changes role; delete own temp user (test data only)
        self.assertEqual(c.patch(f"/admin/users/{vid}", json={"role": "user"}).status_code, 200)
        self.assertEqual(c.delete(f"/admin/users/{vid}").status_code, 200)

    def test_mailer_failure_visible(self):
        orig = api.mailer.send_email
        api.mailer.send_email = lambda *a: (False, "resend HTTP 403: bad key")
        try:
            r = c.post("/auth/register", json={"tenant": "failco", "email": "fail@x.io",
                                               "password": "password-1234"})
            self.assertEqual(r.json()["email_delivery"], "failing")
            self.assertIn("couldn't send", r.json()["message"])
        finally:
            api.mailer.send_email = orig

    def test_forgot_reset(self):
        if not store.user_by_email("new@x.io"):
            store.create_tenant_user("acme2", "new@x.io", "password-1234")
        c.post("/auth/forgot", json={"email": "new@x.io"})
        text = [t for to, s, t in sent if "Reset" in s][-1]
        token = text.split("token=")[1].split()[0]
        r = c.post("/auth/reset", json={"token": token, "password": "new-password-99"})
        self.assertEqual(r.status_code, 200)
        r = c.post("/auth/login", json={"email": "new@x.io", "password": "new-password-99"})
        self.assertEqual(r.status_code, 200)

if __name__ == "__main__":
    unittest.main()

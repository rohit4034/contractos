"""SQLite (WAL) store with versioned migrations.

Choice: SQLite WAL for v1 single-host deployment — transactional, zero-ops,
tenant isolation enforced in every query. Schema is portable SQL; Postgres
path is a connection-string swap documented in README. Migrations are
append-only and applied in order, recorded in schema_migrations.
"""
import hashlib, json, os, secrets, sqlite3, time, uuid

MIGRATIONS = [
    (1, """
    CREATE TABLE tenants(id TEXT PRIMARY KEY, name TEXT, created REAL);
    CREATE TABLE users(id TEXT PRIMARY KEY, tenant_id TEXT, email TEXT, pw_hash TEXT,
      role TEXT CHECK(role IN ('viewer','user','admin','super_admin')), created REAL,
      UNIQUE(tenant_id,email));
    CREATE TABLE sessions(token_hash TEXT PRIMARY KEY, user_id TEXT, expires REAL);
    CREATE TABLE api_keys(key_hash TEXT PRIMARY KEY, tenant_id TEXT, user_id TEXT,
      label TEXT, revoked INTEGER DEFAULT 0, created REAL);
    CREATE TABLE contracts(id TEXT PRIMARY KEY, tenant_id TEXT, slug TEXT, title TEXT,
      kind TEXT CHECK(kind IN ('skill','agents_md','spec')), body TEXT, version INTEGER,
      content_hash TEXT, created REAL, updated REAL, UNIQUE(tenant_id,slug,version));
    CREATE TABLE checks(id TEXT PRIMARY KEY, contract_id TEXT, name TEXT,
      kind TEXT CHECK(kind IN ('command','contains','not_contains','file_exists','deepeval','promptfoo')),
      spec TEXT, threshold REAL DEFAULT 1.0);
    CREATE TABLE tasks(id TEXT PRIMARY KEY, tenant_id TEXT, contract_id TEXT, title TEXT,
      test_cases TEXT, status TEXT DEFAULT 'open', assignee TEXT, created REAL);
    CREATE TABLE proofs(id TEXT PRIMARY KEY, tenant_id TEXT, contract_id TEXT, task_id TEXT,
      verdict TEXT CHECK(verdict IN ('pass','fail')), attribution TEXT, detail TEXT,
      commit_sha TEXT, pr_url TEXT, created REAL);
    CREATE TABLE links(id TEXT PRIMARY KEY, tenant_id TEXT, src_type TEXT, src_id TEXT,
      dst_type TEXT, dst_id TEXT, rel TEXT);
    CREATE TABLE audit(id TEXT PRIMARY KEY, tenant_id TEXT, actor TEXT, action TEXT,
      detail TEXT, created REAL);
    """),
]

def _hash(s): return hashlib.sha256(s.encode()).hexdigest()
def pw_hash(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000)
    return f"{salt}${dk.hex()}"
def pw_check(pw, stored):
    try:
        salt, _ = stored.split("$", 1)
        return secrets.compare_digest(pw_hash(pw, salt), stored)
    except Exception:
        return False

class Store:
    def __init__(self, path=None):
        self.path = path or os.environ.get("CONTRACTOS_DB", "contractos.db")
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self._migrate()
    def _migrate(self):
        self.db.execute("CREATE TABLE IF NOT EXISTS schema_migrations(v INTEGER PRIMARY KEY, applied REAL)")
        done = {r[0] for r in self.db.execute("SELECT v FROM schema_migrations")}
        for v, sql in MIGRATIONS:
            if v not in done:
                self.db.executescript(sql)
                self.db.execute("INSERT INTO schema_migrations VALUES(?,?)", (v, time.time()))
        self.db.commit()
    def audit(self, tenant, actor, action, detail=""):
        self.db.execute("INSERT INTO audit VALUES(?,?,?,?,?,?)",
                        (uuid.uuid4().hex, tenant, actor, action, detail[:500], time.time()))
        self.db.commit()
    # --- auth ---
    def create_tenant_user(self, tenant_name, email, password, role="admin", verified=1):
        tid, uid = uuid.uuid4().hex, uuid.uuid4().hex
        self.db.execute("INSERT INTO tenants VALUES(?,?,?)", (tid, tenant_name, time.time()))
        self.db.execute("INSERT INTO users(id,tenant_id,email,pw_hash,role,created,verified) VALUES(?,?,?,?,?,?,?)",
                        (uid, tid, email.lower(), pw_hash(password), role, time.time(), verified))
        self.db.commit(); self.audit(tid, email, "tenant.create", tenant_name)
        return tid, uid
    def add_user(self, tenant, email, password, role="user", verified=1):
        uid = uuid.uuid4().hex
        self.db.execute("INSERT INTO users(id,tenant_id,email,pw_hash,role,created,verified) VALUES(?,?,?,?,?,?,?)",
                        (uid, tenant, email.lower(), pw_hash(password), role, time.time(), verified))
        self.db.commit(); return uid
    def login(self, email, password):
        r = self.db.execute("SELECT * FROM users WHERE email=?", (email.lower(),)).fetchone()
        if not r or not pw_check(password, r["pw_hash"]):
            return None
        if not r["verified"]:
            return ("unverified", dict(r))
        tok = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO sessions VALUES(?,?,?)", (_hash(tok), r["id"], time.time()+7*86400))
        self.db.commit(); self.audit(r["tenant_id"], email, "login")
        return tok, dict(r)
    def user_for_token(self, tok):
        if not tok: return None
        r = self.db.execute("""SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
            WHERE s.token_hash=? AND s.expires>?""", (_hash(tok), time.time())).fetchone()
        return dict(r) if r else None
    def create_api_key(self, tenant, user_id, label=""):
        key = "sp_" + secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO api_keys VALUES(?,?,?,?,0,?)",
                        (_hash(key), tenant, user_id, label, time.time()))
        self.db.commit(); return key  # shown once
    def user_for_api_key(self, key):
        if not key: return None
        r = self.db.execute("""SELECT u.* FROM api_keys k JOIN users u ON u.id=k.user_id
            WHERE k.key_hash=? AND k.revoked=0""", (_hash(key),)).fetchone()
        return dict(r) if r else None
    def user_by_email(self, email):
        r=self.db.execute("SELECT * FROM users WHERE email=?",(email.lower(),)).fetchone()
        return dict(r) if r else None
    def logout(self, tok):
        self.db.execute("DELETE FROM sessions WHERE token_hash=?",(_hash(tok),)); self.db.commit()
    def create_auth_token(self, user_id, kind, ttl=86400):
        tok=secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO auth_tokens VALUES(?,?,?,?,?)",(_hash(tok),user_id,kind,time.time()+ttl,0))
        self.db.commit(); return tok
    def consume_auth_token(self, tok, kind):
        r=self.db.execute("SELECT * FROM auth_tokens WHERE token_hash=? AND kind=? AND used=0 AND expires>?",
                          (_hash(tok),kind,time.time())).fetchone()
        if not r: return None
        self.db.execute("UPDATE auth_tokens SET used=1 WHERE token_hash=?",(_hash(tok),)); self.db.commit()
        u=self.db.execute("SELECT * FROM users WHERE id=?",(r["user_id"],)).fetchone()
        return dict(u) if u else None
    def mark_verified(self, user_id):
        self.db.execute("UPDATE users SET verified=1 WHERE id=?",(user_id,)); self.db.commit()
    def set_password(self, user_id, password):
        self.db.execute("UPDATE users SET pw_hash=? WHERE id=?",(pw_hash(password),user_id))
        self.db.execute("DELETE FROM sessions WHERE user_id=?",(user_id,)); self.db.commit()
    def ensure_superadmin(self, email, password):
        u=self.user_by_email(email)
        if u:
            self.db.execute("UPDATE users SET pw_hash=?,role='super_admin',verified=1 WHERE id=?",
                            (pw_hash(password),u["id"])); self.db.commit()
            self.audit(u["tenant_id"],email,"superadmin.seed","existing"); return u["tenant_id"],u["id"]
        tid,uid=self.create_tenant_user("ContractOS",email,password,role="super_admin",verified=1)
        self.audit(tid,email,"superadmin.seed","created"); return tid,uid
    def list_users(self, tenant):
        return [dict(r) for r in self.db.execute(
            "SELECT id,tenant_id,email,role,verified,created FROM users WHERE tenant_id=? ORDER BY created",(tenant,))]
    def set_role(self, tenant, user_id, role):
        cur=self.db.execute("UPDATE users SET role=? WHERE tenant_id=? AND id=?",(role,tenant,user_id))
        self.db.commit(); return cur.rowcount>0
    def delete_user(self, tenant, user_id):
        self.db.execute("DELETE FROM sessions WHERE user_id=?",(user_id,))
        cur=self.db.execute("DELETE FROM users WHERE tenant_id=? AND id=?",(tenant,user_id))
        self.db.commit(); return cur.rowcount>0
    def dashboard(self, tenant):
        q=lambda sql: self.db.execute(sql,(tenant,)).fetchone()[0]
        return {"contracts":len(self.list_contracts(tenant)),
          "tasks":q("SELECT COUNT(*) FROM tasks WHERE tenant_id=?"),
          "proofs":q("SELECT COUNT(*) FROM proofs WHERE tenant_id=?"),
          "proof_pass":q("SELECT COUNT(*) FROM proofs WHERE tenant_id=? AND verdict='pass'"),
          "proof_fail":q("SELECT COUNT(*) FROM proofs WHERE tenant_id=? AND verdict='fail'"),
          "review_pending":q("SELECT COUNT(*) FROM review_items WHERE tenant_id=? AND status='pending'"),
          "users":q("SELECT COUNT(*) FROM users WHERE tenant_id=?")}
    # --- contracts ---
    def put_contract(self, tenant, slug, title, kind, body, checks=()):
        prev = self.db.execute("SELECT MAX(version) v FROM contracts WHERE tenant_id=? AND slug=?",
                               (tenant, slug)).fetchone()["v"] or 0
        cid = uuid.uuid4().hex; now = time.time()
        self.db.execute("INSERT INTO contracts VALUES(?,?,?,?,?,?,?,?,?,?)",
            (cid, tenant, slug, title, kind, body, prev+1, _hash(body), now, now))
        for c in checks:
            self.db.execute("INSERT INTO checks VALUES(?,?,?,?,?,?)",
                (uuid.uuid4().hex, cid, c["name"], c["kind"], json.dumps(c.get("spec", {})),
                 c.get("threshold", 1.0)))
        self.db.commit(); self.audit(tenant, "system", "contract.put", f"{slug} v{prev+1}")
        return self.get_contract(tenant, cid)
    def get_contract(self, tenant, cid):
        r = self.db.execute("SELECT * FROM contracts WHERE tenant_id=? AND id=?", (tenant, cid)).fetchone()
        if not r: return None
        d = dict(r)
        d["checks"] = [dict(x, spec=json.loads(x["spec"])) for x in
                       self.db.execute("SELECT * FROM checks WHERE contract_id=?", (cid,))]
        return d
    def list_contracts(self, tenant):
        return [dict(r) for r in self.db.execute(
            """SELECT c.* FROM contracts c WHERE tenant_id=? AND version=
               (SELECT MAX(version) FROM contracts WHERE tenant_id=c.tenant_id AND slug=c.slug)
               ORDER BY slug""", (tenant,))]
    def add_task(self, tenant, contract_id, title, test_cases, assignee=""):
        tid = uuid.uuid4().hex
        self.db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,'open',?,?)",
            (tid, tenant, contract_id, title, json.dumps(test_cases), assignee, time.time()))
        self.link(tenant, "contract", contract_id, "task", tid, "compiles_to")
        self.db.commit(); return tid
    def list_tasks(self, tenant):
        return [dict(r, test_cases=json.loads(r["test_cases"])) for r in
                self.db.execute("SELECT * FROM tasks WHERE tenant_id=? ORDER BY created", (tenant,))]
    def record_proof(self, tenant, contract_id, verdict, attribution, detail, task_id="", commit="", pr=""):
        pid = uuid.uuid4().hex
        self.db.execute("INSERT INTO proofs VALUES(?,?,?,?,?,?,?,?,?,?)",
            (pid, tenant, contract_id, task_id, verdict, attribution, json.dumps(detail),
             commit, pr, time.time()))
        self.link(tenant, "contract", contract_id, "proof", pid, "proven_by")
        if pr: self.link(tenant, "proof", pid, "pr", pr, "gates")
        self.db.commit(); self.audit(tenant, "gate", f"proof.{verdict}", attribution)
        return pid
    def list_proofs(self, tenant, limit=50):
        return [dict(r, detail=json.loads(r["detail"])) for r in self.db.execute(
            "SELECT * FROM proofs WHERE tenant_id=? ORDER BY created DESC LIMIT ?", (tenant, limit))]
    def link(self, tenant, st, sid, dt, did, rel):
        self.db.execute("INSERT INTO links VALUES(?,?,?,?,?,?,?)",
                        (uuid.uuid4().hex, tenant, st, sid, dt, did, rel))
    def graph(self, tenant):
        nodes, edges = {}, []
        for c in self.list_contracts(tenant):
            nodes[c["id"]] = {"id": c["id"], "type": "contract", "label": f"{c['slug']} v{c['version']}"}
        for t in self.list_tasks(tenant):
            nodes[t["id"]] = {"id": t["id"], "type": "task", "label": t["title"]}
        for p in self.list_proofs(tenant):
            nodes[p["id"]] = {"id": p["id"], "type": "proof", "label": f"{p['verdict']} ({p['attribution']})"}
        for r in self.db.execute("SELECT * FROM links WHERE tenant_id=?", (tenant,)):
            edges.append({"src": r["src_id"], "dst": r["dst_id"], "rel": r["rel"]})
            for nid, ntype in ((r["src_id"], r["src_type"]), (r["dst_id"], r["dst_type"])):
                nodes.setdefault(nid, {"id": nid, "type": ntype, "label": nid[:60]})
        return {"nodes": list(nodes.values()), "edges": edges}

# --- review queue (migration 2 appended) ---
MIGRATIONS.append((2, """
CREATE TABLE review_items(id TEXT PRIMARY KEY, tenant_id TEXT, kind TEXT
  CHECK(kind IN ('candidate_test','skill_improvement','threshold_change')),
  contract_id TEXT, payload TEXT, status TEXT DEFAULT 'pending'
  CHECK(status IN ('pending','approved','rejected','edited')),
  evidence TEXT, version INTEGER DEFAULT 1, created REAL,
  decided_by TEXT, decided_at REAL, decision_note TEXT);
"""))

MIGRATIONS.append((3, """
ALTER TABLE users ADD COLUMN verified INTEGER DEFAULT 1;
CREATE TABLE auth_tokens(token_hash TEXT PRIMARY KEY, user_id TEXT, kind TEXT, expires REAL, used INTEGER DEFAULT 0);
"""))

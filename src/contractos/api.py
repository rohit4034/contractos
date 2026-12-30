"""FastAPI app: REST + A2A Agent Card + MCP (streamable HTTP JSON-RPC) + calm UI.
MCP spec 2026-07-28 stateless: no session state; tools/list, tools/call.
Auth: Bearer session token or X-API-Key. RBAC: viewer<user<admin<super_admin.
Tenant isolation: tenant always from auth, never from request body.
"""
import contextvars, json, os, re
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from . import SPEC_VERSIONS, __version__
from .core import compile_tasks, import_contract_file, run_gate
from .learning import LearningLoop
from . import ecosystem, mailer, ui
from .store import Store

store = Store(os.environ.get("CONTRACTOS_DB", "contractos.db"))
_sa_email, _sa_pw = os.environ.get("CONTRACTOS_SUPERADMIN_EMAIL",""), os.environ.get("CONTRACTOS_SUPERADMIN_PASSWORD","")
if _sa_email and _sa_pw:
    store.ensure_superadmin(_sa_email, _sa_pw)
_cookie_token = contextvars.ContextVar("cookie_token", default="")
app = FastAPI(title="ContractOS", version=__version__, docs_url=None, redoc_url=None)
ROLES = {"viewer": 0, "user": 1, "admin": 2, "super_admin": 3}

@app.middleware("http")
async def cookie_auth(request, call_next):
    _cookie_token.set(request.cookies.get("contractos_session", ""))
    return await call_next(request)

def auth(authorization="", x_api_key="", min_role="viewer"):
    user = None
    if authorization.startswith("Bearer "):
        user = store.user_for_token(authorization[7:])
    if not user and _cookie_token.get():
        user = store.user_for_token(_cookie_token.get())
    if not user and x_api_key:
        user = store.user_for_api_key(x_api_key)
    if not user:
        raise HTTPException(401, "authentication required")
    if ROLES[user["role"]] < ROLES[min_role]:
        raise HTTPException(403, f"requires {min_role}")
    return user

@app.get("/health")
def health():
    from .nim import status as nim_status
    ai = nim_status()
    ai["decision_available"] = ai["nim_key_present"]
    ai["embedding_backend"] = ("nim:" + ai["embed_model"] + " if entitled, else "
                               "hf:BAAI/bge-small-en-v1.5 fallback (probed not entitled 2026-12-31)")
    from .agents import AGENTS as _AGENTS
    return {"ok": True, "version": __version__, "specs": SPEC_VERSIONS, "agents": list(_AGENTS),
            "store": "sqlite-wal", "ai": ai, **mailer.status()}

@app.get("/.well-known/agent-card.json")
def agent_card(request: Request):
    base = str(request.base_url).rstrip("/")
    return {"name": "ContractOS", "description": "Contract layer for AI-native development: "
            "versioned skills/specs as contracts, task compiler, proof gate with failure "
            "attribution and self-learning loop.",
            "version": __version__, "protocolVersion": "1.0", "url": base + "/a2a",
            "supportedInterfaces": [{"url": base + "/a2a", "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}],
            "capabilities": {"streaming": False, "pushNotifications": False},
            "defaultInputModes": ["application/json"], "defaultOutputModes": ["application/json"],
            "skills": [{"id": "proof-gate", "name": "Run proof gate",
                        "description": "Prove a change against its contract; pass/fail + attribution.",
                        "tags": ["evals", "contracts", "gate"]},
                       {"id": "contract-registry", "name": "Contract registry",
                        "description": "Versioned Agent Skills / AGENTS.md / specs with acceptance checks.",
                        "tags": ["skills", "specs"]}] + [
                       {"id": f"agent-{n}", "name": f"{n.title()} agent",
                        "description": d["role"], "tags": ["agent", n]}
                       for n, d in __import__("contractos.agents", fromlist=["AGENTS"]).AGENTS.items()],
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
            "security": [{"bearer": []}]}

def _app_url():
    return os.environ.get("CONTRACTOS_APP_URL", "https://contractos.shiptek.space").rstrip("/")

def _send_verification(user):
    tok = store.create_auth_token(user["id"], "verify", 86400)
    return mailer.send_email(user["email"], "Verify your ContractOS account",
        f"Welcome to ContractOS.\n\nVerify your email (link valid 24h):\n"
        f"{_app_url()}/auth/verify?token={tok}\n\nIf you did not sign up, ignore this.")

@app.post("/auth/register")
async def register(req: Request):
    b = await req.json()
    email = (b.get("email") or "").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "valid email required")
    if len(b.get("password", "")) < 10:
        raise HTTPException(400, "password must be 10+ characters")
    if store.user_by_email(email):
        raise HTTPException(409, "account already exists — log in instead")
    tenant = (b.get("tenant") or email.split("@")[0]).strip() or "workspace"
    tid, uid = store.create_tenant_user(tenant, email, b["password"], verified=0)
    ok, reason = _send_verification({"id": uid, "email": email})
    store.audit(tid, email, "auth.register", f"email_delivery={'sent' if ok else 'failing'}")
    if ok:
        return {"tenant_id": tid, "user_id": uid, "email_delivery": "sent",
                "message": "Check your email to verify your account, then log in."}
    return {"tenant_id": tid, "user_id": uid, "email_delivery": "failing",
            "message": "Account created, but we couldn't send the verification email just now. "
                       "Use 'Resend verification email' on the login page in a few minutes."}

@app.get("/auth/verify", response_class=HTMLResponse)
def verify(token: str = ""):
    u = store.consume_auth_token(token, "verify") if token else None
    if not u:
        return HTMLResponse(ui.message_page("Verification link invalid",
            "This link is expired or already used. Resend from the login page."), status_code=400)
    store.mark_verified(u["id"]); store.audit(u["tenant_id"], u["email"], "auth.verified")
    return ui.message_page("Email verified", "Your ContractOS account is verified. Log in to continue.")

@app.post("/auth/resend-verification")
async def resend_verification(req: Request):
    b = await req.json(); u = store.user_by_email(b.get("email", ""))
    if u and not u["verified"]:
        ok, _ = _send_verification(u)
        return {"message": "Verification email sent — check your inbox." if ok else
                "We couldn't send email just now. Please try again in a few minutes.",
                "email_delivery": "sent" if ok else "failing"}
    return {"message": "If that account needs verification, an email is on its way."}

@app.post("/auth/forgot")
async def forgot(req: Request):
    b = await req.json(); u = store.user_by_email(b.get("email", ""))
    if u:
        tok = store.create_auth_token(u["id"], "reset", 3600)
        mailer.send_email(u["email"], "Reset your ContractOS password",
            f"Reset your password (link valid 1h):\n{_app_url()}/reset?token={tok}")
    return {"message": "If that account exists, a reset email is on its way."}

@app.post("/auth/reset")
async def reset(req: Request):
    b = await req.json()
    if len(b.get("password", "")) < 10:
        raise HTTPException(400, "password must be 10+ characters")
    u = store.consume_auth_token(b.get("token", ""), "reset")
    if not u:
        raise HTTPException(400, "reset link invalid or expired")
    store.set_password(u["id"], b["password"]); store.mark_verified(u["id"])
    return {"message": "Password reset. Log in with your new password."}

@app.post("/auth/login")
async def login(req: Request):
    b = await req.json()
    r = store.login(b.get("email", ""), b.get("password", ""))
    if not r:
        raise HTTPException(401, "invalid credentials")
    if r[0] == "unverified":
        raise HTTPException(403, "Please verify your email first — check your inbox or resend from this page.")
    resp = JSONResponse({"token": r[0], "role": r[1]["role"], "tenant_id": r[1]["tenant_id"],
                         "email": r[1]["email"]})
    resp.set_cookie("contractos_session", r[0], httponly=True, samesite="lax",
                    secure=(req.headers.get("x-forwarded-proto", req.url.scheme) == "https"), max_age=7*86400, path="/")
    return resp

@app.post("/auth/logout")
def logout(authorization: str = Header("")):
    tok = authorization[7:] if authorization.startswith("Bearer ") else _cookie_token.get()
    if tok: store.logout(tok)
    resp = JSONResponse({"message": "logged out"})
    resp.delete_cookie("contractos_session", path="/")
    return resp

@app.get("/auth/me")
def me(authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key)
    return {"id": u["id"], "email": u["email"], "role": u["role"],
            "tenant_id": u["tenant_id"], "verified": bool(u["verified"])}

@app.get("/api/dashboard")
def dashboard(authorization: str = Header(""), x_api_key: str = Header("")):
    return store.dashboard(auth(authorization, x_api_key)["tenant_id"])

@app.get("/admin/users")
def admin_users(authorization: str = Header(""), x_api_key: str = Header("")):
    return store.list_users(auth(authorization, x_api_key, "admin")["tenant_id"])

@app.post("/admin/users")
async def admin_add_user(req: Request, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "admin"); b = await req.json()
    role = b.get("role", "user")
    if role not in ROLES: raise HTTPException(400, "unknown role")
    if role == "super_admin" and u["role"] != "super_admin":
        raise HTTPException(403, "only a super admin can grant super_admin")
    if len(b.get("password", "")) < 10:
        raise HTTPException(400, "password must be 10+ characters")
    if store.user_by_email(b.get("email", "")):
        raise HTTPException(409, "account already exists")
    uid = store.add_user(u["tenant_id"], b["email"], b["password"], role)
    store.audit(u["tenant_id"], u["email"], "admin.user_add", f"{b['email']} {role}")
    return {"user_id": uid, "email": b["email"].lower(), "role": role}

def _target_user(actor, user_id):
    users = {x["id"]: x for x in store.list_users(actor["tenant_id"])}
    t = users.get(user_id)
    if not t: raise HTTPException(404, "user not found")
    if t["role"] == "super_admin" and actor["role"] != "super_admin":
        raise HTTPException(403, "only a super admin can modify a super admin")
    return t

@app.patch("/admin/users/{user_id}")
async def admin_set_role(user_id: str, req: Request, authorization: str = Header(""),
                         x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "admin"); b = await req.json(); role = b.get("role", "")
    if role not in ROLES: raise HTTPException(400, "unknown role")
    if role == "super_admin" and u["role"] != "super_admin":
        raise HTTPException(403, "only a super admin can grant super_admin")
    _target_user(u, user_id); store.set_role(u["tenant_id"], user_id, role)
    store.audit(u["tenant_id"], u["email"], "admin.role", f"{user_id} -> {role}")
    return {"user_id": user_id, "role": role}

@app.delete("/admin/users/{user_id}")
def admin_delete_user(user_id: str, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "admin")
    if user_id == u["id"]: raise HTTPException(400, "cannot delete yourself")
    _target_user(u, user_id); store.delete_user(u["tenant_id"], user_id)
    store.audit(u["tenant_id"], u["email"], "admin.user_delete", user_id)
    return {"deleted": user_id}

@app.post("/api-keys")
async def api_key(req: Request, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "user")
    b = await req.json()
    return {"api_key": store.create_api_key(u["tenant_id"], u["id"], b.get("label", "")),
            "note": "shown once"}

@app.get("/contracts")
def contracts(authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key)
    return store.list_contracts(u["tenant_id"])

@app.post("/contracts")
async def put_contract(req: Request, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "user")
    b = await req.json()
    return store.put_contract(u["tenant_id"], b["slug"], b.get("title", b["slug"]),
                              b.get("kind", "spec"), b["body"], b.get("checks", []))

@app.post("/contracts/{cid}/compile")
def compile_(cid: str, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "user")
    c = store.get_contract(u["tenant_id"], cid)
    if not c:
        raise HTTPException(404, "contract not found")
    ids = [store.add_task(u["tenant_id"], cid, t["title"], t["test_cases"]) for t in compile_tasks(c)]
    return {"task_ids": ids}

@app.get("/tasks")
def tasks(authorization: str = Header(""), x_api_key: str = Header("")):
    return store.list_tasks(auth(authorization, x_api_key)["tenant_id"])

@app.post("/contracts/{cid}/gate")
async def gate(cid: str, req: Request, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "user")
    b = await req.json() if await req.body() else {}
    out = run_gate(store, u["tenant_id"], cid, b.get("workdir", "."),
                    b.get("commit", ""), b.get("pr", ""))
    out["repo_impact"] = ecosystem.gate_impact_context(
        b.get("repo_project_id", ""), b.get("symbol_id", ""))
    return out

@app.get("/ecosystem/status")
def ecosystem_status(authorization: str = Header(""), x_api_key: str = Header("")):
    auth(authorization, x_api_key)
    return ecosystem.ecosystem_status()

@app.get("/ecosystem/repo-intelligence/projects")
def ecosystem_projects(authorization: str = Header(""), x_api_key: str = Header("")):
    auth(authorization, x_api_key)
    return ecosystem.repo_projects()

@app.get("/ecosystem/repo-intelligence/impact")
def ecosystem_impact(project_id: str, symbol_id: str,
                     authorization: str = Header(""), x_api_key: str = Header("")):
    auth(authorization, x_api_key)
    return ecosystem.repo_impact(project_id, symbol_id)

@app.get("/proofs")
def proofs(authorization: str = Header(""), x_api_key: str = Header("")):
    return store.list_proofs(auth(authorization, x_api_key)["tenant_id"])

@app.get("/graph")
def graph(authorization: str = Header(""), x_api_key: str = Header("")):
    return store.graph(auth(authorization, x_api_key)["tenant_id"])

@app.post("/learning/run")
async def learning(req: Request, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "admin")
    b = await req.json() if await req.body() else {}
    return LearningLoop(store).run(u["tenant_id"], b.get("transcripts", []))

MCP_TOOLS = [
    {"name": "list_contracts", "description": "List versioned contracts", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_contract", "description": "Get contract + acceptance checks",
     "inputSchema": {"type": "object", "properties": {"contract_id": {"type": "string"}}, "required": ["contract_id"]}},
    {"name": "compile_tasks", "description": "Compile spec into tasks with test cases",
     "inputSchema": {"type": "object", "properties": {"contract_id": {"type": "string"}}, "required": ["contract_id"]}},
    {"name": "run_proof_gate", "description": "Run proof gate; pass/fail + failure attribution",
     "inputSchema": {"type": "object", "properties": {"contract_id": {"type": "string"},
                     "workdir": {"type": "string"}}, "required": ["contract_id"]}},
    {"name": "list_proofs", "description": "Recent proof results", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "repo_impact", "description": "Repo Intelligence impact analysis for a symbol (ecosystem)",
     "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"},
                     "symbol_id": {"type": "string"}}, "required": ["project_id", "symbol_id"]}},
    {"name": "learning_report", "description": "Self-learning: clusters, candidates, calibration",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_agents", "description": "Seven ContractOS agents + loop order",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "run_agent", "description": "Run one agent: architect|compiler|builder|proof|reviewer|learning|watcher",
     "inputSchema": {"type": "object", "properties": {"agent": {"type": "string"},
                     "goal": {"type": "string"}, "contract_id": {"type": "string"},
                     "workdir": {"type": "string"}}, "required": ["agent"]}},
    {"name": "run_agent_loop", "description": "Orchestrated agent loop; halts at human review gate",
     "inputSchema": {"type": "object", "properties": {"goal": {"type": "string"},
                     "contract_id": {"type": "string"}, "workdir": {"type": "string"}}}},
]

@app.post("/mcp")
async def mcp(req: Request, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "user")
    b = await req.json(); method, params, mid = b.get("method"), b.get("params", {}), b.get("id")
    def result(r):
        return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": r})
    if method == "initialize":
        return result({"protocolVersion": "2026-07-28", "capabilities": {"tools": {}},
                       "serverInfo": {"name": "contractos", "version": __version__}})
    if method == "tools/list":
        return result({"tools": MCP_TOOLS})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        t = u["tenant_id"]
        if name == "list_contracts":
            out = store.list_contracts(t)
        elif name == "get_contract":
            out = store.get_contract(t, args["contract_id"])
        elif name == "compile_tasks":
            c = store.get_contract(t, args["contract_id"])
            out = {"task_ids": [store.add_task(t, c["id"], x["title"], x["test_cases"])
                                for x in compile_tasks(c)]} if c else {"error": "not found"}
        elif name == "run_proof_gate":
            out = run_gate(store, t, args["contract_id"], args.get("workdir", "."))
        elif name == "list_proofs":
            out = store.list_proofs(t)
        elif name == "repo_impact":
            out = ecosystem.repo_impact(args["project_id"], args["symbol_id"])
        elif name == "learning_report":
            out = LearningLoop(store).run(t)
        elif name == "list_agents":
            from .agents import AGENTS, LOOP_ORDER
            out = {"agents": AGENTS, "loop_order": LOOP_ORDER}
        elif name == "run_agent":
            from .agents import run_agent
            out = run_agent(store, t, args.pop("agent"), actor=u["email"], **args)
        elif name == "run_agent_loop":
            from .agents import run_loop
            out = run_loop(store, t, actor=u["email"], **args)
        else:
            return JSONResponse({"jsonrpc": "2.0", "id": mid,
                                 "error": {"code": -32602, "message": f"unknown tool {name}"}})
        return result({"content": [{"type": "text", "text": json.dumps(out, default=str)}],
                       "structuredContent": out if isinstance(out, dict) else {"items": out}})
    return JSONResponse({"jsonrpc": "2.0", "id": mid,
                         "error": {"code": -32601, "message": f"unknown method {method}"}})

@app.post("/a2a")
async def a2a(req: Request, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "user")
    b = await req.json()
    params = b.get("params", {})
    skill = params.get("skill", "")
    data = {"contracts": len(store.list_contracts(u["tenant_id"])),
            "proofs": store.list_proofs(u["tenant_id"], 5)}
    if skill.startswith("agent-"):
        from .agents import run_agent
        kw = {k: params[k] for k in ("goal", "contract_id", "workdir") if k in params}
        data = run_agent(store, u["tenant_id"], skill[6:], actor=u["email"], **kw)
    return {"jsonrpc": "2.0", "id": b.get("id"), "result": {
        "kind": "task", "status": {"state": "TASK_STATE_COMPLETED"},
        "artifacts": [{"parts": [{"kind": "data", "data": data}]}]}}

@app.get("/agents")
def agents_list(authorization: str = Header(""), x_api_key: str = Header("")):
    auth(authorization, x_api_key)
    from .agents import AGENTS, LOOP_ORDER
    return {"agents": AGENTS, "loop_order": LOOP_ORDER, "human_final_approver": True}

@app.get("/agents/runs")
def agents_runs(authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key)
    from .agents import list_runs
    return list_runs(store, u["tenant_id"])

@app.post("/agents/loop")
async def agents_loop(req: Request, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "user")
    b = await req.json() if await req.body() else {}
    from .agents import run_loop
    return run_loop(store, u["tenant_id"], goal=b.get("goal", ""),
                    contract_id=b.get("contract_id", ""), workdir=b.get("workdir", "."),
                    files=b.get("files"), actor=u["email"])

@app.post("/agents/apply/{review_id}")
def agents_apply(review_id: str, authorization: str = Header(""), x_api_key: str = Header("")):
    """Human-approved architect draft -> registered contract version."""
    u = auth(authorization, x_api_key, "admin")
    from .review import list_items
    item = next((i for i in list_items(store, u["tenant_id"], "")
                 if i["id"] == review_id), None)
    if not item:
        raise HTTPException(404, "review item not found")
    if item["status"] not in ("approved", "edited"):
        raise HTTPException(409, f"not approved (status={item['status']}) — human gate")
    draft = item["payload"].get("draft_contract")
    if not draft:
        raise HTTPException(422, "review item has no draft contract")
    c = store.put_contract(u["tenant_id"], draft["slug"], draft["title"],
                           draft.get("kind", "spec"), draft["body"], draft.get("checks", []))
    store.audit(u["tenant_id"], u["email"], "agent.architect.applied", draft["slug"])
    return {"applied": True, "contract": c}

@app.post("/agents/{name}/run")
async def agent_run(name: str, req: Request, authorization: str = Header(""), x_api_key: str = Header("")):
    u = auth(authorization, x_api_key, "user")
    b = await req.json() if await req.body() else {}
    from .agents import run_agent
    kw = {k: b[k] for k in ("goal", "slug", "contract_id", "workdir", "files",
                             "commit", "pr", "transcripts") if k in b}
    out = run_agent(store, u["tenant_id"], name, actor=u["email"], **kw)
    if out.get("error", "").startswith("unknown agent"):
        raise HTTPException(404, out["error"])
    return out

@app.get("/review")
def review_list(status: str = "pending", authorization: str = Header(""), x_api_key: str = Header("")):
    from .review import list_items
    u = auth(authorization, x_api_key, "admin")
    return list_items(store, u["tenant_id"], status)

@app.post("/review/{item_id}/decide")
async def review_decide(item_id: str, req: Request, authorization: str = Header(""),
                        x_api_key: str = Header("")):
    from .review import decide
    u = auth(authorization, x_api_key, "admin")
    b = await req.json()
    r = decide(store, u["tenant_id"], item_id, b["decision"], u["email"],
               b.get("note", ""), b.get("edited_payload"))
    if r is None:
        raise HTTPException(404, "review item not found")
    return r

@app.get("/", response_class=HTMLResponse)
def index(): return ui.LANDING

@app.get("/signup", response_class=HTMLResponse)
def signup_page(): return ui.SIGNUP

@app.get("/login", response_class=HTMLResponse)
def login_page(): return ui.LOGIN

@app.get("/dashboard", response_class=HTMLResponse)
@app.get("/app", response_class=HTMLResponse)
def dashboard_page(): return ui.DASHBOARD

@app.get("/admin", response_class=HTMLResponse)
def admin_page(): return ui.ADMIN

@app.get("/reset", response_class=HTMLResponse)
def reset_page(token: str = ""):
    return ui.page("Reset password", """
<h1>Reset password</h1><div class=card><label>New password (10+)</label>
<input id=password type=password><button onclick=go()>Reset</button>
<p class=msg id=msg></p></div>""", f"""
async function go(){{const r=await fetch('/auth/reset',{{method:'POST',
headers:{{'Content-Type':'application/json'}},
body:JSON.stringify({{token:{json.dumps(token)},password:password.value}})}});
const d=await r.json();msg.textContent=d.message||d.detail||'Failed';
if(r.ok)setTimeout(()=>location='/login',800)}}""")

REVIEW_UI = ui.page("Review queue", """
<h1>Review queue</h1><p class=sub>Learned candidate tests, skill improvements and threshold
changes. Nothing auto-applies except deterministic verified cases. Log in as admin first;
or paste a token/API key:</p>
<input id=tok type=password placeholder="token / api key (optional if logged in)">
<button onclick=load()>Load</button><div id=items></div>""", """
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const H=()=>({'Authorization':'Bearer '+tok.value,'X-API-Key':tok.value,'Content-Type':'application/json'});
async function load(){const r=await fetch('/review',{headers:H()});const d=await r.json();
if(!r.ok){items.innerHTML='<p class=err>'+esc(d.detail||'Admin login required')+'</p>';return}
items.innerHTML=d.length?d.map(i=>`<div class=card><b>${esc(i.kind)}</b> · ${esc(i.status)}
<pre>${esc(JSON.stringify(i.payload,null,1).slice(0,900))}</pre>
<p>Evidence: ${esc(JSON.stringify(i.evidence).slice(0,300))}</p>
<button onclick="decide('${i.id}','approve')">Approve</button>
<button onclick="decide('${i.id}','reject')">Reject</button>
<button class=ghost onclick="editItem('${i.id}')">Edit + approve</button></div>`).join('')
:'<p>Queue empty.</p>'}
async function decide(id,decision,edited){await fetch('/review/'+id+'/decide',{method:'POST',headers:H(),
body:JSON.stringify({decision,edited_payload:edited})});load()}
async function editItem(id){const t=prompt('Edited payload JSON');if(t)decide(id,'edit',JSON.parse(t))}
load()""")

@app.get("/review-ui", response_class=HTMLResponse)
def review_ui(): return REVIEW_UI

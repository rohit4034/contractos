"""Calm responsive light/dark product UI (server-rendered shell + fetch)."""
CSS = """:root{color-scheme:light dark;--fg:#1c1a17;--bg:#faf8f4;--card:#fff;--mut:#6b665e;--acc:#8a5a2b}
@media(prefers-color-scheme:dark){:root{--fg:#ece7de;--bg:#16140f;--card:#201d16;--mut:#a49c8e;--acc:#d8a860}}
*{box-sizing:border-box}body{font-family:Georgia,serif;background:var(--bg);color:var(--fg);
max-width:960px;margin:0 auto;padding:28px 20px;line-height:1.55}
nav{display:flex;gap:18px;flex-wrap:wrap;align-items:baseline;margin-bottom:28px}
nav b{font-size:22px}nav a{color:var(--fg);text-decoration:none;opacity:.8}nav a:hover{opacity:1}
h1{font-size:36px;line-height:1.15;margin:.2em 0}.sub{color:var(--mut)}
.card{background:var(--card);border:1px solid #8883;border-radius:14px;padding:18px;margin:14px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px}
.num{font-size:34px}label{display:block;margin:12px 0 4px}
input,select{width:100%;padding:11px;border-radius:9px;border:1px solid #8886;background:var(--card);color:var(--fg)}
button{background:var(--acc);color:#fff;border:0;padding:11px 18px;border-radius:9px;cursor:pointer;margin-top:14px}
button.ghost{background:transparent;color:var(--fg);border:1px solid #8886}
code{background:#8882;padding:2px 6px;border-radius:6px}pre{white-space:pre-wrap;font-size:13px}
.msg{margin-top:12px}.err{color:#c0392b}table{width:100%;border-collapse:collapse}
td,th{text-align:left;padding:8px;border-bottom:1px solid #8883}
@media(max-width:600px){h1{font-size:27px}body{padding:20px 14px}}"""

def page(title, body, script=""):
    return f"""<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>{title} · ContractOS</title>
<style>{CSS}</style></head><body>
<nav><b>ContractOS</b><a href=/>Home</a><a href=/dashboard>Dashboard</a>
<a href=/review-ui>Review</a><a href=/admin>Admin</a><a href=/login>Log in</a>
<a href=/signup>Sign up</a><a href=# onclick="logout();return false">Log out</a></nav>
{body}<script>
async function logout(){{await fetch('/auth/logout',{{method:'POST'}});location='/login'}}
{script}</script></body></html>"""

LANDING = page("Contract layer for AI-native development", """
<h1>Skills and specs as contracts.<br>Agents implement. ContractOS proves.</h1>
<p class=sub>Every change is proven against its contract — evals, tests and traceability —
before it merges. Built on the latest specs: MCP 2026-07-28, Agent Skills, AGENTS.md,
A2A v1.0.1, DeepEval 4.3.7, Promptfoo 0.128.0. NVIDIA NIM for AI, Nemotron Decision for classification.</p>
<div class=grid>
<div class=card><b>Contract registry</b><p>Versioned Agent Skills, AGENTS.md and specs,
immutable versions, acceptance checks attached.</p></div>
<div class=card><b>Task compiler</b><p>Spec → tasks, every task with written test cases.</p></div>
<div class=card><b>Proof gate</b><p>Deterministic checks + DeepEval + Promptfoo. Failures
attributed: spec vs implementation vs eval.</p></div>
<div class=card><b>Self-learning harness</b><p>Failures cluster into candidate tests and
skill improvements. Only deterministic verified cases auto-apply; the rest wait in your review queue.</p></div>
<div class=card><b>Traceability</b><p>Spec → task → code → test → PR, one graph.</p></div>
<div class=card><b>Agent-native</b><p>MCP at <code>/mcp</code>, A2A card at
<code>/.well-known/agent-card.json</code>, CLI <code>contractos gate</code>.</p></div></div>
<p><a href=/signup><button>Create your workspace</button></a>
<a href=/login><button class=ghost>Log in</button></a></p>
<p class=sub>Health: <a href=/health>/health</a></p>""")

SIGNUP = page("Sign up", """
<h1>Create your workspace</h1><p class=sub>You'll be the admin of your tenant.
We email a verification link; login opens after you verify.</p>
<div class=card><label>Workspace name</label><input id=tenant autocomplete=organization>
<label>Email</label><input id=email type=email autocomplete=email>
<label>Password (10+ characters)</label><input id=password type=password autocomplete=new-password>
<button onclick=go()>Sign up</button><p class=msg id=msg></p></div>
<p class=sub>Already have an account? <a href=/login>Log in</a></p>""", """
async function go(){msg.textContent='Creating…';
const r=await fetch('/auth/register',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({tenant:tenant.value,email:email.value,password:password.value})});
const d=await r.json();
msg.className='msg '+(r.ok?'':'err');
msg.textContent=r.ok?(d.message||'Check your email to verify, then log in.'):(d.detail||'Signup failed')}""")

LOGIN = page("Log in", """
<h1>Welcome back</h1>
<div class=card><label>Email</label><input id=email type=email autocomplete=email>
<label>Password</label><input id=password type=password autocomplete=current-password>
<button onclick=go()>Log in</button><p class=msg id=msg></p>
<p><a href=# onclick="resend();return false">Resend verification email</a> ·
<a href=# onclick="forgot();return false">Forgot password</a></p></div>
<p class=sub>New here? <a href=/signup>Sign up</a></p>""", """
async function go(){const r=await fetch('/auth/login',{method:'POST',
headers:{'Content-Type':'application/json'},
body:JSON.stringify({email:email.value,password:password.value})});
const d=await r.json();if(r.ok){location='/dashboard'}
else{msg.className='msg err';msg.textContent=d.detail||'Login failed'}}
async function resend(){const r=await fetch('/auth/resend-verification',{method:'POST',
headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email.value})});
msg.textContent=(await r.json()).message||'If that account needs verification, an email is on its way.'}
async function forgot(){const r=await fetch('/auth/forgot',{method:'POST',
headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email.value})});
msg.textContent=(await r.json()).message||'If that account exists, a reset email is on its way.'}""")

DASHBOARD = page("Dashboard", """
<h1>Dashboard</h1><p class=sub id=who>Loading…</p>
<div class=grid id=counts></div>
<div class=card><h3>Contracts</h3><div id=contracts>—</div></div>
<div class=card><h3>Tasks</h3><div id=tasks>—</div></div>
<div class=card><h3>Recent proof runs</h3><div id=proofs>—</div></div>
<div class=card><h3>Traceability</h3><pre id=graph>—</pre></div>""", """
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function j(u){const r=await fetch(u);if(r.status==401){location='/login';throw 0}return r.json()}
(async()=>{const me=await j('/auth/me');who.textContent=me.email+' · '+me.role;
const d=await j('/api/dashboard');
counts.innerHTML=[['Contracts',d.contracts],['Tasks',d.tasks],
['Proofs pass / fail',d.proof_pass+' / '+d.proof_fail],['Review pending',d.review_pending],
['Users',d.users]].map(x=>`<div class=card><div class=num>${x[1]}</div>${x[0]}</div>`).join('');
const cs=await j('/contracts');
contracts.innerHTML=cs.length?cs.map(c=>`<p><b>${esc(c.slug)}</b> v${c.version} · ${esc(c.kind)} · ${esc(c.title)}</p>`).join(''):'No contracts yet — import a skill or spec via the API/MCP.';
const ts=await j('/tasks');
tasks.innerHTML=ts.length?ts.slice(-20).map(t=>`<p>${esc(t.title)} <span class=sub>(${esc(t.status)}, ${t.test_cases.length} test cases)</span></p>`).join(''):'No tasks yet.';
const ps=await j('/proofs');
proofs.innerHTML=ps.length?ps.slice(0,10).map(p=>`<p><b>${esc(p.verdict)}</b> · attribution ${esc(p.attribution)} · ${new Date(p.created*1000).toLocaleString()}</p>`).join(''):'No proof runs yet.';
const g=await j('/graph');
graph.textContent=g.edges.length?g.edges.map(e=>{const n=id=>(g.nodes.find(x=>x.id==id)||{}).label||id;
return n(e.src)+' —'+e.rel+'→ '+n(e.dst)}).join('\\n'):'No links yet.'})()""")

ADMIN = page("Admin", """
<h1>Admin</h1><p class=sub>Users in your tenant. Admins manage users; only a super admin
can grant super_admin or touch a super admin.</p>
<div class=card><h3>Add user</h3><label>Email</label><input id=nemail type=email>
<label>Password (10+)</label><input id=npassword type=password>
<label>Role</label><select id=nrole><option>viewer</option><option selected>user</option>
<option>admin</option><option>super_admin</option></select>
<button onclick=add()>Add user</button><p class=msg id=msg></p></div>
<div class=card><h3>Users</h3><div id=users>Loading…</div></div>""", """
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function load(){const r=await fetch('/admin/users');
if(r.status==401){location='/login';return}
const d=await r.json();
users.innerHTML=r.ok?'<table><tr><th>Email</th><th>Role</th><th>Verified</th><th></th></tr>'+
d.map(u=>`<tr><td>${esc(u.email)}</td><td>${esc(u.role)}</td><td>${u.verified?'yes':'no'}</td>
<td><button class=ghost onclick="setRole('${u.id}')">Change role</button>
<button class=ghost onclick="del('${u.id}')">Delete</button></td></tr>`).join('')+'</table>'
:'<p class=err>'+esc(d.detail||'Admin access required')+'</p>'}
async function add(){const r=await fetch('/admin/users',{method:'POST',
headers:{'Content-Type':'application/json'},body:JSON.stringify({email:nemail.value,
password:npassword.value,role:nrole.value})});const d=await r.json();
msg.className='msg '+(r.ok?'':'err');msg.textContent=r.ok?'User added.':(d.detail||'Failed');load()}
async function setRole(id){const role=prompt('New role: viewer, user, admin, super_admin');if(!role)return;
const r=await fetch('/admin/users/'+id,{method:'PATCH',headers:{'Content-Type':'application/json'},
body:JSON.stringify({role})});if(!r.ok)alert((await r.json()).detail||'Failed');load()}
async function del(id){if(!confirm('Delete this user?'))return;
const r=await fetch('/admin/users/'+id,{method:'DELETE'});
if(!r.ok)alert((await r.json()).detail||'Failed');load()}
load()""")

def message_page(title, text):
    return page(title, f"<h1>{title}</h1><div class=card><p>{text}</p>"
                       f"<p><a href=/login>Log in</a></p></div>")

"""CLI: contractos import|compile|gate|learn|serve|mcp-stdio"""
import argparse, json, os, sys
from .core import compile_tasks, import_contract_file, run_gate
from .learning import LearningLoop
from .store import Store

def main(argv=None):
    p = argparse.ArgumentParser(prog="contractos")
    p.add_argument("--db", default=os.environ.get("CONTRACTOS_DB", "contractos.db"))
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    i = sub.add_parser("import"); i.add_argument("files", nargs="+")
    i.add_argument("--checks", help="JSON file: {slug: [checks]}")
    sub.add_parser("contracts")
    c = sub.add_parser("compile"); c.add_argument("slug")
    g = sub.add_parser("gate"); g.add_argument("slug"); g.add_argument("--workdir", default=".")
    g.add_argument("--commit", default=""); g.add_argument("--pr", default="")
    sub.add_parser("learn")
    sub.add_parser("agents")
    ag = sub.add_parser("agent"); ag.add_argument("name")
    ag.add_argument("--goal", default=""); ag.add_argument("--slug", default="")
    ag.add_argument("--workdir", default=".")
    lp = sub.add_parser("loop"); lp.add_argument("--goal", default="")
    lp.add_argument("--slug", default=""); lp.add_argument("--workdir", default=".")
    sub.add_parser("graph")
    s = sub.add_parser("serve"); s.add_argument("--port", type=int, default=8080)
    sub.add_parser("mcp-stdio")
    a = p.parse_args(argv)
    store = Store(a.db)
    # CLI operates on the first tenant, creating a local one on init.
    row = store.db.execute("SELECT id FROM tenants LIMIT 1").fetchone()
    if a.cmd == "init" or not row:
        tid, _ = store.create_tenant_user("local", "admin@local", os.environ.get(
            "CONTRACTOS_ADMIN_PASSWORD", "change-me-local-123"), "super_admin")
        print(json.dumps({"tenant_id": tid}))
        if a.cmd == "init":
            return 0
        row = {"id": tid}
    tenant = row["id"]
    by_slug = {c["slug"]: c for c in store.list_contracts(tenant)}
    if a.cmd == "import":
        checks_map = json.load(open(a.checks)) if a.checks else {}
        for f in a.files:
            c = import_contract_file(f)
            saved = store.put_contract(tenant, c["slug"], c["title"], c["kind"], c["body"],
                                       checks_map.get(c["slug"], []))
            print(json.dumps({"slug": saved["slug"], "version": saved["version"], "id": saved["id"]}))
    elif a.cmd == "contracts":
        print(json.dumps(store.list_contracts(tenant), indent=1, default=str))
    elif a.cmd == "compile":
        c = store.get_contract(tenant, by_slug[a.slug]["id"])
        ids = [store.add_task(tenant, c["id"], t["title"], t["test_cases"]) for t in compile_tasks(c)]
        print(json.dumps({"tasks": len(ids)}))
    elif a.cmd == "gate":
        os.environ.setdefault("CONTRACTOS_ALLOW_COMMAND_CHECKS", "1")  # trusted local CLI
        r = run_gate(store, tenant, by_slug[a.slug]["id"], a.workdir, a.commit, a.pr)
        print(json.dumps(r, indent=1))
        return 0 if r["verdict"] == "pass" else 1
    elif a.cmd == "agents":
        from .agents import AGENTS, LOOP_ORDER
        print(json.dumps({"agents": AGENTS, "loop_order": LOOP_ORDER}, indent=1))
    elif a.cmd == "agent":
        from .agents import run_agent
        kw = {}
        if a.goal: kw["goal"] = a.goal
        if a.slug: kw["contract_id"] = by_slug[a.slug]["id"]
        if a.name in ("builder", "proof"): kw["workdir"] = a.workdir
        print(json.dumps(run_agent(store, tenant, a.name, actor="cli", **kw), indent=1, default=str))
    elif a.cmd == "loop":
        from .agents import run_loop
        cid = by_slug[a.slug]["id"] if a.slug else ""
        print(json.dumps(run_loop(store, tenant, goal=a.goal, contract_id=cid,
                                  workdir=a.workdir, actor="cli"), indent=1, default=str))
    elif a.cmd == "learn":
        print(json.dumps(LearningLoop(store).run(tenant), indent=1, default=str))
    elif a.cmd == "graph":
        print(json.dumps(store.graph(tenant), indent=1))
    elif a.cmd == "serve":
        import uvicorn
        os.environ["CONTRACTOS_DB"] = a.db
        uvicorn.run("contractos.api:app", host="0.0.0.0", port=a.port)
    elif a.cmd == "mcp-stdio":
        for line in sys.stdin:
            b = json.loads(line)
            if b.get("method") == "tools/list":
                from .api import MCP_TOOLS
                print(json.dumps({"jsonrpc": "2.0", "id": b.get("id"),
                                  "result": {"tools": MCP_TOOLS}}), flush=True)
            elif b.get("method") == "initialize":
                print(json.dumps({"jsonrpc": "2.0", "id": b.get("id"), "result": {
                    "protocolVersion": "2026-07-28", "capabilities": {"tools": {}},
                    "serverInfo": {"name": "contractos", "version": "1.0.0"}}}), flush=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

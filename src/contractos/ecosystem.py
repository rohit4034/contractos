"""Ecosystem integration v1: ContractOS <-> Repo Intelligence (+ Docwise status).

Env-configured, graceful offline fallback: every call returns a dict with
``available`` bool; failures never raise into the proof gate.
Repo Intelligence auth: backend key header ``x-repo-intelligence-key``
(REPO_INTELLIGENCE_API_KEY) plus optional user session cookie
(REPO_INTELLIGENCE_SESSION) because project endpoints also require sign-in.
Base URL default is the public proxy path; on the Oracle host it can point
straight at the backend container.
"""
import json, os, urllib.request, urllib.error

def _cfg():
    return {
        "repo_intelligence": os.environ.get(
            "REPO_INTELLIGENCE_URL",
            "https://repo-intelligence.shiptek.space/api/backend").rstrip("/"),
        "docwise": os.environ.get("DOCWISE_URL", "https://docwise.shiptek.space").rstrip("/"),
    }

def _get(base, path, headers=None, timeout=6):
    req = urllib.request.Request(base + path, headers={
        "User-Agent": "ContractOS-Ecosystem/1.1", "Accept": "application/json",
        **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
            try:
                data = json.loads(body)
            except ValueError:
                data = {"raw": body[:500]}
            return {"available": True, "status": r.status, "data": data}
    except urllib.error.HTTPError as e:
        return {"available": False, "status": e.code,
                "error": f"http_{e.code}", "detail": e.read().decode("utf-8", "replace")[:300]}
    except Exception as e:  # offline / DNS / timeout: fallback, never raise
        return {"available": False, "status": None, "error": type(e).__name__}

def _ri_headers():
    h = {}
    key = os.environ.get("REPO_INTELLIGENCE_API_KEY", "")
    if key:
        h["x-repo-intelligence-key"] = key
    sess = os.environ.get("REPO_INTELLIGENCE_SESSION", "")
    if sess:
        h["Cookie"] = sess if "=" in sess else f"session={sess}"
    return h

def repo_health():
    return _get(_cfg()["repo_intelligence"], "/health")

def repo_auth_status():
    return _get(_cfg()["repo_intelligence"], "/auth/status", _ri_headers())

def repo_projects():
    return _get(_cfg()["repo_intelligence"], "/projects", _ri_headers())

def repo_impact(project_id, symbol_id):
    from urllib.parse import quote
    return _get(_cfg()["repo_intelligence"],
                f"/projects/{quote(str(project_id), safe='')}/impact"
                f"?symbol_id={quote(str(symbol_id), safe='')}", _ri_headers())

def docwise_status():
    r = _get(_cfg()["docwise"], "/")
    return {"available": r["available"], "status": r["status"]}

def ecosystem_status():
    ri = repo_health()
    return {
        "contractos": {"available": True},
        "repo_intelligence": {"available": ri["available"], "status": ri["status"],
                              "auth": repo_auth_status().get("data") if ri["available"] else None,
                              "api_key_configured": bool(os.environ.get("REPO_INTELLIGENCE_API_KEY"))},
        "docwise": docwise_status(),
    }

def gate_impact_context(project_id="", symbol_id=""):
    """Proof-gate enrichment: impact of the touched symbol, or honest offline note."""
    if not project_id or not symbol_id:
        return {"available": False, "error": "no_repo_mapping",
                "note": "contract has no Repo Intelligence project/symbol mapping"}
    return repo_impact(project_id, symbol_id)

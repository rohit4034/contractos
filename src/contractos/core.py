"""Contract parsing, task compiler, proof gate with failure attribution."""
import json, os, re, subprocess

def parse_skill_md(text):
    """Agent Skills SKILL.md: YAML frontmatter (name, description) + body."""
    meta, body = {}, text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            for line in parts[1].strip().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1); meta[k.strip()] = v.strip()
            body = parts[2].strip()
    return meta, body

def import_contract_file(path):
    text = open(path, encoding="utf-8").read()
    name = os.path.basename(path)
    if name == "SKILL.md":
        meta, body = parse_skill_md(text)
        return {"slug": meta.get("name", "skill"), "title": meta.get("description", meta.get("name", "Skill")),
                "kind": "skill", "body": text}
    if name == "AGENTS.md":
        return {"slug": "agents-md", "title": "AGENTS.md project instructions", "kind": "agents_md", "body": text}
    slug = re.sub(r"[^a-z0-9]+", "-", os.path.splitext(name)[0].lower()).strip("-")
    return {"slug": slug, "title": slug, "kind": "spec", "body": text}

def compile_tasks(contract):
    """Spec -> tasks. Headings / MUST lines become tasks, each with written test cases."""
    tasks, current = [], None
    for line in contract["body"].splitlines():
        h = re.match(r"^#{1,3}\s+(.+)", line)
        if h:
            current = {"title": h.group(1).strip(), "test_cases": []}; tasks.append(current); continue
        m = re.search(r"\b(MUST|SHALL|never|always)\b(.+)", line, re.I)
        if m and current is not None:
            rule = line.strip(" -*")
            current["test_cases"].append(f"Verify: {rule}")
    tasks = [t for t in tasks if t["test_cases"]] or \
            [{"title": f"Implement {contract['slug']}", "test_cases": ["Verify contract acceptance checks pass"]}]
    return tasks

def _contained(workdir, rel):
    base = os.path.realpath(workdir)
    p = os.path.realpath(os.path.join(base, rel))
    return p if p == base or p.startswith(base + os.sep) else None

def run_check(check, workdir):
    """Returns (passed, attribution, evidence). Attribution: spec|implementation|eval.
    Hosted safety: command/eval execution is OFF unless
    CONTRACTOS_ALLOW_COMMAND_CHECKS=1 (trusted local CLI only); file paths
    must stay inside workdir. Prevents verified-signup RCE/secret read."""
    kind, spec = check["kind"], check.get("spec", {})
    allow_cmd = os.environ.get("CONTRACTOS_ALLOW_COMMAND_CHECKS") == "1"
    try:
        if kind in ("command", "deepeval", "promptfoo") and not allow_cmd:
            return False, "eval", (f"{kind} checks disabled on hosted API; "
                                   "run via trusted local CLI")
        if kind == "command":
            r = subprocess.run(spec["cmd"], shell=True, cwd=workdir, capture_output=True,
                               text=True, timeout=spec.get("timeout", 300))
            ok = r.returncode == spec.get("expect_exit", 0)
            return ok, "implementation", (r.stdout + r.stderr)[-800:]
        if kind in ("contains", "not_contains"):
            p = _contained(workdir, spec["file"])
            if p is None:
                return False, "spec", "file path escapes workdir"
            if not os.path.exists(p):
                return False, "implementation", f"missing file {spec['file']}"
            found = spec["text"] in open(p, encoding="utf-8", errors="ignore").read()
            ok = found if kind == "contains" else not found
            return ok, "implementation", f"{spec['file']} contains={found}"
        if kind == "file_exists":
            p = _contained(workdir, spec["file"])
            ok = bool(p) and os.path.exists(p)
            return ok, "implementation", spec["file"]
        if kind in ("deepeval", "promptfoo"):
            # Eval-layer checks: missing runner/config is an eval attribution, not impl.
            cfg = spec.get("config", "evals/promptfooconfig.yaml" if kind == "promptfoo" else "evals/deepeval")
            cfgp = _contained(workdir, cfg)
            if cfgp is None or not os.path.exists(cfgp):
                return False, "eval", f"{kind} config missing: {cfg}"
            cmd = spec.get("cmd") or (f"npx promptfoo@0.128.0 eval -c {cfg} --no-cache" if kind == "promptfoo"
                                      else f"python -m pytest {cfg} -q")
            r = subprocess.run(cmd, shell=True, cwd=workdir, capture_output=True, text=True,
                               timeout=spec.get("timeout", 900))
            return r.returncode == 0, "eval" if r.returncode not in (0, 1) else "implementation", \
                   (r.stdout + r.stderr)[-800:]
        return False, "spec", f"unknown check kind {kind}"
    except subprocess.TimeoutExpired:
        return False, "implementation", "check timed out"
    except Exception as e:  # malformed spec
        return False, "spec", f"{type(e).__name__}: {e}"

def run_gate(store, tenant, contract_id, workdir=".", commit="", pr=""):
    contract = store.get_contract(tenant, contract_id)
    if not contract:
        return {"verdict": "fail", "attribution": "spec", "detail": [{"error": "contract not found"}]}
    if not contract["checks"]:
        detail = [{"error": "contract has no acceptance checks — spec incomplete"}]
        pid = store.record_proof(tenant, contract_id, "fail", "spec", detail, commit=commit, pr=pr)
        return {"proof_id": pid, "verdict": "fail", "attribution": "spec", "detail": detail}
    detail, attributions = [], []
    for c in contract["checks"]:
        ok, attr, evidence = run_check(c, workdir)
        detail.append({"check": c["name"], "kind": c["kind"], "passed": ok,
                       "attribution": None if ok else attr, "evidence": evidence})
        if not ok: attributions.append(attr)
    verdict = "pass" if not attributions else "fail"
    attribution = "none" if verdict == "pass" else max(set(attributions), key=attributions.count)
    advisory = None
    if verdict == "fail":
        try:
            from .nim import classify_failure
            advisory = classify_failure(json.dumps(detail)[:2000])
        except Exception:
            advisory = {"source": "deterministic_fallback"}
    pid = store.record_proof(tenant, contract_id, verdict, attribution, detail, commit=commit, pr=pr)
    return {"proof_id": pid, "verdict": verdict, "attribution": attribution,
            "detail": detail, "advisory_classification": advisory}

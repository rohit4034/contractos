"""NVIDIA NIM for all AI parts (Rohit 31 Dec 2026).

Embeddings: NIM first. Probed 31 Dec 2026 with the server key:
- nvidia/nemotron-3.5-embed-8b -> 400 DEGRADED function cannot be invoked
- nvidia/nv-embedqa-e5-v5, nvidia/nv-embed-v1 -> 410 end of life 2026-08-25
- snowflake/arctic-embed-l -> 404 not found for account (not entitled)
So embeddings fall back to BGE-small-en-v1.5 (MIT, 384d) and /health reports
the real backend — never silently claimed as NIM. The moment a NIM embedding
model is entitled, set CONTRACTOS_EMBED_MODEL and it is used with no code change.

Classification: Nemotron 3.5 Decision 8B via /v1/systemone (probed live,
HTTP 200). Advisory only — deterministic attribution stays authoritative.
"""
import json, os, urllib.request, urllib.error

EMBED_MODEL = os.environ.get("CONTRACTOS_EMBED_MODEL", "nvidia/nemotron-3.5-embed-8b")
DECISION_MODEL = os.environ.get("CONTRACTOS_DECISION_MODEL", "nvidia/nemotron-3.5-decision-8b")
CHAT_MODEL = os.environ.get("CONTRACTOS_CHAT_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b")  # serving + tool-calling, checked 31 Dec 2026
BASE = "https://integrate.api.nvidia.com/v1"

def _key():
    return os.environ.get("NVIDIA_API_KEY", "")

def _post(path, payload, timeout=30):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + _key(), "Content-Type": "application/json",
                 "User-Agent": "contractos/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]
    except Exception as e:
        return 0, f"{type(e).__name__}: {e}"

_bge = None
def embed(texts):
    """Returns (vectors, backend). NIM if entitled, else BGE-small fallback."""
    if _key():
        status, body = _post("/embeddings", {"model": EMBED_MODEL, "input": texts,
                                              "input_type": "query", "encoding_format": "float"})
        if status == 200 and isinstance(body, dict) and body.get("data"):
            return [d["embedding"] for d in body["data"]], f"nim:{EMBED_MODEL}"
        reason = f"nim embeddings unavailable ({status}: {str(body)[:120]})"
    else:
        reason = "NVIDIA_API_KEY not set"
    global _bge
    try:
        if _bge is None:
            from sentence_transformers import SentenceTransformer
            _bge = SentenceTransformer("BAAI/bge-small-en-v1.5")
        vecs = _bge.encode(texts, normalize_embeddings=True).tolist()
        return vecs, f"hf:BAAI/bge-small-en-v1.5 (fallback: {reason})"
    except Exception as e:
        return [], f"none ({reason}; bge unavailable: {type(e).__name__})"

def classify_failure(evidence):
    """Nemotron Decision advisory: spec vs implementation vs eval probabilities."""
    if not _key():
        return {"source": "deterministic_fallback", "reason": "no NVIDIA_API_KEY"}
    status, body = _post("/systemone", {
        "model": DECISION_MODEL, "state": evidence[:2000],
        "questions": {
            "is_spec_failure": {"type": "noul", "instructions":
                "Is this failure caused by an incomplete or wrong contract/spec?"},
            "is_implementation_failure": {"type": "noul", "instructions":
                "Is this failure caused by the implementation code?"},
            "is_eval_failure": {"type": "noul", "instructions":
                "Is this failure caused by the eval harness or grader itself?"}}})
    if status != 200 or not isinstance(body, dict):
        return {"source": "deterministic_fallback", "reason": f"decision {status}"}
    answers = {k: v.get("noul") for k, v in body.get("answers", {}).items()}
    return {"source": "nemotron-decision", "model": DECISION_MODEL, "probabilities": answers}

def status():
    return {"nim_key_present": bool(_key()), "embed_model": EMBED_MODEL,
            "decision_model": DECISION_MODEL, "chat_model": CHAT_MODEL,
            "embeddings_probe_2026_12_31": "nemotron-3.5-embed-8b 400 DEGRADED; "
            "nv-embed* 410 EOL; arctic-embed-l 404 not entitled -> BGE-small fallback"}


def chat(messages, tools=None, max_tokens=1200, temperature=0.2):
    """NIM chat completions (OpenAI-compatible). Honest fallback: no key or
    non-200 -> content None + source deterministic_fallback, never faked."""
    if not _key():
        return {"content": None, "source": "deterministic_fallback", "reason": "no NVIDIA_API_KEY"}
    payload = {"model": CHAT_MODEL, "messages": messages,
               "max_tokens": max_tokens, "temperature": temperature}
    if tools:
        payload["tools"] = tools
    status, body = _post("/chat/completions", payload, timeout=60)
    if status != 200 or not isinstance(body, dict):
        return {"content": None, "source": "deterministic_fallback",
                "reason": f"nim chat {status}: {str(body)[:160]}"}
    msg = (body.get("choices") or [{}])[0].get("message", {})
    return {"content": msg.get("content"), "tool_calls": msg.get("tool_calls"),
            "source": "nim", "model": CHAT_MODEL}

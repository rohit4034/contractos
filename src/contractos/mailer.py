"""Resend mailer. Failure is visible, never silent (Docwise lesson)."""
import json, os, urllib.request, urllib.error

_last = {"ok": None, "reason": "no send attempted yet"}

def status():
    return {"mailer_available": bool(os.environ.get("RESEND_API_KEY")),
            "mailer_last_ok": _last["ok"], "mailer_last_reason": _last["reason"],
            "from": os.environ.get("RESEND_FROM_EMAIL", "ContractOS <noreply@shiptek.space>")}

def send_email(to, subject, text):
    key = os.environ.get("RESEND_API_KEY", "")
    if not key:
        _last.update(ok=False, reason="RESEND_API_KEY not set")
        return False, _last["reason"]
    req = urllib.request.Request("https://api.resend.com/emails",
        data=json.dumps({"from": status()["from"], "to": [to], "subject": subject,
                         "text": text}).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                 "User-Agent": "contractos/1.1"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = json.loads(r.read() or b"{}")
            _last.update(ok=True, reason=f"resend id {body.get('id','?')}")
            return True, _last["reason"]
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:200]
        _last.update(ok=False, reason=f"resend HTTP {e.code}: {detail}")
        print("mailer failed:", _last["reason"])
        return False, _last["reason"]
    except Exception as e:
        _last.update(ok=False, reason=f"{type(e).__name__}: {e}")
        print("mailer failed:", _last["reason"])
        return False, _last["reason"]

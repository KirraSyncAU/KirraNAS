"""KirraNAS Integration agent tokens.

Founder/concept/project management: Rasel Mahmud. Developers: Ashi, Arizrah.
Copyright contact: KirraSyncAU@gmail.com

Scoped, revocable tokens so companion Windows apps connect TO KirraNAS
without ever sharing an admin password:
  - "kirrabackup-windows"  Windows Backup agent  -> KirraNAS / KirraBackup

KirraNAS mints tokens only for agents connecting to KirraNAS.
KirraWatch generates its own agent token inside KirraWatch; KirraNAS
only links to / reports KirraWatch status and never mints KirraWatch
tokens. Any legacy "kirrawatch-windows" (kwa_...) token left in the
store no longer authenticates and is ignored safely (still listed so
an admin can revoke/delete it).

Tokens are shown once at creation and stored only as sha256 hashes.
Admin-only management is enforced by the portal route that calls this
module; this module itself never returns a stored token.
"""
import hashlib, hmac, json, os, secrets, threading, time, uuid

AGENT_TYPES = {
    "kirrabackup-windows": "Windows Backup agent (KirraBackup & Sync)",
}
_PREFIX = {"kirrabackup-windows": "kba_"}
MAX_FAILURES, FAILURE_WINDOW, LOCKOUT_SECONDS = 10, 300, 900


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class AgentTokenStore:
    def __init__(self, path, audit=None):
        self.path, self.audit = path, audit  # audit(event, detail) optional
        self._lock = threading.Lock()
        self._failures = {}  # source -> [timestamps]

    def _load(self):
        try:
            with open(self.path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {"tokens": [], "audit": []}

    def _save(self, data):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def _log(self, data, event, detail):
        entry = {"ts": int(time.time()), "event": event, **detail}
        data["audit"].append(entry)
        data["audit"] = data["audit"][-500:]  # bounded, like portal audit
        if self.audit:
            self.audit(event, detail)
        return entry

    def create(self, name, agent_type, created_by):
        """Return (record_without_hash, plaintext_token_shown_once)."""
        if agent_type not in AGENT_TYPES:
            raise ValueError(f"unknown agent type: {agent_type}")
        if not (name or "").strip():
            raise ValueError("token name is required")
        token = _PREFIX[agent_type] + secrets.token_urlsafe(32)
        rec = {"id": uuid.uuid4().hex[:12], "name": name.strip(),
               "agent_type": agent_type, "hash": _hash(token),
               "created_at": int(time.time()), "created_by": created_by,
               "last_used_at": None, "use_count": 0, "revoked_at": None}
        with self._lock:
            data = self._load(); data["tokens"].append(rec)
            self._log(data, "agent_token_created",
                      {"id": rec["id"], "name": rec["name"],
                       "agent_type": agent_type, "by": created_by})
            self._save(data)
        return {k: v for k, v in rec.items() if k != "hash"}, token

    def list(self):
        return [{k: v for k, v in r.items() if k != "hash"}
                for r in self._load()["tokens"]]

    def revoke(self, token_id, by):
        with self._lock:
            data = self._load()
            for r in data["tokens"]:
                if r["id"] == token_id and not r["revoked_at"]:
                    r["revoked_at"] = int(time.time())
                    self._log(data, "agent_token_revoked",
                              {"id": token_id, "name": r["name"], "by": by})
                    self._save(data); return True
        return False

    def _locked_out(self, source):
        now = time.time()
        fails = [t for t in self._failures.get(source, [])
                 if now - t < FAILURE_WINDOW + LOCKOUT_SECONDS]
        self._failures[source] = fails
        recent = [t for t in fails if now - t < FAILURE_WINDOW]
        return len(recent) >= MAX_FAILURES

    def authenticate(self, token, agent_type, source="unknown"):
        """Return public record on success, None on any failure (generic)."""
        if not token or agent_type not in AGENT_TYPES or self._locked_out(source):
            return None
        digest = _hash(token)
        with self._lock:
            data = self._load()
            for r in data["tokens"]:
                if (r["agent_type"] == agent_type and not r["revoked_at"]
                        and hmac.compare_digest(r["hash"], digest)):
                    r["last_used_at"] = int(time.time()); r["use_count"] += 1
                    self._log(data, "agent_token_used",
                              {"id": r["id"], "name": r["name"],
                               "agent_type": agent_type, "source": source})
                    self._save(data)
                    return {k: v for k, v in r.items() if k != "hash"}
            self._failures.setdefault(source, []).append(time.time())
            self._log(data, "agent_token_auth_failed",
                      {"agent_type": agent_type, "source": source})
            self._save(data)
        return None

    def audit_log(self):
        return self._load()["audit"]

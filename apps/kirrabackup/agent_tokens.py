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

New tokens are stored as sha256 hashes for authentication plus an
encrypted copy (encrypt-then-MAC, key in a separate 0600 file beside
the store) so an admin can reveal the current token KirraWatch-style
after re-entering their password. Legacy hashed-only tokens cannot be
revealed and are labelled as such. Admin-only management and the
password/TOTP check are enforced by the portal route.
"""
import base64, hashlib, hmac, json, os, secrets, threading, time, uuid

AGENT_TYPES = {
    "kirrabackup-windows": "Windows Backup agent (KirraBackup & Sync)",
}
_PREFIX = {"kirrabackup-windows": "kba_"}
MAX_FAILURES, FAILURE_WINDOW, LOCKOUT_SECONDS = 10, 300, 900


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _b64(b): return base64.b64encode(b).decode()
def _ub64(s): return base64.b64decode(s.encode())


def _public(rec):
    out = {k: v for k, v in rec.items() if k not in ("hash", "enc")}
    out["revealable"] = bool(rec.get("enc"))
    return out


class AgentTokenStore:
    def __init__(self, path, audit=None):
        self.path, self.audit = path, audit  # audit(event, detail) optional
        self._lock = threading.Lock()
        self._failures = {}  # source -> [timestamps]

    def _key(self):
        kp = self.path + ".key"
        try:
            with open(kp, "rb") as f:
                key = f.read()
            if len(key) == 32:
                return key
        except OSError:
            pass
        key = secrets.token_bytes(32)
        os.makedirs(os.path.dirname(kp) or ".", exist_ok=True)
        fd = os.open(kp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, key)
        finally:
            os.close(fd)
        os.chmod(kp, 0o600)
        return key

    def _encrypt(self, token):
        key, nonce = self._key(), secrets.token_bytes(16)
        plain, stream, counter = token.encode(), b"", 0
        while len(stream) < len(plain):
            stream += hmac.new(key, nonce + counter.to_bytes(4, "big"),
                               hashlib.sha256).digest()
            counter += 1
        ct = bytes(a ^ b for a, b in zip(plain, stream))
        tag = hmac.new(key, b"kirra-token-v1" + nonce + ct,
                       hashlib.sha256).digest()
        return {"v": 1, "nonce": _b64(nonce), "ct": _b64(ct), "tag": _b64(tag)}

    def _decrypt(self, enc):
        try:
            key = self._key()
            nonce, ct, tag = _ub64(enc["nonce"]), _ub64(enc["ct"]), _ub64(enc["tag"])
            want = hmac.new(key, b"kirra-token-v1" + nonce + ct,
                            hashlib.sha256).digest()
            if not hmac.compare_digest(tag, want):
                return None
            stream, counter = b"", 0
            while len(stream) < len(ct):
                stream += hmac.new(key, nonce + counter.to_bytes(4, "big"),
                                   hashlib.sha256).digest()
                counter += 1
            return bytes(a ^ b for a, b in zip(ct, stream)).decode()
        except Exception:
            return None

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
               "agent_type": agent_type, "hash": _hash(token), "enc": self._encrypt(token),
               "created_at": int(time.time()), "created_by": created_by,
               "last_used_at": None, "use_count": 0, "revoked_at": None}
        with self._lock:
            data = self._load(); data["tokens"].append(rec)
            self._log(data, "agent_token_created",
                      {"id": rec["id"], "name": rec["name"],
                       "agent_type": agent_type, "by": created_by})
            self._save(data)
        return _public(rec), token

    def list(self):
        return [_public(r) for r in self._load()["tokens"]]

    def reveal(self, token_id, by):
        """Return (token, "") or (None, reason). Portal verifies admin
        password/TOTP first; reveal is audited, value never logged."""
        with self._lock:
            data = self._load()
            for r in data["tokens"]:
                if r["id"] != token_id:
                    continue
                if r["agent_type"] not in AGENT_TYPES:
                    return None, "legacy token: mint its replacement in KirraWatch"
                if r.get("revoked_at"):
                    return None, "token is revoked"
                if not r.get("enc"):
                    return None, ("cannot show — this token was stored "
                                  "hashed only; generate a new token to "
                                  "enable show")
                token = self._decrypt(r["enc"])
                if not token or not hmac.compare_digest(r["hash"], _hash(token)):
                    return None, "stored token could not be decrypted"
                self._log(data, "agent_token_revealed",
                          {"id": r["id"], "name": r["name"], "by": by})
                self._save(data)
                return token, ""
        return None, "token not found"

    def rotate(self, token_id, by):
        """Generate NEW token replacing current (same PC/type). Old
        token stops working immediately. Returns (record, token) or
        (None, reason)."""
        with self._lock:
            data = self._load()
            for r in data["tokens"]:
                if r["id"] != token_id:
                    continue
                if r["agent_type"] not in AGENT_TYPES:
                    return None, "legacy token: mint its replacement in KirraWatch"
                if r.get("revoked_at"):
                    return None, "token is revoked"
                token = _PREFIX[r["agent_type"]] + secrets.token_urlsafe(32)
                r["hash"] = _hash(token); r["enc"] = self._encrypt(token)
                r["rotated_at"] = int(time.time()); r["last_used_at"] = None
                self._log(data, "agent_token_rotated",
                          {"id": r["id"], "name": r["name"], "by": by})
                self._save(data)
                return _public(r), token
        return None, "token not found"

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
                    return _public(r)
            self._failures.setdefault(source, []).append(time.time())
            self._log(data, "agent_token_auth_failed",
                      {"agent_type": agent_type, "source": source})
            self._save(data)
        return None

    def audit_log(self):
        return self._load()["audit"]

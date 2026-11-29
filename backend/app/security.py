"""Passwords, tokens, API keys, identifier normalization and rate limiting (stdlib only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import defaultdict, deque

_N, _R, _P = 2**14, 8, 1  # scrypt cost parameters (~16 MiB, tens of ms)


# --------------------------------------------------------------------------- passwords
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_hex, hash_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        dk = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex),
            n=int(n), r=int(r), p=int(p), dklen=len(hash_hex) // 2,
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


# --------------------------------------------------------------------------- session tokens
def _b64(data: bytes) -> bytes:
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def _unb64(data: bytes) -> bytes:
    return base64.urlsafe_b64decode(data + b"=" * (-len(data) % 4))


def make_token(user_id: int, secret: str, ttl_s: int, now: float | None = None) -> str:
    """Signed, expiring token: base64(payload).base64(HMAC-SHA256)."""
    exp = int((time.time() if now is None else now) + ttl_s)
    payload = _b64(json.dumps({"u": user_id, "e": exp}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(secret.encode(), payload, hashlib.sha256).digest())
    return (payload + b"." + sig).decode()


def parse_token(token: str, secret: str, now: float | None = None) -> int | None:
    """Return the user id if the token is authentic and unexpired, else None."""
    try:
        payload, sig = token.encode().split(b".")
        expected = _b64(hmac.new(secret.encode(), payload, hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(_unb64(payload))
        if data["e"] < (time.time() if now is None else now):
            return None
        return int(data["u"])
    except (ValueError, KeyError, TypeError):
        return None


# --------------------------------------------------------------------------- device API keys
def new_api_key() -> str:
    return "lss_" + secrets.token_urlsafe(24)


def hash_api_key(key: str) -> str:
    """Keys are high-entropy random strings, so a plain SHA-256 is enough for lookup."""
    return hashlib.sha256(key.encode()).hexdigest()


# --------------------------------------------------------------------------- identifiers
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def normalize_identifier(raw: str) -> tuple[str, str]:
    """Return (normalized, kind). Accepts emails and Bangladeshi mobile numbers."""
    s = raw.strip()
    if _EMAIL.match(s):
        return s.lower(), "email"
    digits = re.sub(r"[\s\-()]", "", s).translate(_BN_DIGITS)
    m = re.fullmatch(r"(?:\+?88)?(01[3-9]\d{8})", digits)
    if m:
        return "+88" + m.group(1), "phone"
    raise ValueError("invalid_identifier")


# --------------------------------------------------------------------------- rate limiting
class RateLimiter:
    """In-memory sliding-window limiter (good enough for a single-process MVP)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_s: float, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= t - window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(t)
            if len(self._hits) > 20000:  # opportunistic cleanup
                for k in [k for k, v in self._hits.items() if not v]:
                    del self._hits[k]
            return True

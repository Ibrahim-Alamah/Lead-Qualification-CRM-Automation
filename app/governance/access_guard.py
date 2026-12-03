"""
Capstone Demo Access Guard (app/governance/access_guard.py).

Provides backend-enforced access control, non-forgeable session authorization,
sliding-window Rate Limiting, and per-session request caps for the public
Streamlit demo on Render Free.

IMPORTANT SCOPE & LIMITATIONS:
1. Designed specifically for the Capstone demo on Render Free to prevent
   unauthorized usage and Gemini API quota abuse. It is NOT a replacement for a
   full production IAM / OAuth / RBAC identity management system.
2. APP_ACCESS_CODE is read strictly from server-side environment variables
   (Render Secret Env Vars) and is NEVER embedded in frontend UI/JS, sent to
   the browser, or written to Logs / Traces / Audit Logs.
3. Because Render Free uses an ephemeral filesystem and in-memory process state,
   rate-limit counters and active session authorizations reset upon Render Free
   restart or redeploy (requiring users to re-authenticate).
"""

import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional


class AccessDeniedError(PermissionError):
    """Raised when access code verification or backend session authorization fails."""


class RateLimitExceededError(RuntimeError):
    """Raised when per-minute rate limit or per-session request cap is exceeded."""


@dataclass
class AuthorizedSession:
    """Backend-owned authorization record bound to a verified user session."""
    session_id: str
    user_id: str
    auth_token: str
    issued_at: float
    expires_at: float
    requests_made: int = 0
    tokens_used: int = 0


class CapstoneAccessGuard:
    """
    Backend-enforced access, session-authorization, and rate-limiting guard.
    Never trusts client-supplied session_id alone and never relies on UI widget hiding.
    """

    def __init__(
        self,
        access_code: Optional[str] = None,
        *,
        session_ttl_seconds: int = 3600,
        max_requests_per_minute: int = 10,
        max_requests_per_session: int = 25,
        max_tokens_per_session: int = 100_000,
        signing_secret: Optional[bytes] = None,
    ):
        self._access_code = (
            access_code if access_code is not None else os.getenv("APP_ACCESS_CODE", "")
        ).strip()
        self.session_ttl_seconds = session_ttl_seconds
        self.max_requests_per_minute = max_requests_per_minute
        self.max_requests_per_session = max_requests_per_session
        self.max_tokens_per_session = max_tokens_per_session
        self._signing_secret = signing_secret or secrets.token_bytes(32)

        self._lock = threading.Lock()
        self._sessions: Dict[str, AuthorizedSession] = {}
        self._request_timestamps: Dict[str, Deque[float]] = {}

    @property
    def is_access_code_configured(self) -> bool:
        return bool(self._access_code)

    def _sign_session(self, session_id: str, user_id: str, issued_at: float, expires_at: float, nonce: str) -> str:
        payload = f"{session_id}|{user_id}|{issued_at:.6f}|{expires_at:.6f}|{nonce}"
        return hmac.new(self._signing_secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    def authenticate(
        self,
        submitted_code: str,
        session_id: str,
        user_id: str = "demo_user",
        now: Optional[float] = None,
    ) -> AuthorizedSession:
        """
        Verify submitted_code in constant time against server-side APP_ACCESS_CODE
        and mint a backend-stored, HMAC-signed AuthorizedSession.
        """
        if not self._access_code:
            raise AccessDeniedError(
                "APP_ACCESS_CODE is not configured on the server; access is denied (fail-closed)."
            )
        if not submitted_code or not hmac.compare_digest(submitted_code.strip(), self._access_code):
            raise AccessDeniedError("Invalid access code.")
        if not session_id or not session_id.strip():
            raise AccessDeniedError("Valid session_id is required.")

        ts = time.time() if now is None else now
        exp = ts + self.session_ttl_seconds
        nonce = secrets.token_urlsafe(16)
        sig = self._sign_session(session_id, user_id, ts, exp, nonce)
        auth_token = f"{nonce}.{sig}"

        record = AuthorizedSession(
            session_id=session_id,
            user_id=user_id,
            auth_token=auth_token,
            issued_at=ts,
            expires_at=exp,
            requests_made=0,
        )
        with self._lock:
            self._sessions[session_id] = record
            self._request_timestamps.setdefault(session_id, deque())
        return record

    def require_authorized(
        self,
        auth_token: Optional[str],
        session_id: str,
        user_id: str = "demo_user",
        now: Optional[float] = None,
    ) -> AuthorizedSession:
        """
        Backend verification of session authorization.
        Never trusts session_id alone; requires exact match against server-side record,
        valid HMAC-signed auth_token, matching user_id, and active TTL.
        """
        if not auth_token or not session_id:
            raise AccessDeniedError("Unauthorized: missing backend authorization token or session.")

        ts = time.time() if now is None else now
        with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                raise AccessDeniedError("Unauthorized: session is not authorized on the server.")
            if record.user_id != user_id:
                raise AccessDeniedError("Unauthorized: user mismatch.")
            if ts > record.expires_at:
                self._sessions.pop(session_id, None)
                raise AccessDeniedError("Unauthorized: session authorization has expired.")
            if not hmac.compare_digest(auth_token, record.auth_token):
                raise AccessDeniedError("Unauthorized: invalid or tampered authorization token.")
            return record

    def check_and_record_request(
        self,
        auth_token: Optional[str],
        session_id: str,
        user_id: str = "demo_user",
        now: Optional[float] = None,
    ) -> AuthorizedSession:
        """
        Verify backend authorization, then atomically enforce sliding-window
        per-minute rate limit and per-session total request cap BEFORE calling the agent.
        """
        ts = time.time() if now is None else now
        record = self.require_authorized(auth_token, session_id, user_id=user_id, now=ts)

        with self._lock:
            if record.requests_made >= self.max_requests_per_session:
                raise RateLimitExceededError(
                    f"Session request limit reached ({record.requests_made}/{self.max_requests_per_session})."
                )
            if record.tokens_used >= self.max_tokens_per_session:
                raise RateLimitExceededError(
                    f"Session model token limit reached ({record.tokens_used}/{self.max_tokens_per_session})."
                )

            window = self._request_timestamps.setdefault(session_id, deque())
            cutoff = ts - 60.0
            while window and window[0] < cutoff:
                window.popleft()

            if len(window) >= self.max_requests_per_minute:
                raise RateLimitExceededError(
                    f"Rate limit exceeded ({self.max_requests_per_minute} requests/minute). Please wait."
                )

            window.append(ts)
            record.requests_made += 1
            return record

    def record_session_tokens(self, session_id: str, tokens: int) -> None:
        """Accumulate model token usage for a session to enforce per-session consumption limits."""
        if tokens <= 0:
            return
        with self._lock:
            rec = self._sessions.get(session_id)
            if rec is not None:
                rec.tokens_used += int(tokens)

    def require_write_approval_authorized(
        self,
        auth_token: Optional[str],
        session_id: str,
        user_id: str = "demo_user",
        now: Optional[float] = None,
    ) -> AuthorizedSession:
        """Re-verify backend session authorization at the exact moment a human approves/denies a write."""
        return self.require_authorized(auth_token, session_id, user_id=user_id, now=now)

    def revoke_session(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)
            self._request_timestamps.pop(session_id, None)

    def get_session_usage(self, session_id: str) -> Dict[str, int]:
        with self._lock:
            rec = self._sessions.get(session_id)
            return {
                "requests_made": rec.requests_made if rec else 0,
                "max_requests_per_session": self.max_requests_per_session,
                "max_requests_per_minute": self.max_requests_per_minute,
                "tokens_used": rec.tokens_used if rec else 0,
                "max_tokens_per_session": self.max_tokens_per_session,
            }

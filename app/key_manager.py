"""
API Key Manager with Round-Robin Rotation, Rate-Limit Cooldown (429),
and Auth-Failure Isolation (401/403).
"""

import time
import logging
import threading
from typing import Any, Dict, List, Optional

logger = logging.getLogger("LeadQualification.KeyManager")


class KeyStatus:
    def __init__(self, key: str):
        self.key = key
        self.masked_key = f"{key[:4]}...{key[-3:]}" if len(key) >= 8 else f"{key[:2]}***"
        self.failure_count = 0
        self.success_count = 0
        self.cooldown_until: float = 0.0
        self.is_disabled: bool = False
        self.disable_reason: Optional[str] = None

    @property
    def is_available(self) -> bool:
        if self.is_disabled:
            return False
        return time.time() >= self.cooldown_until


class KeyManager:
    """
    Thread-safe API Key Manager supporting Round-Robin rotation,
    temporary cooldown on HTTP 429, and permanent isolation on HTTP 401/403.
    """

    def __init__(self, keys: Optional[List[str]] = None, default_cooldown_seconds: int = 60):
        self._lock = threading.Lock()
        self._keys: List[KeyStatus] = []
        self._current_index: int = 0
        self.default_cooldown_seconds = default_cooldown_seconds

        if keys:
            self.set_keys(keys)

    def set_keys(self, keys: List[str]) -> None:
        """Initialize or update the pool of keys."""
        with self._lock:
            self._keys = [KeyStatus(k.strip()) for k in keys if k.strip()]
            self._current_index = 0
            logger.info("KeyManager initialized with %d key(s)", len(self._keys))

    @property
    def total_keys(self) -> int:
        return len(self._keys)

    @property
    def has_keys(self) -> bool:
        return any(not k.is_disabled for k in self._keys)

    def get_key(self) -> Optional[str]:
        """
        Retrieves the next available key using round-robin rotation.
        Skips disabled (401/403) keys and keys currently on 429 cooldown.
        Returns None if all keys are disabled or pool is empty.
        """
        with self._lock:
            if not self._keys:
                return None

            active_keys = [k for k in self._keys if not k.is_disabled]
            if not active_keys:
                logger.error("All %d API keys are disabled due to auth errors (401/403).", len(self._keys))
                return None

            now = time.time()
            total = len(self._keys)

            # Look for an available key starting from current index
            for i in range(total):
                idx = (self._current_index + i) % total
                candidate = self._keys[idx]
                if candidate.is_available:
                    self._current_index = (idx + 1) % total
                    return candidate.key

            # If all active keys are in 429 cooldown, pick the one expiring earliest
            earliest_key = min(active_keys, key=lambda k: k.cooldown_until)
            wait_time = max(0.0, earliest_key.cooldown_until - now)
            logger.warning(
                "All %d active API keys are currently in cooldown. Earliest resets in %.1fs",
                len(active_keys), wait_time
            )
            return earliest_key.key

    def mark_rate_limited(self, key: str, cooldown_seconds: Optional[int] = None) -> None:
        """Marks a key as HTTP 429 rate-limited, placing it into temporary cooldown."""
        cooldown = cooldown_seconds if cooldown_seconds is not None else self.default_cooldown_seconds
        with self._lock:
            for k in self._keys:
                if k.key == key:
                    k.failure_count += 1
                    k.cooldown_until = time.time() + cooldown
                    logger.warning(
                        "API Key [%s] marked as RATE LIMITED (429). Cooldown for %ds. Failures: %d",
                        k.masked_key, cooldown, k.failure_count
                    )
                    break

    def mark_auth_failed(self, key: str, status_code: int) -> None:
        """
        Permanently disables a key after HTTP 401/403 auth/permission failure
        so it is not retried like a transient 429 rate limit.
        """
        with self._lock:
            for k in self._keys:
                if k.key == key:
                    k.failure_count += 1
                    k.is_disabled = True
                    k.disable_reason = f"HTTP {status_code} auth/permission error"
                    logger.error(
                        "API Key [%s] DISABLED due to HTTP %d auth/permission error.",
                        k.masked_key, status_code
                    )
                    break

    def mark_success(self, key: str) -> None:
        """Records a successful API call with this key."""
        with self._lock:
            for k in self._keys:
                if k.key == key:
                    k.success_count += 1
                    break

    def get_stats(self) -> List[Dict[str, Any]]:
        """Returns diagnostic health metrics for all keys (masked only)."""
        with self._lock:
            now = time.time()
            stats: List[Dict[str, Any]] = []
            for k in self._keys:
                remaining_cooldown = max(0, int(k.cooldown_until - now))
                stats.append({
                    "masked_key": k.masked_key,
                    "available": k.is_available,
                    "disabled": k.is_disabled,
                    "disable_reason": k.disable_reason,
                    "cooldown_remaining_sec": remaining_cooldown,
                    "success_count": k.success_count,
                    "failure_count": k.failure_count,
                })
            return stats

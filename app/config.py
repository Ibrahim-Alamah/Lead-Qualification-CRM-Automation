"""
Configuration loader using python-dotenv.
Manages provider settings, model names, API keys, and Phase 1 Agent Foundation settings.
"""

import os
from typing import List
from pathlib import Path
from dotenv import load_dotenv

# Base project root
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Load .env if present
env_path = PROJECT_ROOT / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
else:
    load_dotenv()


def _parse_bool(value: str, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("true", "1", "yes", "on")


class Settings:
    """Application & Agent configuration settings."""

    # Environment & Safety Controls
    APP_ENV: str = os.getenv("APP_ENV", "development").strip().lower()
    ALLOW_MOCK_FALLBACK: bool = _parse_bool(os.getenv("ALLOW_MOCK_FALLBACK", "False"), default=False)
    ENABLE_OPENAI_FALLBACK: bool = _parse_bool(os.getenv("ENABLE_OPENAI_FALLBACK", "False"), default=False)

    # LLM Settings
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "").strip()
    GEMINI_MODEL_APPROVED: bool = _parse_bool(os.getenv("GEMINI_MODEL_APPROVED", "False"), default=False)

    # API Keys (never logged or exposed)
    _raw_gemini_keys: str = os.getenv("GEMINI_API_KEYS", "").strip()
    _single_gemini_key: str = os.getenv("GEMINI_API_KEY", "").strip()

    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "").strip()
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

    # Agent Loop & Preliminary Budget / Usage Limits
    AGENT_MAX_TURNS: int = int(os.getenv("AGENT_MAX_TURNS", "8"))
    AGENT_MAX_LLM_CALLS: int = int(os.getenv("AGENT_MAX_LLM_CALLS", "8"))
    AGENT_MAX_TOKENS_PER_TASK: int = int(os.getenv("AGENT_MAX_TOKENS_PER_TASK", "16000"))
    AGENT_BUDGET_CAP_USD: float = float(os.getenv("AGENT_BUDGET_CAP_USD", "0.05"))
    AGENT_PERMISSION_POLICY: str = os.getenv("AGENT_PERMISSION_POLICY", "ask_on_write").strip().lower()

    # Gateway & Token Signing Settings
    GATEWAY_PROOF_TTL_SECONDS: int = int(os.getenv("GATEWAY_PROOF_TTL_SECONDS", "60"))
    APPROVAL_TOKEN_TTL_SECONDS: int = int(os.getenv("APPROVAL_TOKEN_TTL_SECONDS", "300"))

    # Persistence & Trace Paths (used in Phases 2-3)
    SQLITE_DB_PATH: str = os.getenv("SQLITE_DB_PATH", str(PROJECT_ROOT / "data" / "agent_state.db")).strip()
    TRACES_DIR: str = os.getenv("TRACES_DIR", str(PROJECT_ROOT / "traces")).strip()

    # Server settings (legacy local use)
    HOST: str = os.getenv("HOST", "127.0.0.1").strip()
    PORT: int = int(os.getenv("PORT", "8000"))
    DEBUG: bool = _parse_bool(os.getenv("DEBUG", "True"), default=True)

    # CRM Settings
    CRM_WEBHOOK_URL: str = os.getenv("CRM_WEBHOOK_URL", "https://httpbin.org/post").strip()

    @property
    def gemini_api_keys(self) -> List[str]:
        """Returns a sanitized list of Gemini API keys."""
        keys = []
        if self._raw_gemini_keys:
            keys.extend([k.strip() for k in self._raw_gemini_keys.split(",") if k.strip()])
        if self._single_gemini_key and self._single_gemini_key not in keys:
            keys.append(self._single_gemini_key)
        return keys

    @property
    def has_gemini_keys(self) -> bool:
        return len(self.gemini_api_keys) > 0

    @property
    def has_openai_key(self) -> bool:
        return bool(self.OPENAI_API_KEY)

    @property
    def is_production(self) -> bool:
        return self.APP_ENV in ("production", "prod")


settings = Settings()

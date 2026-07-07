"""Application configuration — all values come from environment variables (12-factor).

Secrets (AI keys, GitHub token, SMTP creds) are NEVER read by the frontend; they live only in
backend/worker process env. Step 2 needs none of those — only DB, Redis and JWT settings.
"""
from __future__ import annotations

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Core infra
    database_url: str = "postgresql+asyncpg://masp:masp@localhost:5432/masp"
    redis_url: str = "redis://localhost:6379/0"

    @field_validator("database_url")
    @classmethod
    def _force_asyncpg_driver(cls, v: str) -> str:
        """Managed hosts (Railway/Render/Heroku) hand out `postgres://` or `postgresql://`. The async
        engine REQUIRES the `+asyncpg` driver, so normalize any Postgres URL to it. Also strip a
        `sslmode=` query param (a libpq/psycopg option asyncpg rejects) if a public URL includes it."""
        if v.startswith("postgres://"):
            v = "postgresql://" + v[len("postgres://"):]
        if v.startswith("postgresql://"):
            v = "postgresql+asyncpg://" + v[len("postgresql://"):]
        if "sslmode=" in v:
            import re
            v = re.sub(r"[?&]sslmode=[^&]*", "", v).rstrip("?&")
        return v

    # Auth
    jwt_secret: str = "dev-insecure-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    # CORS (comma-separated origins)
    cors_origins: str = "http://localhost:3000"

    # Redis list key used as the agent-execution job queue
    job_queue_key: str = "masp:jobs"

    # --- Step 3: agents + orchestrator ---
    # AI provider keys (env: CLAUDE_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY). Empty => keyless
    # stub mode, which still exercises routing + loop prevention end to end.
    claude_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""

    # Model + generation settings (Claude is the primary coder/QA provider).
    agent_model: str = "claude-opus-4-8"
    agent_max_tokens: int = 8000
    openai_model: str = "gpt-4o"  # used for the Architect role

    # Loop prevention: hard ceiling on agent->agent handoffs within one conversation.
    # Kept modest by default — each hop is a real model call once a key is configured.
    max_hops: int = 12
    # The agent that takes the first turn on a user_manager conversation.
    chain_first_agent: str = "manager"

    # --- Step 5: GitHub + Email (all optional; empty => recorded/degraded mode, no external calls) ---
    # DEPRECATED operator token/repo — kept only so old .env files still parse. NO LONGER USED for
    # pushes: every project pushes with its OWNER's connected GitHub account (per-user OAuth below).
    github_token: str = ""
    github_default_repo: str = ""
    github_branch: str = "main"

    # --- Per-user GitHub OAuth (each user connects their OWN account; repos are created under it) ---
    # Register a GitHub OAuth App; callback = {api}/auth/github/callback. client_secret lives ONLY on
    # the api service. The token-encryption key must be present on BOTH api and worker.
    github_oauth_client_id: str = ""
    github_oauth_client_secret: str = ""
    github_oauth_scope: str = "repo"                       # repo => can create private repos + push
    github_callback_url: str = "http://localhost:8000/auth/github/callback"

    # --- Social LOGIN (GitHub reuses the OAuth App above; Google needs its own OAuth client) ---
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_callback_url: str = "http://localhost:8000/auth/google/callback"
    frontend_base_url: str = "http://localhost:3000"       # where the browser returns after connecting
    token_enc_key: str = ""                                # Fernet key material; empty => derived from jwt_secret

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "multi-agent@localhost"
    smtp_starttls: bool = True

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()

"""Application settings, loaded from environment variables / .env."""
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Smart Digital Library API"
    database_url: str = "sqlite:///./library.db"
    # Local-development placeholder only; set a real secret via the environment.
    secret_key: str = "change-me-local-development-only"
    algorithm: str = "HS256"
    # Kept at the Phase 1 default (24 h) so existing clients that do not yet
    # refresh keep working. With refresh-token rotation available, production
    # deployments should set ACCESS_TOKEN_EXPIRE_MINUTES=30..60 (see README).
    access_token_expire_minutes: int = 1440
    # Refresh tokens are opaque, hashed at rest, rotated on every use.
    refresh_token_expire_days: int = 30
    # Password-reset tokens are opaque, hashed at rest, single-use.
    password_reset_token_expire_minutes: int = 60
    cors_origins: str = "http://localhost:3000,http://localhost:8080,http://10.0.2.2:8000"
    # Comma-separated Host header allow-list (e.g. "library.example.com").
    # Empty (the default) disables TrustedHostMiddleware so local
    # development and tests are unaffected; set it in production behind
    # the HTTPS reverse proxy (see deploy/ and the README checklist).
    trusted_hosts: str = ""
    loan_period_days: int = 14

    # --- Phase 3 file uploads (book covers + printing documents) ----------
    # Directory holding uploaded files, with covers/ and printing/
    # subdirectories created on demand. A relative path is resolved
    # against the backend/ directory (not the process working directory),
    # so the default is backend/uploads/ wherever uvicorn is launched
    # from. In production point this at a persistent, backed-up volume
    # outside the code tree and make sure only the app user can write it.
    upload_dir: str = "uploads"
    # Hard size caps, enforced while streaming the upload (oversize
    # uploads are aborted and the partial file removed).
    max_cover_upload_bytes: int = 5 * 1024 * 1024      # 5 MiB
    max_print_upload_bytes: int = 20 * 1024 * 1024     # 20 MiB

    # --- Password-reset mail delivery -------------------------------------
    # MAILER selects the delivery mechanism: "" (unset), "smtp", or
    # "console". The console mailer logs the reset token to the server
    # console and must only ever be enabled for local development; it is
    # active only when explicitly requested via MAILER=console or
    # PASSWORD_RESET_DEV_CONSOLE=true. With no mailer configured, reset
    # requests still succeed generically but no e-mail is sent (a warning
    # is logged, without the token).
    mailer: str = ""
    password_reset_dev_console: bool = False
    # Optional base for a reset link/deep link, e.g.
    # "https://library.example/reset-password" or an app deep link.
    # The token is appended as "?token=...". Empty = e-mail carries the
    # token as a code to paste into the app.
    password_reset_link_base: str = ""
    # SMTP placeholders for production; real values come from the
    # environment only, never from version control.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True  # STARTTLS after connecting
    smtp_timeout_seconds: int = 10

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        # Hosted PostgreSQL providers (e.g. Render) hand out
        # postgresql:// or postgres:// URLs, which SQLAlchemy would map
        # to the psycopg2 driver. This project ships psycopg 3, so
        # rewrite the scheme to select it explicitly.
        for prefix in ("postgresql://", "postgres://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix):]
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def trusted_host_list(self) -> list[str]:
        return [h.strip() for h in self.trusted_hosts.split(",") if h.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

import os
from dataclasses import dataclass, field
from urllib.parse import urlparse


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    jwt_secret: str = field(repr=False)
    mail_key: str = field(repr=False)
    issuer: str = "spat-api"
    audience: str = "spat-workspace"
    access_seconds: int = 900
    refresh_seconds: int = 2592000
    reset_seconds: int = 1800
    reset_url: str = "http://localhost:3001/reset-password"
    google_client_id: str = ""
    geocoder_search_url: str = "https://nominatim.openstreetmap.org/search"
    environment: str = "local"
    # JWT key ring: entries "kid:secret"; the first signs, all verify (plus `jwt_secret`, kept for the
    # transition). Empty = sign with `jwt_secret` as before. See providers.py for the EdDSA/RS256 plan.
    jwt_secrets: tuple = field(default=(), repr=False)
    # Progressive lockout per account and credential-stuffing detection per IP.
    lockout_threshold: int = 5
    lockout_schedule_seconds: tuple = (60, 300, 900, 3600)
    lockout_level_reset_seconds: int = 86400
    stuffing_distinct_emails: int = 10
    stuffing_window_seconds: int = 900
    stuffing_block_seconds: int = 900
    audit_retention_days: int = 180

    def __post_init__(self):
        for entry in self.jwt_secrets:
            kid, sep, secret = entry.partition(":")
            if not sep or not kid or len(secret.encode()) < 32:
                raise ValueError(
                    "SPAT_JWT_SECRETS entries must be kid:secret with secrets of at least 32 bytes"
                )
        if self.lockout_threshold < 1 or not self.lockout_schedule_seconds:
            raise ValueError("Invalid lockout configuration")
        if len(self.jwt_secret.encode()) < 32:
            raise ValueError("AUTH_JWT_SECRET must contain at least 32 bytes")
        if not self.issuer or not self.audience:
            raise ValueError("JWT issuer and audience are required")
        if min(self.access_seconds, self.refresh_seconds, self.reset_seconds) <= 0:
            raise ValueError("Token lifetimes must be positive")
        url = urlparse(self.reset_url)
        if not url.netloc or url.fragment or url.query:
            raise ValueError(
                "AUTH_RESET_URL must be an absolute URL without query or fragment"
            )
        if url.scheme != "https" and not (
            self.environment in {"local", "test"}
            and url.hostname in {"localhost", "127.0.0.1"}
        ):
            raise ValueError("AUTH_RESET_URL must use HTTPS outside local/test")

    @classmethod
    def from_env(cls):
        runtime = os.getenv("SPAT_RUNTIME", "local").strip().lower()
        return cls(
            database_url=os.getenv("DATABASE_URL", "") if runtime == "aws" else os.environ["DATABASE_URL"],
            jwt_secret=os.environ["AUTH_JWT_SECRET"],
            mail_key=os.environ["AUTH_MAIL_ENCRYPTION_KEY"],
            issuer=os.getenv("AUTH_JWT_ISSUER", "spat-api"),
            audience=os.getenv("AUTH_JWT_AUDIENCE", "spat-workspace"),
            access_seconds=int(os.getenv("AUTH_ACCESS_SECONDS", "900")),
            refresh_seconds=int(os.getenv("AUTH_REFRESH_SECONDS", "2592000")),
            reset_seconds=int(os.getenv("AUTH_RESET_SECONDS", "1800")),
            reset_url=os.getenv(
                "AUTH_RESET_URL", "http://localhost:3001/reset-password"
            ),
            google_client_id=os.getenv("GOOGLE_CLIENT_ID", ""),
            geocoder_search_url=os.getenv(
                "SPAT_GEOCODER_SEARCH_URL", "https://nominatim.openstreetmap.org/search"
            ),
            environment=os.getenv("SPAT_ENVIRONMENT", "local"),
            jwt_secrets=tuple(
                x.strip() for x in os.getenv("SPAT_JWT_SECRETS", "").split(",") if x.strip()
            ),
            lockout_threshold=int(os.getenv("AUTH_LOCKOUT_THRESHOLD", "5")),
            lockout_schedule_seconds=tuple(
                int(x) for x in os.getenv("AUTH_LOCKOUT_SCHEDULE_SECONDS", "60,300,900,3600").split(",")
            ),
            lockout_level_reset_seconds=int(os.getenv("AUTH_LOCKOUT_LEVEL_RESET_SECONDS", "86400")),
            stuffing_distinct_emails=int(os.getenv("AUTH_STUFFING_DISTINCT_EMAILS", "10")),
            stuffing_window_seconds=int(os.getenv("AUTH_STUFFING_WINDOW_SECONDS", "900")),
            stuffing_block_seconds=int(os.getenv("AUTH_STUFFING_BLOCK_SECONDS", "900")),
            audit_retention_days=int(os.getenv("SPAT_AUDIT_RETENTION_DAYS", "180")),
        )

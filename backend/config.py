"""Configuration loader for IntelliVest Backend Application Gateway."""
from ipaddress import ip_address, ip_network
from typing import Literal
from urllib.parse import urlsplit

from psycopg2 import ProgrammingError
from psycopg2.extensions import parse_dsn
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_ENV: str = "development"
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8000
    ALLOWED_ORIGINS: str = "http://127.0.0.1:5173,http://localhost:5173"

    # Databases
    ADVISORY_DB_URL: str = Field(repr=False)
    RISK_DB_URL: str = Field(repr=False)
    TRUSTED_PROXY_IPS: str = ""
    RENDER_FREE_EDGE: bool = False
    RENDER: bool = False
    RENDER_SERVICE_TYPE: str = ""
    RENDER_EXTERNAL_HOSTNAME: str = ""
    INTELLIVEST_PROXY_SECRET: str = Field(default="", repr=False, pattern=r"^(?:[a-f0-9]{64})?$")

    # Market Data
    MARKET_DATA_PROVIDER: Literal["yfinance"] = "yfinance"

    # Yahoo Finance research data, shared across authenticated consumers.
    MARKET_QUOTE_REFRESH_SECONDS: int = Field(default=300, ge=60, le=3600)
    MARKET_QUOTE_STALE_SECONDS: int = Field(default=1800, ge=60, le=7200)
    MARKET_CLOSE_MAX_AGE_DAYS: int = Field(default=7, ge=1, le=10)
    MARKET_HISTORY_CACHE_SECONDS: int = Field(default=3600, ge=300, le=86400)
    MARKET_PROVIDER_BACKOFF_SECONDS: int = Field(default=300, ge=60, le=3600)
    YFINANCE_TIMEOUT_SECONDS: int = Field(default=8, ge=2, le=30)
    RECOMMENDATION_PRICE_CHANGE_FRACTION: float = Field(default=0.02, gt=0, le=0.25)
    STOCK_ANNUAL_RISK_FREE_RATE: float = Field(default=0.04, ge=0, le=1)

    # Research heuristics; all parameters are captured in new decision evidence.
    MOMENTUM_FLAT_RETURN_20: float = Field(default=0.01, gt=0, le=0.1)
    MOMENTUM_FLAT_RETURN_60: float = Field(default=0.02, gt=0, le=0.2)
    MOMENTUM_MA_TOLERANCE: float = Field(default=0.005, ge=0, le=0.05)
    MOMENTUM_STRONG_DECLINE_20: float = Field(default=0.08, gt=0.01, le=0.5)
    MOMENTUM_WEIGHT_20: float = Field(default=0.5, gt=0, le=1)
    MOMENTUM_WEIGHT_60: float = Field(default=0.3, gt=0, le=1)
    MOMENTUM_WEIGHT_MA50: float = Field(default=0.2, gt=0, le=1)
    MOMENTUM_AGREEMENT_STRENGTH: float = Field(default=0.25, ge=0, le=1)
    MOMENTUM_SEVERITY_CAP: float = Field(default=3, gt=0, le=10)
    MOMENTUM_UNKNOWN_SEVERITY: float = Field(default=0.25, gt=0, le=3)
    MOMENTUM_CONSERVATIVE_WEIGHT: float = Field(default=0.75, ge=0, le=3)
    MOMENTUM_MODERATE_WEIGHT: float = Field(default=0.50, ge=0, le=3)
    MOMENTUM_AGGRESSIVE_WEIGHT: float = Field(default=0.25, ge=0, le=3)
    MOMENTUM_NEGATIVE_VOTES: int = Field(default=3, ge=1, le=5)
    MOMENTUM_STRONG_VOTES: int = Field(default=4, ge=1, le=5)
    MOMENTUM_POSITIVE_VOTES: int = Field(default=3, ge=1, le=5)
    MOMENTUM_MAX_GAP_DAYS: int = Field(default=7, ge=3, le=20)
    MOMENTUM_MAX_HISTORY_AGE_DAYS: int = Field(default=4, ge=1, le=10)
    MOMENTUM_FINGERPRINT_RETURN_STEP: float = Field(default=0.005, gt=0, le=0.05)

    # Defaults
    DEFAULT_LIQUID_SAFETY_RESERVE: float = 50000.00
    DEFAULT_VAR_CONFIDENCE_LEVEL: float = 0.95
    DEFAULT_TARGET_HHI_LIMIT: float = 0.25
    RISK_VAR_LIMIT_PERCENT: float = Field(default=0.10, gt=0)
    RISK_DAILY_VOLATILITY_LIMIT: float = Field(default=0.03, gt=0)
    # A rejected batch can be reconsidered after this interval even if inputs
    # have not changed. A changed input fingerprint permits earlier review.
    RECOMMENDATION_RECONSIDER_DAYS: int = Field(default=30, ge=1, le=365)

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.lower() in {"production", "prod"}

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",") if origin.strip()]

    @model_validator(mode="after")
    def validate_production(self):
        if self.RENDER_FREE_EDGE and (
            not self.is_production or not self.RENDER or self.RENDER_SERVICE_TYPE != "web"
            or not self.RENDER_EXTERNAL_HOSTNAME.endswith(".onrender.com")
            or self.TRUSTED_PROXY_IPS.strip()
        ):
            raise ValueError("RENDER_FREE_EDGE requires a public Render production web service with TRUSTED_PROXY_IPS unset")
        if not self.is_production:
            return self

        if not self.allowed_origins:
            raise ValueError("ALLOWED_ORIGINS must list explicit HTTPS origins in production")
        for origin in self.allowed_origins:
            try:
                url = urlsplit(origin)
                valid = (
                    url.scheme == "https" and url.hostname
                    and not _is_local_host(url.hostname)
                    and url.username is None and url.password is None
                    and "*" not in url.netloc and origin == f"https://{url.netloc}"
                    and (url.port is None or url.port > 0)
                    and not any(char.isspace() for char in origin)
                )
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("ALLOWED_ORIGINS must list explicit HTTPS origins in production")

        targets = []
        for name in ("ADVISORY_DB_URL", "RISK_DB_URL"):
            try:
                params = parse_dsn(getattr(self, name))
            except ProgrammingError:
                raise ValueError(f"{name} must be a valid PostgreSQL connection string") from None
            hosts = params.get("hostaddr") or params.get("host", "")
            if (
                not params.get("dbname") or not hosts
                or any(_is_local_host(host) for host in hosts.split(","))
            ):
                raise ValueError(f"{name} must specify a hosted PostgreSQL database")
            host = hosts.lower()
            # Supavisor routes shared endpoints by the project suffix in role.project.
            if "," not in host and host.rstrip(".").endswith(".pooler.supabase.com"):
                role, _, project = params.get("user", "").rpartition(".")
                if role and project.isascii() and project.isalnum():
                    targets.append(("supabase-pooler", project.lower(), params["dbname"]))
                    continue
            targets.append((host, params.get("port", "5432"), params["dbname"]))
        if targets[0] == targets[1]:
            raise ValueError("Advisory and risk connections must target separate databases")

        if self.RENDER_FREE_EDGE:
            return self

        try:
            proxies = [ip_network(item.strip(), strict=False) for item in self.TRUSTED_PROXY_IPS.split(",")]
        except ValueError:
            raise ValueError("TRUSTED_PROXY_IPS must list verified proxy IPs or CIDRs") from None
        if any(proxy.prefixlen == 0 for proxy in proxies):
            raise ValueError("TRUSTED_PROXY_IPS must not trust all addresses")
        return self

    model_config = SettingsConfigDict(
        hide_input_in_errors=True,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


def _is_local_host(host: str) -> bool:
    if not host or host.startswith("/") or host.rstrip(".").lower() == "localhost":
        return True
    try:
        address = ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


settings = Settings()

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, Request, Response
from pydantic import ValidationError

from backend.auth import login_client_address, rate_limit_key
from backend.config import Settings, settings
from backend.routers.auth import Login, login


HOST = "intellivest-test.onrender.com"


def render_settings(**overrides):
    options = {
        "APP_ENV": "production",
        "RENDER_FREE_EDGE": True,
        "RENDER": True,
        "RENDER_SERVICE_TYPE": "web",
        "RENDER_EXTERNAL_HOSTNAME": HOST,
        "TRUSTED_PROXY_IPS": "",
        "ALLOWED_ORIGINS": "https://intellivest-six.vercel.app",
        "ADVISORY_DB_URL": "postgresql://runtime@advisory.example.test/advisory_db",
        "RISK_DB_URL": "postgresql://runtime@risk.example.test/risk_db",
    }
    options.update(overrides)
    return Settings(_env_file=None, **options)


def request_with_edge_headers(*addresses, host=HOST):
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/auth/login",
        "scheme": "http",
        "headers": [
            (b"host", host.encode()),
            (b"x-forwarded-for", b"203.0.113.123"),
            *((b"cf-connecting-ip", address.encode()) for address in addresses),
        ],
        "client": ("192.0.2.1", 1234),
    })


def test_render_free_mode_accepts_production_without_static_proxy_ranges():
    assert render_settings().RENDER_FREE_EDGE


@pytest.mark.parametrize("override", [
    {"APP_ENV": "development"},
    {"RENDER": False},
    {"RENDER_SERVICE_TYPE": "pserv"},
    {"RENDER_EXTERNAL_HOSTNAME": "backend.example.test"},
    {"TRUSTED_PROXY_IPS": "*"},
    {"TRUSTED_PROXY_IPS": "192.0.2.10"},
])
def test_render_free_mode_rejects_other_ingress_configurations(override):
    with pytest.raises(ValidationError, match="RENDER_FREE_EDGE requires"):
        render_settings(**override)


def test_default_mode_ignores_cloudflare_identity(monkeypatch):
    monkeypatch.setattr(settings, "RENDER_FREE_EDGE", False)
    assert login_client_address(request_with_edge_headers("1.1.1.1")) == "192.0.2.1"


@pytest.fixture
def render_edge(monkeypatch):
    monkeypatch.setattr(settings, "RENDER_FREE_EDGE", True)
    monkeypatch.setattr(settings, "RENDER_EXTERNAL_HOSTNAME", HOST)


@pytest.mark.parametrize("addresses,host", [
    ((), HOST),
    (("1.1.1.1", "8.8.8.8"), HOST),
    (("1.1.1.1, 8.8.8.8",), HOST),
    (("invalid",), HOST),
    (("10.0.0.1",), HOST),
    (("224.0.0.1",), HOST),
    (("1.1.1.1",), "backend.example.test"),
])
def test_render_login_fails_closed_on_invalid_ingress(render_edge, addresses, host):
    with pytest.raises(HTTPException) as exc:
        login_client_address(request_with_edge_headers(*addresses, host=host))
    assert exc.value.status_code == 403


def test_render_edge_normalizes_ipv6(render_edge):
    request = request_with_edge_headers("2606:4700:0:0:0:0:0:1111")
    assert login_client_address(request) == "2606:4700::1111"


def test_render_login_preserves_both_rate_limit_buckets(render_edge):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = {"failed_count": 5}
    for email, address in (
        ("one@example.test", "1.1.1.1"),
        ("two@example.test", "1.1.1.1"),
        ("one@example.test", "8.8.8.8"),
    ):
        with pytest.raises(HTTPException) as exc:
            login(Login(email=email, password="fixture"), request_with_edge_headers(address), Response(), conn)
        assert exc.value.status_code == 429
        sql, bindings = cursor.execute.call_args.args
        assert "(identifier_hash=%s OR client_hash=%s)" in sql
        assert bindings == (rate_limit_key(email), rate_limit_key(address))
    assert cursor.execute.call_count == 3


def test_render_login_accepts_only_fresh_signed_proxy_identity(render_edge, monkeypatch):
    import hashlib
    import hmac

    secret = "a" * 64
    now = "1700000000"
    visitor = "8.8.8.8"
    monkeypatch.setattr(settings, "INTELLIVEST_PROXY_SECRET", secret)
    monkeypatch.setattr("backend.auth.time.time", lambda: int(now))

    def proxied(timestamp, signed_ip, supplied_ip):
        request = request_with_edge_headers("1.1.1.1")
        signature = hmac.new(
            secret.encode(), f"login-v1\n{timestamp}\n{signed_ip}".encode(), hashlib.sha256,
        ).hexdigest()
        request.scope["headers"].append(
            (b"x-intellivest-login-identity", f"{timestamp};{supplied_ip};{signature}".encode())
        )
        return request

    assert login_client_address(proxied(now, visitor, visitor)) == visitor
    for request in (proxied(now, visitor, "1.0.0.1"), proxied("1699999969", visitor, visitor)):
        with pytest.raises(HTTPException) as exc:
            login_client_address(request)
        assert exc.value.status_code == 403

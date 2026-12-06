import pytest
from pydantic import ValidationError

from backend.config import Settings


POOLER = "aws-0-test.pooler.supabase.com"


def pooler_url(project, *, role="intellivest_runtime", host=POOLER):
    return (
        f"postgresql://{role}.{project}@{host}:5432/postgres"
        "?sslmode=verify-full&sslrootcert=%2Fetc%2Fsecrets%2Fsupabase-ca.crt"
    )


def production_settings(advisory_url, risk_url):
    return Settings(
        _env_file=None,
        APP_ENV="production",
        ALLOWED_ORIGINS="https://intellivest-six.vercel.app",
        TRUSTED_PROXY_IPS="192.0.2.10",
        ADVISORY_DB_URL=advisory_url,
        RISK_DB_URL=risk_url,
    )


def test_supabase_projects_can_share_a_pooler_endpoint():
    advisory_url = pooler_url("advisoryproject")
    risk_url = pooler_url("riskproject")
    settings = production_settings(advisory_url, risk_url)
    assert settings.ADVISORY_DB_URL == advisory_url
    assert settings.RISK_DB_URL == risk_url


@pytest.mark.parametrize("risk_host", [POOLER, "aws-1-test.pooler.supabase.com"])
def test_different_roles_do_not_make_the_same_supabase_project_distinct(risk_host):
    with pytest.raises(ValidationError, match="must target separate databases"):
        production_settings(
            pooler_url("sameproject"),
            pooler_url("sameproject", role="other_runtime", host=risk_host),
        )


def test_different_roles_do_not_make_an_ordinary_database_distinct():
    with pytest.raises(ValidationError, match="must target separate databases"):
        production_settings(
            "postgresql://advisory@postgres.example.test/shared",
            "postgresql://risk@postgres.example.test/shared",
        )


def test_distinct_ordinary_databases_can_share_a_host():
    settings = production_settings(
        "postgresql://runtime@postgres.example.test/advisory",
        "postgresql://runtime@postgres.example.test/risk",
    )
    assert settings.is_production

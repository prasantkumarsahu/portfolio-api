from app.db import normalize_url


def test_supabase_string_is_made_ready_for_psycopg():
    url = "postgresql://postgres.ref:p%40ss@aws-1-ap-south-1.pooler.supabase.com:6543/postgres?pgbouncer=true"
    assert (
        normalize_url(url)
        == "postgresql+psycopg://postgres.ref:p%40ss@aws-1-ap-south-1.pooler.supabase.com:6543/postgres"
    )


def test_other_options_and_short_scheme_are_kept_working():
    url = " postgres://u:p@host:5432/db?sslmode=require&connection_limit=1\n"
    assert normalize_url(url) == "postgresql+psycopg://u:p@host:5432/db?sslmode=require"


def test_sqlite_is_left_alone():
    assert normalize_url("sqlite:///./local.db") == "sqlite:///./local.db"

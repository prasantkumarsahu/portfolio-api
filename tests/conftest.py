import json
import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import auth
from app.config import Settings, get_settings
from app.db import Base, get_session
from app.main import app
from app.routers import chat as chat_router

SUPABASE_URL = "https://example.supabase.co"
SITE = "http://localhost:3000"

_private_key = ec.generate_private_key(ec.SECP256R1())
_public_jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(_private_key.public_key()))


class FakeJwks:
    def get_signing_key_from_jwt(self, token):
        return jwt.PyJWK(_public_jwk, algorithm="ES256")


def make_token(email="visitor@example.com", sub=None, name="Ada Visitor", **overrides) -> str:
    claims = {
        "sub": str(sub or uuid.uuid4()),
        "aud": "authenticated",
        "role": "authenticated",
        "iss": f"{SUPABASE_URL}/auth/v1",
        "exp": int(time.time()) + 3600,
        "email": email,
        "user_metadata": {"full_name": name, "avatar_url": "https://example.com/a.png"},
        **overrides,
    }
    return jwt.encode(claims, _private_key, algorithm="ES256")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Origin": SITE}


@pytest.fixture
def settings():
    return Settings(
        _env_file=None,
        database_url="sqlite://",
        supabase_url=SUPABASE_URL,
        admin_emails=["owner@example.com"],
        google_generative_ai_api_key="test-key",
        profile_url="https://site.test/assistant-profile.md",
    )


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def client(settings, db, monkeypatch):
    monkeypatch.setattr(auth, "_jwks_client", lambda url: FakeJwks())
    monkeypatch.setattr(chat_router, "get_sessionmaker", lambda: db)

    def session():
        with db() as s:
            yield s

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_session] = session
    # Fresh rate limits for every test
    for module in (chat_router,):
        module.limiter.hits.clear()
    from app.routers import contact, posts

    contact.limiter.hits.clear()
    posts.comment_limiter.hits.clear()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()

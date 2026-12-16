import time

from .conftest import SITE, bearer, make_token


def test_me_requires_sign_in(client):
    assert client.get("/me").status_code == 401


def test_me_reads_the_token(client):
    response = client.get("/me", headers=bearer(make_token(name="Ada Visitor")))
    assert response.status_code == 200
    assert response.json()["name"] == "Ada Visitor"
    assert response.json()["is_admin"] is False


def test_owner_is_admin(client):
    assert client.get("/me", headers=bearer(make_token(email="Owner@Example.com"))).json()["is_admin"] is True


def test_expired_and_forged_tokens_are_refused(client):
    expired = make_token(exp=int(time.time()) - 10)
    assert client.get("/me", headers=bearer(expired)).status_code == 401
    wrong_audience = make_token(aud="something-else")
    assert client.get("/me", headers=bearer(wrong_audience)).status_code == 401
    tampered = make_token()[:-4] + "AAAA"
    assert client.get("/me", headers=bearer(tampered)).status_code == 401


def test_anon_key_tokens_are_refused(client):
    assert client.get("/me", headers=bearer(make_token(role="anon"))).status_code == 401


def test_hs256_tokens_are_refused_without_a_secret(client):
    import jwt

    token = jwt.encode(
        {"sub": "x", "aud": "authenticated", "exp": int(time.time()) + 60},
        "a-guessed-secret-that-is-long-enough-1234",
        algorithm="HS256",
    )
    assert client.get("/me", headers={"Authorization": f"Bearer {token}", "Origin": SITE}).status_code == 401

from .conftest import SITE, bearer, make_token

MESSAGE = {"name": "Recruiter", "email": "hr@example.com", "message": "We'd love to talk about a role."}


def test_message_reaches_the_owner_inbox(client):
    assert client.post("/contact", json=MESSAGE, headers={"Origin": SITE}).status_code == 202
    owner = bearer(make_token(email="owner@example.com"))
    inbox = client.get("/admin/messages", headers=owner).json()
    assert [(m["name"], m["email"], m["signed_in"], m["read_at"]) for m in inbox] == [
        ("Recruiter", "hr@example.com", False, None)
    ]
    assert client.post(f"/admin/messages/{inbox[0]['id']}/read", headers=owner).status_code == 204
    assert client.get("/admin/messages", headers=owner).json()[0]["read_at"] is not None


def test_inbox_is_owner_only(client):
    assert client.get("/admin/messages").status_code == 401
    assert client.get("/admin/messages", headers=bearer(make_token())).status_code == 403


def test_bots_filling_the_hidden_field_are_dropped(client):
    assert (
        client.post(
            "/contact", json={**MESSAGE, "website": "spam.example"}, headers={"Origin": SITE}
        ).status_code
        == 202
    )
    assert client.get("/admin/messages", headers=bearer(make_token(email="owner@example.com"))).json() == []


def test_invalid_messages_are_refused(client):
    assert (
        client.post(
            "/contact", json={**MESSAGE, "email": "not-an-email"}, headers={"Origin": SITE}
        ).status_code
        == 422
    )
    assert (
        client.post("/contact", json={**MESSAGE, "message": "hi"}, headers={"Origin": SITE}).status_code
        == 422
    )

from .conftest import SITE, bearer, make_token


def test_comments_flow(client):
    token = make_token(name="Ada")
    assert client.get("/posts/hello-world/comments").json() == []

    added = client.post(
        "/posts/hello-world/comments", json={"body": "  Great post!  "}, headers=bearer(token)
    )
    assert added.status_code == 201
    assert added.json()["body"] == "Great post!"
    assert added.json()["author_name"] == "Ada"

    listed = client.get("/posts/hello-world/comments", headers=bearer(token)).json()
    assert [c["mine"] for c in listed] == [True]
    assert client.get("/posts/hello-world/comments").json()[0]["mine"] is False


def test_commenting_needs_sign_in_and_text(client):
    assert (
        client.post("/posts/hello-world/comments", json={"body": "hi"}, headers={"Origin": SITE}).status_code
        == 401
    )
    token = make_token()
    assert (
        client.post("/posts/hello-world/comments", json={"body": "   "}, headers=bearer(token)).status_code
        == 422
    )
    assert (
        client.post(
            "/posts/hello-world/comments", json={"body": "x" * 2001}, headers=bearer(token)
        ).status_code
        == 422
    )


def test_bad_slugs_are_refused(client):
    assert client.get("/posts/Not_A_Slug/comments").status_code == 422


def test_other_sites_cannot_post(client):
    headers = {**bearer(make_token()), "Origin": "https://evil.example"}
    assert client.post("/posts/hello-world/comments", json={"body": "hi"}, headers=headers).status_code == 403


def test_only_the_author_or_owner_deletes(client):
    author, stranger, owner = make_token(), make_token(), make_token(email="owner@example.com")
    first = client.post("/posts/p/comments", json={"body": "one"}, headers=bearer(author)).json()["id"]
    second = client.post("/posts/p/comments", json={"body": "two"}, headers=bearer(author)).json()["id"]

    assert client.delete(f"/comments/{first}", headers=bearer(stranger)).status_code == 403
    assert client.delete(f"/comments/{first}", headers=bearer(author)).status_code == 204
    assert client.delete(f"/comments/{second}", headers=bearer(owner)).status_code == 204
    assert client.get("/posts/p/comments").json() == []


def test_likes_count_once_per_visitor(client):
    ada, bob = make_token(), make_token()
    assert client.get("/posts/p/likes").json() == {"count": 0, "liked": False}
    assert client.put("/posts/p/like", headers=bearer(ada)).json() == {"count": 1, "liked": True}
    assert client.put("/posts/p/like", headers=bearer(ada)).json() == {"count": 1, "liked": True}
    assert client.put("/posts/p/like", headers=bearer(bob)).json() == {"count": 2, "liked": True}
    assert client.get("/posts/p/likes", headers=bearer(bob)).json() == {"count": 2, "liked": True}
    assert client.delete("/posts/p/like", headers=bearer(bob)).json() == {"count": 1, "liked": False}
    assert client.get("/posts/p/likes").json() == {"count": 1, "liked": False}


def test_comment_rate_limit(client):
    token = make_token()
    codes = [
        client.post("/posts/p/comments", json={"body": "hi"}, headers=bearer(token)).status_code
        for _ in range(6)
    ]
    assert codes[-1] == 429

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from .conftest import bearer, make_token


def test_publishing(client):
    admin = bearer(make_token("owner@example.com"))
    uid = uuid4()
    user = bearer(make_token(sub=uid))
    root = "/publishing"
    draft = dict(
        title="Test",
        description="",
        tags=["Java"],
        body={
            "type": "doc",
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Hello"}]}],
        },
    )

    def post(path, headers=user, **kw):
        return client.post(root + path, headers=headers, **kw)

    assert post("/draft", json=draft).status_code == 403
    assert post("/apply").is_success
    assert post("/draft", json=draft).status_code == 403
    assert post(f"/writers/{uid}/approved").status_code == 403
    assert post(f"/writers/{uid}/approved", admin).is_success
    p = post("/draft", json=draft).json()
    key = p["id"]
    article = f"{root}/articles/{key}"
    edit = f"{root}/draft/{key}"
    assert client.get(article).status_code == 404
    assert client.put(edit, headers=admin, json=p).status_code == 403
    live = client.put(edit + "?publish=true", headers=user, json=p).json()
    assert client.get(article).json()["title"] == "Test"
    assert client.put(edit, headers=user, json=p).status_code == 409
    changed = client.put(edit, headers=user, json={**live, "title": "Secret"}).json()
    assert client.get(article).json()["title"] == "Test"
    assert not client.get(root + "/articles?q=Secret").json()
    visit = uuid4()
    for _ in range(2):
        assert post(f"/views/{key}/{visit}", {}).is_success
    assert client.put(root + f"/bookmarks/{key}?enabled=true", headers=user).is_success
    today = datetime.now(UTC).date()
    stats = client.get(root + f"/stats?start={today}&end={today}", headers=admin).json()
    assert stats["articles"][key]["views"] == 1
    assert stats["articles"][key]["title"] == "Test"
    assert stats["overview"]["active"] == 1
    assert post(f"/state/{key}/remove", admin).is_success
    assert client.get(article).status_code == 404
    assert client.get(f"/posts/{key}/likes").status_code == 404
    assert not client.get(root + "/bookmarks", headers=user).json()
    assert not client.put(
        edit + "?publish=true", headers=user, json={**changed, "version": changed["version"] + 1}
    ).is_success
    assert post(f"/state/{key}/restore").status_code == 403
    assert post(f"/state/{key}/restore", admin).is_success
    assert post(f"/writers/{uid}/revoked", admin).is_success
    assert client.get(article).json()["title"] == "Test"
    assert post(f"/state/{key}/unpublish").status_code == 403


@pytest.mark.parametrize("use_bucket", [False, True])
def test_owner_import_and_image_visibility(client, monkeypatch, settings, use_bucket):
    import base64

    from app.routers import publishing

    owner = bearer(make_token("owner@example.com"))
    other = bearer(make_token())
    root = "/publishing"
    content = b"\x89PNG\r\n\x1a\nexample"
    settings.supabase_service_role_key = "test" if use_bucket else ""
    monkeypatch.setattr(publishing, "get_settings", lambda: settings)
    if use_bucket:
        monkeypatch.setattr(publishing, "storage", lambda asset, content_in=None: content)
    draft = {
        "title": "Personal",
        "description": "About",
        "tags": [],
        "body": {
            "type": "doc",
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Intro"}]}],
        },
    }
    post = client.post(root + "/draft", headers=owner, json=draft).json()
    assert post["section"] == "blog"
    key = post["id"]
    upload = root + "/images/" + key
    data = {"data": base64.b64encode(content).decode()}
    assert client.post(upload, headers=other, json=data).status_code == 403
    image = client.post(upload, headers=owner, json=data).json()
    url = root + "/images/" + image
    assert client.get(url).status_code == 403
    assert client.get(url, headers=owner).content == content
    post["body"]["content"].append({"type": "image", "attrs": {"src": image}})
    publish = root + "/draft/" + key + "?publish=true"
    live = client.put(publish, headers=owner, json=post).json()
    assert client.get(url).content == content
    assert client.get(root + "/articles?section=community").json() == []
    assert client.get(root + "/articles?section=blog&q=Intro").json()[0]["title"] == "Personal"
    assert client.post(root + "/state/" + key + "/unpublish", headers=owner).is_success
    assert client.get(url).status_code == 403
    workspace = client.get(root + "/workspace", headers=owner).json()
    assert workspace["posts"][0]["state"] == "draft"
    assert (
        client.put(publish, headers=owner, json=workspace["posts"][0]).json()["published"][:10]
        == live["published"][:10]
    )


def test_two_writers_cannot_share_drafts(client):
    admin = bearer(make_token("owner@example.com"))
    users = []
    for _ in range(2):
        uid = uuid4()
        u = bearer(make_token(sub=uid))
        users.append(u)
        assert client.post("/publishing/apply", headers=u).is_success
        assert client.post(f"/publishing/writers/{uid}/approved", headers=admin).is_success
    draft = {"title": "Secrets", "description": "", "tags": [], "body": {"type": "doc"}}
    post = client.post("/publishing/draft", headers=users[0], json=draft).json()
    assert client.get("/publishing/workspace", headers=users[1]).json()["posts"] == []
    assert client.put("/publishing/draft/" + post["id"], json=post, headers=users[1]).status_code == 403
    assert client.get("/publishing/workspace", headers=admin).json()["moderation"] == []

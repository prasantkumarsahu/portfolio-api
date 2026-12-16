"""Author access, private working copies and public article snapshots."""

import base64
import json
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from ..auth import AdminUser, CurrentUser, OptionalUser
from ..config import get_settings
from ..models import Article, ArticleView, Asset, Bookmark, Comment, Like, Writer, now
from ..rate_limit import RateLimiter, Rule
from ..security import SameSiteOnly
from .posts import DB

router = APIRouter(prefix="/publishing", tags=["publishing"], dependencies=[SameSiteOnly])
uploads = RateLimiter([Rule(30, 3600)])


def require(condition, message="Access denied.", code=403):
    if not condition:
        raise HTTPException(code, message)


def save(db):
    try:
        db.commit()
    except (StaleDataError, IntegrityError) as err:
        db.rollback()
        raise HTTPException(409, "Changed elsewhere. Reload before continuing.") from err


def access(user, db):
    if user.is_admin:
        return "admin"
    writer = db.get(Writer, user.id, with_for_update=True)
    return writer.status if writer else "none"


def writing(user, db):
    require(access(user, db) in ("approved", "admin"), "Author approval required.")


def own(db, user, key):
    writing(user, db)
    post = db.get(Article, key, with_for_update=True)
    require(post and post.owner == user.id)
    return post


def visible(db, key):
    post = db.get(Article, key)
    require(post and post.state == "published", "Article not found.", 404)
    return post


def summary(p, private=False):
    data = p.draft if private else p.live
    return dict(
        id=p.id,
        author=p.author,
        owner=p.owner,
        section=p.section,
        published=p.published,
        updated=p.updated,
        **{k: v for k, v in data.items() if k != "body"},
    )


def workspace_post(p):
    return dict(
        **summary(p, True), body=p.draft["body"], version=p.version, state=p.state, changed=p.live != p.draft
    )


@router.get("/workspace")
def workspace(user: CurrentUser, db: DB):
    role = access(user, db)
    result = dict(role=role, posts=[], requests=[], moderation=[])
    if role in ("approved", "admin"):
        result["posts"] = [
            workspace_post(p) for p in db.scalars(select(Article).where(Article.owner == user.id))
        ]
    if user.is_admin:
        result["requests"] = list(db.scalars(select(Writer)))
        result["moderation"] = [
            dict(**summary(p), state=p.state)
            for p in db.scalars(select(Article).where(Article.state.in_(["published", "removed"])))
        ]
    return result


@router.post("/apply")
def apply(user: CurrentUser, db: DB):
    require(access(user, db) in ("none", "rejected"))
    db.merge(Writer(id=user.id, name=user.name, status="pending"))
    save(db)
    return True


@router.post("/writers/{key}/{decision}")
def decide(key: UUID, decision: Literal["approved", "rejected", "revoked"], admin: AdminUser, db: DB):
    writer = db.get(Writer, key, with_for_update=True)
    require(
        writer
        and decision
        in {"pending": ["approved", "rejected"], "approved": ["revoked"], "revoked": ["approved"]}.get(
            writer.status, []
        ),
        "Invalid decision.",
        409,
    )
    writer.status = decision
    save(db)
    return True


BLOCK_TYPES = set(
    [
        "doc",
        "paragraph",
        "text",
        "heading",
        "bulletList",
        "orderedList",
        "listItem",
        "blockquote",
        "horizontalRule",
        "hardBreak",
        "codeBlock",
        "image",
        "callout",
        "fold",
        "table",
        "tableRow",
        "tableHeader",
        "tableCell",
    ]
)
MARK_TYPES = {"bold", "italic", "strike", "underline", "code", "link"}


def nodes(node, depth=0):
    require(
        depth < 50
        and isinstance(node, dict)
        and isinstance(node.get("type"), str)
        and node["type"] in BLOCK_TYPES
        and isinstance(node.get("marks", []), list)
        and all(
            isinstance(mark, dict)
            and isinstance(mark.get("type"), str)
            and mark["type"] in MARK_TYPES
            and isinstance(mark.get("attrs", {}), dict)
            for mark in node.get("marks", [])
        )
        and isinstance(node.get("content", []), list)
        and isinstance(node.get("attrs", {}), dict)
        and isinstance(node.get("text", ""), str),
        "Invalid editor content.",
        422,
    )
    attrs = node.get("attrs", {})
    for key in ("src", "alt", "label", "language"):
        require(attrs.get(key) is None or isinstance(attrs[key], str), "Invalid block attribute.", 422)
    yield node
    for child in node.get("content", []):
        yield from nodes(child, depth + 1)


class Draft(BaseModel):
    title: str = Field(max_length=180)
    description: str = Field(max_length=500)
    tags: list[str] = Field(max_length=12)
    body: dict
    version: int = 0


def snapshot(data, db, article_id=None):
    require(
        data.body.get("type") == "doc"
        and len(json.dumps(data.body)) < 1000000
        and all(len(tag) <= 40 for tag in data.tags),
        "Check article size and tags.",
        422,
    )
    blocks = list(nodes(data.body))
    images = {n.get("attrs", {}).get("src") for n in blocks if n["type"] == "image"}
    if images:
        available = {str(key) for key in db.scalars(select(Asset.id).where(Asset.article == article_id))}
        require(images <= available, "Upload images directly to this article.", 422)
    words = " ".join(n.get("text", "") for n in blocks)
    return dict(**data.model_dump(exclude={"version"}), words=len(words.split())), words


@router.post("/draft")
def create(data: Draft, user: CurrentUser, db: DB):
    writing(user, db)
    draft, _ = snapshot(data, db)
    post = Article(
        owner=user.id, author=user.name, section="blog" if user.is_admin else "community", draft=draft
    )
    db.add(post)
    save(db)
    return workspace_post(post)


@router.put("/draft/{key}")
def edit(key: str, data: Draft, user: CurrentUser, db: DB, publish: bool = False):
    post = own(db, user, key)
    require(data.version == post.version, "Draft changed elsewhere. Reload before saving.", 409)
    post.draft, words = snapshot(data, db, key)
    if publish:
        require(post.state != "removed", "Only the admin can restore this article.")
        require(data.title.strip() and words.strip(), "Add a title and article text.", 422)
        post.live = post.draft
        post.state = "published"
        post.published = post.published or now()
        post.updated = now()
        post.search_text = " ".join([data.title, data.description, *data.tags, words])
    save(db)
    return workspace_post(post)


@router.post("/state/{key}/{action}")
def transition(key: str, action: Literal["unpublish", "remove", "restore"], user: CurrentUser, db: DB):
    if action == "unpublish":
        post = own(db, user, key)
    else:
        require(user.is_admin)
        post = db.get(Article, key, with_for_update=True)
    expected, target = {
        "unpublish": ("published", "draft"),
        "remove": ("published", "removed"),
        "restore": ("removed", "published"),
    }[action]
    require(post and post.state == expected, "Article state changed.", 409)
    post.state = target
    save(db)
    return True


@router.get("/articles")
def articles(
    db: DB,
    section: Literal["blog", "community"] | None = None,
    q: str = Query("", max_length=150),
    author: UUID | None = None,
):
    stmt = select(Article).where(Article.state == "published")
    if section:
        stmt = stmt.where(Article.section == section)
    if author:
        stmt = stmt.where(Article.owner == author)
    if q.strip():
        if db.get_bind().dialect.name == "postgresql":
            stmt = stmt.where(
                text("to_tsvector('simple',search_text) @@ plainto_tsquery('simple',:query)").bindparams(
                    query=q
                )
            )
        else:
            stmt = stmt.where(Article.search_text.icontains(q, autoescape=True))
    return [summary(p) for p in db.scalars(stmt.order_by(Article.published.desc()))]


@router.get("/articles/{key}")
def article(key: str, db: DB):
    p = visible(db, key)
    return dict(**summary(p), body=p.live["body"])


@router.get("/bookmarks")
def saved(user: CurrentUser, db: DB):
    return [
        summary(p)
        for p in db.scalars(
            select(Article)
            .join(Bookmark, Bookmark.article == Article.id)
            .where(Bookmark.reader == user.id, Article.state == "published")
            .order_by(Bookmark.created_at.desc())
        )
    ]


@router.put("/bookmarks/{key}")
def bookmark(key: str, user: CurrentUser, db: DB, enabled: bool):
    visible(db, key)
    if enabled:
        db.merge(Bookmark(article=key, reader=user.id))
    else:
        db.execute(delete(Bookmark).where(Bookmark.article == key, Bookmark.reader == user.id))
    save(db)
    return enabled


@router.post("/views/{key}/{visit}")
def view(key: str, visit: UUID, user: OptionalUser, db: DB):
    p = visible(db, key)
    if not user or user.id != p.owner:
        db.add(ArticleView(article=key, visit=visit))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    return True


@router.get("/stats")
def stats(user: CurrentUser, db: DB, start: date, end: date):
    writing(user, db)
    require(
        0 <= (end - start).days <= 730 and end <= now().date(), "Select up to two years through today.", 422
    )
    stmt = select(Article)
    if not user.is_admin:
        stmt = stmt.where(Article.owner == user.id)
    totals = {
        p.id: dict(
            title=p.draft["title"] if p.owner == user.id else p.live["title"],
            views=0,
            likes=0,
            comments=0,
            bookmarks=0,
        )
        for p in db.scalars(stmt)
        if p.owner == user.id or p.live
    }
    daily = {}
    for name, model, key in [
        ("views", ArticleView, ArticleView.article),
        ("likes", Like, Like.post_slug),
        ("comments", Comment, Comment.post_slug),
        ("bookmarks", Bookmark, Bookmark.article),
    ]:
        day = func.date(model.created_at)
        rows = db.execute(
            select(key, day, func.count())
            .where(key.in_(totals.keys()), day >= start, day <= end)
            .group_by(key, day)
        )
        for article_id, d, count in rows:
            totals[article_id][name] += count
            bucket = daily.setdefault(str(d), {})
            bucket[name] = bucket.get(name, 0) + count
    overview = {}
    if user.is_admin:
        overview["active"] = db.scalar(
            select(func.count(func.distinct(Article.owner))).where(
                Article.published >= now() - timedelta(days=30)
            )
        )
        if db.get_bind().dialect.name == "postgresql":
            overview["registered"] = db.scalar(text("SELECT count(*) FROM auth.users"))
    return dict(overview=overview, daily=daily, articles=totals)


def storage(asset, content=None):
    config = get_settings()
    key = config.supabase_service_role_key
    require(key and config.supabase_url, "Blog image storage is not configured.", 503)
    url = f"{config.supabase_url.rstrip('/')}/storage/v1/object/blog-images/{asset.id}"
    try:
        response = httpx.request(
            "POST" if content else "GET",
            url,
            content=content,
            headers={"Authorization": f"Bearer {key}", "apikey": key, "Content-Type": asset.mime},
            timeout=15,
        )
        response.raise_for_status()
        return response.content
    except httpx.HTTPError as err:
        raise HTTPException(502, "Image storage unavailable.") from err


class Upload(BaseModel):
    data: str = Field(max_length=4000000)


@router.post("/images/{key}")
def upload(key: str, data: Upload, user: CurrentUser, db: DB):
    own(db, user, key)
    uploads.enforce(str(user.id))
    try:
        raw = base64.b64decode(data.data, validate=True)
    except ValueError as err:
        raise HTTPException(422, "Invalid image.") from err
    mime = (
        "image/png"
        if raw.startswith(b"\x89PNG\r\n\x1a\n")
        else "image/jpeg"
        if raw.startswith(b"\xff\xd8\xff")
        else None
    )
    require(mime, "Choose a PNG or JPEG.", 422)
    asset = Asset(article=key, mime=mime)
    db.add(asset)
    db.flush()
    if get_settings().supabase_service_role_key:
        storage(asset, raw)
    else:
        asset.content = raw
    save(db)
    return asset.id


@router.get("/images/{key}")
def image(key: UUID, user: OptionalUser, db: DB):
    asset = db.get(Asset, key)
    require(asset, "Image not found.", 404)
    post = db.get(Article, asset.article)
    public = post.state == "published" and any(
        n["type"] == "image" and n.get("attrs", {}).get("src") == str(key) for n in nodes(post.live["body"])
    )
    if not public:
        require(user and user.id == post.owner)
        writing(user, db)
    return Response(
        asset.content if asset.content is not None else storage(asset),
        media_type=asset.mime,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )

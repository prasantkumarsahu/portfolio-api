"""Comments and likes for published articles and legacy slugs."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BaseModel, StringConstraints
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import CurrentUser, OptionalUser
from ..db import get_session
from ..models import Article, Comment, Like
from ..rate_limit import RateLimiter, Rule
from ..security import SameSiteOnly

router = APIRouter(prefix="/posts", tags=["posts"])
comments_router = APIRouter(prefix="/comments", tags=["posts"])

Slug = Annotated[str, Path(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=100)]
DB = Annotated[Session, Depends(get_session)]

comment_limiter = RateLimiter([Rule(5, 60), Rule(30, 24 * 3600)])


def published(slug: Slug, session: DB):
    if slug.startswith("article-"):
        post = session.get(Article, slug)
        if not post or post.state != "published":
            raise HTTPException(404, "Article not found.")


router.dependencies.append(Depends(published))


class CommentIn(BaseModel):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class CommentOut(BaseModel):
    id: uuid.UUID
    author_name: str
    author_avatar: str | None
    body: str
    created_at: datetime
    mine: bool = False


class Likes(BaseModel):
    count: int
    liked: bool


def to_out(comment: Comment, viewer: uuid.UUID | None) -> CommentOut:
    out = CommentOut.model_validate(comment, from_attributes=True)
    out.mine = viewer == comment.user_id
    return out


@router.get("/{slug}/comments")
def list_comments(slug: Slug, user: OptionalUser, session: DB) -> list[CommentOut]:
    rows = session.scalars(
        select(Comment).where(Comment.post_slug == slug).order_by(Comment.created_at).limit(500)
    ).all()
    return [to_out(c, user.id if user else None) for c in rows]


@router.post("/{slug}/comments", status_code=status.HTTP_201_CREATED, dependencies=[SameSiteOnly])
def add_comment(slug: Slug, payload: CommentIn, user: CurrentUser, session: DB) -> CommentOut:
    comment_limiter.enforce(str(user.id))
    comment = Comment(
        post_slug=slug, user_id=user.id, author_name=user.name, author_avatar=user.avatar, body=payload.body
    )
    session.add(comment)
    session.commit()
    return to_out(comment, user.id)


@comments_router.delete("/{comment_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[SameSiteOnly])
def delete_comment(comment_id: uuid.UUID, user: CurrentUser, session: DB):
    comment = session.get(Comment, comment_id)
    if comment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Comment not found.")
    if comment.user_id != user.id and not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only delete your own comments.")
    session.delete(comment)
    session.commit()


def likes_of(slug: str, user: OptionalUser, session: Session) -> Likes:
    count = session.scalar(select(func.count()).select_from(Like).where(Like.post_slug == slug)) or 0
    liked = (
        bool(user)
        and session.scalar(
            select(func.count()).select_from(Like).where(Like.post_slug == slug, Like.user_id == user.id)
        )
        > 0
    )
    return Likes(count=count, liked=liked)


@router.get("/{slug}/likes")
def get_likes(slug: Slug, user: OptionalUser, session: DB) -> Likes:
    return likes_of(slug, user, session)


@router.put("/{slug}/like", dependencies=[SameSiteOnly])
def like(slug: Slug, user: CurrentUser, session: DB) -> Likes:
    if not session.scalar(select(Like.id).where(Like.post_slug == slug, Like.user_id == user.id)):
        session.add(Like(post_slug=slug, user_id=user.id))
        try:
            session.commit()
        except IntegrityError:  # liked twice at once: already liked
            session.rollback()
    return likes_of(slug, user, session)


@router.delete("/{slug}/like", dependencies=[SameSiteOnly])
def unlike(slug: Slug, user: CurrentUser, session: DB) -> Likes:
    session.execute(delete(Like).where(Like.post_slug == slug, Like.user_id == user.id))
    session.commit()
    return likes_of(slug, user, session)

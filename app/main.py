"""API for prasantkumarsahu.com, served at api.prasantkumarsahu.com."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .auth import CurrentUser
from .config import get_settings
from .routers import chat, contact, posts, publishing

logging.basicConfig(level=logging.INFO)

settings = get_settings()

app = FastAPI(
    title="Portfolio API",
    summary="Chat, comments, likes, contact form and saved chat history for prasantkumarsahu.com",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_origin_regex=settings.allowed_origin_regex,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Retry-After"],
    max_age=600,
)

app.include_router(chat.router)
app.include_router(publishing.router)
app.include_router(posts.router)
app.include_router(posts.comments_router)
app.include_router(contact.router)


@app.get("/", include_in_schema=False)
def root():
    return {"name": "portfolio-api", "docs": "/docs"}


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/me")
def me(user: CurrentUser):
    """Who the token belongs to, and whether they can open the inbox."""
    return {
        "id": str(user.id),
        "email": user.email,
        "name": user.name,
        "avatar": user.avatar,
        "is_admin": user.is_admin,
    }

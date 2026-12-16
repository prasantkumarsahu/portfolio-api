import re
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from .config import Settings, get_settings


def origin_allowed(origin: str, settings: Settings) -> bool:
    return origin in settings.allowed_origins or bool(re.fullmatch(settings.allowed_origin_regex, origin))


def same_site_only(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """Refuses writes from other websites. Browsers always send Origin on POST, PUT and
    DELETE; requests without one (curl, server code) still need a token where it matters."""
    origin = request.headers.get("origin")
    if origin and not origin_allowed(origin, settings):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Forbidden.")


SameSiteOnly = Depends(same_site_only)

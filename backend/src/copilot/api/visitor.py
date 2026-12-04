"""A signed browser cookie. The id is the owner of that browser's chats."""

from __future__ import annotations

import hashlib
import hmac
from uuid import UUID, uuid4

from fastapi import Request, Response

COOKIE_NAME = "copilot_visitor"
HEADER_NAME = "x-copilot-visitor"
_MAX_AGE = 60 * 60 * 24 * 365
_TEST_SECRET = "test-visitor-secret"


def sign_visitor(visitor_id: str, secret: str) -> str:
    digest = hmac.new(secret.encode(), visitor_id.encode(), hashlib.sha256).hexdigest()
    return f"{visitor_id}.{digest}"


def read_visitor(token: str | None, secret: str) -> str | None:
    """Return the id when the signature matches. A forged cookie reads as missing."""
    if not token or "." not in token:
        return None
    visitor_id, digest = token.split(".", 1)
    try:
        UUID(visitor_id)
    except ValueError:
        return None
    expected = hmac.new(secret.encode(), visitor_id.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(digest, expected):
        return None
    return visitor_id


def issue_visitor(secret: str) -> tuple[str, str]:
    visitor_id = str(uuid4())
    return visitor_id, sign_visitor(visitor_id, secret)


def attach_visitor_cookie(response: Response, token: str, *, secure: bool) -> None:
    # The live page and the API are different sites. Lax cookies stay behind.
    # None requires Secure, so local http keeps Lax.
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=_MAX_AGE,
        httponly=True,
        samesite="none" if secure else "lax",
        secure=secure,
        path="/",
    )


def cookie_secret(request: Request) -> str:
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        return _TEST_SECRET
    value = getattr(settings, "visitor_cookie_secret", None)
    if hasattr(value, "get_secret_value"):
        value = value.get_secret_value()
    text = str(value or "").strip()
    if not text:
        raise RuntimeError("visitor cookie secret is missing")
    return text


def install_visitor_middleware(app) -> None:
    @app.middleware("http")
    async def resolve_visitor(request: Request, call_next):
        if not request.url.path.startswith("/api/conversations"):
            return await call_next(request)
        secret = cookie_secret(request)
        presented = request.cookies.get(COOKIE_NAME) or request.headers.get(HEADER_NAME)
        visitor_id = read_visitor(presented, secret)
        minted = None
        if visitor_id is None:
            visitor_id, minted = issue_visitor(secret)
        request.state.visitor_id = visitor_id
        response = await call_next(request)
        if minted is not None:
            attach_visitor_cookie(response, minted, secure=request.url.scheme == "https")
            response.headers[HEADER_NAME] = minted
        return response

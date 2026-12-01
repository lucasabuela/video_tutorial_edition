"""Rejects browser requests sent by other websites or local services."""

from collections.abc import Collection

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class OriginCheckMiddleware:
    """Rejects requests whose `Origin` is not allowed, without reading their body.

    CORS is not enough: it controls what browsers allow, but does not make the
    API reject a request. Browsers set `Origin` and pages cannot change it.
    Other clients, such as curl, can leave it out or fake it: only
    authentication can stop them.
    """

    def __init__(self, app: ASGIApp, allowed_origins: Collection[str]) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            origins = Headers(scope=scope).getlist("origin")
            if not self.allowed_origins.issuperset(origins):
                response = JSONResponse({"code": "origin_not_allowed"}, status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

"""Защита локального API от чужих веб-страниц (CSRF, CSWSH, DNS rebinding)."""

from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class LocalOnlyGuard:
    """Пропускает только известные Host и, если браузер прислал Origin, известные Origin.

    CORS не распространяется на WebSocket и «простые» POST-запросы, поэтому проверка
    выполняется на сервере. Клиенты без Origin (curl, скрипты) не затрагиваются.
    """

    def __init__(self, app: ASGIApp, *, hosts: list[str], origins: list[str]) -> None:
        self.app = app
        self.hosts = {host.lower() for host in hosts}
        self.origins = set(origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or self._allowed(Headers(scope=scope)):
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            await PlainTextResponse("Forbidden", status_code=403)(scope, receive, send)

    def _allowed(self, headers: Headers) -> bool:
        host = headers.get("host", "")
        if urlsplit(f"//{host}").hostname not in self.hosts:
            return False
        origin = headers.get("origin")
        return origin is None or origin in self.origins or urlsplit(origin).netloc == host

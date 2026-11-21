"""Keep private application responses out of browser and intermediary caches."""
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class PrivateResponseHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_private(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # Public profile pages (`/@handle`) set their own short public
                # cache; everything else is private and never stored.
                public = scope.get("path", "").startswith("/@") and headers.get(
                    "Cache-Control", "").startswith("public")
                if not public:
                    headers["Cache-Control"] = "no-store, private"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Frame-Options"] = "DENY"
            await send(message)

        await self.app(scope, receive, send_private)

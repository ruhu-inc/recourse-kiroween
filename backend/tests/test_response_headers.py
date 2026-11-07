"""Private success, error and permission-hiding responses cannot be cached."""
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.responses import JSONResponse, StreamingResponse

from app.core.response_headers import PrivateResponseHeaders


@pytest.mark.parametrize("status", [200, 202, 401, 404, 409, 412, 422, 503])
async def test_response_headers_override_cacheable_routes_and_preserve_status(status):
    app = FastAPI()
    app.add_middleware(PrivateResponseHeaders)

    @app.get("/v1/example")
    async def route():
        return JSONResponse({"safe": True}, status_code=status, headers={
            "Cache-Control": "public, max-age=600", "ETag": '"revision"',
        })

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/v1/example")
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store, private"
    assert response.headers["ETag"] == '"revision"'
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.json() == {"safe": True}


async def test_streaming_body_is_not_buffered_or_rewritten():
    app = FastAPI()
    app.add_middleware(PrivateResponseHeaders)

    @app.get("/v1/download")
    async def download():
        async def body():
            yield b"first"
            yield b"second"
        return StreamingResponse(body(), media_type="application/octet-stream")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/v1/download")
    assert response.content == b"firstsecond"
    assert response.headers["Cache-Control"] == "no-store, private"

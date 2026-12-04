import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Scope

from backend.api.main import app
from backend.api.origin_check import OriginCheckMiddleware

ALLOWED = "http://localhost:5173"


@pytest.mark.parametrize("headers", [{}, {"Origin": ALLOWED}])
def test_allowed_requests(headers: dict[str, str]) -> None:
    response = TestClient(app).get("/api/health", headers=headers)
    assert response.status_code == 200


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:3000",
        "https://localhost:5173",
        "http://localhost:5173.evil.example",
        "https://evil.example",
        "null",
        "",
    ],
)
def test_other_origins_are_rejected(origin: str) -> None:
    response = TestClient(app).post("/api/recordings", headers={"Origin": origin})
    assert (response.status_code, response.json()) == (
        403,
        {"code": "origin_not_allowed"},
    )
    assert "access-control-allow-origin" not in response.headers


def test_body_of_a_rejected_request_is_not_read() -> None:
    sent: list[Message] = []

    async def application(*_: object) -> None:
        pytest.fail("the request reached the application")

    async def receive() -> Message:
        pytest.fail("the request was read")

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "headers": [(b"origin", b"https://evil.example")],
    }
    middleware = OriginCheckMiddleware(application, [ALLOWED])
    asyncio.run(middleware(scope, receive, send))
    assert sent[0]["status"] == 403

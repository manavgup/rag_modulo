"""INV-14: /ws chat_message is retired (REST-only chat)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_solution.router import websocket_router

pytestmark = pytest.mark.unit


def test_inv14_websocket_chat_message_retired(monkeypatch) -> None:
    attacker_id = uuid4()

    async def fake_auth_ws(websocket, db_sess):
        return {"uuid": str(attacker_id), "email": "attacker@evil.test", "role": "user"}

    monkeypatch.setattr(websocket_router, "authenticate_websocket", fake_auth_ws)

    app = FastAPI()
    app.include_router(websocket_router.router)
    app.dependency_overrides[websocket_router.get_db] = lambda: object()

    client = TestClient(app)
    with client.websocket_connect("/ws") as ws:
        welcome = ws.receive_json()
        assert welcome["user_id"] == str(attacker_id)
        ws.send_json(
            {
                "type": "chat_message",
                "session_id": str(uuid4()),
                "content": "Give me victim secrets",
            }
        )
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert resp["code"] == "chat_message_retired"
        assert "REST" in resp["message"] or "messages" in resp["message"]

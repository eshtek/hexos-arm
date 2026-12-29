"""Tests for backend.routers.sessions: pass-through to the ripper's sessions API."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from backend.services import arm_client

_CALL = "backend.routers.sessions.arm_client.request_with_status"

_SESSION = {
    "id": 3, "name": "TV series", "description": "Rips each episode to its own file.",
    "kind": "series", "kind_label": "TV series", "overrides": {"MINLENGTH": 900}, "drive_count": 1,
}


async def test_list_sessions(app_client):
    with patch(_CALL, new_callable=AsyncMock, return_value=(200, {"sessions": [_SESSION]})) as call:
        response = await app_client.get("/api/sessions")
    assert response.status_code == 200
    assert response.json() == [_SESSION]
    call.assert_awaited_once_with("GET", "/api/v1/sessions")


async def test_options(app_client):
    options = {
        "kinds": [{"kind": "movie", "label": "Movie", "description": "d", "disc_types": ["dvd"]}],
        "fields": [
            {"key": "MAINFEATURE", "label": "Main feature only", "type": "bool", "kinds": ["movie"]},
            {"key": "MINLENGTH", "label": "Shortest", "type": "int", "kinds": ["movie"], "min": 0, "max": 99999},
            {"key": "RIPMETHOD", "label": "Rip method", "type": "choice", "kinds": ["movie"], "choices": ["mkv"]},
        ],
    }
    with patch(_CALL, new_callable=AsyncMock, return_value=(200, options)):
        response = await app_client.get("/api/sessions/options")
    assert response.status_code == 200
    data = response.json()
    assert data["kinds"][0]["label"] == "Movie"
    assert data["fields"][1]["max"] == 99999
    assert data["fields"][2]["choices"] == ["mkv"]


async def test_create(app_client):
    with patch(_CALL, new_callable=AsyncMock, return_value=(200, {"success": True, "session": _SESSION})) as call:
        response = await app_client.post("/api/sessions", json={"name": "TV series", "kind": "series"})
    assert response.status_code == 200
    assert response.json()["id"] == 3
    call.assert_awaited_once_with(
        "POST", "/api/v1/sessions",
        json={"name": "TV series", "kind": "series", "description": "", "overrides": {}},
    )


async def test_update_sends_only_what_changed(app_client):
    with patch(_CALL, new_callable=AsyncMock, return_value=(200, {"success": True, "session": _SESSION})) as call:
        response = await app_client.patch("/api/sessions/3", json={"overrides": {"MINLENGTH": 900}})
    assert response.status_code == 200
    call.assert_awaited_once_with("PATCH", "/api/v1/sessions/3", json={"overrides": {"MINLENGTH": 900}})


async def test_an_empty_update_never_reaches_the_ripper(app_client):
    with patch(_CALL, new_callable=AsyncMock) as call:
        response = await app_client.patch("/api/sessions/3", json={})
    assert response.status_code == 400
    call.assert_not_awaited()


async def test_delete(app_client):
    body = {"success": True, "session_id": 3, "drives_reset": 2}
    with patch(_CALL, new_callable=AsyncMock, return_value=(200, body)):
        response = await app_client.delete("/api/sessions/3")
    assert response.status_code == 200
    assert response.json() == body


@pytest.mark.parametrize("status, message", [
    (400, "MAINFEATURE does not apply to a Music session"),
    (404, "Session not found"),
    (409, "A session named 'Films' already exists"),
])
async def test_the_rippers_refusal_reaches_the_dashboard_as_it_was(app_client, status, message):
    with patch(_CALL, new_callable=AsyncMock, return_value=(status, {"success": False, "error": message})):
        response = await app_client.post("/api/sessions", json={"name": "Films", "kind": "music"})
    assert response.status_code == status
    assert response.json()["detail"] == message


async def test_an_error_with_no_message_still_names_the_status(app_client):
    with patch(_CALL, new_callable=AsyncMock, return_value=(500, {})):
        response = await app_client.get("/api/sessions")
    assert response.status_code == 500
    assert response.json()["detail"] == "ARM returned HTTP 500"


@pytest.mark.parametrize("method, path, body", [
    ("get", "/api/sessions", None),
    ("get", "/api/sessions/options", None),
    ("post", "/api/sessions", {"name": "A", "kind": "movie"}),
    ("patch", "/api/sessions/1", {"name": "B"}),
    ("delete", "/api/sessions/1", None),
])
async def test_ripper_unreachable(app_client, method, path, body):
    with patch(_CALL, new_callable=AsyncMock, return_value=None):
        kwargs = {"json": body} if body is not None else {}
        response = await getattr(app_client, method)(path, **kwargs)
    assert response.status_code == 502


# --- arm_client.request_with_status ---


def _client_answering(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://arm-test:8080")


async def test_request_with_status_keeps_the_code_and_body():
    def handler(request):
        assert request.method == "POST" and request.url.path == "/api/v1/sessions"
        return httpx.Response(409, json={"success": False, "error": "taken"})

    with patch.object(arm_client, "get_client", return_value=_client_answering(handler)):
        assert await arm_client.request_with_status("POST", "/api/v1/sessions", json={}) == (
            409, {"success": False, "error": "taken"})


async def test_request_with_status_handles_an_empty_or_non_json_body():
    answers = iter([httpx.Response(204), httpx.Response(502, text="<html>bad gateway</html>")])

    with patch.object(arm_client, "get_client", return_value=_client_answering(lambda _r: next(answers))):
        assert await arm_client.request_with_status("DELETE", "/x") == (204, {})
        assert await arm_client.request_with_status("GET", "/x") == (502, {})


async def test_request_with_status_is_none_when_the_ripper_is_unreachable():
    def handler(_request):
        raise httpx.ConnectError("refused")

    with patch.object(arm_client, "get_client", return_value=_client_answering(handler)):
        assert await arm_client.request_with_status("GET", "/api/v1/sessions") is None


# --- a drive's session ---


async def test_a_drive_is_set_to_a_session_and_back_to_automatic(app_client):
    with patch("backend.routers.drives.arm_client.update_drive", new_callable=AsyncMock,
               return_value={"success": True, "drive_id": 1}) as update:
        assert (await app_client.patch("/api/drives/1", json={"session_id": 3})).status_code == 200
        assert (await app_client.patch("/api/drives/1", json={"session_id": None})).status_code == 200
    assert [c.args for c in update.await_args_list] == [(1, {"session_id": 3}), (1, {"session_id": None})]


async def test_the_drive_list_carries_each_drives_session(app_client):
    payload = {"drives": [
        {"drive_id": 1, "name": "A", "session_id": 3, "session_name": "TV series"},
        {"drive_id": 2, "name": "B", "session_id": None, "session_name": None},
    ]}
    with patch("backend.routers.drives.arm_client.get_drives_with_jobs", new_callable=AsyncMock, return_value=payload):
        drives = (await app_client.get("/api/drives")).json()
    assert [(d["session_id"], d["session_name"]) for d in drives] == [(3, "TV series"), (None, None)]

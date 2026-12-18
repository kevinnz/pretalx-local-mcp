from __future__ import annotations

import json

import httpx
import pytest
import respx

from pretalx_mcp.config import Settings
from pretalx_mcp.pretalx_client import PretalxClient
from pretalx_mcp.tools.write import register_write_tools
from tests._tooling import BASE_URL, ToolRegistry


def _settings(*, read_only: bool) -> Settings:
    return Settings(base_url=BASE_URL, default_event="demo", read_only=read_only, _env_file=None)


@pytest.fixture
async def write_tools() -> dict[str, object]:
    settings = _settings(read_only=False)
    registry = ToolRegistry()
    client = PretalxClient(settings)
    register_write_tools(registry, client, settings)
    try:
        yield registry.tools
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_write_tools_refuse_in_read_only_mode(respx_mock: respx.MockRouter) -> None:
    settings = _settings(read_only=True)
    registry = ToolRegistry()
    client = PretalxClient(settings)
    register_write_tools(registry, client, settings)
    try:
        with pytest.raises(RuntimeError, match="read-only"):
            await registry.tools["pretalx_create_submission"](title="A talk", submission_type=1)
        with pytest.raises(RuntimeError, match="read-only"):
            await client.post("/api/events/demo/submissions/", json={})
    finally:
        await client.aclose()
    assert not respx_mock.calls


@pytest.mark.asyncio
async def test_create_submission_posts_only_given_fields(
    respx_mock: respx.MockRouter,
    write_tools: dict[str, object],
) -> None:
    route = respx_mock.post(f"{BASE_URL}/api/events/demo/submissions/").mock(
        return_value=httpx.Response(
            200, json={"code": "NEW123", "title": "A talk", "state": "submitted", "track": 9}
        )
    )

    result = await write_tools["pretalx_create_submission"](
        title=" A talk ", submission_type=7521, track=9, internal_notes="placeholder"
    )

    assert json.loads(route.calls.last.request.content) == {
        "title": "A talk",
        "submission_type": 7521,
        "track": 9,
        "internal_notes": "placeholder",
    }
    assert result["submission"]["code"] == "NEW123"
    assert result["submission"]["state"] == "submitted"


@pytest.mark.asyncio
async def test_accept_then_schedule_patches_the_wip_slot(
    respx_mock: respx.MockRouter,
    write_tools: dict[str, object],
) -> None:
    accept = respx_mock.post(f"{BASE_URL}/api/events/demo/submissions/NEW123/accept/").mock(
        return_value=httpx.Response(200, json={"code": "NEW123", "state": "accepted"})
    )
    respx_mock.get(f"{BASE_URL}/api/events/demo/schedules/wip/").mock(
        return_value=httpx.Response(200, json={"id": 77, "version": None})
    )
    slots = respx_mock.get(f"{BASE_URL}/api/events/demo/slots/").mock(
        return_value=httpx.Response(200, json={"count": 1, "next": None, "results": [{"id": 5}]})
    )
    patch = respx_mock.patch(f"{BASE_URL}/api/events/demo/slots/5/").mock(
        return_value=httpx.Response(200, json={"id": 5, "room": 2, "start": "S", "end": "E"})
    )

    accepted = await write_tools["pretalx_accept_submission"](submission_code="NEW123")
    placed = await write_tools["pretalx_schedule_submission"](
        submission_code="NEW123",
        room=2,
        start="2027-03-04T13:50:00+01:00",
        end="2027-03-04T14:15:00+01:00",
    )

    assert accept.called
    assert accepted["submission"]["state"] == "accepted"
    assert slots.calls.last.request.url.params["schedule"] == "77"
    assert json.loads(patch.calls.last.request.content) == {
        "room": 2,
        "start": "2027-03-04T13:50:00+01:00",
        "end": "2027-03-04T14:15:00+01:00",
    }
    assert placed["slot"]["id"] == 5


@pytest.mark.asyncio
async def test_schedule_without_slot_asks_to_accept_first(
    respx_mock: respx.MockRouter,
    write_tools: dict[str, object],
) -> None:
    respx_mock.get(f"{BASE_URL}/api/events/demo/schedules/wip/").mock(
        return_value=httpx.Response(200, json={"id": 77, "version": None})
    )
    respx_mock.get(f"{BASE_URL}/api/events/demo/slots/").mock(
        return_value=httpx.Response(200, json={"count": 0, "next": None, "results": []})
    )

    with pytest.raises(ValueError, match="Accept it first"):
        await write_tools["pretalx_schedule_submission"](
            submission_code="NEW123", room=2, start="2027-03-04T13:50:00+01:00"
        )


@pytest.mark.asyncio
async def test_validation_errors_from_pretalx_are_shown(
    respx_mock: respx.MockRouter,
    write_tools: dict[str, object],
) -> None:
    respx_mock.post(f"{BASE_URL}/api/events/demo/submissions/").mock(
        return_value=httpx.Response(400, json={"submission_type": ["Invalid pk"]})
    )

    with pytest.raises(Exception, match="Invalid pk"):
        await write_tools["pretalx_create_submission"](title="A talk", submission_type=1)

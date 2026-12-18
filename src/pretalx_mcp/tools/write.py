"""Write MCP tools. Every tool here is refused while PRETALX_READ_ONLY is true."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pretalx_mcp.safety import require_write_enabled

if TYPE_CHECKING:
    from fastmcp import FastMCP

    from pretalx_mcp.config import Settings
    from pretalx_mcp.pretalx_client import PretalxClient


def register_write_tools(mcp: FastMCP, client: PretalxClient, settings: Settings) -> None:
    """Register tools that change data in pretalx."""

    @mcp.tool(name="pretalx_create_submission")
    async def pretalx_create_submission(
        title: str,
        submission_type: int,
        track: int | None = None,
        abstract: str | None = None,
        description: str | None = None,
        duration: int | None = None,
        internal_notes: str | None = None,
        notes: str | None = None,
        do_not_record: bool | None = None,
        event: str | None = None,
    ) -> dict[str, Any]:
        """Create a session.

        It starts in state "submitted", without speakers, and sends no email.
        """

        require_write_enabled(settings)
        event_slug = _resolve_event_slug(event, settings)
        cleaned_title = title.strip()
        if not cleaned_title:
            msg = "title must not be empty."
            raise ValueError(msg)

        body: dict[str, Any] = {"title": cleaned_title, "submission_type": submission_type}
        optional = {
            "track": track,
            "abstract": abstract,
            "description": description,
            "duration": duration,
            "internal_notes": internal_notes,
            "notes": notes,
            "do_not_record": do_not_record,
        }
        body.update({key: value for key, value in optional.items() if value is not None})

        created = await client.post(f"/api/events/{event_slug}/submissions/", json=body)
        return {"event": event_slug, "submission": _compact(created)}

    @mcp.tool(name="pretalx_accept_submission")
    async def pretalx_accept_submission(
        submission_code: str,
        event: str | None = None,
    ) -> dict[str, Any]:
        """Accept a session, so that it gets a slot in the unreleased schedule."""

        require_write_enabled(settings)
        event_slug = _resolve_event_slug(event, settings)
        code = _clean_code(submission_code)
        accepted = await client.post(f"/api/events/{event_slug}/submissions/{code}/accept/")
        return {"event": event_slug, "submission": _compact(accepted)}

    @mcp.tool(name="pretalx_schedule_submission")
    async def pretalx_schedule_submission(
        submission_code: str,
        room: int | None,
        start: str | None,
        end: str | None = None,
        event: str | None = None,
    ) -> dict[str, Any]:
        """Place an accepted session in the unreleased schedule.

        start and end are ISO 8601 date-times with offset, for example
        2027-03-04T13:50:00+01:00. Pass room and start as null to take the
        session off the schedule again. Only the unreleased schedule changes.
        """

        require_write_enabled(settings)
        event_slug = _resolve_event_slug(event, settings)
        code = _clean_code(submission_code)

        # The slots filter "schedule_version" only knows released versions,
        # so look up the id of the unreleased schedule and filter by that.
        wip = await client.get(f"/api/events/{event_slug}/schedules/wip/")
        wip_id = wip.get("id") if isinstance(wip, dict) else None
        if wip_id is None:
            msg = "Could not find the unreleased schedule of this event."
            raise ValueError(msg)
        slots = await client.get_paginated(
            f"/api/events/{event_slug}/slots/",
            params={"submission": code, "schedule": wip_id},
            max_pages=2,
        )
        slot_ids = [item.get("id") for item in slots if item.get("id") is not None]
        if not slot_ids:
            msg = (
                f"Session {code} has no slot in the unreleased schedule. "
                "Accept it first with pretalx_accept_submission."
            )
            raise ValueError(msg)

        body: dict[str, Any] = {"room": room, "start": start}
        if end is not None or start is None:
            body["end"] = end
        updated = await client.patch(f"/api/events/{event_slug}/slots/{slot_ids[0]}/", json=body)
        return {
            "event": event_slug,
            "submission_code": code,
            "slot": updated,
            "other_slot_ids": slot_ids[1:],
        }


def _compact(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    keys = ("code", "title", "state", "submission_type", "track", "duration")
    return {key: payload.get(key) for key in keys if payload.get(key) is not None}


def _clean_code(value: str) -> str:
    code = value.strip()
    if not code or not code.isalnum():
        msg = "submission_code must be a pretalx session code such as ABC123."
        raise ValueError(msg)
    return code


def _resolve_event_slug(event: str | None, settings: Settings) -> str:
    candidate = event if event is not None else settings.default_event
    slug = candidate.strip() if candidate else ""
    if not slug:
        msg = "Event slug is required. Provide 'event' or set PRETALX_DEFAULT_EVENT."
        raise ValueError(msg)
    return slug

from __future__ import annotations

import pytest

from pretalx_mcp.config import Settings
from pretalx_mcp.safety import require_write_enabled


def test_require_write_enabled_raises_in_read_only_mode() -> None:
    settings = Settings(base_url="https://pretalx.com", read_only=True, _env_file=None)

    with pytest.raises(RuntimeError, match="read-only mode"):
        require_write_enabled(settings)


def test_require_write_enabled_allows_when_writes_enabled() -> None:
    settings = Settings(base_url="https://pretalx.com", read_only=False, _env_file=None)

    require_write_enabled(settings)


@pytest.mark.parametrize(("read_only", "expected"), [(True, False), (False, True)])
def test_write_tools_are_only_registered_when_writes_are_enabled(
    monkeypatch: pytest.MonkeyPatch,
    read_only: bool,
    expected: bool,
) -> None:
    import pretalx_mcp.server as server_module
    from pretalx_mcp.pretalx_client import PretalxClient

    registered: list[bool] = []
    monkeypatch.setattr(
        server_module, "register_write_tools", lambda *args: registered.append(True)
    )
    settings = Settings(base_url="https://pretalx.com", read_only=read_only, _env_file=None)

    server_module.create_server(settings, PretalxClient(settings))

    assert bool(registered) is expected

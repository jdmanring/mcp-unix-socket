import asyncio
import json
import os
import stat

import pytest
from mcp.server import Server
from mcp.types import Tool

from mcp_uds import serve_unix


def build_server() -> Server:
    """
    A minimal server with one tool. Registered through add_request_handler
    because the decorator helpers were removed in the 2.x SDK.
    """
    from mcp import types

    server = Server("test-server")

    async def handle_list_tools(_req: object, _params: object) -> types.ListToolsResult:
        # ServerResult is a union alias in the 2.x SDK, so the concrete result
        # type is what a handler returns.
        return types.ListToolsResult(
            tools=[
                Tool(
                    name="echo",
                    description="Returns what it was given",
                    inputSchema={
                        "type": "object",
                        "properties": {"text": {"type": "string"}},
                        "required": ["text"],
                    },
                )
            ]
        )

    server.add_request_handler("tools/list", types.ListToolsRequest, handle_list_tools)
    return server


async def _send(writer: asyncio.StreamWriter, payload: dict) -> None:
    # Newline-delimited JSON-RPC: the framing the specification asks a
    # byte-stream transport to reuse.
    writer.write((json.dumps(payload) + "\n").encode())
    await writer.drain()


async def _recv(reader: asyncio.StreamReader) -> dict:
    line = await asyncio.wait_for(reader.readline(), timeout=10)
    assert line, "server closed the connection without replying"
    return json.loads(line)


@pytest.mark.asyncio
async def test_a_client_can_initialize_and_list_tools_over_the_socket(tmp_path):
    socket_path = str(tmp_path / "test.sock")
    task = asyncio.create_task(serve_unix(build_server(), socket_path, server_name="test-server"))
    for _ in range(100):
        if os.path.exists(socket_path):
            break
        await asyncio.sleep(0.05)
    assert os.path.exists(socket_path), "the socket was never created"

    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        await _send(writer, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "probe", "version": "1"},
            },
        })
        initialized = await _recv(reader)
        assert initialized["id"] == 1
        assert "result" in initialized, initialized

        await _send(writer, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        await _send(writer, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        listed = await _recv(reader)
        assert [t["name"] for t in listed["result"]["tools"]] == ["echo"]

        writer.close()
        await writer.wait_closed()
    finally:
        task.cancel()


@pytest.mark.asyncio
async def test_the_socket_is_not_readable_by_other_users(tmp_path):
    socket_path = str(tmp_path / "perm.sock")
    task = asyncio.create_task(serve_unix(build_server(), socket_path))
    for _ in range(100):
        if os.path.exists(socket_path):
            break
        await asyncio.sleep(0.05)
    try:
        mode = stat.S_IMODE(os.stat(socket_path).st_mode)
        assert mode == 0o600, f"socket mode is {oct(mode)}, expected 0o600"
    finally:
        task.cancel()


@pytest.mark.asyncio
async def test_a_stale_socket_file_does_not_block_startup(tmp_path):
    socket_path = tmp_path / "stale.sock"
    socket_path.write_text("")  # a leftover from a previous process
    task = asyncio.create_task(serve_unix(build_server(), str(socket_path)))
    for _ in range(100):
        if socket_path.exists() and stat.S_ISSOCK(os.stat(socket_path).st_mode):
            break
        await asyncio.sleep(0.05)
    try:
        assert stat.S_ISSOCK(os.stat(socket_path).st_mode), "the stale file was not replaced"
    finally:
        task.cancel()

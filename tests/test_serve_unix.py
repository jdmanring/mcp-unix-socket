# SPDX-License-Identifier: Apache-2.0
import asyncio
import contextlib
import json
import logging
import os
import stat
import sys

import pytest
from mcp.server import Server
from mcp.types import Tool

from mcp_unix_socket import serve_unix

# AF_UNIX does not exist on Windows. The loopback transport that replaces it
# there is covered in test_hardening.py, which runs everywhere.
pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="Unix domain sockets are not available on Windows"
)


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

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)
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
    task = asyncio.create_task(serve_unix(build_server(), socket_path))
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


async def _serve_on(tmp_path, name: str, **kwargs):
    """Start a server and wait for its socket to appear. Returns (task, path)."""
    socket_path = str(tmp_path / name)
    task = asyncio.create_task(serve_unix(build_server(), socket_path, **kwargs))
    for _ in range(100):
        if os.path.exists(socket_path):
            return task, socket_path
        # The server raising is the informative outcome, and polling for a file
        # cannot see it: every failure reads as "never created". On macOS that
        # turned "AF_UNIX path too long" into a blank timeout in 13 tests.
        if task.done():
            task.result()
            raise AssertionError("the server returned without creating a socket")
        await asyncio.sleep(0.05)
    task.cancel()
    raise AssertionError("the socket was never created")


@pytest.mark.asyncio
async def test_a_malformed_line_does_not_end_the_session(tmp_path):
    task, socket_path = await _serve_on(tmp_path, "bad.sock")
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        # Not JSON at all. The read loop must log and carry on rather than
        # tearing down a session over one bad frame.
        writer.write(b"{ this is not json\n")
        await writer.drain()
        await _send(writer, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "probe", "version": "1"}},
        })
        reply = await _recv(reader)
        assert reply["id"] == 1 and "result" in reply, reply
        writer.close()
        await writer.wait_closed()
    finally:
        task.cancel()


@pytest.mark.asyncio
async def test_two_clients_are_served_concurrently(tmp_path):
    task, socket_path = await _serve_on(tmp_path, "multi.sock")

    async def one(client_id: int) -> dict:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        await _send(writer, {
            "jsonrpc": "2.0", "id": client_id, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": f"probe{client_id}", "version": "1"}},
        })
        reply = await _recv(reader)
        writer.close()
        await writer.wait_closed()
        return reply

    try:
        # A socket server that handled one connection at a time would deadlock
        # here rather than fail an assertion.
        first, second = await asyncio.gather(one(1), one(2))
        assert {first["id"], second["id"]} == {1, 2}
        assert "result" in first and "result" in second
    finally:
        task.cancel()


@pytest.mark.asyncio
async def test_cancelling_the_server_is_not_swallowed(tmp_path):
    task, socket_path = await _serve_on(tmp_path, "cancel.sock")
    reader, writer = await asyncio.open_unix_connection(socket_path)
    await _send(writer, {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "probe", "version": "1"}},
    })
    await _recv(reader)

    task.cancel()
    # A handler that caught BaseException without re-raising, or a listener
    # waiting on its handlers to finish, would leave this hanging instead of
    # settling as cancelled. One second, not five: the point is that shutdown
    # does not wait on a client that is idle but still connected.
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=1)
    assert task.cancelled()
    # Settling is not enough on its own. A cleanup path that was skipped
    # entirely would also settle promptly, so check it ran: the socket file is
    # unlinked by the listener and by nothing else.
    assert not os.path.exists(socket_path)
    writer.close()


@pytest.mark.asyncio
async def test_the_library_does_not_configure_logging(tmp_path):
    # A library that calls basicConfig hijacks the host application's logging.
    root = logging.getLogger()
    before = list(root.handlers)
    await _serve_on(tmp_path, "log.sock")
    assert list(root.handlers) == before
    assert logging.getLogger("mcp_unix_socket").propagate is True


@pytest.mark.asyncio
async def test_the_server_can_run_on_an_inherited_listening_socket(tmp_path):
    """
    A service manager binds the socket and hands the listening fd over, so the
    library must serve on a socket it did not create and must leave the path
    alone on shutdown, since the manager owns it.
    """
    import socket

    socket_path = str(tmp_path / "inherited.sock")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(socket_path)
    listener.listen()
    listener.setblocking(False)
    task = asyncio.create_task(serve_unix(build_server(), sock=listener))
    try:
        await asyncio.sleep(0.1)
        reader, writer = await asyncio.open_unix_connection(socket_path)
        await _send(writer, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "t", "version": "0"}},
        })
        reply = await _recv(reader)
        # Identity comes from the Server, which build_server names
        # "test-server". Passing it as an argument to serve_unix is gone:
        # the modern era reads serverInfo from the Server's own fields, so a
        # separately-passed name reached legacy clients and no one else.
        assert reply["result"]["serverInfo"]["name"] == "test-server"
        writer.close()
        await writer.wait_closed()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    # The path belongs to the manager: the library must not have unlinked it.
    assert os.path.exists(socket_path)
    listener.close()


@pytest.mark.asyncio
async def test_serve_unix_refuses_both_or_neither_of_path_and_sock(tmp_path):
    import socket

    with pytest.raises(TypeError):
        await serve_unix(build_server())
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        with pytest.raises(TypeError):
            await serve_unix(build_server(), str(tmp_path / "x.sock"), sock=listener)
    finally:
        listener.close()


@pytest.mark.asyncio
async def test_blank_lines_and_crlf_do_not_count_as_malformed_frames(tmp_path):
    """
    A bare newline is not a frame and must not advance the malformed-frame
    counter; twenty of them would otherwise end the session before the first
    real message. CRLF is a frame with a trailing \\r that json ignores.
    """
    task, socket_path = await _serve_on(tmp_path, "blank.sock")
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        writer.write(b"\n" * 20 + b"   \n")
        await writer.drain()
        payload = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "probe", "version": "1"}},
        })
        writer.write((payload + "\r\n").encode())
        await writer.drain()
        reply = await _recv(reader)
        assert reply["id"] == 1 and "result" in reply, reply
        writer.close()
        await writer.wait_closed()
    finally:
        task.cancel()


@pytest.mark.asyncio
async def test_both_protocol_eras_report_the_servers_own_identity(tmp_path):
    """
    A legacy handshake and a modern `server/discover` must agree on who the
    server is.

    They did not. `serve_unix` passed `server_name` and `server_version` into
    `InitializationOptions`, which only the handshake reads; the 2026-07-28
    era stamps `serverInfo` from the `Server`'s own constructor fields, so a
    Server named `X` served as `mcp-unix-socket` answered a modern client with
    `X` and an empty version, and a legacy client with `mcp-unix-socket`. Two
    identities for one server, decided by which era asked.

    The identity now comes from one source, so this asserts agreement rather
    than either half: a fix that only moved the arguments would satisfy
    either era alone.
    """
    server = Server("identity-probe", version="7.8.9")
    socket_path = str(tmp_path / "identity.sock")
    task = asyncio.create_task(serve_unix(server, socket_path))
    for _ in range(100):
        if os.path.exists(socket_path):
            break
        await asyncio.sleep(0.05)
    assert os.path.exists(socket_path), "the socket was never created"

    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        await _send(writer, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "probe", "version": "1"}},
        })
        legacy = (await _recv(reader))["result"]["serverInfo"]
        writer.close()
        await writer.wait_closed()

        reader, writer = await asyncio.open_unix_connection(socket_path)
        await _send(writer, {
            "jsonrpc": "2.0", "id": 2, "method": "server/discover",
            "params": {"_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            }},
        })
        modern = (await _recv(reader))["result"]["_meta"][
            "io.modelcontextprotocol/serverInfo"
        ]
        writer.close()
        await writer.wait_closed()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert legacy["name"] == "identity-probe", legacy
    assert modern["name"] == "identity-probe", modern
    # An empty version is the SDK's "unversioned server" reading, and it is
    # what the modern era reported while the legacy one reported 0.1.0.
    assert legacy["version"] == modern["version"] == "7.8.9", (legacy, modern)


_INITIALIZE = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "probe", "version": "1"},
    },
}


def _hang_up(socket_path: str, shape: str) -> None:
    """
    One client connection that leaves before the server is done with it.

    Blocking and run in a thread, so the server's loop keeps serving while the
    client sleeps. Each shape reaches a different place in the transport:

    - `reset`: SO_LINGER 0 turns the close into a reset, so the server's
      `drain()` raises `Connection lost` mid-reply.
    - `close`: an ordinary close straight after the request, before the reply
      is written; the reply then hits a closed peer.
    - `unread`: the client sends three messages and leaves with the replies
      sitting unread in its buffer. On Linux the kernel answers that with a
      reset, so the server's *read* raises rather than returning EOF; this is
      the shape of a probe that kills its child once it has an answer.
      FreeBSD 15.1, OpenBSD 7.9 and macOS 26 answer the same AF_UNIX close
      with a clean EOF, so no reset reaches the server and the shape
      exercises nothing there. See `_UNREAD_CLOSE_IS_EOF` below.
    """
    import socket
    import struct
    import time

    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(socket_path)
    if shape == "reset":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    s.sendall((json.dumps(_INITIALIZE) + "\n").encode())
    if shape == "unread":
        s.sendall(
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n'
        )
        time.sleep(0.3)
    s.close()


# Platforms measured to answer an AF_UNIX close with unread receive data with
# a clean EOF instead of a reset (FreeBSD 15.1, OpenBSD 7.9, macOS 26). There
# the `unread` shape reaches no hangup path, so it is dropped rather than left
# to fail its own reached-the-path assertion. Listed by measurement, not by
# guess: a platform not named here keeps the shape, and a run there says which
# way it goes. TCP is a separate property; see tests/test_hardening.py.
_UNREAD_CLOSE_IS_EOF = ("freebsd", "openbsd", "darwin")
_SHAPES = ["reset", "close"] + (
    [] if sys.platform.startswith(_UNREAD_CLOSE_IS_EOF) else ["unread"]
)


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", _SHAPES)
async def test_a_client_that_hangs_up_mid_request_is_not_an_error(tmp_path, caplog, shape):
    """
    A client leaving early ends its session quietly and the listener stays up.

    Before this held, one early hangup produced six ERROR records, one of
    them a 56-line ExceptionGroup traceback: the write stream reported the
    dead peer as `ConnectionError`, which the SDK's dispatcher does not
    recognise as a closed stream, so the hangup became a handler crash that
    escaped `Server.run`. A health probe that disconnects as soon as it has
    an answer made that happen on every probe.

    The assertion is on the record level, not on the absence of an
    exception, because the listener already caught the escaping group: the
    failure was the log, and the log is what is tested. Followed by a
    successful session on the same listener, so a fix that silenced the log
    by breaking the server would not pass.
    """
    socket_path = str(tmp_path / f"hangup-{shape}.sock")
    task = asyncio.create_task(serve_unix(build_server(), socket_path))
    for _ in range(100):
        if os.path.exists(socket_path):
            break
        await asyncio.sleep(0.05)

    try:
        with caplog.at_level(logging.DEBUG):
            for _ in range(3):
                await asyncio.to_thread(_hang_up, socket_path, shape)
            # Let the server finish writing into the dead connections.
            await asyncio.sleep(0.3)

            errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
            assert not errors, "\n".join(
                f"{r.name}: {r.getMessage().splitlines()[0]}" for r in errors
            )
            # Not a vacuous pass: the hangup path ran and was logged where
            # it belongs.
            assert any(
                r.levelno == logging.DEBUG
                and r.name in ("mcp_unix_socket", "mcp.shared.jsonrpc_dispatcher")
                and ("disconnect" in r.getMessage() or "peer gone" in r.getMessage()
                     or "dropped result" in r.getMessage())
                for r in caplog.records
            ), "no hangup was observed; the test did not exercise the path"

        assert not task.done(), "the listener stopped"
        reader, writer = await asyncio.open_unix_connection(socket_path)
        await _send(writer, _INITIALIZE)
        assert "result" in await _recv(reader)
        writer.close()
        await writer.wait_closed()
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_content_length_framing_is_named_once_not_decoded(tmp_path, caplog):
    """
    A client framing as LSP gets one line naming the mismatch.

    Newline-delimited JSON-RPC is the only framing here. A `Content-Length`
    header read as a frame failed to decode, and so did every body after it,
    which glued to the next header; the log showed `Expecting value` and
    `Extra data` errors that never said what was wrong, and the client was
    never answered.
    """
    socket_path = str(tmp_path / "lsp.sock")
    task = asyncio.create_task(serve_unix(build_server(), socket_path))
    for _ in range(100):
        if os.path.exists(socket_path):
            break
        await asyncio.sleep(0.05)

    try:
        with caplog.at_level(logging.DEBUG, logger="mcp_unix_socket"):
            reader, writer = await asyncio.open_unix_connection(socket_path)
            body = json.dumps(_INITIALIZE).encode()
            writer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
            await writer.drain()
            # The server ends the session rather than waiting for more.
            assert await asyncio.wait_for(reader.read(), timeout=10) == b""
            writer.close()
            await writer.wait_closed()

        ours = [r for r in caplog.records if r.name == "mcp_unix_socket"]
        named = [r for r in ours if "Content-Length" in r.getMessage()]
        assert len(named) == 1, [r.getMessage() for r in ours]
        assert "newline-delimited" in named[0].getMessage()
        assert not any("deserialize" in r.getMessage() for r in ours)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [b"", b"{\n", b"\n"])
async def test_a_connection_that_never_sends_a_request_does_not_leak_its_session(
    tmp_path, payload
):
    """
    A connect-and-close with no request leaves no task behind.

    The SDK's runner iterates the read stream twice: once to find the opening
    request, then again to relay everything after it. The stream ended with a
    single sentinel, which the first iteration consumed, so the second waited
    on an empty queue for good. Every connection that closed before a request
    (a liveness check, a probe that gave up, this package's own stale-socket
    probe from a second instance) left its session task running and its slot
    under `max_connections` taken, until enough of them refused real clients.
    Twenty such connections left forty tasks.
    """
    import socket

    socket_path = str(tmp_path / "leak.sock")
    task = asyncio.create_task(serve_unix(build_server(), socket_path))
    for _ in range(100):
        if os.path.exists(socket_path):
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.1)

    def connect_and_close() -> None:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(socket_path)
        if payload:
            s.sendall(payload)
        s.close()

    try:
        baseline = set(asyncio.all_tasks())
        for _ in range(5):
            await asyncio.to_thread(connect_and_close)
        # Long enough for a session to start and end; a leaked one never does.
        for _ in range(50):
            leaked = set(asyncio.all_tasks()) - baseline
            if not leaked:
                break
            await asyncio.sleep(0.05)
        assert not leaked, sorted(t.get_name() for t in leaked)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

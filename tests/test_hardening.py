# SPDX-License-Identifier: Apache-2.0
"""
The failure modes found by probing the transport rather than reading it.

Each test here corresponds to a defect that was present and is now fixed, so
each should fail if the guard it covers is removed.
"""

import asyncio
import json
import os
import socket
import sys
from pathlib import Path

import pytest
from mcp import types
from mcp.server import Server

from mcp_unix_socket import (
    DEFAULT_MAX_MESSAGE_BYTES,
    IS_WINDOWS,
    MAX_SOCKET_PATH_BYTES,
    SocketInUse,
    SocketPathTooLong,
    open_local_connection,
    peer_uid,
    serve_unix,
)

BIG = 200_000

# Applied to the Unix-socket tests individually rather than as a module mark,
# so the loopback tests below still run on Windows, which is the platform they
# exist for.
unix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="Unix domain sockets are not available on Windows"
)


def build_server(payload_size: int = BIG) -> Server:
    server = Server("hardening")

    async def handle_list_tools(_req, _params):
        return types.ListToolsResult(
            tools=[types.Tool(name="big", description="b", inputSchema={"type": "object"})]
        )

    async def handle_call_tool(_req, params):
        received = len(json.dumps(params.arguments or {}))
        return types.CallToolResult(
            content=[types.TextContent(type="text", text="x" * payload_size + f"|{received}")]
        )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, handle_call_tool)
    return server


async def serve_on(tmp_path, name, **kwargs):
    path = str(tmp_path / name)
    task = asyncio.create_task(serve_unix(build_server(), path, **kwargs))
    for _ in range(100):
        if os.path.exists(path):
            return task, path
        await asyncio.sleep(0.05)
    task.cancel()
    raise AssertionError("the socket was never created")


async def send(writer, payload):
    writer.write((json.dumps(payload) + "\n").encode())
    await writer.drain()


async def recv(reader):
    return json.loads(await asyncio.wait_for(reader.readline(), timeout=10))


async def handshake(reader, writer):
    await send(writer, {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "probe", "version": "1"}},
    })
    result = await recv(reader)
    await send(writer, {"jsonrpc": "2.0", "method": "notifications/initialized"})
    return result


@unix_only
async def test_a_message_larger_than_the_asyncio_default_survives_both_directions(tmp_path):
    # asyncio's stream default is 64 KiB and readline RAISES past it rather
    # than truncating. Before the limit was raised, one ordinary tool result
    # killed the read loop with a ValueError nothing caught, and the session
    # went silent with no error to the client.
    task, path = await serve_on(tmp_path, "big.sock")
    try:
        reader, writer = await open_local_connection(path)
        await handshake(reader, writer)
        blob = "y" * BIG
        await send(writer, {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "big", "arguments": {"blob": blob}},
        })
        result = await recv(reader)
        text = result["result"]["content"][0]["text"]
        assert len(text) > BIG, "the large response came back short"
        # The server saw the whole inbound message, not a prefix of it.
        assert int(text.rsplit("|", 1)[1]) > BIG
        writer.close()
    finally:
        task.cancel()


@unix_only
async def test_the_client_helper_defaults_to_the_servers_limit(tmp_path):
    # The limit binds whichever side is reading, so a client left on the 64 KiB
    # default cannot read a response the server was willing to send. The helper
    # exists so a caller does not have to know that.
    task, path = await serve_on(tmp_path, "limit.sock")
    try:
        reader, writer = await open_local_connection(path)
        assert reader._limit == DEFAULT_MAX_MESSAGE_BYTES
        writer.close()

        bare_reader, bare_writer = await asyncio.open_unix_connection(path)
        assert bare_reader._limit == 64 * 1024, (
            "asyncio's default moved; the helper's point changes"
        )
        bare_writer.close()
    finally:
        task.cancel()


@unix_only
async def test_a_second_server_will_not_steal_a_live_socket(tmp_path):
    # The socket file left by a dead process and the one held by a running
    # server look identical to stat. Unlinking unconditionally meant starting a
    # second instance silently detached the first, which kept running unreachable.
    task, path = await serve_on(tmp_path, "busy.sock")
    try:
        # wait_for, not a bare await: without the guard the second server
        # binds and serves forever, and a test that hangs on a regression
        # gives CI a timeout instead of a failure.
        with pytest.raises(SocketInUse):
            await asyncio.wait_for(serve_unix(build_server(), path), timeout=5)
        # The incumbent is untouched and still serving.
        assert os.path.exists(path)
        reader, writer = await open_local_connection(path)
        assert "result" in await handshake(reader, writer)
        writer.close()
    finally:
        task.cancel()


@unix_only
async def test_a_stale_socket_file_is_still_replaced(tmp_path):
    # The other half of the same guard: refusing to remove a LIVE socket must
    # not turn into refusing to start after a crash.
    path = str(tmp_path / "stale.sock")
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    dead.bind(path)
    dead.close()  # bound, never listening: what a killed process leaves
    assert os.path.exists(path)

    task = asyncio.create_task(serve_unix(build_server(), path))
    try:
        for _ in range(100):
            await asyncio.sleep(0.05)
            if not task.done():
                try:
                    reader, writer = await open_local_connection(path)
                except (ConnectionRefusedError, FileNotFoundError):
                    continue
                assert "result" in await handshake(reader, writer)
                writer.close()
                return
        raise AssertionError("never started over the stale file")
    finally:
        task.cancel()


@unix_only
async def test_a_connection_without_the_token_is_refused(tmp_path):
    task, path = await serve_on(tmp_path, "auth.sock", auth_token="s3cret")
    try:
        reader, writer = await asyncio.open_unix_connection(path)
        await send(writer, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "p", "version": "1"}}})
        # Refused before any message is processed: EOF, not a JSON-RPC error.
        assert await asyncio.wait_for(reader.readline(), timeout=5) == b""
        writer.close()
    finally:
        task.cancel()


@unix_only
async def test_a_connection_with_the_token_is_served(tmp_path):
    task, path = await serve_on(tmp_path, "auth-ok.sock", auth_token="s3cret")
    try:
        reader, writer = await open_local_connection(path, auth_token="s3cret")
        assert "result" in await handshake(reader, writer)
        writer.close()
    finally:
        task.cancel()


@unix_only
def test_the_peer_uid_of_our_own_socket_is_us():
    # The check that refuses another user's connection is only worth anything
    # if it reports the right uid for a known peer. A socketpair is one.
    left, right = socket.socketpair(socket.AF_UNIX)
    try:
        assert peer_uid(left) == os.getuid()
        assert peer_uid(right) == os.getuid()
    finally:
        left.close()
        right.close()


async def test_the_loopback_transport_authenticates_and_serves(tmp_path):
    # This is the Windows path. It runs here so it is exercised rather than
    # merely compiled: on Windows the only difference is that serve_local
    # selects it, and that selection is one branch.
    from mcp_unix_socket import serve_loopback

    endpoint = str(tmp_path / "win")
    task = asyncio.create_task(serve_loopback(build_server(), endpoint))
    try:
        for _ in range(100):
            await asyncio.sleep(0.05)
            if os.path.exists(f"{endpoint}.port"):
                break
        assert os.path.exists(f"{endpoint}.port"), "the port file was never written"
        assert os.path.exists(f"{endpoint}.token"), "the token file was never written"

        reader, writer = await open_local_connection(endpoint, loopback=True)
        assert "result" in await handshake(reader, writer)
        writer.close()
    finally:
        task.cancel()


async def test_the_loopback_token_file_is_not_readable_by_other_users(tmp_path):
    from mcp_unix_socket import serve_loopback

    endpoint = str(tmp_path / "perm")
    task = asyncio.create_task(serve_loopback(build_server(), endpoint))
    try:
        for _ in range(100):
            await asyncio.sleep(0.05)
            if os.path.exists(f"{endpoint}.token"):
                break
        # The token is the whole access control on this transport; a readable
        # one hands the connection to any local process. Asserting on st_mode
        # would pass vacuously on Windows, which reports 0o666 for a file
        # icacls has locked to one account, so ask the platform who it
        # actually grants access to.
        from mcp_unix_socket._local import (
            principals_with_access as _principals_with_access,
        )
        granted = _principals_with_access(f"{endpoint}.token")
        # On a failure the parsed names alone cannot say whether an extra entry
        # was inherited (icacls prefixes those with `(I)`, so `/inheritance:r`
        # did not take) or explicit. Carry the raw output into the message, or
        # the next reader has to reproduce a Windows runner to learn which.
        detail = granted
        if IS_WINDOWS:
            import subprocess

            raw = subprocess.run(  # noqa: ASYNC221
                ["icacls", f"{endpoint}.token"],
                capture_output=True,
                text=True,
                check=False,
            )
            detail = f"{granted}\n--- icacls ---\n{raw.stdout}{raw.stderr}"

        if IS_WINDOWS:
            # Measured on windows-latest, CI run 35318730283: the restricted
            # file grants the owner, NT AUTHORITY\SYSTEM, BUILTIN\Administrators
            # and OWNER RIGHTS, all four as explicit entries. None carries the
            # `(I)` marker, so inheritance was removed and these are what the
            # platform leaves behind rather than what the parent directory
            # handed down.
            #
            # Requiring exactly one principal here asserts something Windows
            # does not deliver, and achieving it would buy nothing: an account
            # in Administrators holds SeTakeOwnershipPrivilege and can rewrite
            # any DACL on the machine, so its absence from this one is not a
            # boundary. The property that does hold, and the one this transport
            # depends on, is that no ordinary local user can read the token.
            # An empty or unparsed list would satisfy every check below while
            # proving nothing, so establish the owner is actually in there
            # before asserting about who else is.
            assert granted, f"icacls reported no principals at all\n{detail}"
            owner_name = os.environ["USERNAME"].lower()
            assert any(owner_name in name.lower() for name in granted), (
                f"the token file does not grant its own owner {owner_name!r}\n{detail}"
            )
            administrative = {
                "nt authority\\system",
                "builtin\\administrators",
                "owner rights",
            }
            owner = os.environ["USERNAME"].lower()
            others = [
                name
                for name in granted
                if name.lower() not in administrative and owner not in name.lower()
            ]
            assert not others, (
                "the token file grants access to a principal that is neither its "
                f"owner nor an administrative account: {others}\n{detail}"
            )
            # The threat is an unprivileged local process, so name those groups
            # rather than trusting the filter above to have covered them.
            wide_open = {"everyone", "builtin\\users", "nt authority\\authenticated users"}
            assert not wide_open & {name.lower() for name in granted}, detail
        else:
            assert len(granted) == 1, detail
            assert str(os.getuid()) in granted[0], (granted, os.getuid())
        return
    finally:
        task.cancel()


async def test_a_loopback_connection_without_the_token_is_refused(tmp_path):
    from mcp_unix_socket import serve_loopback

    endpoint = str(tmp_path / "noauth")
    task = asyncio.create_task(serve_loopback(build_server(), endpoint))
    try:
        for _ in range(100):
            await asyncio.sleep(0.05)
            if os.path.exists(f"{endpoint}.port"):
                break
        port = int(Path(f"{endpoint}.port").read_text(encoding="utf-8").strip())
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"not-the-token\n")
        await writer.drain()
        assert await asyncio.wait_for(reader.readline(), timeout=5) == b""
        writer.close()
    finally:
        task.cancel()


@pytest.mark.skipif(not IS_WINDOWS, reason="the icacls path only runs on Windows")
def test_an_unrestrictable_token_file_refuses_to_be_written(tmp_path, monkeypatch):
    # The failure that matters is the silent one: a token file left under
    # inherited permissions is a shared secret every local process can read,
    # while the transport still advertises a boundary. It has to raise.
    from mcp_unix_socket._local import _write_secret

    monkeypatch.delenv("USERNAME", raising=False)
    token = tmp_path / "t.token"
    with pytest.raises(PermissionError):
        _write_secret(token, "secret")
    # And nothing is left behind that another reader would take for a token.
    assert not token.exists()


@unix_only
async def test_an_overlong_socket_path_says_so(tmp_path):
    # Binding one raises a bare OSError naming no limit, and a caller polling
    # for the socket file sees only that it never appeared. macOS puts the
    # default temporary directory ~100 bytes deep, so this is reachable with an
    # ordinary path rather than a contrived one.
    too_long = str(tmp_path / ("d" * MAX_SOCKET_PATH_BYTES) / "over.sock")
    with pytest.raises(SocketPathTooLong) as caught:
        await asyncio.wait_for(serve_unix(build_server(), too_long), timeout=5)
    assert str(MAX_SOCKET_PATH_BYTES) in str(caught.value)


@unix_only
def test_liveness_is_decided_by_file_type_not_by_errno(tmp_path, monkeypatch):
    # The stale-socket test that covers this end to end passes on Linux whether
    # or not the file-type branch exists, because connecting to a regular file
    # is refused there. macOS answers ENOTSOCK instead, which the ambiguous
    # case reads as live. Calling the predicate directly runs the deciding
    # branch on every platform rather than only where the errno differs.
    from mcp_unix_socket._serve import _socket_is_live

    plain = tmp_path / "not-a-socket"
    plain.write_text("leftover")
    assert _socket_is_live(str(plain)) is False

    assert _socket_is_live(str(tmp_path / "absent")) is False

    # Asserting only the answer cannot discriminate on Linux, where connecting
    # to a regular file is refused and reaches False by the other route. The
    # claim is that the file type settles it, so assert no connection is
    # attempted: that runs the deciding branch on every platform.
    from mcp_unix_socket import _serve

    def no_connect(*args, **kwargs):
        raise AssertionError("liveness probed a path that is not a socket")

    monkeypatch.setattr(_serve.socket, "socket", no_connect)
    assert _socket_is_live(str(plain)) is False
    assert _socket_is_live(str(tmp_path / "absent")) is False
    monkeypatch.undo()

    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    bound = str(tmp_path / "live.sock")
    listening.bind(bound)
    listening.listen(1)
    try:
        assert _socket_is_live(bound) is True
    finally:
        listening.close()

    # Bound, then abandoned without a listener: the case the unlink exists for.
    orphan = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    abandoned = str(tmp_path / "orphan.sock")
    orphan.bind(abandoned)
    orphan.close()
    assert _socket_is_live(abandoned) is False


@unix_only
def test_an_unstattable_path_is_not_reported_free(tmp_path, monkeypatch):
    # A denial from stat is not evidence the path is free. Reporting it free
    # sends _bind_socket on to unlink whatever is there, which is the
    # socket-stealing failure this liveness check exists to prevent.
    from mcp_unix_socket import _serve

    live = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    path = str(tmp_path / "guarded.sock")
    live.bind(path)
    live.listen(1)

    real_stat = os.stat

    def denied(target, *args, **kwargs):
        if str(target) == path:
            raise PermissionError(13, "Permission denied")
        return real_stat(target, *args, **kwargs)

    monkeypatch.setattr(_serve.os, "stat", denied)
    try:
        assert _serve._socket_is_live(path) is True
    finally:
        live.close()


@unix_only
def test_the_linux_peer_uid_is_read_unsigned(monkeypatch):
    """
    struct ucred carries uid_t, which is unsigned. The overflow uid 4294967294
    read as signed is -2, which never equals os.getuid() and misreports in
    the refusal log. A fake socket returns that uid packed the way the kernel
    packs it.
    """
    import socket as socket_mod
    import struct

    if not hasattr(socket_mod, "SO_PEERCRED"):
        pytest.skip("SO_PEERCRED is Linux only")
    from mcp_unix_socket._peercred import _linux_peer_uid

    class Fake:
        def getsockopt(self, _level, _opt, size):
            return struct.pack("iII", 1, 4294967294, 65534)[:size]

    assert _linux_peer_uid(Fake()) == 4294967294


@unix_only
@pytest.mark.asyncio
async def test_an_abstract_namespace_name_is_refused_before_binding():
    """
    "\\0name" binds on Linux without touching the filesystem, so there is no
    mode to set and no 0600 guarantee. Refusing up front beats a listener
    left open after chmod raises on the embedded null.
    """
    with pytest.raises(ValueError, match="abstract"):
        await asyncio.wait_for(serve_unix(build_server(), "\0mcp-abstract-test"), timeout=5)


@unix_only
@pytest.mark.asyncio
async def test_an_oversized_reply_costs_one_call_not_the_session(tmp_path):
    """
    The write stream refuses a frame over the limit before writing it. The
    SDK's dispatcher turns that into a JSON-RPC error for the request that
    caused it, and the next request on the same connection is answered.
    """
    from mcp import types

    server = Server("big")

    async def list_tools(_req: object, _params: object) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[types.Tool(name="t", description="d" * 5000, inputSchema={"type": "object"})]
        )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, list_tools)
    socket_path = str(tmp_path / "big.sock")
    task = asyncio.create_task(serve_unix(server, socket_path, max_message_bytes=2048))
    try:
        await asyncio.sleep(0.1)
        reader, writer = await asyncio.open_unix_connection(socket_path, limit=2048)

        async def send(payload: dict) -> None:
            writer.write((json.dumps(payload) + "\n").encode())
            await writer.drain()

        async def recv() -> dict:
            return json.loads(await asyncio.wait_for(reader.readline(), timeout=5))

        await send({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "t", "version": "0"}},
        })
        assert "result" in await recv()
        await send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        await send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        reply = await recv()
        assert reply["id"] == 2 and "error" in reply, reply
        assert "2048" in reply["error"]["message"]
        await send({"jsonrpc": "2.0", "id": 3, "method": "ping"})
        assert (await recv())["id"] == 3
        writer.close()
        await writer.wait_closed()
    finally:
        task.cancel()


@pytest.mark.asyncio
async def test_serve_local_on_windows_refuses_the_unix_only_arguments(tmp_path, monkeypatch):
    """
    `auth_token` and `require_same_uid` mean nothing on the loopback transport,
    which has its own token file. Dropping them silently would let a caller
    believe a check was on. The platform flag is forced so the branch runs
    everywhere, not only on the Windows legs.
    """
    from mcp_unix_socket import _local

    monkeypatch.setattr(_local, "IS_WINDOWS", True)
    with pytest.raises(TypeError, match=r"\['auth_token', 'require_same_uid'\]"):
        await _local.serve_local(
            build_server(), str(tmp_path / "ep"), auth_token="x", require_same_uid=False
        )


async def test_cancelling_the_loopback_server_cancels_its_open_sessions(tmp_path):
    # The Unix path tracks its handler tasks and cancels them on the way out;
    # the loopback path closed the listener and unlinked the token file while
    # leaving an authenticated session running, so the session outlived the
    # credential that admitted it. Windows has only this path.
    #
    # Asserting that the server task settles promptly would pass without the
    # fix: nothing in its cleanup awaits, so it always settled. The handler
    # task itself has to be observed.
    from mcp_unix_socket import serve_loopback

    endpoint = str(tmp_path / "cancel")
    before = asyncio.all_tasks()
    task = asyncio.create_task(serve_loopback(build_server(), endpoint))
    try:
        for _ in range(100):
            await asyncio.sleep(0.05)
            if os.path.exists(f"{endpoint}.port"):
                break
        assert os.path.exists(f"{endpoint}.port"), "the port file was never written"

        reader, writer = await open_local_connection(endpoint, loopback=True)
        assert "result" in await handshake(reader, writer)

        sessions = [
            t for t in asyncio.all_tasks() if t not in before and t is not task and not t.done()
        ]
        assert sessions, "no handler task was running to observe"
    finally:
        task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=1)
    # The loop needs a turn to deliver the cancellations the listener queued.
    for _ in range(20):
        await asyncio.sleep(0.05)
        if all(t.done() for t in sessions):
            break
    assert all(t.done() for t in sessions), (
        "a session task outlived the listener and the token file it authenticated against"
    )
    writer.close()


async def test_loopback_serves_one_identity_on_both_protocol_eras(tmp_path):
    """
    The loopback transport must report the Server's identity on both eras.

    `serve_unix` and `serve_loopback` each hand-built `InitializationOptions`,
    so both carried a copy of the identity that only the legacy handshake
    reads. A fix applied to one transport would have left the other answering
    two different names, which is exactly the shape of the earlier defect in
    this file: the Unix path was right and the loopback path was not, and
    Windows runs only the loopback one. This asserts agreement directly, so it
    fails for either transport drifting.
    """
    from mcp_unix_socket import serve_loopback

    endpoint = str(tmp_path / "identity")
    server = Server("loopback-identity", version="2.3.4")

    async def handle_list_tools(_req, _params):
        return types.ListToolsResult(tools=[])

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)

    task = asyncio.create_task(serve_loopback(server, endpoint))
    try:
        for _ in range(100):
            if os.path.exists(f"{endpoint}.port") and os.path.exists(f"{endpoint}.token"):
                break
            await asyncio.sleep(0.05)
        assert os.path.exists(f"{endpoint}.port"), "the loopback server never wrote its port"

        async def ask(payload):
            # loopback=True because POSIX would otherwise aim at a Unix socket
            # that this endpoint does not have. The transport is chosen
            # explicitly here; production picks it with IS_WINDOWS.
            reader, writer = await open_local_connection(endpoint, loopback=True)
            writer.write((json.dumps(payload) + "\n").encode())
            await writer.drain()
            line = await asyncio.wait_for(reader.readline(), timeout=10)
            writer.close()
            await writer.wait_closed()
            return json.loads(line)

        legacy = (await ask({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "probe", "version": "1"}},
        }))["result"]["serverInfo"]
        modern = (await ask({
            "jsonrpc": "2.0", "id": 2, "method": "server/discover",
            "params": {"_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientCapabilities": {},
            }},
        }))["result"]["_meta"]["io.modelcontextprotocol/serverInfo"]
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert legacy["name"] == modern["name"] == "loopback-identity", (legacy, modern)
    assert legacy["version"] == modern["version"] == "2.3.4", (legacy, modern)


def test_the_peer_uid_does_not_assume_the_linux_struct_layout(monkeypatch):
    """
    A platform that defines SO_PEERCRED does not necessarily use Linux's
    struct. OpenBSD lays struct sockpeercred out as (uid, gid, pid), so
    unpacking it as Linux's (pid, uid, gid) reads the peer's gid and calls it
    the uid. On an account whose uid differs from its gid that refuses the
    user's own connection: measured on OpenBSD 7.9 as uid 2 / gid 5, which
    logged "refused connection from uid 5, expected 2".

    The guard is ordering, which the platform cannot be trusted to enforce:
    getpeereid reports two integers and has no layout to misread, so it is
    consulted first and SO_PEERCRED is reached only on Linux. Here a
    getpeereid that resolves must win even though SO_PEERCRED also exists,
    which is the OpenBSD combination.
    """
    import socket as socket_mod

    from mcp_unix_socket import _peercred

    def fake_getpeereid(_fd, uid_ptr, gid_ptr):
        uid_ptr._obj.value = 4242
        gid_ptr._obj.value = 4343
        return 0

    def explode(*_args, **_kwargs):
        raise AssertionError("SO_PEERCRED was used although getpeereid resolved")

    monkeypatch.setattr(_peercred, "_GETPEEREID", fake_getpeereid)
    monkeypatch.setattr(_peercred, "_linux_peer_uid", explode)

    # No assertion that SO_PEERCRED exists here. Linux and OpenBSD have it and
    # FreeBSD does not, and the point is that getpeereid wins wherever it
    # resolves regardless: on FreeBSD that is the only branch available, on
    # OpenBSD and Linux it must beat the option that also exists. Asserting
    # the option's presence made this test fail on FreeBSD for a reason that
    # has nothing to do with the defect.
    assert _peercred.peer_uid(socket_mod.socket()) == 4242


@unix_only
def test_the_getpeereid_guard_fires_when_the_symbol_is_absent(monkeypatch):
    """
    The `None` guard inside `_bsd_peer_uid`, driven directly.

    This guard is unreachable through `peer_uid`, which selects that branch by
    the same global the guard tests, so no platform and no run of the public
    path can execute it: on a platform where `getpeereid` resolves the guard
    is false, and where it does not resolve the branch is never taken. It was
    therefore uncovered while the verification matrix claimed a macOS run had
    exercised it, which is the kind of row that reads as a clearance.

    Called directly, so the guard's own line runs and the exception it raises
    is the one `peer_uid` promises rather than the `TypeError` a bare call
    would give.
    """
    from mcp_unix_socket import PeerCredentialUnavailable, _peercred

    monkeypatch.setattr(_peercred, "_GETPEEREID", None)
    with pytest.raises(PeerCredentialUnavailable, match="getpeereid is not available"):
        _peercred._bsd_peer_uid(socket.socket())


@pytest.mark.asyncio
async def test_the_cleanup_socket_guard_asks_the_loop_not_the_helper():
    """
    `asyncio.start_unix_server` forwards unknown keyword arguments to the
    loop's `create_unix_server`, and it is the loop that names
    `cleanup_socket`. The module-level helper does not always name it: on
    Linux 3.13.14 and OpenBSD 3.13.14 it does not, while the loop does. A
    guard testing the helper's signature therefore concludes the feature is
    absent and never passes `cleanup_socket=False`, so the loop defaults to
    True and unlinks an inherited socket's path, which belongs to the service
    manager that bound it. Measured both ways on Linux 3.13.14: with the old
    guard the inherited path is gone after cancellation, with this one it
    survives.

    On 3.12 the parameter exists nowhere, the guard passes nothing, and the
    package's own unlink is what removes the file, so this asserts the
    resolved signature rather than the outcome.
    """
    import asyncio
    import inspect

    loop_accepts_it = "cleanup_socket" in inspect.signature(
        asyncio.get_running_loop().create_unix_server
    ).parameters
    if not loop_accepts_it:
        pytest.skip("this Python's loop has no cleanup_socket parameter")

    # The loop names it, so the package must be asking the loop. Asking the
    # module-level helper instead finds nothing on this Python and silently
    # leaves the default (True) in place.
    assert "cleanup_socket" not in inspect.signature(
        asyncio.start_unix_server
    ).parameters, (
        "this Python now names cleanup_socket on the helper too, so the "
        "reason for asking the loop has changed and this test should be "
        "re-derived rather than kept"
    )

    source = Path(__file__).resolve().parent.parent / "src" / "mcp_unix_socket" / "_serve.py"
    text = source.read_text(encoding="utf-8")
    assert "asyncio.get_running_loop().create_unix_server" in text, (
        "the cleanup_socket guard no longer asks the loop, so on this Python "
        "an inherited socket's path will be unlinked on shutdown"
    )


async def test_the_connection_count_is_capped_and_existing_sessions_survive(tmp_path):
    """
    An uncapped listener lets one local process run the server out of
    descriptors. Measured: 2 fds per idle connection, and 508 of them wedged
    a server under the 1024 soft limit a systemd unit gets by default, after
    which a legitimate client could not connect. The peer-uid check does not
    help, because the process is the same user.

    At the cap the new connection is closed, not queued, so the sessions
    already open keep working. That distinction is the point: a cap that
    dropped existing sessions to admit new ones would be a worse defect than
    the one it fixes.
    """
    from mcp_unix_socket import serve_loopback

    endpoint = str(tmp_path / "capped")
    task = asyncio.create_task(serve_loopback(build_server(), endpoint, max_connections=2))
    try:
        for _ in range(100):
            if os.path.exists(f"{endpoint}.token"):
                break
            await asyncio.sleep(0.05)
        assert os.path.exists(f"{endpoint}.token"), "loopback never wrote its token"

        reader, writer = await open_local_connection(endpoint, loopback=True)
        writer.write((json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "first", "version": "1"}},
        }) + "\n").encode())
        await writer.drain()
        first = json.loads(await asyncio.wait_for(reader.readline(), timeout=10))
        assert first["id"] == 1, first

        # Fill the cap: one more admitted, then refused ones. A refused
        # connection is closed without a reply, so the read either returns
        # empty or raises ConnectionResetError. Both are the refusal.
        held = []
        for _ in range(5):
            r, w = await open_local_connection(endpoint, loopback=True)
            try:
                w.write((json.dumps({
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                               "clientInfo": {"name": "x", "version": "1"}},
                }) + "\n").encode())
                await w.drain()
                line = await asyncio.wait_for(r.readline(), timeout=10)
            except (ConnectionResetError, BrokenPipeError, TimeoutError):
                line = b""
            held.append((line, r, w))

        admitted = [h for h in held if h[0]]
        refused = [h for h in held if not h[0]]
        assert refused, "the cap admitted every connection: nothing was refused"
        assert len(admitted) <= 1, f"cap of 2 admitted {len(admitted) + 1} connections"

        # The first session, opened before the cap was reached, still works.
        writer.write((json.dumps({
            "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {},
        }) + "\n").encode())
        await writer.drain()
        later = json.loads(await asyncio.wait_for(reader.readline(), timeout=10))
        assert later["id"] == 2 and "result" in later, later

        for _, _r, w in held:
            w.close()
        writer.close()
        await writer.wait_closed()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


def test_the_default_connection_cap_scales_with_the_descriptor_limit():
    """
    The budget is descriptors, so the ceiling is derived from the descriptor
    limit rather than fixed at a literal. The same literal is generous where
    the soft limit is 262144 and fatal where it is 1024, which is what a
    systemd unit gets, and 508 connections were enough to wedge such a host.
    """
    from mcp_unix_socket import _serve, default_max_connections

    # `resource` is POSIX only; on Windows the derivation returns a fixed
    # ceiling instead, and asserting the POSIX arithmetic there would fail for
    # the same reason the import did.
    if _serve.resource is None:
        assert default_max_connections() == _serve.DEFAULT_MAX_CONNECTIONS
        return
    import resource

    soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    derived = default_max_connections()

    if soft != resource.RLIM_INFINITY:
        # Two descriptors per connection, with headroom left for the rest of
        # the process, so the cap can never be the thing that exhausts the
        # limit it was derived from.
        assert derived < soft / 2, (derived, soft)
        assert derived > 0
        # A tighter limit must not produce a larger cap.
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, soft))
        except (OSError, ValueError):
            pass
        assert default_max_connections() == derived


@pytest.mark.asyncio
async def test_closing_the_read_stream_does_not_wait_for_a_full_queue():
    """
    `_read_loop`'s finally used `put_nowait` with a QueueFull guard and a
    comment naming the hazard; `__aexit__` used `await put(None)`. With the
    bounded 100-message queue full and no consumer draining, that await never
    returns, so the handler stayed blocked inside the `async with` in
    _serve.py. Reachable from a client that authenticates, sends more than 100
    messages and stops reading.
    """
    from mcp_unix_socket import UDSReadStream

    total = 150

    class Flood:
        """Feeds frames forever, then idles like an open socket with no data."""

        def __init__(self, n: int) -> None:
            self.n = n
            self.finished = asyncio.Event()

        async def readline(self) -> bytes:
            if self.n <= 0:
                await self.finished.wait()
            self.n -= 1
            return json.dumps({
                "jsonrpc": "2.0",
                "method": "notifications/progress",
                "params": {"progressToken": "t", "progress": 1},
            }).encode() + b"\n"

    stream = UDSReadStream(Flood(total))
    await stream.__aenter__()
    # Let the read loop fill the queue to maxsize and block on put().
    for _ in range(100):
        if stream._queue.full():
            break
        await asyncio.sleep(0.02)
    assert stream._queue.full(), "the queue never filled; the test proves nothing"

    # No consumer drains. This is the shutdown path, and it must return.
    await asyncio.wait_for(stream.__aexit__(None, None, None), timeout=5)


def test_the_connection_cap_survives_a_platform_without_resource(monkeypatch):
    """
    `resource` is POSIX only, so importing it at module scope broke the import
    on Windows, which runs the loopback transport and nothing else. Caught by
    running the suite on the Windows guest, not by the Linux run.

    The Windows branch is simulated here so a Linux-only run still covers it:
    `monkeypatch` makes the module None, which is what the guarded import
    leaves in place, and the derivation must still return a usable ceiling
    rather than raising.
    """
    from mcp_unix_socket import _serve

    monkeypatch.setattr(_serve, "resource", None)
    assert _serve.default_max_connections() == _serve.DEFAULT_MAX_CONNECTIONS
    assert _serve.DEFAULT_MAX_CONNECTIONS > 0


async def test_the_client_transport_refuses_an_oversized_frame_without_losing_the_session(
    tmp_path,
):
    """
    `open_local_transport` applies one `max_message_bytes` to both ceilings,
    and that coupling is the reason it exists as a function.

    The two ceilings govern opposite directions and default differently: the
    reader's is asyncio's 64 KiB on a raw connection, the writer's is this
    package's 32 MiB. Composed by hand, a caller who raises one and not the
    other sends a frame the server rejects, and the server ends the session
    for it. Measured both ways: with the coupling the client refuses the
    oversized frame itself with `ValueError` and the session survives, without
    it the frame reaches the server and the next call fails with `MCPError:
    Connection closed`.

    Asserting survival, not the refusal. A test that stops at "an exception
    was raised" passes in both worlds, which is exactly the fake pass here.
    """
    from mcp import Client

    from mcp_unix_socket import open_local_transport, serve_loopback

    endpoint = str(tmp_path / "transport")
    limit = 100_000

    async def handle_list_tools(_req, _params):
        return types.ListToolsResult(
            tools=[types.Tool(name="len", description="d",
                              inputSchema={"type": "object",
                                           "properties": {"b": {"type": "string"}}})]
        )

    async def handle_call_tool(_req, params):
        # The reply is tiny on purpose, so the REQUEST is what must cross the
        # writer's ceiling. A large reply would exercise the reader instead,
        # which open_local_connection already handles on its own.
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=str(len(params.arguments["b"])))]
        )

    server = Server("transport-coupling")
    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, handle_call_tool)

    task = asyncio.create_task(
        serve_loopback(server, endpoint, max_message_bytes=limit, max_connections=4)
    )
    try:
        for _ in range(100):
            if os.path.exists(f"{endpoint}.token"):
                break
            await asyncio.sleep(0.05)
        assert os.path.exists(f"{endpoint}.token"), "the loopback server never started"

        async with Client(
            open_local_transport(endpoint, max_message_bytes=limit, loopback=True)
        ) as client:
            # Over the limit: refused before a byte leaves the client.
            with pytest.raises(ValueError):
                await client.call_tool("len", {"b": "x" * (limit * 2)})

            # The decisive assertion: the session is still usable.
            result = await client.call_tool("len", {"b": "small"})
            assert result.content[0].text == "5", result
    finally:
        # The task may already have finished: the client's disconnect ends the
        # session, and the loopback server keeps serving. Cancelling a task
        # that is already done is a no-op, so awaiting it must tolerate both
        # the CancelledError a live task raises and a plain return from a
        # finished one.
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


async def test_the_client_transport_reads_a_reply_larger_than_the_asyncio_default(tmp_path):
    """
    The reader half of the same coupling.

    asyncio's stream default is 64 KiB, so a client left on it cannot read a
    large reply from a server that was willing to send one, and the failure
    appears on the client as a truncated or rejected read rather than anything
    naming the limit. The transport passes its `max_message_bytes` to the
    connection, so the reply crosses.

    A payload above 64 KiB is required for this to mean anything: anything
    smaller crosses under the default too, and the test would pass with the
    limit never applied.
    """
    from mcp import Client

    from mcp_unix_socket import open_local_transport, serve_loopback

    endpoint = str(tmp_path / "bigreply")
    payload = 200_000  # above the 64 KiB asyncio default, below the 32 MiB package default
    assert payload > 64 * 1024

    async def handle_list_tools(_req, _params):
        return types.ListToolsResult(tools=[])

    async def handle_call_tool(_req, _params):
        return types.CallToolResult(
            content=[types.TextContent(type="text", text="x" * payload)]
        )

    server = Server("transport-bigreply")
    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, handle_call_tool)

    task = asyncio.create_task(serve_loopback(server, endpoint, max_connections=4))
    try:
        for _ in range(100):
            if os.path.exists(f"{endpoint}.token"):
                break
            await asyncio.sleep(0.05)
        assert os.path.exists(f"{endpoint}.token"), "the loopback server never started"

        async with Client(open_local_transport(endpoint, loopback=True)) as client:
            result = await client.call_tool("ignored", {})
            assert len(result.content[0].text) == payload
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


async def test_a_read_limit_failure_names_the_limit_and_the_direction(caplog):
    """
    The reading process is the only one that can state the cause of a read
    limit failure, so the message has to carry it.

    The peer is a separate process whose own `max_message_bytes` was fixed at
    its own connect: this connection's ceiling is not visible to it, and it has
    no way to know it overshot one. Measured against a real `serve_unix`
    listener with a client limited to 64 KiB against a 300,000-byte reply: the
    server's write succeeds with no error anywhere, and the caller gets
    `ExceptionGroup: unhandled errors in a TaskGroup` with nothing else. So if
    this line does not carry the number and the direction, neither is in the
    failure at all.

    Asserted on the message, not on the exception. "It logged something" would
    pass with the old line, which named neither.
    """
    import logging

    from mcp_unix_socket import UDSReadStream

    limit = 4096

    class OverLimit:
        """Stand-in for an asyncio reader that hit its separator limit.

        Carries `_limit` because that is where the real StreamReader keeps it,
        and the point of reading it from the reader is that the call site
        cannot pass a value that disagrees with the one in force.
        """

        def __init__(self) -> None:
            self._limit = limit
            self._sent = False

        async def readline(self) -> bytes:
            if self._sent:
                return b""
            self._sent = True
            raise ValueError("Separator is not found, and chunk exceed the limit")

    stream = UDSReadStream(OverLimit())
    with caplog.at_level(logging.ERROR, logger="mcp_unix_socket"):
        await stream.__aenter__()
        for _ in range(200):
            if caplog.records:
                break
            await asyncio.sleep(0.02)
        await stream.__aexit__(None, None, None)

    assert caplog.records, "an over-limit read logged nothing at all"
    message = caplog.records[0].getMessage()
    assert str(limit) in message, message
    assert "peer sent" in message, message
    assert "ceiling" in message, message


async def test_receive_drains_the_same_queue_as_iteration():
    """
    `receive()` is the method the SDK's `ReadStream` protocol names, and the
    stream did not have it.

    The server runner consumes by `async for`, which reaches `__anext__`, so
    the path this package itself takes never called a missing method and every
    test passed. What that hid is a consumer driving the stream through the
    protocol rather than through the runner: mypy found it only once the
    package's annotations were checked, which is why the check now runs in CI.

    Both routes read one queue, so a frame delivered to either is not lost or
    delivered twice. Asserting on the payload rather than on "it returned",
    which would pass for a method handing back the wrong item.
    """
    from mcp_unix_socket import UDSReadStream

    frames = [b'{"jsonrpc":"2.0","method":"x","params":{}}\n',
              b'{"jsonrpc":"2.0","method":"y","params":{}}\n']

    class Feeder:
        def __init__(self) -> None:
            self.pending = list(frames)
            self.finished = asyncio.Event()

        async def readline(self) -> bytes:
            if self.pending:
                return self.pending.pop(0)
            await self.finished.wait()  # idle, like an open socket
            return b""

    stream = UDSReadStream(Feeder())
    await stream.__aenter__()
    try:
        first = await asyncio.wait_for(stream.receive(), timeout=5)
        second = await asyncio.wait_for(stream.receive(), timeout=5)
        assert first.message.method == "x", first
        assert second.message.method == "y", second
    finally:
        await stream.aclose()


async def test_receive_ends_the_stream_the_way_the_protocol_does():
    """
    End of stream raises `anyio`'s `EndOfStream`, not `StopAsyncIteration`.

    The protocol's own implementations end that way, and a caller looping on
    `receive()` writes `except EndOfStream`. Handing it `StopAsyncIteration`
    would escape that handler and surface as an unhandled error far from the
    cause.

    The other half is that `__aiter__` still ends by stopping iteration, since
    that is what `async for` requires. One stream, two documented endings, and
    a change to either is what this test exists to catch.
    """
    from anyio import EndOfStream

    from mcp_unix_socket import UDSReadStream

    class Empty:
        async def readline(self) -> bytes:
            return b""  # immediate EOF, so the loop posts its sentinel

    stream = UDSReadStream(Empty())
    await stream.__aenter__()
    try:
        with pytest.raises(EndOfStream):
            await asyncio.wait_for(stream.receive(), timeout=5)
    finally:
        await stream.aclose()

    # A fresh stream for the iteration ending: the first one has consumed its
    # sentinel, so reusing it would assert on a drained queue and pass for the
    # wrong reason.
    stream2 = UDSReadStream(Empty())
    await stream2.__aenter__()
    try:
        seen = 0
        async for _ in stream2:
            seen += 1
        assert seen == 0, "an empty stream yielded a frame"
    finally:
        await stream2.aclose()


@unix_only
async def test_a_connection_from_another_uid_is_refused(tmp_path, monkeypatch):
    """
    The refusal itself, which no test exercised.

    Coverage measured on 2026-09-25 put `_serve.py` at 75% and showed the
    `uid != os.getuid()` branch among the uncovered lines: the suite proved the
    peer uid could be READ correctly (the OpenBSD struct ordering, the unsigned
    Linux read) and never that a wrong one is turned away. Reading a credential
    and acting on it are different claims, and this package's whole access
    control is the second one.

    `peer_uid` is patched rather than the socket faked, so the real handler path
    runs: the same code that admits a matching peer, with one different number.
    Asserted on the connection being closed, not on the log line, since a
    refusal that logs and serves anyway would pass a log assertion.
    """
    from mcp_unix_socket import _serve

    # Only `peer_uid` is patched. Patching `_serve.os.getuid` as well recursed,
    # because `_serve.os` IS the `os` module: the replacement called itself.
    # The real uid is what the handler compares against, so faking the peer side
    # alone is enough and leaves the comparison genuine.
    monkeypatch.setattr(_serve, "peer_uid", lambda _sock: os.getuid() + 1)

    task, socket_path = await serve_on(tmp_path, "other-uid.sock")
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        # An initialize is SENT first, and the assertion is that no result comes
        # back. Reading before sending proves nothing: a served connection that
        # is merely idle also returns empty, so the first version of this test
        # passed with the guard replaced by `if False:`. Measured both ways
        # after that was caught: with the guard, empty; without it, a full
        # initialize result.
        writer.write((json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "foreign", "version": "0"}},
        }) + "\n").encode())
        try:
            await writer.drain()
        except (ConnectionResetError, BrokenPipeError):
            pass  # refused before the write landed, which is also a refusal
        # A refusal is a close with nothing sent, and the peer sees it either as
        # EOF or as a reset depending on timing. Measured: the server logs
        # "refused connection from uid 1001, expected 1000" and the reader takes
        # ConnectionResetError. Both mean refused; a result frame means served,
        # which is what the assertion has to exclude.
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=5)
        except ConnectionResetError:
            line = b""
        assert line == b"", f"a connection from another uid was served: {line!r}"
        writer.close()
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@unix_only
async def test_a_socket_with_no_credential_is_refused(tmp_path, monkeypatch):
    """
    A check that cannot run has not passed.

    `PeerCredentialUnavailable` from `peer_uid` must close the connection rather
    than fall through to serving it. This is the fail-closed half of the peer
    check and it was uncovered, which matters most on the platforms where the
    credential is hardest to obtain: a transport that degrades to open when
    `getpeereid` is missing is worse than one that never checked.

    `require_same_uid=False` is the documented opt-out, so the refusal is
    asserted to disappear under it: a guard that fires regardless would make the
    parameter a lie.
    """
    from mcp_unix_socket import PeerCredentialUnavailable, _serve

    def unavailable(_sock):
        raise PeerCredentialUnavailable("no credential on this platform")

    monkeypatch.setattr(_serve, "peer_uid", unavailable)
    task, socket_path = await serve_on(tmp_path, "no-cred.sock")
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        line = await asyncio.wait_for(reader.readline(), timeout=5)
        assert line == b"", f"served without a credential: {line!r}"
        writer.close()
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    # And the documented opt-out really opts out.
    task2, path2 = await serve_on(tmp_path, "no-cred-optout.sock", require_same_uid=False)
    try:
        reader, writer = await asyncio.open_unix_connection(path2)
        await writer.drain()
        assert writer.get_extra_info("socket") is not None
        # With the check off, the session is served: an initialize gets a reply.
        writer.write((json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "opt-out", "version": "0"}},
        }) + "\n").encode())
        await writer.drain()
        reply = await asyncio.wait_for(reader.readline(), timeout=5)
        assert reply, "require_same_uid=False did not serve the connection"
        writer.close()
    finally:
        task2.cancel()
        try:
            await task2
        except asyncio.CancelledError:
            pass


@unix_only
async def test_serve_local_serves_over_the_unix_socket_on_posix(tmp_path):
    """
    `serve_local`'s POSIX branch, which nothing exercised.

    The only test naming this function drives its Windows refusal, so the path
    every POSIX caller actually takes, which is the delegation to `serve_unix`,
    had never run. Coverage made that visible: `_local.py` sat at 75% with the
    whole delegation among the missing lines.

    Delegation is not a no-op: `max_message_bytes` and `max_connections` are
    forwarded, and a wrapper that dropped either would look correct in a
    request-response test and fail only under load or on a large frame. So the
    assertion is that a real client completes a round trip through
    `serve_local`, which is the contract the README documents.
    """
    from mcp import Client

    from mcp_unix_socket import open_local_transport, serve_local

    endpoint = str(tmp_path / "local.sock")
    task = asyncio.create_task(serve_local(build_server(), endpoint))
    try:
        for _ in range(100):
            if os.path.exists(endpoint):
                break
            await asyncio.sleep(0.05)
        assert os.path.exists(endpoint), "serve_local never bound the socket"
        import stat as _stat
        assert _stat.S_ISSOCK(os.stat(endpoint).st_mode), "not a socket"

        async with Client(open_local_transport(endpoint, loopback=False)) as client:
            tools = await client.list_tools()
            assert [t.name for t in tools.tools], "no tools over serve_local"

        # The forwarded argument, asserted rather than assumed, and asserted on
        # the SERVER's reader. The obvious version of this sends an oversized
        # frame through `open_local_transport` and expects `ValueError`, which
        # proves nothing: that refusal comes from the client's own writer
        # ceiling, so it fires whether or not the server was told anything.
        # Measured: it passed with the delegation stripped.
        #
        # A raw connection removes the client from the question. The frame is
        # over the small ceiling and far under the 32 MiB default, so the server
        # ends the session only if the value reached it.
        small = str(tmp_path / "small.sock")
        task2 = asyncio.create_task(
            serve_local(build_server(), small, max_message_bytes=2048)
        )
        try:
            for _ in range(100):
                if os.path.exists(small):
                    break
                await asyncio.sleep(0.05)
            reader, writer = await asyncio.open_unix_connection(small, limit=64 * 1024)
            await send(writer, {
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "over", "version": "0"}},
            })
            await recv(reader)
            # 4000 bytes of padding, no newline inside, so it is one frame of
            # about 4 KB: over 2048, under the default.
            writer.write((json.dumps({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "big", "arguments": {"pad": "y" * 4000}},
            }) + "\n").encode())
            await writer.drain()
            # No reply: the server's reader hit the forwarded ceiling and ended
            # the session rather than serving the call.
            line = await asyncio.wait_for(reader.readline(), timeout=5)
            assert line == b"", f"the server served a frame over its forwarded limit: {line[:60]!r}"
            writer.close()
        finally:
            task2.cancel()
            try:
                await task2
            except asyncio.CancelledError:
                pass
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@unix_only
async def test_a_malformed_frame_never_ends_the_session_by_itself(tmp_path):
    """
    Framing fuzzing: the reader must survive garbage and stay parseable.

    This is the transport's only parser, on the input an unprivileged local
    process controls, and nothing had thrown adversarial bytes at it. The
    property under test is not "it rejects bad input" but "it stays resynced":
    framing is newline-delimited, so any byte sequence without a newline is one
    unterminated message and any newline ends it, whatever is inside.

    Random bytes rather than hand-picked cases, because the interesting frames
    are the ones nobody thinks to write: truncated UTF-8, a bare CR, a lone
    brace, escaped quotes that unbalance the JSON. The session must answer a
    good request after each, which is what separates "skipped the frame" from
    "the reader is now misaligned".
    """
    import random

    task, socket_path = await serve_on(tmp_path, "fuzz.sock")
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        await send(writer, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "fuzz", "version": "0"}},
        })
        assert await recv(reader), "the session did not start"

        rng = random.Random(20260925)  # fixed, so a failure reproduces
        # Kept under the ten-failure cutoff so the session survives by design;
        # the point is resync; the cutoff has its own test at the end of this file.
        for i in range(8):
            n = rng.randrange(1, 64)
            frame = bytes(rng.randrange(256) for _ in range(n))
            # No embedded newline: this must arrive as one unterminated message
            # rather than be split into frames the reader would then count.
            frame = frame.replace(b"\n", b"x").replace(b"\r", b"y")
            writer.write(frame + b"\n")
            await writer.drain()
            # A good request after each; a misaligned reader cannot answer it.
            await send(writer, {"jsonrpc": "2.0", "id": 100 + i, "method": "tools/list",
                                 "params": {}})
            reply = await recv(reader)
            assert reply.get("id") == 100 + i, f"lost sync after frame {i}: {reply}"
        writer.close()
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


async def test_a_non_positive_connection_cap_is_refused_on_the_loopback_path(tmp_path, monkeypatch):
    """
    `max_connections <= 0` raises, and the branch had never run.

    Coverage showed it uncovered on 2026-09-25. It sits on the loopback path,
    which is why no Linux run reached it, but the validation is not
    platform-specific: the platform flag is forced so it runs here rather than
    only on the Windows legs.

    The consequence of not raising is the interesting part. The cap is compared
    with `len(sessions) > max_connections`, so zero would refuse every
    connection including the first, and a negative would too: a server that
    starts, logs "listening", and refuses everyone, which reads as a transport
    fault rather than as a bad argument.
    """
    from mcp_unix_socket import _local

    monkeypatch.setattr(_local, "IS_WINDOWS", True)
    for bad in (0, -1):
        with pytest.raises(ValueError, match="positive number"):
            await _local.serve_local(
                build_server(), str(tmp_path / f"cap{bad}"), max_connections=bad
            )


@unix_only
async def test_the_unix_listener_caps_connections_too(tmp_path):
    """
    The cap on `serve_unix`, which the loopback test above does not reach.

    The cap is implemented once per listener, and the earlier test drives the
    loopback copy. Line coverage on 2026-09-26 showed the Unix copy's refusal
    body had never executed, so the listener every POSIX deployment uses was
    the one whose cap had never fired. Same assertions as the loopback test:
    connections past the cap are closed, the session opened before it still
    answers.
    """
    task, socket_path = await serve_on(tmp_path, "capped.sock", max_connections=2)
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        assert (await handshake(reader, writer)).get("id") == 1

        held = []
        for _ in range(5):
            r, w = await asyncio.open_unix_connection(socket_path)
            try:
                await send(w, {
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                               "clientInfo": {"name": "x", "version": "1"}},
                })
                line = await asyncio.wait_for(r.readline(), timeout=10)
            except (ConnectionResetError, BrokenPipeError, TimeoutError):
                line = b""
            held.append((line, w))

        admitted = [h for h in held if h[0]]
        assert len(admitted) < len(held), "the cap admitted every connection"
        assert len(admitted) <= 1, f"cap of 2 admitted {len(admitted) + 1} connections"

        await send(writer, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        assert (await recv(reader)).get("id") == 2, "the first session stopped answering"
        for _, w in held:
            w.close()
        writer.close()
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@unix_only
async def test_ten_consecutive_malformed_frames_end_the_session(tmp_path):
    """
    The cutoff the fuzz test stays under, which nothing had exercised.

    The fuzz test's comment said the cutoff was tested separately. Line
    coverage on 2026-09-26 showed the two lines that end the session had never
    run. The counter is asserted to reset on a good frame as well: a counter
    that only grows turns ten bad frames spread over a long session into a
    disconnect the client cannot attribute to anything it just sent.
    """
    task, socket_path = await serve_on(tmp_path, "cutoff.sock")
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        await handshake(reader, writer)

        for _ in range(9):
            writer.write(b"{\n")
        await writer.drain()
        await send(writer, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        assert (await recv(reader)).get("id") == 2, "nine malformed frames ended the session"

        for _ in range(10):
            writer.write(b"{\n")
        await writer.drain()
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=5)
        except ConnectionResetError:
            line = b""
        assert line == b"", f"the session survived ten malformed frames: {line!r}"
        writer.close()
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@unix_only
async def test_a_deeply_nested_frame_is_malformed_not_a_crash(tmp_path, caplog):
    """
    Depth past the recursion limit is a peer's bad frame, not an internal error.

    Valid JSON nested deeper than `sys.getrecursionlimit()` makes `json.loads`
    raise `RecursionError`, a `RuntimeError` subclass the reader's malformed
    frame tuple did not name. It escaped to the outer `except (OSError,
    RuntimeError)`, which logged it as an unexpected error in the read loop and
    ended the session, so one hostile frame could disconnect a client and
    report an internal crash. It is now counted as one bad frame and the
    session survives; the negative control is removing `RecursionError` from
    the tuple, at which point the next request gets no reply.
    """
    task, socket_path = await serve_on(tmp_path, "deep.sock")
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        await handshake(reader, writer)

        # Past what the JSON decoder recurses to at the default limit of 1000:
        # measured on 3.13, 9000 nested arrays still decode and 12000 raises
        # RecursionError. Derived from the limit rather than a literal, since
        # the threshold moves with the interpreter, and a depth below it would
        # be an ordinary ValidationError the reader already caught.
        depth = sys.getrecursionlimit() * 15
        writer.write(("[" * depth + "]" * depth + "\n").encode())
        await writer.drain()
        await send(writer, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})

        line = await asyncio.wait_for(reader.readline(), timeout=5)
        assert line, "a deeply nested frame ended the session"
        assert json.loads(line).get("id") == 2
        assert "unexpected error in UDS read loop" not in caplog.text
        writer.close()
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@unix_only
async def test_two_servers_starting_together_on_one_path_leave_one_winner(tmp_path):
    """
    Bind decides the winner; the loser is refused and the incumbent keeps serving.

    Two servers started on the same path in the same event-loop turn both reach
    `_bind_socket` before either has bound, which is the window a
    check-then-bind would let both through. bind(2) is atomic on the path, so
    exactly one succeeds and the other raises `SocketInUse`, never a bare
    OSError and never a silent takeover. The winner's socket file must still be
    the one at the path afterwards, answering a handshake.

    Negative control: restoring an unlink-before-bind on the first attempt (the
    old `_prepare_socket_path`) leaves both servers bound, one detached from
    the path, and the path answering the wrong one.
    """
    def _inode(target: str) -> int:
        return os.stat(target).st_ino

    path = str(tmp_path / "raced.sock")

    first = asyncio.create_task(serve_unix(build_server(), path))
    second = asyncio.create_task(serve_unix(build_server(), path))
    try:
        outcomes = await asyncio.wait(
            [first, second], timeout=5, return_when=asyncio.FIRST_COMPLETED
        )
        done = list(outcomes[0])
        assert len(done) == 1, "both servers started on one path"
        # FIRST_COMPLETED reports whichever task finishes first, and the
        # loser is the one that finishes: it raises SocketInUse while the
        # winner is still serving. So the finished task is the loser, and the
        # winner is the one still pending. (Reading it the other way round
        # re-raised the loser's own SocketInUse as if it were a crash.)
        loser = done[0]
        winner = second if loser is first else first
        assert not winner.done(), "the serving task finished instead of the refused one"
        reader, writer = await open_local_connection(path)
        inode = _inode(path)  # after the loser is refused: the winner's file
        assert "result" in await handshake(reader, writer)
        writer.close()
    finally:
        assert _inode(path) == inode, "the winner's socket file was replaced"
        for task in (first, second):
            task.cancel()
        for task in (first, second):
            try:
                await task
            except (asyncio.CancelledError, SocketInUse):
                # SocketInUse is the loser's expected ending. Re-raised above
                # in the body, so reaching here with it means the assertion
                # already ran, or the task finished as the loser before
                # asyncio.wait returned it.
                pass


@unix_only
async def test_a_peer_credential_read_error_is_refused(tmp_path, monkeypatch, caplog):
    """
    `OSError` from the credential call is the other fail-closed branch.

    `PeerCredentialUnavailable` is covered above; the syscall itself failing
    was not. Both the close and the log line are asserted, because a close
    alone is also what an uncaught exception in the handler produces, and
    that would pass the connection assertion for the wrong reason.
    """
    from mcp_unix_socket import _serve

    def failing(_sock):
        raise OSError(22, "getpeereid failed")

    monkeypatch.setattr(_serve, "peer_uid", failing)
    task, socket_path = await serve_on(tmp_path, "cred-error.sock")
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path)
        line = await asyncio.wait_for(reader.readline(), timeout=5)
        assert line == b"", f"served after the credential call failed: {line!r}"
        assert "peer verification failed" in caplog.text
        writer.close()
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


def test_serve_unix_forever_reports_the_error_and_reraises(monkeypatch, capsys):
    """
    The blocking entry point the README shows, which no test had called.

    It has two behaviors of its own: an `OSError` or `RuntimeError` from the
    server is written to stderr with the package's prefix and re-raised, and
    a keyboard interrupt ends it quietly. `asyncio.run` is replaced so neither
    needs a socket, and the coroutine is closed so nothing is left unawaited.
    """
    from mcp_unix_socket import _serve

    def failing_run(coro):
        coro.close()
        raise OSError("address already in use")

    monkeypatch.setattr(asyncio, "run", failing_run)
    with pytest.raises(OSError, match="address already in use"):
        _serve.serve_unix_forever(build_server(), "/nonexistent/x.sock")
    assert "[mcp-unix-socket] address already in use" in capsys.readouterr().err

    def interrupted_run(coro):
        coro.close()
        raise KeyboardInterrupt

    monkeypatch.setattr(asyncio, "run", interrupted_run)
    assert _serve.serve_unix_forever(build_server(), "/nonexistent/x.sock") is None


@unix_only
async def test_a_non_positive_connection_cap_is_refused_on_the_unix_path(tmp_path):
    """
    The same validation as the loopback test above, on the other listener.

    Found the same way as the cap refusal: the loopback copy was tested and
    line coverage showed the Unix copy's `raise` had never run. Wrapped in a
    timeout because a cap of zero that is not refused starts a server that
    refuses everyone, and that hangs rather than fails.
    """
    for bad in (0, -1):
        with pytest.raises(ValueError, match="positive number"):
            await asyncio.wait_for(
                serve_unix(build_server(), str(tmp_path / f"cap{bad}.sock"), max_connections=bad),
                timeout=5,
            )


@unix_only
async def test_the_client_transport_completes_the_token_handshake(tmp_path):
    """
    The token reaches the server through the transport, not around it.

    `open_local_connection(..., auth_token=...)` was tested; the same argument
    on `open_local_transport` was not, and that is the one a caller reaches for,
    since the README's client example is the transport. A transport that
    accepted `auth_token` and dropped it connects, is refused by the server for
    the missing line, and reports it as an SDK `ExceptionGroup` naming nothing,
    which is the failure the README's Message size section describes for a
    different cause.

    The negative control is the token itself: with `auth_token` removed from
    the client call below, the server refuses and this test fails. Verified.
    """
    from mcp import Client

    from mcp_unix_socket import open_local_transport

    server = build_server(payload_size=16)
    path = str(tmp_path / "token-transport.sock")
    task = asyncio.create_task(serve_unix(server, path, auth_token="s3cret"))
    try:
        for _ in range(100):
            if os.path.exists(path):
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("the socket was never created")

        async with Client(open_local_transport(path, auth_token="s3cret")) as client:
            tools = await client.list_tools()
            assert [t.name for t in tools.tools] == ["big"]
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


def _slow_call_server() -> Server:
    """A server whose tool answers late, so a reply can outlive its client."""
    server = Server("slow")

    async def handle_call_tool(_req, _params):
        await asyncio.sleep(0.5)
        return types.CallToolResult(content=[types.TextContent(type="text", text="late")])

    server.add_request_handler("tools/call", types.CallToolRequestParams, handle_call_tool)
    return server


def _hang_up_over_loopback(endpoint: str, shape: str) -> None:
    """
    One authenticated loopback client that leaves before the server is done.

    Blocking and run in a thread so the server's loop keeps serving. Each
    shape reaches one side of the transport, on Linux and on Windows alike:

    - `mid-call`: the client waits for the initialize reply, so the server
      has consumed everything sent so far, then sends a call to the slow
      tool and resets the connection while the handler sleeps. The late
      reply is written into a dead socket, which is the write-side path.
      Resetting any earlier does not get there on Windows: an arriving RST
      discards unread receive data, so the server never reads the token.
    - `unread`: the client leaves with replies unread in its buffer. Over TCP
      on Linux and macOS that makes the server's *read* raise rather than
      return EOF; FreeBSD 15.1 and OpenBSD 7.9 answer the same close with a
      clean EOF, so the shape is dropped there (see
      `_TCP_UNREAD_CLOSE_IS_EOF` below).
    """
    import struct
    import time

    port = int(Path(f"{endpoint}.port").read_text(encoding="utf-8").strip())
    token = Path(f"{endpoint}.token").read_text(encoding="utf-8").strip()
    s = socket.create_connection(("127.0.0.1", port))
    initialize = {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "probe", "version": "1"}},
    }
    s.sendall(token.encode() + b"\n" + json.dumps(initialize).encode() + b"\n")
    if shape == "mid-call":
        s.makefile("rb").readline()
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "slow", "arguments": {}}}
        s.sendall(
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            + json.dumps(call).encode() + b"\n"
        )
        time.sleep(0.2)
        # struct linger is two u_shorts on Windows and two ints elsewhere.
        s.setsockopt(
            socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("HH" if IS_WINDOWS else "ii", 1, 0)
        )
    else:
        s.sendall(
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n'
        )
        time.sleep(0.3)
    s.close()


# Platforms measured to answer a TCP close with unread receive data with a
# clean EOF instead of a reset (FreeBSD 15.1, OpenBSD 7.9). There `unread`
# reaches no hangup path and is dropped rather than left to fail its own
# reached-the-path assertion. This is not the AF_UNIX list in
# tests/test_serve_unix.py: macOS returns EOF over AF_UNIX but resets over
# TCP, so it keeps this shape.
_TCP_UNREAD_CLOSE_IS_EOF = ("freebsd", "openbsd")
_LOOPBACK_HANGUP_SHAPES = [("mid-call", "peer disconnected before a write")] + (
    []
    if sys.platform.startswith(_TCP_UNREAD_CLOSE_IS_EOF)
    else [("unread", "peer disconnected:")]
)


@pytest.mark.parametrize(("shape", "path_reached"), _LOOPBACK_HANGUP_SHAPES)
async def test_a_loopback_client_that_hangs_up_is_not_an_error(
    tmp_path, caplog, shape, path_reached
):
    """
    The hangup fix holds on the transport Windows runs.

    The write stream turns a dead peer into `anyio.BrokenResourceError`, the
    one type the SDK's dispatcher drops quietly. Its Unix-socket test skips on
    Windows, where the Proactor loop reports a dead peer as `WinError 64`, so
    this drives the same fix over loopback, which runs everywhere.

    Each shape asserts the record of the path it exists to reach, because a
    shape that reaches none passes with the fix removed. Two were measured to
    do exactly that: the Unix test's `close`, since over TCP a reply to a peer
    that sent FIN lands in the kernel buffer without error, and a reset sent
    with the request, which Windows refuses at the token check.
    """
    import logging

    from mcp_unix_socket import serve_loopback

    endpoint = str(tmp_path / f"hangup-{shape}")
    task = asyncio.create_task(serve_loopback(_slow_call_server(), endpoint))
    try:
        for _ in range(100):
            await asyncio.sleep(0.05)
            if os.path.exists(f"{endpoint}.port"):
                break
        with caplog.at_level(logging.DEBUG):
            for _ in range(3):
                await asyncio.to_thread(_hang_up_over_loopback, endpoint, shape)
            await asyncio.sleep(1.0)

            errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
            assert not errors, "\n".join(
                f"{r.name}: {r.getMessage().splitlines()[0]}" for r in errors
            )
            ours = [r.getMessage() for r in caplog.records if r.name == "mcp_unix_socket"]
            assert any(m.startswith(path_reached) for m in ours), (
                f"{shape} did not reach its path; the test exercised nothing:\n"
                + "\n".join(ours)
            )

        assert not task.done(), "the listener stopped"
        reader, writer = await open_local_connection(endpoint, loopback=True)
        assert "result" in await handshake(reader, writer)
        writer.close()
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@unix_only
async def test_a_server_taking_the_path_during_stale_recovery_is_refused(tmp_path, monkeypatch):
    """
    The one retry can lose, and the loss is reported as SocketInUse.

    Stale recovery is bind, probe, unlink, bind again. Between the unlink and
    the second bind another process can take the path, and the retry's
    EADDRINUSE is the only thing standing between that fact and a second
    server bound to a path one of them already owns. The break is placed in
    the window itself: the unlink is replaced with one that also binds a
    rival socket at the path, which is exactly what a racing process does.
    The server must raise SocketInUse and not leave a listener behind.

    Negative control: without the retry's EADDRINUSE branch the server
    silently serves on a path the rival socket still owns.
    """
    from mcp_unix_socket import _serve

    path = str(tmp_path / "stolen-mid-recovery.sock")
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    dead.bind(path)
    dead.close()

    real_unlink = os.unlink

    def unlink_and_race(target, *args, **kwargs):
        if str(target) != path:
            return real_unlink(target, *args, **kwargs)
        real_unlink(target)
        rival = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        rival.bind(path)  # a racer binds the moment the path is free
        rival.listen(1)
        tests_rival.append(rival)

    tests_rival = []
    monkeypatch.setattr(_serve.os, "unlink", unlink_and_race)

    task = asyncio.create_task(serve_unix(build_server(), path))
    try:
        with pytest.raises(SocketInUse):
            await asyncio.wait_for(task, timeout=5)
        assert tests_rival, "the rival never took the path; the test raced nothing"
    finally:
        task.cancel()
        for rival in tests_rival:
            rival.close()

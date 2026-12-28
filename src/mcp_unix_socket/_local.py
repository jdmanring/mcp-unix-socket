# SPDX-License-Identifier: Apache-2.0
"""
One local endpoint across platforms.

Unix domain sockets do not exist on Windows, and neither does any of the
credential machinery that makes them safe. The substitute used here is a
listener on the loopback interface with an ephemeral port, guarded by a
shared secret that a client proves it can read from a file only that user can
open. The filesystem still does the access control; the token carries the
proof onto a transport that has no credential of its own.

This is weaker than SO_PEERCRED, because any local process that can read the
token file can connect. It is the reason the Unix socket is preferred wherever
it exists.
"""

import asyncio
import logging
import os
import secrets
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from mcp.server import Server

from ._serve import DEFAULT_MAX_MESSAGE_BYTES, default_max_connections, serve_unix
from ._streams import UDSReadStream, UDSWriteStream

logger = logging.getLogger("mcp_unix_socket")

IS_WINDOWS = sys.platform == "win32"

# mypy also runs with --platform win32, where asyncio has no unix connections.
# The alias binds it once through Any so one file checks on both platforms; it
# is None there, and that path is only reached when loopback is false.
OPEN_UNIX_CONNECTION: Any = getattr(asyncio, "open_unix_connection", None)

__all__ = [
    "IS_WINDOWS",
    "open_local_connection",
    "open_local_transport",
    "serve_local",
    "serve_loopback",
]

_TOKEN_BYTES = 32


def _port_file(endpoint: str) -> Path:
    return Path(f"{endpoint}.port")


def _token_file(endpoint: str) -> Path:
    return Path(f"{endpoint}.token")


def _restrict_to_current_user(path: Path) -> None:
    """
    Make `path` readable only by this user.

    chmod carries no weight on Windows, where the ACL is what counts, so icacls
    is the equivalent. Failure raises. The token is the entire access control
    on the loopback transport, so a file this call could not tighten is a
    secret every local process can read, and serving from it would offer a
    boundary that is not there. Refusing to start is the smaller harm.
    """
    if not IS_WINDOWS:
        os.chmod(path, 0o600)
        return
    user = os.environ.get("USERNAME")
    if not user:
        raise PermissionError(
            f"cannot restrict {path} to the current user: USERNAME is unset"
        )
    try:
        result = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise PermissionError(f"cannot restrict {path} to the current user: {error}") from error
    if result.returncode != 0:
        raise PermissionError(
            f"cannot restrict {path} to the current user: "
            f"icacls exited {result.returncode}: {result.stderr.decode(errors='replace').strip()}"
        )


def principals_with_access(path: Path | str) -> list[str]:
    """
    Who the platform reports as having access, empty if anyone else does.

    `st_mode` is a fiction on Windows: a file locked to one account by icacls
    still stats as 0o666, so a permission test written against the mode bits
    passes whatever the ACL says. This reads the enforced answer instead, as
    account names like `DOMAIN\\user`. On POSIX the mode bits are the enforced
    answer, and the identifier is the owner's numeric uid, not a name and not
    necessarily the calling user. Compare the values within one platform; they
    are not the same kind of string across platforms.
    """
    path = Path(path)
    if not IS_WINDOWS:
        info = path.stat()
        # Loose bits mean the file is not restricted to one principal. An empty
        # list says that without inventing an account name a caller might
        # mistake for a real one.
        return [] if info.st_mode & 0o077 else [str(info.st_uid)]
    result = subprocess.run(
        ["icacls", str(path)], capture_output=True, text=True, timeout=10, check=False
    )
    if result.returncode != 0:
        raise OSError(f"icacls could not read {path}: {result.stderr.strip()}")
    names = []
    for line in result.stdout.splitlines():
        # "<path> DOMAIN\user:(F)" on the first line, "       DOMAIN\user:(R)"
        # after it. Anything without a grant is the trailing summary.
        head, sep, _ = line.partition(":(")
        if not sep:
            continue
        name = head.replace(str(path), "").strip()
        if name:
            names.append(name)
    return names


def _write_secret(path: Path, content: str) -> None:
    """Create the file empty and restricted, then write, so no window exists
    where the content sits under inherited permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    try:
        _restrict_to_current_user(path)
        path.write_text(content, encoding="utf-8")
    except Exception:
        # The file was created before it could be restricted. Leaving it is
        # harmless, since nothing was written to authenticate against, but it
        # would be read as a token file by anything looking for one.
        path.unlink(missing_ok=True)
        raise


async def serve_local(
    server: Server,
    endpoint: str,
    *,
    max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
    max_connections: int | None = None,
    **kwargs: object,
) -> None:
    """
    Serve `server` on the best local transport this platform has.

    On POSIX this is `serve_unix` on `endpoint`. On Windows it is a loopback
    listener on an ephemeral port, with `<endpoint>.port` and `<endpoint>.token`
    written beside it for `open_local_connection` to find.
    """
    if not IS_WINDOWS:
        await serve_unix(
            server,
            endpoint,
            max_message_bytes=max_message_bytes,
            max_connections=max_connections,
            **kwargs,  # type: ignore[arg-type]
        )
        return
    unsupported = set(kwargs)
    if unsupported:
        raise TypeError(
            f"serve_local on Windows does not support {sorted(unsupported)}; "
            "the loopback transport uses its own token authentication and "
            "always checks the peer"
        )
    await serve_loopback(
        server,
        endpoint,
        max_message_bytes=max_message_bytes,
        max_connections=max_connections,
    )


async def serve_loopback(
    server: Server,
    endpoint: str,
    *,
    max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
    max_connections: int | None = None,
) -> None:
    """
    Serve on an ephemeral loopback port guarded by a shared secret.

    This is what `serve_local` uses on Windows. It is a module-level function
    rather than a branch inside `serve_local` so that it can be run, and
    therefore tested, on a platform that also has Unix sockets: shipping the
    Windows path with no coverage but the platform check would mean shipping
    it unexercised.
    """
    if max_connections is None:
        max_connections = default_max_connections()
    elif max_connections <= 0:
        raise ValueError("max_connections must be a positive number of connections")

    token = secrets.token_hex(_TOKEN_BYTES)
    _write_secret(_token_file(endpoint), token)
    instance = None
    # Same reason the Unix path tracks them: asyncio's close does not wait
    # for handlers, but serve_forever's cancellation path does, and this
    # finally block must not run while a session is still reading.
    sessions: set[asyncio.Task[None]] = set()
    try:
        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            current = asyncio.current_task()
            if current is not None:
                sessions.add(current)
            try:
                # Same ceiling as the Unix path, for the same reason: a
                # connection costs descriptors whether or not it ever sends
                # the token, and this transport's whole access control is a
                # file the same user can read.
                if len(sessions) > max_connections:
                    logger.warning(
                        "refusing loopback connection: %s of %s already open",
                        len(sessions) - 1,
                        max_connections,
                    )
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except (OSError, RuntimeError):
                        pass
                    return
                try:
                    line = await asyncio.wait_for(reader.readline(), timeout=5)
                except (TimeoutError, ValueError, OSError):
                    line = b""
                if not secrets.compare_digest(line.decode("utf-8", "replace").strip(), token):
                    logger.warning("refused loopback connection with a bad or missing token")
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except (OSError, RuntimeError):
                        pass
                    return
                async with (
                    UDSReadStream(reader) as read_stream,
                    UDSWriteStream(writer, max_message_bytes=max_message_bytes) as write_stream,
                ):
                    # Identity comes from the Server, as in serve_unix:
                    # the modern era reads serverInfo from Server's own
                    # constructor fields, so neither transport may carry a
                    # second, divergent copy.
                    await server.run(
                        read_stream=read_stream,
                        write_stream=write_stream,
                        initialization_options=server.create_initialization_options(),
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("session error")
            finally:
                if current is not None:
                    sessions.discard(current)
                writer.close()
                try:
                    await writer.wait_closed()
                except (OSError, RuntimeError):
                    pass

        instance = await asyncio.start_server(
            handle, "127.0.0.1", 0, limit=max_message_bytes
        )
        port = instance.sockets[0].getsockname()[1]
        _write_secret(_port_file(endpoint), str(port))
        logger.info("listening on 127.0.0.1:%s (token authenticated)", port)
        await asyncio.Event().wait()
    finally:
        # Cancellation is already in flight: no awaits in this block. The
        # loop reaps the cancelled session tasks after this returns.
        for session in list(sessions):
            session.cancel()
        sessions.clear()
        if instance is not None:
            instance.close()
        for path in (_port_file(endpoint), _token_file(endpoint)):
            try:
                path.unlink()
            except OSError:
                pass


async def open_local_connection(
    endpoint: str,
    *,
    max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
    auth_token: str | None = None,
    loopback: bool | None = None,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """
    Connect to a `serve_local` endpoint, whatever transport it ended up on.

    The stream limit has to match the server's, because it is enforced on
    whichever side is reading: a client on the 64 KiB default cannot read a
    large response from a server that was happy to send it.
    """
    if loopback is None:
        loopback = IS_WINDOWS
    if loopback:
        try:
            port = int(_port_file(endpoint).read_text(encoding="utf-8").strip())
            token = _token_file(endpoint).read_text(encoding="utf-8").strip()
        except (OSError, ValueError) as error:
            raise FileNotFoundError(f"no server found at {endpoint}: {error}") from error
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", port, limit=max_message_bytes
        )
        writer.write((token + "\n").encode("utf-8"))
        await writer.drain()
        return reader, writer

    reader, writer = await OPEN_UNIX_CONNECTION(endpoint, limit=max_message_bytes)
    if auth_token is not None:
        writer.write((auth_token + "\n").encode("utf-8"))
        await writer.drain()
    return reader, writer


@asynccontextmanager
async def open_local_transport(
    endpoint: str,
    *,
    max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
    auth_token: str | None = None,
    loopback: bool | None = None,
) -> AsyncIterator[tuple[UDSReadStream, UDSWriteStream]]:
    """
    Connect to a `serve_local` endpoint as an `mcp.Client` transport.

    The SDK has no Unix-socket client, so a caller would otherwise compose
    `open_local_connection` with `UDSReadStream` and `UDSWriteStream` by hand.
    That composition is short but not obvious, and one detail decides whether
    it works: `max_message_bytes` is two independent ceilings, the reader's and
    the writer's, so a value passed to one and defaulted on the other lets a
    frame through that the peer's reader then rejects, ending the session. This
    applies one value to both, from this one argument.

    It is an async context manager rather than a class because that is all the
    SDK requires, and a caller keeps every `Client` option:

        async with Client(open_local_transport("/run/user/1000/my-server.sock")) as client:
            tools = await client.list_tools()

    There is no reconnect here. An MCP session is stateful and the SDK's
    dispatcher is single-shot, so a retry is the caller's to make, with a new
    `Client`.
    """
    reader, writer = await open_local_connection(
        endpoint,
        max_message_bytes=max_message_bytes,
        auth_token=auth_token,
        loopback=loopback,
    )
    async with (
        UDSReadStream(reader) as read_stream,
        UDSWriteStream(writer, max_message_bytes=max_message_bytes) as write_stream,
    ):
        yield read_stream, write_stream

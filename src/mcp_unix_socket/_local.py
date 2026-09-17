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
from pathlib import Path

from mcp.server import Server

from ._serve import DEFAULT_MAX_MESSAGE_BYTES, serve_unix

logger = logging.getLogger("mcp_unix_socket")

IS_WINDOWS = sys.platform == "win32"

__all__ = ["IS_WINDOWS", "open_local_connection", "serve_local", "serve_loopback"]

_TOKEN_BYTES = 32


def _port_file(endpoint: str) -> Path:
    return Path(f"{endpoint}.port")


def _token_file(endpoint: str) -> Path:
    return Path(f"{endpoint}.token")


def _restrict_to_current_user(path: Path) -> None:
    """
    Make `path` readable only by this user.

    chmod carries no weight on Windows, where the ACL is what counts, so icacls
    is the equivalent. A failure is logged rather than raised: the caller is
    told the file is not tightened and can decide, which beats refusing to
    start on a machine where icacls is missing.
    """
    if not IS_WINDOWS:
        os.chmod(path, 0o600)
        return
    user = os.environ.get("USERNAME")
    if not user:
        logger.warning("token file ACL not tightened: USERNAME is unset")
        return
    try:
        result = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.warning("token file ACL not tightened (icacls unavailable: %s)", error)
        return
    if result.returncode != 0:
        logger.warning("token file ACL not tightened (icacls exit %s)", result.returncode)


def _write_secret(path: Path, content: str) -> None:
    """Create the file empty and restricted, then write, so no window exists
    where the content sits under inherited permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    _restrict_to_current_user(path)
    path.write_text(content, encoding="utf-8")


async def serve_local(
    server: Server,
    endpoint: str,
    *,
    server_name: str = "mcp-unix-socket",
    server_version: str = "0.1.0",
    max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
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
            server_name=server_name,
            server_version=server_version,
            max_message_bytes=max_message_bytes,
            **kwargs,  # type: ignore[arg-type]
        )
        return
    await serve_loopback(
        server,
        endpoint,
        server_name=server_name,
        server_version=server_version,
        max_message_bytes=max_message_bytes,
    )


async def serve_loopback(
    server: Server,
    endpoint: str,
    *,
    server_name: str = "mcp-unix-socket",
    server_version: str = "0.1.0",
    max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
) -> None:
    """
    Serve on an ephemeral loopback port guarded by a shared secret.

    This is what `serve_local` uses on Windows. It is a module-level function
    rather than a branch inside `serve_local` so that it can be run, and
    therefore tested, on a platform that also has Unix sockets: shipping the
    Windows path with no coverage but the platform check would mean shipping
    it unexercised.
    """
    from mcp.server.lowlevel.server import NotificationOptions
    from mcp.server.models import InitializationOptions

    from ._streams import UDSReadStream, UDSWriteStream

    token = secrets.token_hex(_TOKEN_BYTES)
    _write_secret(_token_file(endpoint), token)

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            try:
                line = await asyncio.wait_for(reader.readline(), timeout=5)
            except (asyncio.TimeoutError, ValueError, OSError):
                line = b""
            if not secrets.compare_digest(line.decode("utf-8", "replace").strip(), token):
                logger.warning("refused loopback connection with a bad or missing token")
                writer.close()
                return
            async with (
                UDSReadStream(reader) as read_stream,
                UDSWriteStream(writer) as write_stream,
            ):
                await server.run(
                    read_stream=read_stream,
                    write_stream=write_stream,
                    initialization_options=InitializationOptions(
                        server_name=server_name,
                        server_version=server_version,
                        capabilities=server.get_capabilities(
                            notification_options=NotificationOptions(),
                            experimental_capabilities={},
                        ),
                    ),
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("session error")
        finally:
            writer.close()

    instance = await asyncio.start_server(
        handle, "127.0.0.1", 0, limit=max_message_bytes
    )
    port = instance.sockets[0].getsockname()[1]
    _write_secret(_port_file(endpoint), str(port))
    logger.info("listening on 127.0.0.1:%s (token authenticated)", port)
    try:
        await asyncio.Event().wait()
    finally:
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

    reader, writer = await asyncio.open_unix_connection(endpoint, limit=max_message_bytes)
    if auth_token is not None:
        writer.write((auth_token + "\n").encode("utf-8"))
        await writer.drain()
    return reader, writer

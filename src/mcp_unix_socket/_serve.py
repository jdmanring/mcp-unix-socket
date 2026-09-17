"""Serving an MCP server over a Unix domain socket."""

import asyncio
import logging
import os
import socket
import struct
import sys
import traceback

from mcp.server import Server
from mcp.server.lowlevel.server import NotificationOptions
from mcp.server.models import InitializationOptions

from ._streams import UDSReadStream, UDSWriteStream

logger = logging.getLogger("mcp_unix_socket")

__all__ = ["serve_unix", "serve_unix_forever"]



def _peer_uid(writer: asyncio.StreamWriter) -> int | None:
    """
    The uid of the connecting process, or None when the platform cannot report
    it. SO_PEERCRED is a Linux interface; other platforms carry the credential
    differently or not at all, and a transport that refused every connection on
    those platforms would be worse than one that declines to check.
    """
    sock = writer.get_extra_info("socket")
    if sock is None or not hasattr(socket, "SO_PEERCRED"):
        return None
    creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iii"))
    _pid, uid, _gid = struct.unpack("iii", creds)
    return uid


async def serve_unix(
    server: Server,
    socket_path: str,
    *,
    server_name: str = "mcp-unix-socket",
    server_version: str = "0.1.0",
    require_same_uid: bool = True,
) -> None:
    """
    Serve `server` on a Unix domain socket at `socket_path` until cancelled.

    Framing is newline-delimited JSON-RPC, which is what the specification asks
    a byte-stream transport to reuse rather than inventing its own.

    The socket is created with mode 0600 and, by default, a connection whose
    peer uid differs from this process's is closed before any message is read.
    """
    # asyncio's server waits for every active handler when it closes, and a
    # handler sits blocked reading from an idle client. Without tracking them
    # here, shutdown never completes while a client is connected.
    sessions: set[asyncio.Task[None]] = set()

    async def handle_connection(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        current = asyncio.current_task()
        if current is not None:
            sessions.add(current)
        if require_same_uid:
            try:
                uid = _peer_uid(writer)
            except (OSError, RuntimeError) as error:
                # A credential check that errors is a refusal, never a pass.
                logger.error("peer verification failed: %s", error)
                writer.close()
                await writer.wait_closed()
                return
            if uid is not None and uid != os.getuid():
                logger.warning("refused connection from uid %s, expected %s", uid, os.getuid())
                writer.close()
                await writer.wait_closed()
                return

        try:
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
            # The server is shutting down. Swallowing this would leave the
            # connection task uncancellable.
            raise
        except Exception:
            # One failed session must not take down the listener.
            logger.error("session error: %s", traceback.format_exc())
        finally:
            if current is not None:
                sessions.discard(current)
            try:
                writer.close()
                await writer.wait_closed()
            except (OSError, RuntimeError, asyncio.CancelledError):
                pass

    # A stale socket file from a previous process would make bind fail.
    if os.path.exists(socket_path):
        try:
            os.unlink(socket_path)
        except OSError as error:
            logger.error("could not remove existing socket file: %s", error)
            raise

    instance = await asyncio.start_unix_server(handle_connection, path=socket_path)
    os.chmod(socket_path, 0o600)
    logger.info("listening on %s (mode 0600)", socket_path)

    try:
        # Not `instance.serve_forever()`. Its own cancellation handler runs
        # `self.close()` then `await self.wait_closed()` before the caller sees
        # the CancelledError, and `wait_closed` waits for every active handler.
        # A handler sits blocked reading from an idle client, so that await
        # never returns and the cleanup below never gets to run. Waiting on an
        # event nobody sets gives the same "serve until cancelled" behaviour
        # with the cancellation delivered straight here. `start_unix_server`
        # has already begun accepting, so nothing else is needed to serve.
        await asyncio.Event().wait()
    finally:
        # Cancellation is already in flight here, so this path does not await:
        # the first suspension point would abandon the rest of the cleanup.
        # Cancelling the sessions and closing the server are both synchronous,
        # and the loop reaps the cancelled tasks afterwards.
        #
        # Sessions are cancelled before the close for the reason above: a close
        # with handlers still blocked is a close that waits on them.
        for session in list(sessions):
            session.cancel()
        sessions.clear()
        instance.close()
        # asyncio does not unlink the socket file when the server closes.
        try:
            os.unlink(socket_path)
        except OSError:
            pass


def serve_unix_forever(server: Server, socket_path: str, **kwargs: object) -> None:
    """Blocking wrapper around `serve_unix` for use as a process entry point."""
    try:
        asyncio.run(serve_unix(server, socket_path, **kwargs))  # type: ignore[arg-type]
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as error:
        sys.stderr.write(f"[mcp-unix-socket] {error}\n")
        raise

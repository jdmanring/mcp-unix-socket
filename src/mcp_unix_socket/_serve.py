# SPDX-License-Identifier: Apache-2.0
"""Serving an MCP server over a Unix domain socket."""

import asyncio
import errno
import inspect
import logging
import os
import secrets
import socket
import stat
import sys
import traceback
from typing import Any

from mcp.server import Server

from ._peercred import PeerCredentialUnavailable, peer_uid
from ._streams import DEFAULT_MAX_MESSAGE_BYTES, UDSReadStream, UDSWriteStream

# mypy runs a second time with --platform win32, where the stubs drop the
# members named below: socket.AF_UNIX, os.getuid, asyncio.start_unix_server and
# every attribute of resource. Binding them through Any aliases lets one file
# check on both platforms; a guard inside a function does not help, because the
# attribute is still read from the module in that pass. Nothing is evaluated
# here, so importing this module on Windows still succeeds, and Windows routes
# to _local.serve_loopback instead of reaching the Unix code below.
# Windows imports this module and runs none of the Unix code: serve_local
# routes it to _local.serve_loopback. The None bindings exist so the import
# has the same shape on both platforms.
if sys.platform == "win32":  # pragma: no cover - Windows is not on this path
    resource: Any = None
    AF_UNIX: Any = None
    START_UNIX_SERVER: Any = None
    GETUID: Any = None
else:
    import resource  # POSIX only; Windows reads a fixed ceiling instead.

    AF_UNIX: Any = socket.AF_UNIX
    START_UNIX_SERVER: Any = asyncio.start_unix_server
    GETUID: Any = os.getuid

logger = logging.getLogger("mcp_unix_socket")

__all__ = ["DEFAULT_MAX_MESSAGE_BYTES", "SocketInUse", "serve_unix", "serve_unix_forever"]


class SocketInUse(OSError):
    """Another process is already listening on the socket path."""


def _socket_is_live(socket_path: str) -> bool:
    """
    Whether something is accepting connections on `socket_path`.

    A socket file left by a killed process is indistinguishable from a live
    one by stat alone, and the difference decides whether removing it is
    recovery or sabotage. Connecting is the only way to ask.
    """
    try:
        if not stat.S_ISSOCK(os.stat(socket_path).st_mode):
            # Nothing can be listening on a path that is not a socket, and the
            # errno for connecting to one is not portable: Linux answers
            # ECONNREFUSED, which reads as stale, while macOS answers ENOTSOCK,
            # which the catch-all below reads as live. Measured on 26.5.2.
            # Deciding by file type asks the question directly.
            return False
    except FileNotFoundError:
        return False
    except OSError:
        # stat answers what type of file this is, not whether it may be read.
        # A denial there leaves the question open, so it falls through to the
        # probe rather than reporting the path free for the caller to unlink.
        pass

    probe = socket.socket(AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.settimeout(0.5)
        probe.connect(socket_path)
        return True
    except (ConnectionRefusedError, FileNotFoundError):
        # Refused means bound but unattended: a stale file from a dead process.
        return False
    except OSError:
        # Anything else (a timeout, a permission error) leaves the question
        # open, and an open question is not license to delete another
        # process's socket.
        return True
    finally:
        probe.close()


# sun_path in struct sockaddr_un, minus the terminating NUL. Linux gives 108
# bytes, macOS and the BSDs 104. Measured on macOS 26.5.2 (x86_64): binding a
# 124-byte path raises OSError("AF_UNIX path too long") with nothing naming the
# limit, and the default temporary directory there is already ~100 bytes deep,
# so an ordinary path under TMPDIR overruns it.
MAX_SOCKET_PATH_BYTES = 107 if sys.platform.startswith("linux") else 103

# A connection costs two descriptors on the serving side: the accepted socket
# and the asyncio transport's. Measured at 2.00/connection on Linux 3.13.
# Anything left unfixed is a local denial of service: a peer-uid check does
# not help against a process running as the same user, and 508 idle
# connections were enough to wedge a server under the 1024 soft limit a
# systemd unit gets by default, after which a legitimate client could not
# connect at all.
_FDS_PER_CONNECTION = 2
# Descriptors the process needs for the listener, the import machinery, and
# whatever the embedding application is doing. Subtracted before the cap is
# derived, so a server at its connection limit is never also out of fds.
_FD_HEADROOM = 64
MIN_MAX_CONNECTIONS = 16
# Used where no descriptor limit can be read, including Windows.
DEFAULT_MAX_CONNECTIONS = 1024


def default_max_connections() -> int:
    """
    A connection ceiling derived from this process's descriptor limit.

    The resource being budgeted is file descriptors, so the budget is read
    from the descriptor limit rather than fixed at a number that means
    different things on different hosts: the same literal is generous where
    the soft limit is 262144 and fatal where it is 1024. Half the limit is
    left for the rest of the process.
    """
    if resource is None:
        # Windows has no RLIMIT_NOFILE and no per-process descriptor table to
        # exhaust in the same way. A fixed ceiling still bounds the resource
        # the accept loop and its tasks consume.
        return DEFAULT_MAX_CONNECTIONS
    try:
        soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    except (OSError, ValueError):
        return DEFAULT_MAX_CONNECTIONS
    if soft == resource.RLIM_INFINITY:
        return DEFAULT_MAX_CONNECTIONS
    return max(MIN_MAX_CONNECTIONS, (soft - _FD_HEADROOM) // _FDS_PER_CONNECTION)


class SocketPathTooLong(ValueError):
    """The path is longer than sockaddr_un can carry on this platform."""


def _check_socket_path_length(socket_path: str) -> None:
    encoded = os.fsencode(socket_path)
    if encoded[:1] == b"\0":
        # A Linux abstract-namespace name has no file, so no mode bits and no
        # 0600 guarantee: any process on the host can connect. asyncio binds
        # it, then the chmod raises with the listener already open.
        raise ValueError(
            "abstract-namespace socket names are not supported: they carry no "
            "file permissions, so the 0600 guarantee cannot hold"
        )
    if len(encoded) <= MAX_SOCKET_PATH_BYTES:
        return
    raise SocketPathTooLong(
        f"socket path is {len(encoded)} bytes; {sys.platform} allows "
        f"{MAX_SOCKET_PATH_BYTES}. Use a shorter directory: {socket_path}"
    )


def _bind_socket(listener: socket.socket, socket_path: str) -> None:
    """
    Bind `listener` to `socket_path`, clearing one stale file if that is what
    is in the way.

    The bind comes first so the kernel decides, atomically: bind(2) refuses
    every occupied path with EADDRINUSE, a live socket, a stale socket file and
    a regular file alike (measured on Linux 7.x). So there is no check-then-act
    here for a second server to slip through: the loser of a race gets
    EADDRINUSE and stops.

    Only then is the occupant asked about. A live one is `SocketInUse`. A stale
    one is unlinked and the bind retried once, which is the recovery path after
    a crash; a second EADDRINUSE inside that retry means another process took
    the path in the meantime, and that is SocketInUse too. The unlink is a
    window, so nothing re-checks liveness in it: a retry is one bind, and its
    errno is the answer.
    """
    try:
        listener.bind(socket_path)
        return
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        cause = error

    if _socket_is_live(socket_path):
        raise SocketInUse(
            f"{socket_path} is already being served by another process; "
            "stop it first, or choose a different path"
        ) from cause

    logger.info("removing stale socket file at %s", socket_path)
    try:
        os.unlink(socket_path)
    except FileNotFoundError:
        # Someone else removed it between the bind and the probe; the retry
        # below is still the right next move.
        pass
    except OSError as error:
        logger.error("could not remove stale socket file: %s", error)
        raise

    try:
        listener.bind(socket_path)
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            raise SocketInUse(
                f"{socket_path} was taken by another process while starting"
            ) from error
        raise


async def _read_auth_line(reader: asyncio.StreamReader, expected: str) -> bool:
    """
    Compare the connection's first line against the shared secret.

    compare_digest rather than ==, so a wrong token cannot be recovered a
    character at a time from how long the comparison took.
    """
    try:
        line = await asyncio.wait_for(reader.readline(), timeout=5)
    except (TimeoutError, ValueError, OSError):
        return False
    return secrets.compare_digest(line.decode("utf-8", "replace").strip(), expected)


async def serve_unix(
    server: Server,
    socket_path: str | None = None,
    *,
    sock: socket.socket | None = None,
    require_same_uid: bool = True,
    auth_token: str | None = None,
    max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
    max_connections: int | None = None,
) -> None:
    """
    Serve `server` on a Unix domain socket at `socket_path` until cancelled.

    Pass `sock` instead of `socket_path` to serve on a listening socket the
    caller already holds, which is how a service manager hands one over:
    systemd on fd 3 under `LISTEN_FDS`, s6-ipcserver-socketbinder on fd 0.
    The manager then owns the path, its mode and its lifetime, so none of the
    stale-socket check, the chmod or the unlink below runs; the peer check and
    the token still do, since those are about the connection, not the file.

    Framing is newline-delimited JSON-RPC, which is what the specification asks
    a byte-stream transport to reuse rather than inventing its own.

    The socket is created with mode 0600. By default a connection whose peer
    uid differs from this process's is closed before any message is read, and
    so is one whose uid cannot be determined. Pass an `auth_token` to require
    a shared secret as the connection's first line as well, which is what
    protects a socket deliberately shared through group permissions.

    Concurrent connections are capped at `max_connections`, defaulting to a
    value derived from this process's descriptor limit. A connection over the
    cap is closed rather than queued, so an existing session is never
    disturbed. Each one costs two descriptors while it is open, so an
    unlimited listener can be made to run the process out of descriptors by
    any process running as the same user, which no peer check can prevent.

    Raises SocketInUse if another process is already listening on the path.
    """
    if max_connections is None:
        max_connections = default_max_connections()
    elif max_connections <= 0:
        raise ValueError("max_connections must be a positive number of connections")

    # asyncio's server waits for every active handler when it closes, and a
    # handler sits blocked reading from an idle client. Without tracking them
    # here, shutdown never completes while a client is connected.
    sessions: set[asyncio.Task[None]] = set()

    async def reject(writer: asyncio.StreamWriter) -> None:
        writer.close()
        try:
            await writer.wait_closed()
        except (OSError, RuntimeError):
            pass

    async def handle_connection(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        current = asyncio.current_task()
        if current is not None:
            sessions.add(current)
        try:
            # Counted before any credential work, so a refused connection
            # costs a close and a log line. `sessions` holds only the tasks
            # that are still running, so the count frees itself as clients
            # leave; the same set the shutdown path drains is the one that
            # reports pressure, which keeps the two from disagreeing.
            if len(sessions) > max_connections:
                logger.warning(
                    "refusing connection: %s of %s connections already open",
                    len(sessions) - 1,
                    max_connections,
                )
                await reject(writer)
                return
            if require_same_uid:
                sock = writer.get_extra_info("socket")
                try:
                    if sock is None:
                        raise PeerCredentialUnavailable("no socket on this connection")
                    uid = peer_uid(sock)
                except PeerCredentialUnavailable as error:
                    # Refusing is the safe side: a check that cannot run has
                    # not passed. require_same_uid=False is the opt out.
                    logger.error("refusing connection, %s", error)
                    await reject(writer)
                    return
                except OSError as error:
                    logger.error("peer verification failed: %s", error)
                    await reject(writer)
                    return
                own_uid = GETUID()
                if uid != own_uid:
                    logger.warning("refused connection from uid %s, expected %s", uid, own_uid)
                    await reject(writer)
                    return

            if auth_token is not None and not await _read_auth_line(reader, auth_token):
                logger.warning("refused connection with a bad or missing auth token")
                await reject(writer)
                return

            async with (
                UDSReadStream(reader) as read_stream,
                UDSWriteStream(writer, max_message_bytes=max_message_bytes) as write_stream,
            ):
                # Identity comes from the Server, not from arguments here.
                # The SDK reads the modern era's serverInfo from Server's own
                # constructor fields, so any identity passed separately would
                # be reported to legacy clients and silently dropped for
                # modern ones. One source cannot disagree with itself.
                await server.run(
                    read_stream=read_stream,
                    write_stream=write_stream,
                    initialization_options=server.create_initialization_options(),
                )
        except asyncio.CancelledError:
            # The server is shutting down. Swallowing this would leave the
            # connection task uncancellable.
            raise
        except Exception:  # noqa: BLE001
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

    if (socket_path is None) == (sock is None):
        raise TypeError("serve_unix takes exactly one of socket_path or sock")

    if sock is not None:
        if sock.family != AF_UNIX or sock.type != socket.SOCK_STREAM:
            raise ValueError(
                f"sock must be an AF_UNIX SOCK_STREAM socket, got {sock.family!r} {sock.type!r}"
            )
        # 3.13's cleanup_socket defaults on and unlinks the path of a passed
        # sock as well, which would delete a file the service manager owns.
        #
        # The parameter is asked of the loop, not of asyncio.start_unix_server.
        # On OpenBSD's 3.13.14 the module-level helper takes **kwds and does
        # not name it, so testing that helper's signature found nothing, the
        # parameter was never passed, and the loop defaulted to True and
        # unlinked the manager's file; measured on OpenBSD 7.9, where the path
        # was present while serving and gone after cancellation. The loop is
        # what accepts it either way.
        # The keyword is passed through a dict because the loop is what decides
        # whether it exists: `asyncio.start_unix_server` re-exports whatever
        # `create_unix_server` accepts, and on 3.12 that is not the same
        # parameter list. `Any` because the unpack is checked against the
        # helper's own signature, which does not name the keyword, so any
        # narrower annotation is a claim the checker then holds against the
        # wrong function.
        keep: dict[str, Any] = {}
        if "cleanup_socket" in inspect.signature(
            asyncio.get_running_loop().create_unix_server
        ).parameters:
            keep["cleanup_socket"] = False
        instance = await START_UNIX_SERVER(
            handle_connection, sock=sock, limit=max_message_bytes, **keep
        )
        logger.info(
            "listening on inherited socket %s (max message %s bytes)",
            sock.getsockname() or "<unnamed>",
            max_message_bytes,
        )
    else:
        assert socket_path is not None
        _check_socket_path_length(socket_path)

        # No cleanup_socket keyword here: asyncio only records a path to unlink
        # when it bound the path itself, and this listener is bound below (for
        # the reason stated there). The finally at the end of serve_unix is
        # what removes the file, on every path a close takes.
        # umask before bind so the socket file does not appear with permissive
        # permissions in the window between create and chmod. Restored on every
        # path, including the one where the bind itself raises.
        old_umask = os.umask(0o077)
        listener = socket.socket(AF_UNIX, socket.SOCK_STREAM)
        try:
            # Bound here rather than by start_unix_server(path=...). That
            # route removes any socket file already at the path before
            # binding, with no liveness check (measured on 3.13.14:
            # create_unix_server on an occupied path unlinks and succeeds, and
            # the incumbent keeps serving with no path), so two servers
            # starting together do not collide: the second silently takes the
            # path and detaches the first. _bind_socket asks bind(2) first and
            # only clears a stale file after it refuses. With sock= asyncio
            # skips the path branch entirely.
            _bind_socket(listener, socket_path)
            os.chmod(socket_path, 0o600)
            instance = await START_UNIX_SERVER(
                handle_connection, sock=listener, limit=max_message_bytes
            )
        except BaseException:
            listener.close()
            raise
        finally:
            os.umask(old_umask)
        logger.info(
            "listening on %s (mode 0600, max message %s bytes)", socket_path, max_message_bytes
        )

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
        # asyncio does not unlink the socket file when the server closes,
        # except under cleanup_socket above. An inherited socket's path
        # belongs to whoever bound it.
        if socket_path is not None:
            try:
                os.unlink(socket_path)
            except OSError:
                pass


def serve_unix_forever(server: Server, socket_path: str | None = None, **kwargs: object) -> None:
    """Blocking wrapper around `serve_unix` for use as a process entry point."""
    try:
        asyncio.run(serve_unix(server, socket_path, **kwargs))  # type: ignore[arg-type]
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as error:
        sys.stderr.write(f"[mcp-unix-socket] {error}\n")
        raise

# SPDX-License-Identifier: Apache-2.0
"""
MCP over a Unix domain socket.

The specification defines two standard transports, stdio and Streamable HTTP,
and permits custom ones. It also says what a custom byte-stream transport
should do:

    Custom transports that run over a reliable bidirectional byte stream
    (e.g., Unix domain sockets or TCP) SHOULD reuse the stdio framing rather
    than defining a new one.

This package does that: newline-delimited JSON-RPC over a Unix socket, with the
socket created 0600 and the peer's uid checked before the first message.
"""

from importlib.metadata import PackageNotFoundError as _PackageNotFoundError
from importlib.metadata import version as _pkg_version

from ._local import (
    IS_WINDOWS,
    open_local_connection,
    open_local_transport,
    serve_local,
    serve_loopback,
)
from ._peercred import PeerCredentialUnavailable, peer_uid
from ._serve import (
    DEFAULT_MAX_MESSAGE_BYTES,
    MAX_SOCKET_PATH_BYTES,
    SocketInUse,
    SocketPathTooLong,
    default_max_connections,
    serve_unix,
    serve_unix_forever,
)
from ._streams import UDSReadStream, UDSWriteStream

__all__ = [
    "DEFAULT_MAX_MESSAGE_BYTES",
    "IS_WINDOWS",
    "MAX_SOCKET_PATH_BYTES",
    "PeerCredentialUnavailable",
    "SocketInUse",
    "SocketPathTooLong",
    "UDSReadStream",
    "UDSWriteStream",
    "default_max_connections",
    "open_local_connection",
    "open_local_transport",
    "peer_uid",
    "serve_local",
    "serve_loopback",
    "serve_unix",
    "serve_unix_forever",
]
# Single-sourced from the installed distribution metadata so a wheel built
# from a different source tree reports the version it shipped with. A
# "0.0.0" fallback is the conventional sentinel for "not installed yet",
# e.g. running from a checkout without `pip install -e`.
#
# The exception is imported under a private name: importing it plainly left
# `PackageNotFoundError` bound in this namespace, so a caller could read
# `mcp_unix_socket.PackageNotFoundError` while every other public name is in
# `__all__` and documented. `__version__` is public by convention and not in
# `__all__`, which is why the surface test below cannot see either one.
try:
    __version__ = _pkg_version("mcp-unix-socket")
except _PackageNotFoundError:
    __version__ = "0.0.0"

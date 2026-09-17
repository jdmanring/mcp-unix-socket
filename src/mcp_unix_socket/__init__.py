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

from ._local import (
    IS_WINDOWS,
    open_local_connection,
    principals_with_access,
    serve_local,
    serve_loopback,
)
from ._peercred import PeerCredentialUnavailable, peer_uid
from ._serve import (
    MAX_SOCKET_PATH_BYTES,
    SocketPathTooLong,
    DEFAULT_MAX_MESSAGE_BYTES,
    SocketInUse,
    serve_unix,
    serve_unix_forever,
)
from ._streams import UDSReadStream, UDSWriteStream

__all__ = [
    "DEFAULT_MAX_MESSAGE_BYTES",
    "IS_WINDOWS",
    "PeerCredentialUnavailable",
    "principals_with_access",
    "MAX_SOCKET_PATH_BYTES",
    "SocketInUse",
    "SocketPathTooLong",
    "UDSReadStream",
    "UDSWriteStream",
    "open_local_connection",
    "peer_uid",
    "serve_local",
    "serve_loopback",
    "serve_unix",
    "serve_unix_forever",
]
__version__ = "0.1.0"

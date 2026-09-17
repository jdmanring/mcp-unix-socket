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

from ._serve import serve_unix, serve_unix_forever
from ._streams import UDSReadStream, UDSWriteStream

__all__ = ["UDSReadStream", "UDSWriteStream", "serve_unix", "serve_unix_forever"]
__version__ = "0.1.0"

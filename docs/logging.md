# Logging

What the package logs, at which level, and the two client behaviors that look like faults
and are logged as healthy.

The package logs to the `mcp_unix_socket` logger and never configures logging itself,
so a host application's handlers and levels are left alone. Nothing is emitted
above DEBUG on a healthy connection; a refused peer logs a warning naming both
uids, and a failed session logs an error with the traceback.

A client that disconnects before its reply is written is a healthy connection
for this purpose. Health probes do it routinely, killing the client as soon as
they have an answer, and the hangup is logged at DEBUG wherever it surfaces: a
write into the closed socket, a read that sees the reset, the close. A client
framing with `Content-Length` headers, as the Language Server Protocol does,
gets one warning naming the framing this transport expects and the session
ends, rather than a decode error per frame.

A malformed frame is logged at ERROR and dropped, and no JSON-RPC error reply
is sent for it. That matches the SDK's stdio transport in the release this
package is built against, whose dispatcher logs a deserialize failure and
returns without answering, so a client sees the same silence on both
transports. A peer that keeps sending them is cut off: ten consecutive
malformed frames end the session, and a message nested deeper than the
interpreter's recursion limit counts as one of them rather than crashing the
reader.

`UDSWriteStream.send` raises `anyio.BrokenResourceError` when the peer has
gone, because that is the type the SDK's dispatcher recognizes as a closed
stream and drops the reply for. A caller driving the stream directly should
catch that type.

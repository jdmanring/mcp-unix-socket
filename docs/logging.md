# Logging

Every line the package can emit, its level and its message, and the two client
behaviors that look like faults and are logged as healthy.

The package logs to the `mcp_unix_socket` logger and never configures logging itself,
so a host application's handlers and levels are left alone. Nothing is emitted
above DEBUG on a healthy connection; a refused peer logs a warning naming both
uids, and a failed session logs an error with the traceback.

## Every line, by level

| Level | Message | When |
|---|---|---|
| INFO | `listening on <path> (mode 0600, max message N bytes)` | A Unix listener bound its own path. |
| INFO | `listening on inherited socket <name> (max message N bytes)` | `sock=` was passed, so a service manager owns the file. |
| INFO | `listening on 127.0.0.1:<port> (token authenticated)` | A loopback listener started; the address is the one written to `<endpoint>.port`. |
| INFO | `removing stale socket file at <path>` | `bind` found a socket file nothing is listening on, and it is being replaced. |
| WARNING | `refused connection from uid N, expected M` | The peer's uid differs from this process's. |
| WARNING | `refused connection with a bad or missing auth token` | `auth_token` was set and the first line did not match, or no line arrived within 5 seconds. |
| WARNING | `refusing connection: N of M connections already open` | A Unix-socket connection arrived at or over `max_connections` and was closed. |
| WARNING | `refusing loopback connection: N of M already open` | The same on the loopback transport, which carries its own copy of the cap. |
| WARNING | `refused loopback connection with a bad or missing token` | The loopback transport's token did not match, or no line arrived within 5 seconds. |
| WARNING | `peer sent a Content-Length header; this transport expects newline-delimited JSON-RPC...` | The client frames as LSP does; the session ends. |
| ERROR | `failed to deserialize MCP message: <exception>` | One frame was not valid JSON-RPC. It is dropped and the session continues. |
| ERROR | `too many malformed frames, ending session` | Ten consecutive frames failed to decode; the session ends. |
| ERROR | `read limit exceeded, ending session: the peer sent a line longer than this connection's N-byte ceiling...` | An inbound frame passed `max_message_bytes`; the session ends. |
| ERROR | `refusing connection, <reason>` | The peer's uid could not be read, or there is no socket to ask. The connection is refused. |
| ERROR | `peer verification failed: <exception>` | Reading the peer credential raised `OSError`. The connection is refused. |
| ERROR | `session error: <traceback>` | The Unix listener: the SDK raised out of `Server.run` for one session, which ends while the listener keeps serving. |
| ERROR | `session error`, with the traceback on the lines below | The loopback listener, which formats the same event with `logger.exception`. The text is not colon-joined there, so do not match on `session error:` to catch both. |
| ERROR | `could not remove stale socket file: <exception>` | The stale-removal path could not unlink, so startup fails. |
| ERROR | `failed to send MCP message: <exception>` | A write failed for a reason other than the peer having gone. |
| ERROR | `error closing UDS write stream: <exception>` | The write stream's close raised. |
| ERROR | `unexpected error in UDS read loop` | The read loop raised something the package does not classify. |
| DEBUG | `peer disconnected: <exception>`, `peer disconnected before a write`, `peer gone at close` | The client left before its reply. Healthy: see below. |
| DEBUG | `queue full at close; consumer already stopped`, `queue full at shutdown`, `read loop ended with <exception>` | Teardown with a consumer that has already stopped. |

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

The read-limit line is the one message written for the other end's operator,
not for this process's. The peer is a separate process and set its own
`max_message_bytes` when it connected, so this server's ceiling is not visible
to it and it cannot tell that it overshot one. A client author sees only the
SDK's `ExceptionGroup`, with no cause in it. The ceiling and the direction are
therefore in this one ERROR line and nowhere else: `N-byte ceiling` is the
limit in force on this side, and "the peer sent a line longer than" says which
direction was refused. That is why the number is read from the live reader
rather than from a constructor argument, which could disagree with the one in
force.

`UDSWriteStream.send` raises `anyio.BrokenResourceError` when the peer has
gone, because that is the type the SDK's dispatcher recognizes as a closed
stream and drops the reply for. A caller driving the stream directly should
catch that type. It raises `ValueError` for a frame over `max_message_bytes`
before anything is written, and the connection is still usable after that: the
refusal means this message will not go, not that the peer left.

To watch a server, configure logging and set the level you want:

```python
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
```

`level=logging.INFO` shows when a listener started, when a stale socket was
replaced, and why each refused connection was refused; nothing on this logger
is above INFO unless something went wrong for that connection. Set
`level=logging.DEBUG` to add the healthy hangup lines listed in the table
above.

# Limits: message size and connections

The two ceilings the transport enforces, why each is derived rather than fixed, and what
happens at the limit.

## Message size

asyncio's stream default is 64 KiB, and a line over the limit raises rather
than truncating. One ordinary tool result exceeds it: a file read, a search
result, a directory listing. The default here is 32 MiB, adjustable with
`max_message_bytes`.

The limit binds whichever side is doing the reading, so a client left on
asyncio's default cannot read a large response from a server willing to send
it. `open_local_connection` applies the same default on the client, which is
the main reason to use it over `asyncio.open_unix_connection`.

An inbound message that exceeds the limit ends the session rather than being
skipped. The reader is left positioned inside a message with no way to find
the next boundary, so continuing would parse the tail of one message as the
whole of the next.

A failure here is diagnosed from the reading side's log, because that is the
only place the cause exists. The peer's own ceiling was fixed at its own
connect, so it cannot see this connection's, and a write over it completes with
no error anywhere. A client author therefore sees only the SDK's
`ExceptionGroup: unhandled errors in a TaskGroup`, with nothing naming the
limit. The transport logs the ceiling and the direction at the point of
failure, on the `mcp_unix_socket` logger, so configure that logger on the
reading side before debugging a session that ends early.

An outbound message that would exceed it is refused before a byte is written.
The SDK's dispatcher turns that refusal into a JSON-RPC error reply naming
both sizes, and the session continues: a tool result too large for the
client's reader costs that one call, not the connection.

## Connections

Every open connection costs the serving process two descriptors: the accepted
socket and the asyncio transport's. Measured at 2.00 per connection on Linux,
CPython 3.13 (`fd_probe.py` at the time of writing: 9 descriptors before, 49
after 20 idle connections), so an uncapped listener can be run out of
descriptors by any process running as the same user, which the peer-uid check
cannot prevent because the process is that user.

The cap is derived from the process's own descriptor limit rather than fixed
at a number, because the resource being budgeted is descriptors: the same
literal is generous where `RLIMIT_NOFILE` is 262144 and fatal where it is
1024, which is what a systemd unit gets by default. `default_max_connections()`
reports what this process would use: 64 descriptors of headroom are set aside
first, then the remainder is halved, since each connection costs two
descriptors, and the result is floored at 16. Written as arithmetic,
`max(16, (RLIMIT_NOFILE - 64) // 2)`. On this host, where the soft limit is
262144, that is 131040.

To print it before you size anything:

```python
from mcp_unix_socket import default_max_connections

print(default_max_connections())  # 131040 at RLIMIT_NOFILE=262144
```

A service manager usually hands the process a lower limit than your shell has,
so read the number in the process that serves, not the one you started it from.
Under `systemd`, `LimitNOFILE=` in the unit decides it; without one the unit
gets 1024 and the cap comes out at 480.

Measured under a 1024 limit: 508 idle connections, none of which ever sent a
byte, were enough to exhaust the process and make a legitimate client unable
to connect. The server recovered once they were released, so the exposure is
a window rather than a permanent failure, but it is a window any same-user
process can open.

At the cap a new connection is closed rather than queued, matching the SDK's
own `max_sessions` behavior on Streamable HTTP: sessions already open are
never disturbed, and room frees as clients leave. Pass a number to set the cap
yourself; `max_connections=None` is the sentinel for the derived default, not
for no cap, and there is deliberately no spelling that removes it. A cap of
zero or less is refused rather than read as "unlimited", because a listener
with no ceiling is the exposure this exists to close.

Each connection runs as its own task on the server's event loop, and nothing
here moves a call off it. A handler that blocks the loop therefore starves
every other session for its duration, and `max_connections` does not help: the
cap bounds how many sessions exist, not how the loop is shared between them. A
synchronous call inside an `async def` handler is the usual cause, so wrap it
in `asyncio.to_thread`. A single client is not exempt either, since a blocked
loop cannot service that client's own reads while it is blocked.

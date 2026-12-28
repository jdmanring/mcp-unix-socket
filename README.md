# mcp-unix-socket

Serve a Model Context Protocol server over a Unix domain socket.

For a person running a long-lived local MCP server that several clients reach
on one machine, with access decided by file permissions and a kernel check of
the connecting process. It does not fit when the client is on another machine
(the SDK's HTTP transport does that) or when the server's lifetime should be
tied to one client (stdio already does that); see [Windows](#windows) for the
loopback fallback the one platform without `AF_UNIX` gets instead.

## Quick start

Install with the `uv add` line under [Install](#install), which pins a
release tag.

A server and a client talking over one socket, in one process so it runs as
written. In a deployment they are separate processes; the sections below take
each half in full.

```python
import asyncio
import os

from mcp import Client, types
from mcp.server import Server
from mcp_unix_socket import open_local_transport, serve_unix

SOCKET = "/run/user/1000/my-server.sock"


async def main():
    server = Server("my-server", version="1.0.0")

    async def handle_list_tools(_req, _params):
        return types.ListToolsResult(
            tools=[types.Tool(name="ping", description="ping", inputSchema={"type": "object"})]
        )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)

    task = asyncio.create_task(serve_unix(server, SOCKET))
    while not os.path.exists(SOCKET):  # the bind is inside the task
        await asyncio.sleep(0.01)

    async with Client(open_local_transport(SOCKET)) as client:
        print(await client.list_tools())

    task.cancel()


asyncio.run(main())
```

That prints the tool list. From there: [Serve](#serve) covers the server half,
[Connect](#connect) the client half and the `socat` bridge that lets any
existing MCP client reach the socket, and [Security](#security) explains the
peer-uid check that runs before a byte is read.

## About the name

The Unix socket is the product and the loopback listener is the fallback for
the one platform without `AF_UNIX`. That is why the name says socket rather
than something covering both: a name describing the fallback equally would
describe the design less accurately, not more. See [Windows](#windows) for what
the other half does and why it needs a shared secret where the socket needs
only file permissions.

## Why this exists

The protocol defines two standard transports, stdio and Streamable HTTP, and
allows custom ones. For a local server, neither standard transport is a good
fit: stdio ties the server's lifetime to one client subprocess, and HTTP opens
a port on the machine. A Unix socket gives a long-lived server that several
clients can reach, with access controlled by the filesystem.

People build this by hand. A recurring shape on Hacker News in 2026 is a hub
daemon on a Unix socket that several agent sessions share, described in its
own announcement as "same-host only, no auth". Another is a daemon that holds
the secrets and exposes them over a socket so the agent never sees them. Each
one wrote its own transport, and none checked who was on the other end of the
socket. This package is that transport, with the check.

The specification anticipates this and says what such a transport should do:

> Custom transports that run over a reliable bidirectional byte stream (e.g.,
> Unix domain sockets or TCP) SHOULD reuse the stdio framing rather than
> defining a new one: the stdio binding is just newline-delimited JSON-RPC over
> a byte stream.

This package follows that. Messages are newline-delimited JSON-RPC, identical
to the stdio binding, carried over `AF_UNIX`.

Neither official SDK ships such a transport, and the Python SDK's documented
answer to "connect to a server that is already running" is HTTP. This package
is the socket option.

That is a search result rather than an assumption, and it is dated because a
claim about what exists ages: as of 2026-09-26, a code search across both SDK
repositories for `AF_UNIX`, `open_unix_connection` and `start_unix_server`
returns no file, seven candidate names on PyPI all return 404, and the one
project found speaking MCP over `AF_UNIX` is a Go multiplexer that dials
sockets without checking who is at the other end. It is a consumer of servers
like this one, not an alternative to it.

The name check re-runs in one line. All seven returned 404 when this was
written, and the block below checks all seven rather than a sample, since a
subset returning 404 is not the claim:

```sh
for n in mcp-unix-socket mcp-uds mcp-socket mcp-ipc mcp-unix mcp-socket-transport fastmcp-socket; do
  printf '%s: %s\n' "$n" "$(curl -s -o /dev/null -w '%{http_code}' https://pypi.org/pypi/$n/json)"
done
```

The code search is `gh search code` for the same three symbols over the SDK
repositories, bounded by the SDK revision this package is built against, which
Install and SDK compatibility both name. This paragraph is the only part of
this document that ages, so re-run both before trusting the date on it.

## Install

Git-only. The package is not on PyPI.

```sh
uv add "mcp-unix-socket @ git+https://github.com/jdmanring/mcp-unix-socket@v0.2.0"
```

Requires Python 3.12 or later and `mcp` 1.8.0 or later, the first release
with `SessionMessage`; developed against 2.2.0.

Pin a tag rather than `main`. The default branch moves between releases, and
a dependency that resolves differently tomorrow is a build that cannot be
reproduced. Do not install `v0.1.0`: it predates the connection cap, the
OpenBSD peer-credential fix, the `cleanup_socket` guard, the single-identity
change and the client transport, and its `serve_unix` still takes the
`server_name` and `server_version` arguments that were removed.

## Serve

```python
from mcp import types
from mcp.server import Server
from mcp_unix_socket import serve_unix_forever

server = Server("my-server")

async def handle_list_tools(_req, _params):
    return types.ListToolsResult(
        tools=[types.Tool(name="ping", description="ping", inputSchema={"type": "object"})]
    )

server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)

serve_unix_forever(server, "/run/user/1000/my-server.sock")
```

`serve_unix` is the async form, for when you already have a running loop.
Neither creates the parent directory; the socket path must sit somewhere that
already exists.

Put the socket under `$XDG_RUNTIME_DIR` (`/run/user/<uid>`) rather than `/tmp`.
It is a tmpfs owned by the user, mode 0700, cleared when the last session ends,
so a stale socket cannot outlive a login and no other user can traverse it.

| Argument | Default | Meaning |
| --- | --- | --- |
| `server` | required | An `mcp.server.Server` with its handlers already registered. |
| `socket_path` | required | Where to bind. An existing file at the path is replaced if nothing is listening on it. |
| `sock` | `None` | A listening `AF_UNIX` socket to serve on instead of binding `socket_path`. See Socket activation. |
| `require_same_uid` | `True` | Close a connection whose peer uid differs from this process's, or whose uid cannot be determined. See Security. |
| `auth_token` | `None` | Require a shared secret as the connection's first line, in addition to the uid check. |
| `max_message_bytes` | 32 MiB | Largest single JSON-RPC message, in either direction. |
| `max_connections` | From `RLIMIT_NOFILE` | Concurrent connections; one over the cap is closed. `None` derives it, `default_max_connections()` reports the value. See Connections. |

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
socket and the asyncio transport's. Measured at 2.00 per connection on
Linux 3.13, so an uncapped listener can be run out of descriptors by any
process running as the same user, which the peer-uid check cannot prevent
because the process is that user.

The cap is derived from the process's own descriptor limit rather than fixed
at a number, because the resource being budgeted is descriptors: the same
literal is generous where `RLIMIT_NOFILE` is 262144 and fatal where it is
1024, which is what a systemd unit gets by default. `default_max_connections()`
reports what this process would use: 64 descriptors of headroom are set aside
first, then the remainder is halved, since each connection costs two
descriptors, and the result is floored at 16. Written as arithmetic,
`max(16, (RLIMIT_NOFILE - 64) // 2)`. On this host, where the soft limit is
262144, that is 131040.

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

## Connect

No MCP client speaks `AF_UNIX` directly, because the transport is not one of
the two the specification standardizes. The framing is byte-identical to
stdio, so `socat` bridges the two with no adapter code:

```sh
socat - UNIX-CONNECT:/run/user/1000/my-server.sock
```

That is a working stdio MCP server on its own stdin and stdout, which is what
a client configuration wants as its `command`:

```json
{
  "mcpServers": {
    "my-server": {
      "command": "socat",
      "args": ["-", "UNIX-CONNECT:/run/user/1000/my-server.sock"]
    }
  }
}
```

The client's lifetime then governs the bridge, not the server: the server
keeps running, and a second client gets its own `socat` and its own session.
That is the property stdio cannot give you.

A server started with `auth_token` needs the token sent before the MCP
bytes. The handshake is the connection's first line, so the bridge has to
write it first and then splice stdin behind it. The `socat` line above sends
nothing and is refused; this form carries the token:

```sh
{ printf '%s\n' "$MY_TOKEN"; cat; } | socat - UNIX-CONNECT:/run/user/1000/my-server.sock
```

As a client configuration, that same shape goes in the command. Read the
token from the environment rather than inlining it, since a client config is
often a file other people can read. `"the shared secret"` below is a
placeholder for the string the server was started with, not a default:

```json
{
  "mcpServers": {
    "my-server": {
      "command": "sh",
      "args": [
        "-c",
        "{ printf '%s\\n' \"$MY_TOKEN\"; cat; } | socat - UNIX-CONNECT:/run/user/1000/my-server.sock"
      ],
      "env": { "MY_TOKEN": "the shared secret" }
    }
  }
}
```

If the socket is absent, `socat` exits non-zero at once and the client reports
the server as failed to start, which is the behavior you want. To check a
server by hand without a client, send the three opening messages. The
`protocolVersion` here is illustrative; the SDK's negotiated default is
`2025-03-26`, and any version the server accepts is fine for a probe:

```sh
printf '%s\n' \
 '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}' \
 '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
 '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' \
 | socat - UNIX-CONNECT:/run/user/1000/my-server.sock
```

An initialize result and a tool list come back on stdout.

### From Python

For a client you are writing yourself, the package supplies the transport. The
SDK has no Unix-socket client, but `mcp.Client` accepts any async context
manager that yields a read and a write stream, which is what
`open_local_transport` is:

```python
from mcp import Client
from mcp_unix_socket import open_local_transport

async with Client(open_local_transport("/run/user/1000/my-server.sock")) as client:
    tools = await client.list_tools()
```

Every `Client` option is still yours, because this is the transport rather than
a client: `mode`, `read_timeout_seconds` and the callbacks all pass through
unchanged.

Against a server started with `auth_token`, pass the same secret to the
transport. The handshake happens as the connection opens, so there is nothing
for the caller to send first:

```python
async with Client(open_local_transport(endpoint, auth_token=token)) as client:
    tools = await client.list_tools()
```

`open_local_connection` takes the same arguments, and `loopback` on either
forces or forbids the Windows transport rather than letting the platform
decide, which is what a test wants.

Use it rather than composing the connection yourself. `max_message_bytes` is
two independent ceilings, the reader's and the writer's, and they govern
opposite directions: the reader bounds what the client can receive, the writer
what it will send. A value applied to one and left default on the other lets a
frame through that the peer then rejects, and the peer ends the session for it.
`open_local_transport` applies one value to both, and the same reasoning is why
`open_local_connection` sets it rather than leaving asyncio's 64 KiB default.

### There is no reconnect

An MCP session is stateful: the initialize handshake, the negotiated protocol
version, and whatever server-side context the session holds. Reconnecting is
therefore not resuming, it is starting a different session, and anything the
caller held across it (subscriptions, resource handles, roots) now points at a
session that no longer exists. The SDK's own transports do not retry either,
and its dispatcher is single-shot.

So a retry is the caller's to make, which means constructing a new `Client` and
re-establishing whatever the application needs. That is a policy decision about
your application's state, not something a transport can make for you.

## Security

Three measures. The first two are on by default.

The socket is created with mode `0600`, so only the owning user can open it.
A Linux abstract-namespace name (`\0name`) is refused for that reason: it has
no file, so it has no mode, and any process on the host could connect.
There is no port, so there is no Host or Origin header to validate and nothing
for a page in the user's browser to reach. That is the concrete difference
from Streamable HTTP on localhost: the Python SDK's HTTP transport ships its
DNS-rebinding guard off by default, for backwards compatibility, so a local
HTTP server on the defaults accepts a request from any origin.

Each connection's peer uid is checked before any message is read, and a
connection from another uid is closed. `getpeereid(2)`, reached with `ctypes`,
answers on macOS and the BSDs; Linux answers through `SO_PEERCRED`. The
`getpeereid` branch is preferred wherever it resolves, because it reports the
credentials as two integers and has no struct layout to get wrong.

That preference is deliberate. OpenBSD defines `SO_PEERCRED` too, but lays out
`struct sockpeercred` as `(uid, gid, pid)` where Linux's `struct ucred` is
`(pid, uid, gid)`, so reading it the Linux way returns the peer's **gid** as
the uid. On an account whose uid differs from its gid that refuses the user's
own connection to their own server; measured on OpenBSD 7.9 running as uid 2 /
gid 5, which logged `refused connection from uid 5, expected 2`. The
`getpeereid` branch sidesteps it rather than special-casing the struct, and
`SO_PEERCRED` is now used only on Linux, where the layout is the one above.

Where neither interface is available the connection is **refused**, because a
check that could not run has not passed. `require_same_uid=False` turns the
whole check off, for a socket deliberately shared through group permissions.

`auth_token` adds a shared secret, sent as the connection's first line and
compared with `secrets.compare_digest` so a wrong token cannot be recovered a
character at a time from how long the comparison took. It is what makes a
group-shared socket defensible, and it is required rather than optional on the
Windows transport below, which has no peer credential to check.

### Path length

A socket address is a fixed-size field: 108 bytes on Linux, 104 on macOS and
the BSDs (FreeBSD 15.1 measured at the boundary: a 103-byte path binds, 104
raises). An overlong path is rejected before the server does any work, with
`SocketPathTooLong` naming both numbers, rather than failing at `bind` with an
`OSError` that names neither. This is easy to hit on macOS by accident, where
the default temporary directory is already about 100 bytes deep, so put the
socket somewhere shallow there.

### Starting over an existing socket

A socket file left behind by a killed process has to be told apart from one
held by a running server, because the difference decides whether removing the
file is recovery or sabotage. The bind asks first: `bind(2)` refuses every
occupied path, a live socket, a stale socket file and a regular file alike,
with `EADDRINUSE` (measured on Linux), so two servers starting together
cannot both take a path, and there is no check-then-unlink window for the
loser to slip through. Only after the kernel refuses is the occupant asked
about, by connecting: a successful connection means the path is in use and
`SocketInUse` is raised; a refused connection means the file is stale, so it
is removed and the bind retried once. Anything else, a timeout or a
permission error, leaves the question open and is treated as in use, because
an open question is not license to delete another process's socket. A second
`EADDRINUSE` on the retry means another process took the path in between,
and that raises `SocketInUse` too.

The unlink on that recovery path is the one window left. Between the probe
and the unlink, a process able to write in the socket's directory could put a
different file at the name and have this server remove it. POSIX offers no
unlink that checks the inode, so the window cannot be closed portably; it is
bounded by the directory's permissions, which is one reason the socket belongs
under `$XDG_RUNTIME_DIR`, mode 0700, rather than in `/tmp`.

## Windows

Windows has no Unix domain sockets and none of the credential machinery that
makes them safe. `serve_local` uses the Unix socket wherever it exists and
falls back on Windows to a listener on an ephemeral loopback port, guarded by
a 256-bit secret written to `<endpoint>.token` with an ACL restricting it to
the current user. A client proves it can read that file by sending the token
as its first line.

```python
from mcp_unix_socket import serve_local, open_local_connection

# Serve and connect run in separate processes in a real deployment, since
# the server lives at the endpoint and a client reaches it across that
# boundary. In one process they must run concurrently, e.g. with
# `asyncio.create_task(serve_local(...))`, otherwise `serve_local` never
# returns and the second line is never reached.
await serve_local(server, "/run/user/1000/my-server.sock")
reader, writer = await open_local_connection("/run/user/1000/my-server.sock")
```

This is weaker than `SO_PEERCRED`: any local process able to read the token
file can connect, where the Unix socket is guarded by the kernel's own view of
who is calling. It is a fallback, not an equal, and it is why the Unix socket
is preferred wherever it exists.

`serve_local` is the same call on both platforms, but the Unix-only arguments
(anything `serve_unix` accepts beyond `max_message_bytes` and
`max_connections`) are refused on Windows with a `TypeError` naming them,
before any file is written. They are not ignored: a silently dropped
`require_same_uid=False` or `auth_token` would leave a caller believing a
boundary was in place that the loopback transport does not implement.

The loopback server is `serve_loopback`, a function in its own right rather
than a branch inside `serve_local`, so the tests exercise the token handshake
on every platform and not only where the fallback is used.

The ACL is the whole access control here, and `chmod` does not apply on
Windows, so a failure to set it raises rather than warns: a token file left
under inherited permissions is a secret every local process can read while the
transport still advertises a boundary. `st_mode` cannot confirm it either,
because Windows reports 0o666 for a file `icacls` has locked to one account, so
the test reads the ACL itself.

## SDK compatibility

Built and tested against `mcp` 2.2.0. The transport calls only `Server.run`
and `Server.create_initialization_options`, both stable across the 1.x and 2.x
SDKs.

Four 1.x idioms do not survive into 2.x, and are fixed here. They are worth
knowing if you port a transport of your own:

- `JSONRPCMessage` is a union alias in 2.x rather than a model, so
  `JSONRPCMessage(**data)` raises `TypeError: 'types.UnionType' object is not
  callable`. Build one through a `pydantic.TypeAdapter` instead.
- `InitializationOptions` no longer accepts `client_capabilities`.
- The 2.x server runner closes the streams itself, so both streams must
  implement `aclose()`. A 1.x stream that only had context-manager exits
  raises `AttributeError` partway through the session.
- **The server's identity belongs to the `Server`, not to the transport.**
  A 1.x-style `initialization_options=InitializationOptions(server_name=...,
  server_version=...)` is read only by the legacy `initialize` handshake. The
  2026-07-28 era stamps `serverInfo` from the `Server`'s own constructor
  fields (`Server(name, version=...)`), and never consults those options. A
  transport that passes identity separately therefore serves two different
  identities: the arguments it was given to legacy clients, and the Server's
  own to modern ones. This package has no such arguments, and calls
  `create_initialization_options()` so both eras read one source.

  **The version is easy to lose in this move, because the SDK defaults it to
  the empty string.** `Server(name)` is a valid constructor whose `version` is
  `''`, so a caller porting away from the removed transport arguments will
  find that removing them makes the server start and report a blank version to
  modern-era clients, with nothing raised to say so. Pass it explicitly:
  `Server(name, version="1.2.3")`. On stdio the same process still reports the
  `InitializationOptions` version to legacy clients, so the two eras disagree
  again, in a new place, until the `Server` itself carries it.

Tool registration changed too, though that is a server concern rather than a
transport one: the `@server.list_tools()` decorators are gone, replaced by
`Server.add_request_handler`, and a handler returns a concrete result type
rather than a `ServerResult` wrapper. Its middle argument is the **params**
model, not the request model. Passing `CallToolRequest` where
`CallToolRequestParams` belongs makes every call to that tool fail validation
with `-32602 Invalid request parameters`, and the mistake hides on `tools/list`,
whose params are absent and so are never validated.

## Status

Extracted from a memory server that had been running this transport, then
ported to the current SDK. The framing, the permission mode and the peer check
are unchanged from the original; the fixes listed under SDK compatibility above
were needed to make it run against `mcp` 2.x.

The code and documentation are written with the assistance of AI tools.

The tests, run over a real socket rather than a mock: an initialize and
`tools/list` round trip, the 0600 mode, recovery from a stale socket file left
by a previous process, refusal to take over a socket another process is still
serving, that liveness is decided by file type rather than by the errno of a
failed connect, an overlong socket path refused before binding with both
numbers in the message, a connection from another uid refused before a byte is
read, a connection whose uid cannot be determined refused for the same reason,
a malformed frame not ending the session, a message larger than the
asyncio default crossing in both directions, that a read over the limit logs
the limit and the direction, the token handshake on the
loopback transport and its file permissions, two clients served concurrently,
that the package never calls `logging.basicConfig`, that canceling the
serve task settles within a second while a client is still connected, with the
socket file unlinked, that a listening socket inherited from a service manager
is served and its path left alone, that the `cleanup_socket` guard asks the
event loop rather than the module helper, that `serve_unix` refuses both or
neither of `socket_path` and `sock`, that an abstract-namespace name is
refused, that the Linux peer uid is read unsigned, that blank lines on the wire
are not counted as malformed frames, that a reply over the size limit costs one
call rather than the session, that both a Unix socket and a loopback endpoint
report the same `serverInfo` on the legacy and the modern protocol era, that a
connection over the cap is refused while open sessions keep working, on the
Unix listener and the loopback one separately since each carries its own copy
of the cap, that a cap
of zero or less is refused by both rather than read as unlimited, that closing the read
stream returns even with a full queue, that `receive()` drains the same queue
as iteration and ends it the way the protocol does, that ten consecutive
malformed frames end the session while nine followed by a good one do not,
that a deeply nested frame counts as malformed rather than ending the session
with an internal error, that two servers starting together on one path leave
one winner with the path's inode unchanged, and that a server taking the path
during stale recovery is refused,
that a client which hangs up mid-reply is dropped at DEBUG rather than logged
as a handler crash, in three disconnect shapes over a Unix socket and two over
loopback, one reaching the read side and one the write side, that a connection
which closes before sending a request ends rather than holding its session
task and a slot under the cap, that a client framing with `Content-Length`
gets one warning naming the framing this transport expects rather than a
decode error per frame, that a failing credential call is refused the same
way as a missing one,
that `serve_unix_forever` writes a server error to stderr under the package's
prefix and re-raises it, and that an SDK
`Client` driving this package's own transport completes a large round trip in
both directions and completes the token handshake against a server started
with `auth_token`, and that the Quick start block above runs as written when
it is extracted from this file. The Unix-specific ones skip on Windows.

That is a summary of what the suite covers rather than an inventory of it, and
it is worth reading as one: it names the behaviors a reader would otherwise
have to infer, not every test. The suite is the authority, and a behavior
added without a line here is a documentation gap rather than a test gap.

The CI workflow runs the suite on Linux, macOS and Windows across CPython 3.12
and 3.13. While the repository is private the job is skipped, since Actions
minutes are metered there, and the gate is the suite run locally on both
Python versions, plus the real-platform runs recorded under Platform
verification below for code whose behavior is the platform's.

### Platform verification

Each platform's transport was also run outside CI, on the platform itself,
because the parts that differ are the parts a Linux run cannot reach.

Every row below ran after the three stream-contract commits, `e433bd7`,
`44627b4` and `509384d`. The hangup fix passes on all five platforms in the
table. The sticky end of stream and the `Content-Length` warning pass on the
four with a Unix socket, because their tests drive one and skip on Windows.

One hangup shape is a kernel claim rather than a transport one. A client that
closes with replies still unread gets the server a reset on Linux, and a clean
end of stream on macOS, FreeBSD and OpenBSD over a Unix socket, and on FreeBSD
and OpenBSD over TCP as well. Where the reply is end of stream, the `unread`
shape reaches no hangup path, so the tests drop it there by a list of measured
platforms rather than letting it pass with nothing exercised.

The bind-first takeover in 0.2.0 is measured on Linux and on FreeBSD, re-run
2026-12-28: the stale-socket replacement, two servers starting together, and
the rival that takes the path during stale recovery all pass there by name. No
row above has run it yet.

| platform | verified on | what it establishes |
| --- | --- | --- |
| Linux | 6.18 / 7.2, CPython 3.13, `509384d` | `SO_PEERCRED`, and the three stream-contract fixes |
| macOS | 26.5.2, x86_64, CPython 3.12, `mcp` 2.2.0, re-run 2026-10-06 at `7697a23` plus the macOS half of the `68b16d4` test gate | The three stream-contract fixes: the Unix-socket `reset` and `close` hangup shapes and both loopback shapes pass by name, as do the sticky end of stream and the `Content-Length` warning. `getpeereid(2)` through ctypes and both client-transport tests. Not the `None` guard in `_bsd_peer_uid`: it tests the same global `peer_uid` selects that branch by, so no run on a real platform can reach it. It is covered by a direct call in `tests/test_hardening.py`, whose negative control is the guard's removal. The Unix-socket `unread` shape failed its reached-the-path assertion before the gate, because a close with replies unread is a clean end of stream over a Unix socket here and a reset over TCP. 66 passed, 3 skipped: the Windows `icacls` test, the Linux `SO_PEERCRED` test, the `cleanup_socket` guard |
| FreeBSD | 15.1-RELEASE-p1, amd64, CPython 3.12, re-run 2026-12-28 at `087409b` | The bind-first takeover of 0.2.0, the stale-socket replacement, the two servers starting together and the rival that takes the path during stale recovery, and the deeply nested frame counted as malformed rather than a crash: 66 passed, 5 skipped, the same five skips as the 2026-10-06 run below. The three stream-contract fixes: the `reset`, `close` and `mid-call` hangup shapes pass, the sticky end of stream passes, and `Content-Length` framing is named once. `getpeereid(2)` returning the right uid and `sun_path` at the boundary (a 103-byte path binds, 104 raises) hold from the 2026-09-20 run at `5f9bed2`, whose peer-credential code differs from this tree by one guard on a branch that run could not reach. One platform difference, from this run: closing a socket with replies still unread returns a clean end of stream here, where Linux answers with a reset, so the `unread` hangup shape reaches nothing and is skipped (63 passed, 5 skipped: the Windows `icacls` test, the Linux `SO_PEERCRED` test, the `cleanup_socket` guard, and the two `test_stands_alone` scans, which skipped because the tree was shipped without `.git`) |
| OpenBSD | 7.9, amd64, CPython 3.13, `mcp` 2.2.0, re-run 2026-10-06 at `68b16d4` | The three stream-contract fixes: the Unix-socket `reset` and `close` hangup shapes and the loopback `mid-call` shape pass by name, as do the sticky end of stream and the `Content-Length` warning. `getpeereid(2)`, and the two defects only this platform showed, found on 2026-09-20 at `c3a80e3` and passing again here. `SO_PEERCRED` is laid out as OpenBSD's `struct sockpeercred`, so reading it the Linux way returned the gid as the uid and refused a uid 2 / gid 5 account its own connection. And `asyncio.start_unix_server` here does not name `cleanup_socket` while the loop does, so the guard that tested the helper left the default on and unlinked an inherited socket's path. Both `unread` shapes failed their reached-the-path assertions before the gate, because a close with replies unread is a clean end of stream here over a Unix socket and over TCP; with the gate removed again they failed again. 67 passed, 1 skipped: the Windows `icacls` test |
| Windows | 11 build 26100, CPython 3.12.10, re-run 2026-10-06 at `4d29680` | loopback token handshake, `icacls` ACL, `serve_local` refusing the Unix-only arguments before any file is written, the loopback listener canceling its open sessions on shutdown, both protocol eras reporting one `serverInfo` on the loopback endpoint, the connection cap and the read-stream teardown on a platform with no `resource` module. And the hangup fix on the loopback transport: a dead peer surfaces as `WinError 64` on both the read and the write side, and both loopback hangup tests pass by name. Not the sticky end of stream or the `Content-Length` warning, whose tests drive a Unix socket and skip there (25 passed, 45 skipped) |

The macOS run is the one that mattered most. `getpeereid` is reached through
ctypes and had never executed anywhere: Linux takes the `SO_PEERCRED` branch
and Windows takes neither. Because the peer check fails closed, a wrong call
signature there would have refused every connection rather than degrading, and
a socketpair does not test it, since a real server gets its peer from
`accept`.

That run also found two defects no Linux test could see. Deciding whether a
leftover socket file is stale by connecting to it reads a different errno per
platform: Linux answers `ECONNREFUSED`, which means stale, while macOS answers
`ENOTSOCK`, which the ambiguous case treated as live, so the server refused to
start over any leftover file. Liveness is now decided by file type, which is
the same question on both. And `sun_path` holds 104 bytes there against 108 on
Linux, while the default temporary directory is already about 100 bytes deep,
so an ordinary path overran the address and `bind` raised an `OSError` naming
no limit. The length is now checked first, and reported with the path's size
and the platform's allowance.

## Socket activation

A service manager can bind the socket itself and hand the listening
descriptor to the server. The manager then owns the path, its mode and its
lifetime; the server starts with a socket that already has clients queued on
it, and a crash-restart does not drop a connection that arrived in between.
Pass the socket as `sock` instead of a path:

```python
import os, socket
from mcp_unix_socket import serve_unix_forever

# systemd: `ListenStream=%t/my-server.sock` in a .socket unit, fd 3 in the
# service.  s6: `s6-ipcserver-socketbinder -a 0600 /run/user/1000/my-server.sock
# python server.py`, fd 0.
fd = 3 if os.environ.get("LISTEN_FDS") else 0
sock = socket.socket(fileno=fd)
serve_unix_forever(server, sock=sock)
```

With `sock`, none of the stale-socket check, the `chmod` or the unlink at
shutdown runs, since the file is not the server's to manage. Set the mode in
the manager (`SocketMode=0600` for systemd, `-a 0600` for s6). The peer check
and `auth_token` still apply; they are about the connection, not the file.

`max_connections` is the transport's and does not move to the manager. A
systemd `.socket` unit can hold a backlog of connections the service has not
accepted, which looks like the same knob and is not: the backlog bounds what the
kernel queues before `accept`, while the cap bounds how many sessions the
process may hold open. Leave the cap defaulted unless the unit's descriptor
limit is deliberately lower than the process's, since the default is derived
from that limit.

## Shutdown

Cancel the task returned by `serve_unix`, or send the process an interrupt if
it runs under `serve_unix_forever`. Both listeners, the Unix-socket one and
the loopback one `serve_local` falls back to on Windows, cancel their open
sessions, close their socket, and remove the files they created: the socket
file on the Unix listener, the `.port` and `.token` files on the loopback one.
Neither waits on clients that are connected but idle.

That last part is the reason this does not call `asyncio.Server.serve_forever`.
On cancellation that method runs `close()` and then awaits `wait_closed()`
before the caller ever sees the `CancelledError`, and `wait_closed` waits for
every active handler. An MCP handler blocked reading from an idle client never
returns, so the await never finishes and no cleanup after it runs. Waiting on
an event nobody sets gives the same behavior with the cancellation delivered
to the code that can act on it.

Sessions are canceled rather than drained, so a shutdown can interrupt a tool
call that is still running. The transport hands its streams to `Server.run`
and never sees an individual call, so it cannot tell a busy session from an
idle one; a server that dispatches its own tools can, and can drain the busy
ones first. Where you control the clients, close them before shutting down.

`serve_unix_forever` does not install a `SIGTERM` handler. The default
disposition kills the process outright, so a socket file can outlive a
`kill`; the next start removes it. Install a handler that cancels the task if
you want the file cleaned up on `SIGTERM`.

## The whole public surface

Everything in `__all__`, so nothing exported here is undocumented.

### Serving

| Name | What it does |
|---|---|
| `serve_unix_forever(server, socket_path, ...)` | Blocking entry point. Serves until interrupted, then cleans up. |
| `serve_unix(server, socket_path, ...)` | The same, as a coroutine, for a caller that owns the event loop. `sock=` instead of `socket_path` serves on an inherited listening socket. |
| `serve_local(server, endpoint, ...)` | `serve_unix` where `AF_UNIX` exists, `serve_loopback` where it does not. |
| `serve_loopback(server, endpoint, ...)` | An ephemeral loopback port guarded by a shared secret, written to `<endpoint>.port` and `<endpoint>.token`. A function in its own right rather than a branch inside `serve_local`, so the token handshake is exercised by its own tests on every platform. |

### Connecting

| Name | What it does |
|---|---|
| `open_local_connection(endpoint, ...)` | Connects to a `serve_local` endpoint, whichever transport it landed on. Takes `max_message_bytes`, `auth_token` and `loopback`; returns the raw reader and writer for a caller driving its own transport. |
| `open_local_transport(endpoint, ...)` | The `mcp.Client` transport for a `serve_local` endpoint, applying one `max_message_bytes` to both directions. |
| `UDSReadStream`, `UDSWriteStream` | The stream pair the SDK's session is driven with, for a caller wiring its own transport. `UDSReadStream` implements the SDK's `ReadStream` protocol, so `receive()` and `async for` both work and drain the same queue. |

### Asking about the peer

| Name | What it does |
|---|---|
| `peer_uid(sock)` | The uid owning the process at the other end. |
| `PeerCredentialUnavailable` | Raised when the platform cannot report a peer credential on this socket. The peer check fails closed, so this **refuses the connection** as well: a check that cannot run has not passed. `require_same_uid=False` is the opt-out. |

### Constants and errors

| Name | Value here | Meaning |
|---|---|---|
| `IS_WINDOWS` | `sys.platform == "win32"` | Which half of the transport this platform gets. |
| `MAX_SOCKET_PATH_BYTES` | `107` on Linux, `103` elsewhere | What `sun_path` can carry, minus the terminator. macOS's default temporary directory is already about 100 bytes deep, so this is reached in practice rather than in theory. |
| `DEFAULT_MAX_MESSAGE_BYTES` | `33554432` (32 MiB) | The frame ceiling, so a peer cannot exhaust memory with one unterminated line. |
| `default_max_connections()` | `int` | The connection ceiling derived from this process's `RLIMIT_NOFILE`: `max(16, (limit - 64) // 2)`. `1024` where the platform has no descriptor limit to read. |
| `SocketPathTooLong` | | The path exceeds `MAX_SOCKET_PATH_BYTES`. Raised before binding, with both numbers in the message. |
| `SocketInUse` | | Another process is already listening there. Raised rather than unlinking, because unlinking a live socket steals it. |
| `__version__` | The installed version | Read from the distribution's own metadata, so a wheel built from a different source tree reports what it shipped with. `"0.0.0"` when the package is not installed, which is the conventional sentinel rather than an error. |

## Throughput

Measured on 2026-09-25, because nothing had ever put a number on this and a
consumer sizing a deployment has no other basis. One client, sequential calls,
over `serve_unix` on Linux 7.2.6, CPython 3.12.13, 24 CPUs:

| Payload | Calls/s | Latency | Bytes/s |
| --- | --- | --- | --- |
| 64 B | 12,200 to 13,200 | 73 to 80 us median, 107 to 130 us p99 | 2.1 MB/s |
| 1 MiB | 349 to 373 | 2.68 to 2.81 ms per call | 366 to 391 MB/s |

The small row's throughput is small because the work per call is fixed rather
than because anything is slow: the frame is about 168 bytes on the wire, so
12,700 calls/s is one call every 79 us regardless of how little is in it.

The configuration is part of the number: one connection, one call in flight at
a time, so this is per-session rate and not a concurrency figure. Frames are
newline-delimited JSON, so the cost is dominated by JSON encode and decode
rather than by the socket: the 1 MiB row moves about 370 MB/s, and the small
row's 75 us is far above the syscall cost of a 64-byte write. A server that
answers with large results, as a search or a file read does, is paying for
serialization.

Concurrency is a separate question and the table above does not answer it.
Measured 2026-09-26 with `benchmarks/throughput.py --concurrency 12`, twelve
clients sending one call each whose handler sleeps 250 ms, all issued in
parallel: wall time 0.260 s against 3.000 s if the transport serialized them.
So each connection is its own task on one event loop and the transport imposes
no queueing between sessions. That matters to a consumer only if it holds a
resource with a single-writer rule: several clients through one listener share
one process but not one writer's turn, so any mutual exclusion has to live
above the transport or in the store. This package cannot supply it, because it
sees a byte stream and never an individual call.

The probe is a measurement, not a load test. It reports what the transport does
at a client count on one machine with a handler that does no work. Its first
version reported a fake pass: without the `initialize` handshake the server
answers `-32602` in microseconds, and the probe read that rejection as
fast concurrency. It now asserts every reply is a result rather than an error,
which is the check that would have caught it.

These are single-host numbers on one machine and are here to give an order of
magnitude, not to be a benchmark. Nothing in the transport is tuned: there is
no buffer pooling and no size threshold that changes the write path.

Re-running them reproduces lower figures, and that is not a regression.
Measured 2026-09-26, four runs of the same code on the same host reported
10,485 to 12,802 calls/s where the floor above is 12,200, and 243 to 311
calls/s at 1 MiB where the floor is 349. Two candidate causes were checked and
neither explains it alone: the figures did not track load average (a run at
load 12.36 reported 11,047, within the range of runs at load 1.05), and this
host scales CPU frequency between roughly 3000 and 4800 MHz, which was not
held constant for either the published range or the re-runs. Until the
frequency is pinned, treat the range as the figure from one quiet session
rather than as an envelope, and read the script's own configuration line for
the conditions of any new run.

`benchmarks/throughput.py` produced them and is in the repository, so the
numbers above can be checked rather than taken on trust. It runs in seconds:
`uv run python benchmarks/throughput.py`, or `--concurrency N` for the second
measurement. It prints its CPU count and load average, because a figure
without its conditions cannot be compared against these.

## Logging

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

## License

Apache-2.0, matching the project this transport was extracted from.

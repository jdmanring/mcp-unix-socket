# Reference: the API

Every exported name, the serve and connect calls, and the constants. [docs/README.md](README.md)
lists the other documents.

## Serve

```python
from mcp import types
from mcp.server import Server
from mcp_unix_socket import serve_unix_forever

# Server(name) alone is valid but reports version "" to modern-era clients.
# See sdk-compatibility.md for why that is easy to lose.
server = Server("my-server", version="1.2.3")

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
The 1000 in the examples is this user's uid; use your own directory, which the
environment variable names on Linux. macOS has no such directory: pick a short
path instead, because the kernel's socket address is only 104 bytes there.

| Argument | Default | Meaning |
| --- | --- | --- |
| `server` | required | An `mcp.server.Server` with its handlers already registered. |
| `socket_path` | required | Where to bind. An existing file at the path is replaced if nothing is listening on it. |
| `sock` | `None` | A listening `AF_UNIX` socket to serve on instead of binding `socket_path`. See [Socket activation](lifecycle.md#socket-activation). |
| `require_same_uid` | `True` | Close a connection whose peer uid differs from this process's, or whose uid cannot be determined. See [Security](security.md). |
| `auth_token` | `None` | Require a shared secret as the connection's first line, in addition to the uid check. |
| `max_message_bytes` | 32 MiB | Largest single JSON-RPC message, in either direction. |
| `max_connections` | From `RLIMIT_NOFILE` | Concurrent connections; one over the cap is closed. `None` derives it, `default_max_connections()` reports the value. See [Connections](limits.md#connections). |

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
`protocolVersion` here is illustrative, and this drives the legacy handshake.
The SDK's current era is `2026-07-28` (its `LATEST_PROTOCOL_VERSION`), whose
first request is `server/discover` rather than `initialize`. This listener
answers both, but discover is version-gated, and both refusals are the gate
working rather than a fault: sent with no
`io.modelcontextprotocol/protocolVersion` envelope it is a legacy peer and gets
`-32601`, and sent stamped with an older version it gets `-32022` naming the
versions the server does support. Driving it by hand needs the envelope under
`params._meta`: protocolVersion and clientCapabilities are required, and
clientInfo is not. Measured: without clientInfo the server returns a
DiscoverResult, and without clientCapabilities it answers `-32602` naming that
key. The legacy handshake below is shorter to type and is the one a probe wants:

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
| `UDSReadStream`, `UDSWriteStream` | The stream pair the SDK's session is driven with, for a caller wiring its own transport. `UDSReadStream` implements the SDK's `ReadStream` protocol, so `receive()` and `async for` both work and drain the same queue. They end differently: `async for` stops on `StopAsyncIteration`, and `receive()` raises `anyio.EndOfStream`. Catch the one that belongs to the call you made. |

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
| `default_max_connections()` | `int` | The connection ceiling derived from this process's `RLIMIT_NOFILE`: `max(16, (limit - 64) // 2)`, so `480` at the 1024 a systemd unit gets without `LimitNOFILE=`. `1024` where the platform has no descriptor limit to read: Windows has no `resource` module, and an infinite limit takes the same branch. |
| `SocketPathTooLong` | | The path exceeds `MAX_SOCKET_PATH_BYTES`. Raised before binding, with both numbers in the message. |
| `SocketInUse` | | Another process is already listening there. Raised rather than unlinking, because unlinking a live socket steals it. |
| `__version__` | The installed version | Read from the distribution's own metadata, so a wheel built from a different source tree reports what it shipped with. `"0.0.0"` when the package is not installed, which is the conventional sentinel rather than an error. |

### The errors a caller meets, by name

Everything the public surface raises, so a caller can catch it rather than read
the traceback:

| Raised by | Exception | Meaning |
|---|---|---|
| `serve_unix`, `serve_unix_forever` | `TypeError` | Neither `socket_path` nor `sock` was given, or both were. |
| `serve_unix` | `ValueError` | `sock` is not an `AF_UNIX` `SOCK_STREAM` socket, `max_connections` is zero or negative, or the path began with a NUL byte. |
| `serve_unix` | `SocketPathTooLong`, `SocketInUse` | As in the table above. |
| `serve_local` on Windows | `TypeError` | A Unix-only argument was passed to the loopback transport. |
| `serve_loopback` | `ValueError` | `max_connections` is zero or negative, refused on the same rule the Unix listener applies. |
| `serve_loopback` | `PermissionError` | The token file's ACL could not be restricted, so the transport refused to start rather than serve a readable secret. |
| `open_local_connection`, `open_local_transport` | `FileNotFoundError` | On the loopback transport, no `<endpoint>.port` beside the endpoint. On the Unix transport, no such file at the path at all, which is `FileNotFoundError` rather than the `ConnectionRefusedError` a stale socket file gives. |
| `peer_uid` | `PeerCredentialUnavailable` | No interface on this platform, or none for this socket. The listener treats it as a refusal. |
| `UDSWriteStream.send` | `ValueError` | The frame is over `max_message_bytes`. Nothing was written and the connection is still usable. |
| `UDSWriteStream.send` | `anyio.BrokenResourceError` | The peer is gone. The SDK's dispatcher recognizes this type and drops the reply instead of logging a handler crash. |

A refused connection is not an exception at the client: the server closes it
after logging the reason, so the client sees the session end and reads the
cause from the server's log. [Logging](logging.md) lists every line it can be.

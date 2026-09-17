# mcp-uds

Serve a Model Context Protocol server over a Unix domain socket.

## Why this exists

The protocol defines two standard transports, stdio and Streamable HTTP, and
allows custom ones. For a local server, neither standard transport is a good
fit: stdio ties the server's lifetime to one client subprocess, and HTTP opens
a port on the machine. A Unix socket gives a long-lived server that several
clients can reach, with access controlled by the filesystem.

The specification anticipates this and says what such a transport should do:

> Custom transports that run over a reliable bidirectional byte stream (e.g.,
> Unix domain sockets or TCP) SHOULD reuse the stdio framing rather than
> defining a new one: the stdio binding is just newline-delimited JSON-RPC over
> a byte stream.

This package follows that. Messages are newline-delimited JSON-RPC, identical
to the stdio binding, carried over `AF_UNIX`.

## Install

```sh
uv add mcp-uds
```

## Use

```python
from mcp.server import Server
from mcp_uds import serve_unix_forever

server = Server("my-server")
# register tools on `server` as usual

serve_unix_forever(server, "/run/user/1000/my-server.sock", server_name="my-server")
```

`serve_unix` is the async form, for when you already have a running loop.

## Security

Two measures, both on by default.

The socket is created with mode `0600`, so only the owning user can open it.

Each connection's peer is checked with `SO_PEERCRED` before any message is
read, and a connection whose uid differs from the server process's is closed.
Pass `require_same_uid=False` to turn that off, for the case where a socket is
deliberately shared through group permissions.

`SO_PEERCRED` is a Linux interface. Where the platform cannot report a peer
credential, the check reports nothing rather than failing closed, because a
transport that refused every connection there would be worse than one that
declines to check. If you need the guarantee on such a platform, keep the
socket in a directory only your user can traverse.

## SDK compatibility

Built and tested against `mcp` 2.2.0. The transport calls only `Server.run`,
`Server.get_capabilities` and `InitializationOptions`, all of which are stable
across the 1.x and 2.x SDKs.

Three 1.x idioms do not survive into 2.x, and are fixed here. They are worth
knowing if you port a transport of your own:

- `JSONRPCMessage` is a union alias in 2.x rather than a model, so
  `JSONRPCMessage(**data)` raises `TypeError: 'types.UnionType' object is not
  callable`. Build one through a `pydantic.TypeAdapter` instead.
- `InitializationOptions` no longer accepts `client_capabilities`.
- The 2.x server runner closes the streams itself, so both streams must
  implement `aclose()`. A 1.x stream that only had context-manager exits
  raises `AttributeError` partway through the session.

Tool registration changed too, though that is a server concern rather than a
transport one: the `@server.list_tools()` decorators are gone, replaced by
`Server.add_request_handler`, and a handler returns a concrete result type
rather than a `ServerResult` wrapper.

## Status

Extracted from a memory server that had been running this transport, then
ported to the current SDK. The framing, the permission mode and the peer check
are unchanged from the original; the three fixes above were needed to make it
run against `mcp` 2.x.

Tests cover an initialize and `tools/list` round trip over a real socket, the
0600 mode, and recovery from a stale socket file left by a previous process.

## Logging

The package logs to the `mcp_uds` logger and never configures logging itself,
so a host application's handlers and levels are left alone. Nothing is emitted
above DEBUG on a healthy connection; a refused peer logs a warning naming both
uids, and a failed session logs an error with the traceback.

## Known issues

**Cancelling the serve task does not settle promptly while a client is
connected.** Closing an asyncio server waits for its active handlers, and an
MCP handler sits blocked reading from an idle client. The listener here
cancels its sessions before closing and its shutdown path performs no awaits,
which removes the indefinite hang seen with `async with server`, but the task
still does not complete within five seconds in that state. The test that
exposes this is kept in the suite as an expected failure rather than removed.

Until it is resolved, shut the process down rather than relying on cancelling
the task inside a longer-lived program, and close client connections first
where you control them.

## Licence

MIT

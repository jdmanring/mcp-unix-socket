# mcp-unix-socket

Serve a Model Context Protocol (MCP) server over a Unix domain socket, so one
long-lived server on a machine can be reached by several clients, guarded by
file permissions and a kernel check of who is connecting.

- **One server, several clients.** The server outlives each client; stdio ties
  the server to one client process and cannot.
- **No port.** Access is a file's mode, so no other machine reaches it.
- **The peer is checked.** A connection from another user, or one whose user
  cannot be read, is closed before a byte is read.
- **The same call on Windows,** which has no Unix socket, falls back to a
  loopback port guarded by a token file.

[![CI](https://github.com/jdmanring/mcp-unix-socket/actions/workflows/ci.yml/badge.svg)](https://github.com/jdmanring/mcp-unix-socket/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/jdmanring/mcp-unix-socket)](https://github.com/jdmanring/mcp-unix-socket/releases)
[![License: Apache-2.0](https://img.shields.io/github/license/jdmanring/mcp-unix-socket)](LICENSE)

**State:** 0.2.0, private until publication, install from the tag rather than
PyPI. Tested on Linux, macOS, FreeBSD, OpenBSD and Windows.

| You want to | Go to |
| --- | --- |
| try it | [Quick start](#quick-start) |
| repair a problem | [If it fails](#if-it-fails) |
| let an AI assistant do it | [AGENTS.md](AGENTS.md) |
| change the code | [CONTRIBUTING.md](CONTRIBUTING.md) |
| read the details | [docs/README.md](docs/README.md) |

## When to use it

Use it when a local MCP server must serve more than one client, or outlive the
client that started it, on one machine.

Do not use it when the client is on another machine: the SDK's Streamable HTTP
transport does that, and this socket is local to one host. Do not use it when
the server's lifetime should end with one client: stdio already does that, and
is simpler. [docs/why-a-socket.md](docs/why-a-socket.md) has the longer answer,
and [docs/windows.md](docs/windows.md) what Windows gets instead.

## Requirements

- Python 3.12 or later.
- `mcp` 1.8.0 or later, the first release with `SessionMessage`; developed
  against 2.2.0.

  ```sh
  python -c 'import mcp, sys; print(sys.version, mcp.__version__)'
  ```

- A filesystem path the server may bind under, short enough for the kernel's
  socket address. The limit is `MAX_SOCKET_PATH_BYTES`: 107 bytes on Linux,
  103 elsewhere.

On Windows, which has no Unix socket, `serve_local` falls back to a loopback
port; `IS_WINDOWS` reports which half this platform gets, and
[docs/windows.md](docs/windows.md) explains the fallback.

### The two calls

- `serve_unix_forever(server, socket_path, ...)` blocks and serves until
  interrupted. `serve_unix(server, socket_path, ...)` is the same as a
  coroutine, for a caller that owns the event loop, and takes `sock=` instead
  of a path to serve on a listener a service manager made.
- `serve_local(server, endpoint, ...)` picks between `serve_unix` and
  `serve_loopback(server, endpoint, ...)`, which serves the loopback port and
  writes its secret to `<endpoint>.token`.
- `open_local_transport(endpoint, ...)` is the `mcp.Client` transport for either
  kind of endpoint. `open_local_connection(endpoint, ...)` returns the reader
  and writer instead, for a caller wiring its own. `UDSReadStream` and
  `UDSWriteStream` are that pair, as the SDK's stream types.
- `peer_uid(sock)` reads the uid at the other end. It raises
  `PeerCredentialUnavailable` where the platform cannot answer, and that
  refuses the connection rather than letting it through.
- `SocketInUse` means something is already listening on the path, and
  `SocketPathTooLong` means the path is longer than `MAX_SOCKET_PATH_BYTES`;
  both are raised before any work is done
- `DEFAULT_MAX_MESSAGE_BYTES` is the largest single frame: `33554432` (32 MiB).
  `default_max_connections()` reports how many clients this process would
  accept, derived from its descriptor limit.

[docs/api.md](docs/api.md) gives each argument and every constant in full.

## Quick start

1. Install it from the release tag:

   ```sh
   uv add "mcp-unix-socket @ git+https://github.com/jdmanring/mcp-unix-socket@v0.2.0"
   ```

   You see `Installed 1 package` among the lines uv prints, and no error.
   Pin a tag rather than `main`, which moves between releases.

2. Save this as `ping.py`. It runs a server and a client against one socket in
   one process, so it works as written:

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

3. Run it:

   ```sh
   python ping.py
   ```

   You see the tool list, with `name='ping'` in it.

4. Where a real deployment differs: the server and the client run in separate
   processes. [docs/api.md](docs/api.md) has the server on its own, the client on
   its own, and the `socat` bridge that lets an existing stdio client reach the
   socket.

Put the socket under `$XDG_RUNTIME_DIR` (`/run/user/<uid>`), not in `/tmp`:
that directory is a tmpfs owned by you with mode 0700.

## If it fails

| You see | Why | Do this |
| --- | --- | --- |
| `already being served by another process` | something is listening on that path | stop it, or choose another path |
| `socket path is ... bytes` | the path is longer than the kernel's socket address holds | use a shorter directory |
| `abstract-namespace socket names are not supported` | the path began with a NUL byte | pass a filesystem path |
| `read limit exceeded, ending session` | a message was larger than the reading side's ceiling, 32 MiB by default | raise `max_message_bytes` on both sides, or use `open_local_transport`, which applies one value to both ([docs/limits.md](docs/limits.md)) |
| `peer sent a Content-Length header` | the client frames messages the way the Language Server Protocol does | send one JSON-RPC message per line |
| `too many malformed frames, ending session` | ten consecutive lines that are not JSON-RPC | fix the client's framing |
| `refused connection from uid N, expected M` | the connecting process runs as another user | run the client as the same user, or share the socket deliberately with `require_same_uid=False` and an `auth_token` ([docs/security.md](docs/security.md)) |
| `ExceptionGroup: unhandled errors in a TaskGroup` on the client | most often a reply over the client's read ceiling, which the client cannot see | raise `max_message_bytes` on both sides |

Something else? [Report it](https://github.com/jdmanring/mcp-unix-socket/issues)
with the output of `python -c 'import sys, mcp, mcp_unix_socket; print(sys.version, sys.platform, mcp.__version__, mcp_unix_socket.__version__)'`.

## Documents

[docs/README.md](docs/README.md) lists every document by the question it
answers: the API, the two limits, security, Windows, SDK compatibility,
lifecycle, what has been run where, throughput and logging.

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) has the build, test and format commands, and
what a change must come with. [AGENTS.md](AGENTS.md) is the same for an AI
assistant.

## Security

Report a security problem in private: [SECURITY.md](SECURITY.md). How the
socket is guarded is in [docs/security.md](docs/security.md).

## License

[Apache-2.0](LICENSE). It may be used in a product that is sold, including
closed-source ones, provided the license text and any notices are kept with it.
mcp-unix-socket is made with the assistance of AI tools.

# mcp-unix-socket

Serve a Model Context Protocol server over a Unix domain socket.

Programs on one computer share one long-lived background service. The
connection is a file whose permissions decide who may open it, and the kernel
names the user before a message is read.

- **One server, several clients.** It outlives each client; stdio cannot.
- **No port.** Access is a file's mode, so no other machine reaches it.
- **The peer is checked.** Another user is refused before a byte is read.

[![CI](https://github.com/jdmanring/mcp-unix-socket/actions/workflows/ci.yml/badge.svg)](https://github.com/jdmanring/mcp-unix-socket/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/jdmanring/mcp-unix-socket)](https://github.com/jdmanring/mcp-unix-socket/releases)
[![License: Apache-2.0](https://img.shields.io/github/license/jdmanring/mcp-unix-socket)](LICENSE)

**State:** 0.2.2 from the release tag, not on PyPI. The suite passes on Linux,
macOS, FreeBSD, OpenBSD and Windows. What is incomplete is measurement, not
function: [docs/status.md](docs/status.md) records which change each platform's
row predates.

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
- `uv`, which the Quick start uses to make the project and install into it.
- `mcp` 1.8.0 or later, the first release with `SessionMessage`; developed
  against 2.2.0. `uv add` installs it, so there is nothing to install by hand.
- A filesystem path the server may bind under, short enough for the kernel's
  socket address. The limit is `MAX_SOCKET_PATH_BYTES`: 107 bytes on Linux,
  103 elsewhere.

On Windows, which has no Unix socket, `serve_local` falls back to a loopback
port; `IS_WINDOWS` reports which half this platform gets, and
[docs/windows.md](docs/windows.md) explains the fallback.

### The names in this README

The README names every export it refers to, so no name is a surprise:
`serve_unix_forever`, `serve_unix`, `serve_local`, `serve_loopback`,
`open_local_transport`, `open_local_connection`, `UDSReadStream`,
`UDSWriteStream`, `peer_uid`, `PeerCredentialUnavailable`, `SocketInUse`,
`SocketPathTooLong`, `DEFAULT_MAX_MESSAGE_BYTES` and
`default_max_connections()`. [docs/api.md](docs/api.md) gives each one's
arguments, what it does, and every constant in full, including
`MAX_SOCKET_PATH_BYTES`, `IS_WINDOWS` and `__version__`.

## Quick start

1. In an empty folder, make a uv project, then install the package from the
   release tag (`main` moves between releases; a tag stays the same):

   ```sh
   uv init
   uv add "mcp-unix-socket @ git+https://github.com/jdmanring/mcp-unix-socket@v0.2.2"
   ```

   You see uv install the packages and no error. `uv init` makes the
   `pyproject.toml` that `uv add` writes into; in a project you already have,
   skip it. Do not pin `v0.1.0`: it predates the connection cap, the OpenBSD
   peer-credential fix, the single-identity change and the client transport.

2. Save this as `ping.py`. It runs a server and a client against one socket in
   one process, so it works as written:

```python
import asyncio
import os

from mcp import Client, types
from mcp.server import Server
from mcp_unix_socket import open_local_transport, serve_unix

SOCKET = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "my-server.sock")


async def main():
    server = Server("my-server", version="1.0.0")

    async def handle_list_tools(_req, _params):
        return types.ListToolsResult(
            tools=[types.Tool(name="ping", description="ping", inputSchema={"type": "object"})]
        )

    server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)

    # serve_unix returns only when it is cancelled, so it runs beside the client
    # as a task rather than being awaited here.
    task = asyncio.create_task(serve_unix(server, SOCKET))

    # The bind happens inside that task, so the file appears a moment after it
    # starts. Connecting before the file exists raises FileNotFoundError.
    while not os.path.exists(SOCKET):
        await asyncio.sleep(0.01)

    async with Client(open_local_transport(SOCKET)) as client:
        print(await client.list_tools())

    # The client has finished. Without this the server keeps the process alive
    # forever, because nothing else cancels it.
    task.cancel()


asyncio.run(main())
```

3. Run it through uv, which runs in the project's own environment rather
   than the system Python:

   ```sh
   uv run python ping.py
   ```

   You see the tool list, with `name='ping'` in it.

4. Where a real deployment differs: the server and the client run in separate
   processes. [docs/api.md](docs/api.md) has the server on its own, the client on
   its own, and the `socat` bridge that lets an existing stdio client reach the
   socket.

Put the socket under `$XDG_RUNTIME_DIR` (`/run/user/<uid>`), not in `/tmp`.
That directory is a tmpfs owned by you, mode 0700, so no other user can create
an entry in it. `/tmp` is mode 1777: every local user may create files there.
Its sticky bit then stops you deleting what another user owns, so a squatter's
entry at your socket's name makes the bind fail, the recovery path cannot
remove it, and the server refuses to start with `could not remove stale socket
file` instead of serving. The cost there is denial of startup, not exposure:
your socket's own mode 0600 still keeps other users off it. A world-writable
directory without the sticky bit is worse, and
[docs/security.md](docs/security.md) describes the window that opens. The
`/tmp` fallback in the example above is for a machine with no
`XDG_RUNTIME_DIR` set, which is not a normal desktop login.

## If it fails

Most first failures are one of the first two rows: a folder that is not a uv
project yet, or a script run under the system Python instead of through
`uv run`. Find your message in the left column.

| You see | Why | Do this |
| --- | --- | --- |
| `No pyproject.toml found` on `uv add` | the folder is not a uv project yet | run `uv init` first, then the `uv add` line |
| `No module named 'mcp'` on `python ping.py` | uv installed into the project's environment, not the system Python | run `uv run python ping.py` |
| uv refuses the Python interpreter | Python is older than 3.12 | install 3.12 or later, or run `uv python install 3.12` |
| `already being served by another process` | something is listening on that path | `fuser <path>` prints its pid; stop that process, or choose another path |
| `socket path is ... bytes` | the path is longer than the kernel's socket address holds | use a shorter directory |
| `abstract-namespace socket names are not supported` | the path began with a NUL byte | pass a filesystem path |
| `read limit exceeded, ending session` | a message was larger than the reading side's ceiling, 32 MiB by default | raise `max_message_bytes` on both sides, or use `open_local_transport`, which applies one value to both ([docs/limits.md](docs/limits.md)) |
| `peer sent a Content-Length header` | the client frames messages the way the Language Server Protocol does | send one JSON-RPC message per line |
| `too many malformed frames, ending session` | ten consecutive lines that are not JSON-RPC | fix the client's framing |
| `refused connection from uid N, expected M` | the connecting process runs as another user | run the client as the same user, or share the socket deliberately with `require_same_uid=False` and an `auth_token` ([docs/security.md](docs/security.md)) |
| `ExceptionGroup: unhandled errors in a TaskGroup` on the client | most often a reply over the client's read ceiling, which the client cannot see | raise `max_message_bytes` on both sides |

Something else? [Report it](https://github.com/jdmanring/mcp-unix-socket/issues)
with the output of `uv run python -c 'import sys, importlib.metadata as m, mcp_unix_socket; print(sys.version, sys.platform, m.version("mcp"), mcp_unix_socket.__version__)'`.

## Documents

[docs/README.md](docs/README.md) lists every document by the question it
answers: the API and every error it raises, the two limits, security, Windows,
SDK compatibility, lifecycle, what has been run where, throughput, logging,
and why a socket at all.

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

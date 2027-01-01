# AGENTS.md

For AI assistants. Part 1 is for helping someone use this package, part 2 for
changing its code. Run the commands as written; each one works by itself.

## What it is

`mcp-unix-socket` serves a Model Context Protocol (MCP) server over a
Unix domain socket: one long-lived local server, several clients, access
control from the socket file's mode and a kernel check of the peer's
uid. On Windows, which has no Unix sockets, the same call serves on a
loopback port guarded by a token file.

Messages are newline-delimited JSON-RPC, the same framing as MCP over
stdio, so a plain `socat` bridge turns the socket into a stdio server
for any MCP client.

It does not fit when the person

- wants to reach the server from another machine: the socket is local to one
  host. Use the SDK's HTTP transport for that;
- wants the server's lifetime tied to one client process: stdio already does
  that;
- is on Python older than 3.12, or has `mcp` older than 1.8.0.

If one of these holds, say so and stop.

## Part 1: using it

### Step 1: install

In an empty folder, make a uv project, then install the package from the
release tag. In a project that already has a `pyproject.toml`, skip the
`uv init` line:

```sh
uv init
uv add "mcp-unix-socket @ git+https://github.com/jdmanring/mcp-unix-socket@v0.2.2"
```

The package is not on PyPI. Pin a tag; `main` moves between releases. Do not
pin `v0.1.0`: it predates the connection cap, the OpenBSD peer-credential
fix, the `cleanup_socket` guard, the single-identity change and the client
transport, and its `serve_unix` still takes the `server_name` and
`server_version` arguments that were removed.

Run everything through `uv run`, which uses the project's own environment;
`python file.py` alone raises `No module named 'mcp'` until it is activated.

### Step 2: serve and call

Copy the Quick start block from this repository's README and save it as
`ping.py`. Run it with:

```sh
uv run python ping.py
```

`tests/test_public_surface_is_documented.py` extracts that exact block and
executes it, so it cannot have drifted. You see the tool list, with
`name='ping'` in it, and the process exits on its own once the client and the
server are both done. The socket path goes under `$XDG_RUNTIME_DIR`
(`/run/user/<uid>`), not `/tmp`.

### Step 3: check a running server by hand

The Quick start script stops by itself, so for a server that stays up, save
this as `serve.py` and run it in the same folder:

```python
import os

from mcp import types
from mcp.server import Server
from mcp_unix_socket import serve_unix_forever

# The version is not decoration: Server(name) alone reports version "" to
# modern-era clients, and nothing raises to say so.
server = Server("my-server", version="1.2.3")

async def handle_list_tools(_req, _params):
    return types.ListToolsResult(
        tools=[types.Tool(name="ping", description="ping", inputSchema={"type": "object"})]
    )

server.add_request_handler("tools/list", types.PaginatedRequestParams, handle_list_tools)

SOCKET_DIR = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
serve_unix_forever(server, os.path.join(SOCKET_DIR, "my-server.sock"))
```

```sh
uv run python serve.py &
```

Wait for the socket file to appear, then ask it with `socat` (the system's
package manager installs it if missing):

```sh
printf '%s\n' \
 '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}' \
 '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
 '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' \
 | socat - UNIX-CONNECT:"${XDG_RUNTIME_DIR:-/tmp}/my-server.sock"
```

An initialize result and a tool list come back on stdout. The
`protocolVersion` is illustrative; any version the server accepts is
fine for a probe. End the server with `kill %1` when done.

That stops it without the cleanup, so the socket file is left behind:
the next start replaces a leftover socket file, and `rm -f
"${XDG_RUNTIME_DIR:-/tmp}/my-server.sock"` clears it now. A server that
stops on its own, or on `Ctrl-C`, removes its own socket file.

### When it fails

| the message has | the cause | do this |
|---|---|---|
| `No pyproject.toml found` on `uv add` | the folder is not a uv project yet | run `uv init` first |
| `No module named 'mcp'` on `python file.py` | the file ran under the system Python, not the project environment | run it as `uv run python file.py` |
| uv refuses the Python interpreter | Python is older than 3.12 | install 3.12 or later, or run `uv python install 3.12` |
| `already being served by another process` | another process is listening on that path | `fuser <path>` prints its pid, or `lsof -U | grep <path>` where psmisc is absent; stop that process, or choose a different path |
| `socket path is ... bytes` | the path is longer than `sun_path` carries: 107 bytes on Linux, 103 on macOS and the BSDs | use a shorter directory |
| `abstract-namespace socket names are not supported` | the path began with a NUL byte | pass a filesystem path |
| `read limit exceeded, ending session` | a frame was larger than the reading side's ceiling, 32 MiB by default | raise `max_message_bytes` on both sides, or use `open_local_transport`, which applies one value to both |
| `peer sent a Content-Length header` | the client frames the way LSP does | send one JSON-RPC message per line |
| `too many malformed frames, ending session` | ten consecutive undecodable lines | fix the client's framing |
| `refused connection from uid N, expected M` | the connecting process runs as another user | run the client as the same user, or share the socket deliberately with `require_same_uid=False` and an `auth_token` |
| `ExceptionGroup: unhandled errors in a TaskGroup` on the client | most often a reply over the client's read ceiling, which the client cannot see | raise `max_message_bytes` on both sides |

### Do not

- put the socket in `/tmp`, where any user can reach the directory;
- pass `server_name` or `server_version` to a serve call: they were removed.
  Set them on the `Server` itself: `Server("my-server", version="1.2.3")`;
- expect a reconnect: a new client is a new session, and writing the retry is
  the caller's job;
- open an issue before the person asks for one.

## Part 2: changing the code

```sh
uv sync --all-extras --dev
uv run ruff check .
uv run mypy
uv run --no-project mypy --platform win32 --config-file pyproject.toml src/mcp_unix_socket
uv run pytest -q
```

All five must pass. The second mypy pass checks the Windows stubs, where
the POSIX-only members this package names do not exist. The native run
cannot see that, and without it the Windows CI legs fail.

Then read CONTRIBUTING.md before opening a pull request: a fix comes
with a test that fails without it, a line in CHANGELOG.md, and any
number the prose states held to the code by a test.

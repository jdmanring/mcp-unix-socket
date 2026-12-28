# AGENTS.md

For AI assistants. Part 1 is for helping someone use this package, part 2 for
changing its code. Run the commands as written; each one works by itself.

## What it is

`mcp-unix-socket` serves a Model Context Protocol (MCP) server over a Unix
domain socket: one long-lived local server, several clients, access control
from the socket file's mode and a kernel check of the peer's uid. On Windows,
which has no Unix sockets, the same call serves on a loopback port guarded by
a token file. Messages are newline-delimited JSON-RPC, the same framing as
MCP over stdio, so a plain `socat` bridge turns the socket into a stdio
server for any MCP client.

It does not fit when the person

- wants to reach the server from another machine: the socket is local to one
  host. Use the SDK's HTTP transport for that;
- wants the server's lifetime tied to one client process: stdio already does
  that;
- is on Python older than 3.12, or has `mcp` older than 1.8.0.

If one of these holds, say so and stop.

## Part 1: using it

### Step 1: install

```sh
uv add "mcp-unix-socket @ git+https://github.com/jdmanring/mcp-unix-socket@v0.2.0"
```

The package is not on PyPI. Pin a tag; `main` moves between releases. Do not
pin `v0.1.0`: it predates the connection cap, the OpenBSD peer-credential
fix, the `cleanup_socket` guard, the single-identity change and the client
transport, and its `serve_unix` still takes the `server_name` and
`server_version` arguments that were removed.

### Step 2: serve and call

Copy the Quick start block from this repository's README and run it as
written. A test extracts that exact block and executes it, so it cannot have
drifted. The socket path goes under `$XDG_RUNTIME_DIR` (`/run/user/<uid>`),
not `/tmp`.

### Step 3: check a running server by hand

```sh
printf '%s\n' \
 '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}' \
 '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
 '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' \
 | socat - UNIX-CONNECT:/run/user/1000/my-server.sock
```

An initialize result and a tool list come back on stdout. The `protocolVersion`
is illustrative; any version the server accepts is fine for a probe.

### When it fails

| the message has | the cause | do this |
|---|---|---|
| `already being served by another process` | another process is listening on that path | stop it, or choose a different path |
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
uv run pytest -q
```

All four must pass. Then read CONTRIBUTING.md before opening a pull request:
a fix comes with a test that fails without it, a line in CHANGELOG.md, and
any number the prose states held to the code by a test.

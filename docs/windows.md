# Windows: the loopback fallback

Windows has no AF_UNIX, so the same call serves on a loopback port guarded by a token
file. It is weaker than the socket and is used only there.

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

The port is written to `<endpoint>.port` and the secret to `<endpoint>.token`,
both beside the endpoint path. That directory is created if it is missing, so
the only requirement is that the serving user can write under it. A client that
finds no `.port` file raises `FileNotFoundError` naming the path it looked for,
which is also what a stopped server looks like. Nothing is listened on a path
where the write failed: the startup raises `PermissionError` rather than
serving a token under inherited permissions.

A client does not pass the secret here. `open_local_connection` and
`open_local_transport` read `<endpoint>.token` themselves, so an `auth_token`
argument is inert on this transport, where the file already carries it. The
same argument is sent as the token line on the Unix transport, which is why
[api.md](api.md) shows it there.

The loopback server is `serve_loopback`, a function in its own right rather
than a branch inside `serve_local`, so the tests exercise the token handshake
on every platform and not only where the fallback is used.

The ACL is the whole access control here, and `chmod` does not apply on
Windows, so a failure to set it raises rather than warns: a token file left
under inherited permissions is a secret every local process can read while the
transport still advertises a boundary. `st_mode` cannot confirm it either,
because Windows reports 0o666 for a file `icacls` has locked to one account, so
the test reads the ACL itself.

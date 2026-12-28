# Lifecycle: socket activation and shutdown

Handing the listener to a service manager, and what canceling the serve task does.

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

# Security

The socket mode, the peer uid check, the shared secret, and the one window the takeover
path leaves open. The first two are on by default.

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
[Windows transport](windows.md), which has no peer credential to check.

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

Where the directory carries the sticky bit, `/tmp` among them, that removal
fails instead, because it is not your file to delete: the log line
`could not remove stale socket file` appears and the startup is refused. On
such a directory a squatter costs you the ability to start, not a file of
theirs removed, and your socket's own mode 0600 still keeps them off it.

# Security

If you have found a vulnerability in this package, report it in private
through GitHub's private vulnerability reporting on this repository: the
Security tab, then "Report a vulnerability". Do not open a public issue.
Include the version, the platform, and a reproduction.

## Security model

A Unix domain socket is guarded by the kernel's own view of who is calling
(`SO_PEERCRED` on Linux, `getpeereid(2)` on macOS and the BSDs). The transport
checks the peer uid before reading any message, and closes connections from
other uids. Where the platform cannot report a peer credential, the connection
is refused: a check that cannot run has not passed. `require_same_uid=False`
opts out for sockets deliberately shared through group permissions, and
`auth_token` adds a shared-secret handshake on top.

The socket is created mode 0600. The umask is set to 0o077 around the bind and
the chmod is applied immediately after, so a permissive mode is never visible
in the gap between create and chmod.

Concurrent connections are capped, with the default derived from the
process's descriptor limit. Each connection costs two descriptors, so a
listener without a cap can be run out of them by any process running as the
same user, which the peer-uid check cannot prevent because that process is
the user. Measured under a 1024 limit: 508 idle connections, none of which
sent a byte, exhausted the server and left a legitimate client unable to
connect. It recovered once they were released. At the cap a new connection is
closed rather than queued, so an open session is never disturbed.

On Windows, which has no `AF_UNIX`, the package falls back to a loopback
listener guarded by a 256-bit secret in a token file beside the endpoint. The
token file's ACL is restricted to the current user via `icacls`. The loopback
listener is weaker than the Unix socket: any local process able to read the
token file can connect, so the transport is preferable wherever it exists.

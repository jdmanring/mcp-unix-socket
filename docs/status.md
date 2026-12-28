# What works, and what the tests cover

A platform row here means a run on that platform; nothing else counts as one.

Extracted from a memory server that had been running this transport, then
ported to the current SDK. The framing, the permission mode and the peer check
are unchanged from the original; the fixes listed under [SDK compatibility](sdk-compatibility.md)
were needed to make it run against `mcp` 2.x.

The code and documentation are written with the assistance of AI tools.

The tests, run over a real socket rather than a mock: an initialize and
`tools/list` round trip, the 0600 mode, recovery from a stale socket file left
by a previous process, refusal to take over a socket another process is still
serving, that liveness is decided by file type rather than by the errno of a
failed connect, an overlong socket path refused before binding with both
numbers in the message, a connection from another uid refused before a byte is
read, a connection whose uid cannot be determined refused for the same reason,
a malformed frame not ending the session, a message larger than the
asyncio default crossing in both directions, that a read over the limit logs
the limit and the direction, the token handshake on the
loopback transport and its file permissions, two clients served concurrently,
that the package never calls `logging.basicConfig`, that canceling the
serve task settles within a second while a client is still connected, with the
socket file unlinked, that a listening socket inherited from a service manager
is served and its path left alone, that the `cleanup_socket` guard asks the
event loop rather than the module helper, that `serve_unix` refuses both or
neither of `socket_path` and `sock`, that an abstract-namespace name is
refused, that the Linux peer uid is read unsigned, that blank lines on the wire
are not counted as malformed frames, that a reply over the size limit costs one
call rather than the session, that both a Unix socket and a loopback endpoint
report the same `serverInfo` on the legacy and the modern protocol era, that a
connection over the cap is refused while open sessions keep working, on the
Unix listener and the loopback one separately since each carries its own copy
of the cap, that a cap
of zero or less is refused by both rather than read as unlimited, that closing the read
stream returns even with a full queue, that `receive()` drains the same queue
as iteration and ends it the way the protocol does, that ten consecutive
malformed frames end the session while nine followed by a good one do not,
that a deeply nested frame counts as malformed rather than ending the session
with an internal error, that two servers starting together on one path leave
one winner with the path's inode unchanged, and that a server taking the path
during stale recovery is refused,
that a client which hangs up mid-reply is dropped at DEBUG rather than logged
as a handler crash, in three disconnect shapes over a Unix socket and two over
loopback, one reaching the read side and one the write side, that a connection
which closes before sending a request ends rather than holding its session
task and a slot under the cap, that a client framing with `Content-Length`
gets one warning naming the framing this transport expects rather than a
decode error per frame, that a failing credential call is refused the same
way as a missing one,
that `serve_unix_forever` writes a server error to stderr under the package's
prefix and re-raises it, and that an SDK
`Client` driving this package's own transport completes a large round trip in
both directions and completes the token handshake against a server started
with `auth_token`, and that the Quick start block in the README runs as written when
it is extracted from that file. The Unix-specific ones skip on Windows.

That is a summary of what the suite covers rather than an inventory of it, and
it is worth reading as one: it names the behaviors a reader would otherwise
have to infer, not every test. The suite is the authority, and a behavior
added without a line here is a documentation gap rather than a test gap.

The CI workflow runs the suite on Linux, macOS and Windows across CPython 3.12
and 3.13. While the repository is private the job is skipped, since Actions
minutes are metered there, and the gate is the suite run locally on both
Python versions, plus the real-platform runs recorded under Platform
verification below for code whose behavior is the platform's.

### Platform verification

Each platform's transport was also run outside CI, on the platform itself,
because the parts that differ are the parts a Linux run cannot reach.

Every row below ran after the three stream-contract commits, `e433bd7`,
`44627b4` and `509384d`. The hangup fix passes on all five platforms in the
table. The sticky end of stream and the `Content-Length` warning pass on the
four with a Unix socket, because their tests drive one and skip on Windows.

One hangup shape is a kernel claim rather than a transport one. A client that
closes with replies still unread gets the server a reset on Linux, and a clean
end of stream on macOS, FreeBSD and OpenBSD over a Unix socket, and on FreeBSD
and OpenBSD over TCP as well. Where the reply is end of stream, the `unread`
shape reaches no hangup path, so the tests drop it there by a list of measured
platforms rather than letting it pass with nothing exercised.

The bind-first takeover in 0.2.0 is measured on Linux and on FreeBSD, re-run
2026-12-28: the stale-socket replacement, two servers starting together, and
the rival that takes the path during stale recovery all pass there by name,
and both rows record the run. The macOS, OpenBSD and Windows rows predate it;
on Windows its tests skip anyway, since they drive a Unix socket.

| platform | verified on | what it establishes |
| --- | --- | --- |
| Linux | kernel 7.3.9, CPython 3.13.14, re-run 2026-12-28 at `a07c668`, which is the `v0.2.1` tag; kernels 6.18 / 7.2 at `509384d` before it | `SO_PEERCRED`, and the three stream-contract fixes. At `a07c668`: the bind-first takeover of 0.2.0 as well, its three tests passing by name, 72 passed and 1 skipped (the Windows `icacls` test) |
| macOS | 26.5.2, x86_64, CPython 3.12, `mcp` 2.2.0, re-run 2026-10-06 at `7697a23` plus the macOS half of the `68b16d4` test gate | The three stream-contract fixes: the Unix-socket `reset` and `close` hangup shapes and both loopback shapes pass by name, as do the sticky end of stream and the `Content-Length` warning. `getpeereid(2)` through ctypes and both client-transport tests. Not the `None` guard in `_bsd_peer_uid`: it tests the same global `peer_uid` selects that branch by, so no run on a real platform can reach it. It is covered by a direct call in `tests/test_hardening.py`, whose negative control is the guard's removal. The Unix-socket `unread` shape failed its reached-the-path assertion before the gate, because a close with replies unread is a clean end of stream over a Unix socket here and a reset over TCP. 66 passed, 3 skipped: the Windows `icacls` test, the Linux `SO_PEERCRED` test, the `cleanup_socket` guard |
| FreeBSD | 15.1-RELEASE-p1, amd64, CPython 3.12, re-run 2026-12-28 at `087409b`; 2026-10-06 at `f4bd824` before it | From the 2026-12-28 run: the bind-first takeover of 0.2.0, its stale-socket replacement, the two servers starting together and the rival that takes the path during stale recovery, and the deeply nested frame counted as malformed rather than a crash, 66 passed and 5 skipped. From the 2026-10-06 run: the three stream-contract fixes, its `reset`, `close` and `mid-call` hangup shapes passing, the sticky end of stream passing, and `Content-Length` framing named once, 63 passed and 5 skipped. Both runs skipped the same five: the Windows `icacls` test, the Linux `SO_PEERCRED` test, the `cleanup_socket` guard, and the two `test_stands_alone` scans, which skipped because the tree was shipped without `.git`. `getpeereid(2)` returning the right uid and `sun_path` at the boundary (a 103-byte path binds, 104 raises) hold from the 2026-09-20 run at `5f9bed2`, whose peer-credential code differs from this tree by one guard on a branch that run could not reach. Closing a socket with replies still unread returns a clean end of stream here, where Linux answers with a reset, so the `unread` hangup shape reaches nothing and is dropped by the measured-platforms list |
| OpenBSD | 7.9, amd64, CPython 3.13, `mcp` 2.2.0, re-run 2026-10-06 at `68b16d4` | The three stream-contract fixes: the Unix-socket `reset` and `close` hangup shapes and the loopback `mid-call` shape pass by name, as do the sticky end of stream and the `Content-Length` warning. `getpeereid(2)`, and the two defects only this platform showed, found on 2026-09-20 at `c3a80e3` and passing again here. `SO_PEERCRED` is laid out as OpenBSD's `struct sockpeercred`, so reading it the Linux way returned the gid as the uid and refused a uid 2 / gid 5 account its own connection. And `asyncio.start_unix_server` here does not name `cleanup_socket` while the loop does, so the guard that tested the helper left the default on and unlinked an inherited socket's path. Both `unread` shapes failed their reached-the-path assertions before the gate, because a close with replies unread is a clean end of stream here over a Unix socket and over TCP; with the gate removed again they failed again. 67 passed, 1 skipped: the Windows `icacls` test |
| Windows | 11 build 26100, CPython 3.12.10, re-run 2026-10-06 at `4d29680` | loopback token handshake, `icacls` ACL, `serve_local` refusing the Unix-only arguments before any file is written, the loopback listener canceling its open sessions on shutdown, both protocol eras reporting one `serverInfo` on the loopback endpoint, the connection cap and the read-stream teardown on a platform with no `resource` module. And the hangup fix on the loopback transport: a dead peer surfaces as `WinError 64` on both the read and the write side, and both loopback hangup tests pass by name. Not the sticky end of stream or the `Content-Length` warning, whose tests drive a Unix socket and skip there (25 passed, 45 skipped) |

The macOS run is the one that mattered most. `getpeereid` is reached through
ctypes and had never executed anywhere: Linux takes the `SO_PEERCRED` branch
and Windows takes neither. Because the peer check fails closed, a wrong call
signature there would have refused every connection rather than degrading, and
a socketpair does not test it, since a real server gets its peer from
`accept`.

That run also found two defects no Linux test could see. Deciding whether a
leftover socket file is stale by connecting to it reads a different errno per
platform: Linux answers `ECONNREFUSED`, which means stale, while macOS answers
`ENOTSOCK`, which the ambiguous case treated as live, so the server refused to
start over any leftover file. Liveness is now decided by file type, which is
the same question on both. And `sun_path` holds 104 bytes there against 108 on
Linux, while the default temporary directory is already about 100 bytes deep,
so an ordinary path overran the address and `bind` raised an `OSError` naming
no limit. The length is now checked first, and reported with the path's size
and the platform's allowance.

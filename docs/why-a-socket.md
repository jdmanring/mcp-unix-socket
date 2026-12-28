# Why a Unix socket

The protocol defines two standard transports, stdio and Streamable HTTP, and
allows custom ones. For a local server, neither standard transport is a good
fit: stdio ties the server's lifetime to one client subprocess, and HTTP opens
a port on the machine. A Unix socket gives a long-lived server that several
clients can reach, with access controlled by the filesystem.

People build this by hand. A recurring shape on Hacker News in 2026 is a hub
daemon on a Unix socket that several agent sessions share, described in its
own announcement as "same-host only, no auth". Another is a daemon that holds
the secrets and exposes them over a socket so the agent never sees them. Each
one wrote its own transport, and none checked who was on the other end of the
socket. This package is that transport, with the check.

The specification anticipates this and says what such a transport should do:

> Custom transports that run over a reliable bidirectional byte stream (e.g.,
> Unix domain sockets or TCP) SHOULD reuse the stdio framing rather than
> defining a new one: the stdio binding is just newline-delimited JSON-RPC over
> a byte stream.

This package follows that. Messages are newline-delimited JSON-RPC, identical
to the stdio binding, carried over `AF_UNIX`.

Neither official SDK ships such a transport, and the Python SDK's documented
answer to "connect to a server that is already running" is HTTP. This package
is the socket option.

That is a search result rather than an assumption, and it is dated because a
claim about what exists ages: as of 2026-09-26, a code search across both SDK
repositories for `AF_UNIX`, `open_unix_connection` and `start_unix_server`
returns no file, seven candidate names on PyPI all return 404, and the one
project found speaking MCP over `AF_UNIX` is a Go multiplexer that dials
sockets without checking who is at the other end. It is a consumer of servers
like this one, not an alternative to it.

The name check re-runs in one line. All seven returned 404 when this was
written, and the block below checks all seven rather than a sample, since a
subset returning 404 is not the claim:

```sh
for n in mcp-unix-socket mcp-uds mcp-socket mcp-ipc mcp-unix mcp-socket-transport fastmcp-socket; do
  printf '%s: %s\n' "$n" "$(curl -s -o /dev/null -w '%{http_code}' https://pypi.org/pypi/$n/json)"
done
```

The code search is `gh search code` for the same three symbols over the SDK
repositories, bounded by the SDK revision this package is built against, which
Install and SDK compatibility both name. This paragraph is the only part of
this document that ages, so re-run both before trusting the date on it.

## About the name

The Unix socket is the product and the loopback listener is the fallback for
the one platform without `AF_UNIX`. That is why the name says socket rather
than something covering both: a name describing the fallback equally would
describe the design less accurately, not more. See [Windows](windows.md) for what
the other half does and why it needs a shared secret where the socket needs
only file permissions.

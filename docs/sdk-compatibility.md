# SDK compatibility

Built and tested against mcp 2.2.0. The four 1.x idioms that do not survive into 2.x, and
the identity rule a transport can break silently.

Built and tested against `mcp` 2.2.0. The transport calls only `Server.run`
and `Server.create_initialization_options`, both stable across the 1.x and 2.x
SDKs.

Four 1.x idioms do not survive into 2.x, and are fixed here. They are worth
knowing if you port a transport of your own:

- `JSONRPCMessage` is a union alias in 2.x rather than a model, so
  `JSONRPCMessage(**data)` raises `TypeError: 'types.UnionType' object is not
  callable`. Build one through a `pydantic.TypeAdapter` instead.
- `InitializationOptions` no longer accepts `client_capabilities`.
- The 2.x server runner closes the streams itself, so both streams must
  implement `aclose()`. A 1.x stream that only had context-manager exits
  raises `AttributeError` partway through the session.
- **The server's identity belongs to the `Server`, not to the transport.**
  A 1.x-style `initialization_options=InitializationOptions(server_name=...,
  server_version=...)` is read only by the legacy `initialize` handshake. The
  2026-07-28 era stamps `serverInfo` from the `Server`'s own constructor
  fields (`Server(name, version=...)`), and never consults those options. A
  transport that passes identity separately therefore serves two different
  identities: the arguments it was given to legacy clients, and the Server's
  own to modern ones. This package has no such arguments, and calls
  `create_initialization_options()` so both eras read one source.

  **The version is easy to lose in this move, because the SDK defaults it to
  the empty string.** `Server(name)` is a valid constructor whose `version` is
  `''`, so a caller porting away from the removed transport arguments will
  find that removing them makes the server start and report a blank version to
  modern-era clients, with nothing raised to say so. Pass it explicitly:
  `Server(name, version="1.2.3")`. On stdio the same process still reports the
  `InitializationOptions` version to legacy clients, so the two eras disagree
  again, in a new place, until the `Server` itself carries it.

Tool registration changed too, though that is a server concern rather than a
transport one: the `@server.list_tools()` decorators are gone, replaced by
`Server.add_request_handler`, and a handler returns a concrete result type
rather than a `ServerResult` wrapper. Its middle argument is the **params**
model, not the request model. Passing `CallToolRequest` where
`CallToolRequestParams` belongs makes every call to that tool fail validation
with `-32602 Invalid request parameters`, and the mistake hides on `tools/list`,
whose params are absent and so are never validated.

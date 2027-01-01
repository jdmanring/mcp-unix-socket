# Changelog

## Unreleased

- The README's export list said it gave "the package's exports, as the pages
  above name them" and then named fourteen of the sixteen in `__all__`.
  `IS_WINDOWS` and `MAX_SOCKET_PATH_BYTES` appeared only in the clause about
  constants, so a reader could conclude they are not exported. The list names
  all sixteen now, and says `__version__` is public but not an export.

- The README's State line said "the suite passes on Linux, macOS, FreeBSD,
  OpenBSD and Windows" without saying that most of it skips on Windows, where
  28 of 73 tests carry a Unix-socket skip and `docs/status.md` records 25
  passed and 45 skipped. True as written, and it reads as though the Windows
  path is exercised like the others. It now names the skip and its reason.

- The README Quick start numbered a fourth step that issued no instruction:
  it said how a real deployment differs, which is a note rather than
  something to do, so it is a note now. Three sentences beside it were also
  off: "Most first failures are one of the first two rows" did not agree in
  number, "let an AI assistant do it" was the wrong verb for a reader
  choosing a path, and the install step promised uv would "finish with no
  error" instead of saying what it prints.

- The README's Quick start left three lines unexplained: why `serve_unix` runs
  as a task, why the loop waits for the socket file, and why the task is
  canceled at the end. Each now has a sentence. The socket-location note says
  what `/tmp`'s mode 1777 costs, rather than only that the socket belongs
  elsewhere.

- Both failure tables said "stop it" for `SocketInUse` without saying how to
  find the process. `fuser <path>` prints its pid, and `AGENTS.md` gives
  `lsof -U` for a system without psmisc.

- `CONTRIBUTING.md` had no map from a behavior to the file that holds it, so a
  reader changing one had to read all five. It has one now, and it names the
  duplicated checks, because a test named for a guard must show the guard's
  lines executed in the file the guard lives in.

- `docs/windows.md` said the endpoint's directory must exist, where the code
  creates it when missing, and said nothing about an `auth_token` argument
  being inert on the loopback transport. `docs/api.md` omitted the
  `ValueError` that `serve_loopback` raises for a zero connection cap, and
  gave `receive()` and `async for` as interchangeable where they end on
  different exceptions. `docs/logging.md` gave the loopback session-error line
  as colon-joined, which only the Unix listener's is.

- `docs/api.md` called `2025-03-26` the SDK's negotiated protocol default. The
  `mcp` this tree installs reports `2026-07-28` as its latest, and answers
  `server/discover` only to a request stamped with that version in
  `params._meta`: sent without the stamp it is a legacy peer and gets
  `-32601`, and sent with an older stamp it gets `-32022` naming the versions
  the server does support. Both were measured over a real socket, and the page
  now gives them, with the envelope a hand-driven discover needs.

- Two more corrections, from a second audit of the same pages. The README said
  a squatter's file in `/tmp` would be deleted by the stale-recovery path;
  `/tmp` has the sticky bit set, so the unlink fails and startup is refused
  instead, which `docs/security.md` now says too. And `docs/api.md` listed
  `clientInfo` among the envelope keys discover requires, where only
  `protocolVersion` and `clientCapabilities` are.

- The pull request template listed the checks a change must pass and omitted
  both mypy passes, including the `--platform win32` one whose absence failed
  the Windows legs twice. It now names them, with the reason a native run
  cannot see those errors. The bug report template asked for the reproduction
  from "the README's `socat` example", which the README does not contain; the
  example is in `docs/api.md`.

- Both pages that show a server on its own built it as `Server("my-server")`.
  The SDK defaults that version to the empty string, so the example a reader
  copies reports a blank version to modern-era clients, and
  `docs/sdk-compatibility.md` already warned about exactly that trap. Measured
  on the released package: version-less reports `'version': ''`, and passing one
  reports the value. `AGENTS.md` and `docs/api.md` now pass one, and `AGENTS.md`
  says what a successful quick start prints and names the test that runs it.

- The README's `/tmp` paragraph was twelve lines of sticky-bit detail inside
  the Quick start. It now gives the cost in four lines and links
  `docs/security.md`. The export list was a subsection of Requirements and is
  now its own section beside the document map, and the State line says plainly
  what `docs/status.md` records.

- The README's export list opened with "every name the pages above use is an
  export", which was false: the code examples also use names from the `mcp`
  package. It now says what the list is. The AI-assistance sentence has its
  own section instead of trailing the License paragraph.

## 0.2.2 - 2026-12-28

- The two Windows CI legs failed their first real run, after publication, on
  `mypy`: it runs on Windows against stubs in which `socket.AF_UNIX`,
  `socket.SO_PEERCRED`, `os.getuid`, `asyncio.start_unix_server`,
  `asyncio.open_unix_connection` and `resource.*` do not exist. The tests
  passed there (27 passed, 46 skipped). The POSIX-only names are now bound once
  per module through `Any`-typed aliases, so one file checks under both
  `--platform win32` and the native one. The local gate list gains that pass.

- `docs/logging.md`, `docs/api.md`, `docs/windows.md`, `docs/limits.md` and
  `docs/README.md` each answered less than a reader needed. `logging.md` now
  lists every message the package emits with its level, and why the read-limit
  error carries the limit and the direction. `api.md` names every exception
  the public surface raises, and states what `default_max_connections()`
  returns at `RLIMIT_NOFILE` 1024 and which branch Windows takes.
  `windows.md` says the port and token live beside the endpoint.
  `limits.md` shows the call that prints the cap and names the probe behind
  the two-descriptors figure. `README.md` documents every page. `CONTRIBUTING.md`
  and the pull request template pointed at a README section that had moved to
  `docs/status.md`.

- `docs/status.md` claimed no verification row had run the bind-first takeover,
  one line above the FreeBSD row recording that run. The paragraph now says
  both rows carry it and names the three that predate it. The Linux row cites
  the 2026-12-28 run on kernel 7.3.9 at `a07c668` (72 passed, 1 skipped), and
  the FreeBSD row separates its two runs' pass counts instead of mixing them
  in one cell.

- `docs/limits.md` said "Measured at 2.00 per connection on Linux 3.13",
  which reads as a kernel version. 3.13 is the CPython release; the sentence
  now says so.

- The README's State block read "Not yet run on macOS and OpenBSD", which a
  reader takes as the package being unverified there. The suite passes on all
  five platforms; only the bind-first takeover is unrecorded on macOS and
  OpenBSD, and the sentence now says that.

## 0.2.1 - 2026-12-28

- The README is now a front page of about 1,050 words, and the reference
  material moved unchanged into `docs/`, one document per question, with
  `docs/README.md` as the map. The old README was 7,144 words, which is a
  manual rather than an introduction, and a reader had to pass fifty lines of
  justification to reach the first working example.

- The Quick start did not run from an empty folder. It now runs `uv init`
  before `uv add`, names `uv` under Requirements, and runs the example as
  `uv run python ping.py`, because uv installs into the project's own
  environment rather than the system Python. The socket path comes from
  `XDG_RUNTIME_DIR` rather than a hardcoded uid 1000, so the block runs
  unchanged for any user; the test that extracts and executes it now sets that
  variable instead of rewriting the block.

- The failure table gained the three installation faults a new user meets: no
  `pyproject.toml`, `No module named 'mcp'`, and a Python older than 3.12. The
  fault-report command reads the `mcp` version through
  `importlib.metadata.version`, because `mcp.__version__` no longer exists in
  2.4.

- `AGENTS.md` Part 1 had the same gaps and two more: it named no `uv init`, and
  its hand-check step probed a server the Quick start script had already
  exited. It now carries a `serve.py` built from `serve_unix_forever`, started
  with `uv run python serve.py &`, probed with `socat`, and a note that
  `kill %1` leaves the socket file behind while Ctrl-C removes it, measured on
  Linux with SIGINT, SIGTERM and a plain kill.

- `SECURITY.md` named an email address for vulnerability reports. It now points
  at GitHub's private vulnerability reporting, and `pyproject.toml` carries the
  author's name without an address, so no contact detail reaches a reader of
  the package metadata. `CODE_OF_CONDUCT.md` is added from the studio's
  standard file and linked from `CONTRIBUTING.md`.

- The CI workflow needed neither a write scope nor a credential: it now
  declares `permissions: contents: read`, passes `persist-credentials: false`
  to checkout, and cancels a superseded run on the same ref.

- The lock file held `pyjwt` 2.14.0, within the published ranges of
  `PYSEC-2026-4141` and `PYSEC-2026-4183` (first repaired in 2.15.0), and
  `opentelemetry-api` 1.44.0, within those of `GHSA-mf5v-w3w3-f6cg` and
  `GHSA-xcq7-p3pf-p88h` (first repaired in 1.45.2). Both reach the tree
  through `mcp`'s own bounds (`pyjwt[crypto]>=2.10.1`,
  `opentelemetry-api>=1.28.0`), not through a pin of ours. The lock now
  holds 2.15.1 and 1.46.2. Anyone installing from the repository, or from
  the release tag, resolves their own dependencies and was never bound to the
  lock's versions; a fresh resolution of the tag already picked the repaired
  releases, so only an environment synced from this repository's earlier
  `uv.lock` held the four holes.

- Each source file now begins with `SPDX-License-Identifier: Apache-2.0`,
  which `pyproject.toml` and the README already named. The license text
  itself is unchanged.

## 0.2.0 - 2026-12-28

- The README's section on starting over an existing socket described the
  check-then-unlink sequence that the path-race fix above removed, so the
  public instructions contradicted the code shipped in the same release. It
  now describes the bind-first sequence, and it states the one window that
  remains in it: between the liveness probe and the unlink on the stale
  recovery path, bounded by the socket directory's permissions, which is one
  reason the socket belongs under `$XDG_RUNTIME_DIR` rather than in `/tmp`.

- Malformed frames are documented, which no public text stated: a malformed
  frame is logged at ERROR and dropped with no JSON-RPC error reply, which is
  also what the SDK's stdio transport does in 2.2.0, and ten consecutive ones
  end the session. A reader who expected a `-32700` reply had no way to learn
  the behavior from this repository.

- The Install section pins a release tag rather than telling readers to take
  `main`, which was the right instruction only while no current tag existed.
  A dependency that resolves differently tomorrow is a build that cannot be
  reproduced.

- The README states that the code and documentation are written with the
  assistance of AI tools.

- Two servers starting together on one path did not collide: the second took
  the path and the first kept serving with none. The bind was left to
  `asyncio.start_unix_server(path=...)`, which removes any socket file
  already at the path before binding, with no liveness check (measured on
  3.13.14: it unlinks the incumbent's socket and succeeds). The socket is now
  bound by `serve_unix` itself, before anything is removed, so the kernel's
  atomic `bind(2)` decides: `bind` refuses a live socket, a stale socket
  file and a regular file alike with `EADDRINUSE` (measured on Linux), and
  only then is the occupant asked about. A live one raises `SocketInUse`; a
  stale one is unlinked and the bind retried once, which is the recovery path
  after a crash. The check-then-unlink-then-bind sequence that let a second
  server slip through is gone.

- A message nested deeper than the interpreter's recursion limit ended the
  session and was logged as an unexpected internal error. `json.loads` answers
  that input with `RecursionError`, a `RuntimeError` subclass the reader's
  malformed-frame tuple did not name, so it escaped to the handler for
  unexpected faults. It is now counted as one more malformed frame: the session
  survives, and the existing ten-frame cutoff still ends it if a peer keeps
  sending them. Measured on 3.13: 9000 nested arrays decode and 12000 raise.

- A client that disconnected before its reply was written produced six ERROR
  records on the server, one of them a 56-line ExceptionGroup traceback. The
  write stream reported the dead peer as `ConnectionError`, a type the SDK's
  dispatcher does not recognize as a closed stream, so the hangup became a
  handler crash: logged at ERROR, answered with a second write that also
  failed, and escaping `Server.run`. A health probe that kills its client
  once it has an answer did this on every probe. `UDSWriteStream.send` now
  raises `anyio.BrokenResourceError`, which the dispatcher catches around
  every reply and drops at DEBUG. The read side and the close log the same
  hangup at DEBUG too: a client leaving with replies unread makes the kernel
  reset the connection, so the next read raises rather than returning EOF.
  Measured on four disconnect shapes, from 30 ERROR records per five
  connections to none. **A caller driving `UDSWriteStream` directly and
  catching `ConnectionError` from `send` must catch
  `anyio.BrokenResourceError` instead.** An SDK `Client` sees the same failure
  as before when the server goes away, measured both ways.

- A connection that closed without sending a request leaked its session task
  and held its slot under `max_connections` for the life of the server. The
  SDK's runner iterates the read stream twice, once to find the opening
  request and again to relay the rest; the stream ended with a single
  sentinel, the first iteration consumed it, and the second waited on an
  empty queue for good. Twenty connect-and-close cycles left forty tasks
  running. Enough of them would have refused real clients at the cap. End of
  stream is now a state the stream keeps, so every later iteration ends too,
  as `anyio`'s own streams do.

- A client framing with `Content-Length` headers, as LSP does, got one
  `failed to deserialize` error per frame and no answer: each body was glued
  to the next header, so no line ever decoded. The header is now recognized
  and the session ends with one warning naming the newline-delimited framing
  this transport expects.

- The README's competitive-position paragraph claimed a name check it did not
  show. It said seven candidate PyPI names all return 404 and then printed a
  block checking three, so the block proved a different claim than the
  sentence made, and a reader who ran it could not tell whether the other four
  had been checked at all. All seven do return 404, verified by running them;
  the block now checks all seven, and the sentence says it checks the set
  rather than a sample. The same paragraph said "both returned 404" about the
  name check and the code search, which is false for the second: a code search
  returns no matching file, not a 404. That sentence is gone. The paragraph
  below the block still gives the command that reproduces the search, so
  nothing is left asserting a result no reader can re-derive.

- The README opens with a Quick start: a server and a client over one socket,
  in one process so the block runs as written. A reader who arrived already
  convinced previously had to scroll past fifty lines of justification to
  reach the first working example. The block is executed by a test that
  extracts it from the README and runs it against a temporary socket path, and
  the negative control is the bind wait: removing it fails the test. The
  install line is not repeated there, only linked, since a command kept in two
  places is the shape that drifted in this file twice already.

- The README cited an internal note by filename as the record of its
  competitive-position search. No reader of this repository can open that
  path, so the citation was a dead end in a public document: it asked a
  reader to trust a file they cannot see. The paragraph now carries the
  one-line command that reproduces the PyPI check, which was run and returns
  404 for all three candidate names as stated.

- The verification matrix claimed a macOS run had exercised the `None` guard
  in `_bsd_peer_uid`. It could not have: that guard tests the same global
  `peer_uid` selects the branch by, so where `getpeereid` resolves the guard
  is false and where it does not the branch is never taken. No platform and no
  run of the public path reaches it. The guard is now driven by a direct call,
  whose negative control is the guard's removal, and the matrix row says what
  it did establish rather than claiming a line it never executed. A row that
  claims coverage it did not get is worse than one that claims none, because
  it reads as a clearance.

- The FreeBSD and OpenBSD matrix rows now state what changed since they ran,
  instead of implying they cover the current tree. Their `_peercred.py` is the
  file at HEAD but for the guard above, which neither run could reach, so the
  credentials they establish still hold. Neither was re-run for this change.

- The client transport's `auth_token` argument was documented nowhere and
  driven by no test. A server started with `auth_token` refuses a bridge that
  does not send the token as the connection's first line, and the README's own
  `socat` recipe sent nothing, so a reader following it against a
  token-protected server got a refusal reported as the SDK's
  `ExceptionGroup: unhandled errors in a TaskGroup`, naming no cause. Both
  client paths now carry the token: `open_local_transport(..., auth_token=...)`
  in Python, and a `socat` command that prints the token ahead of splicing
  stdin. The transport's own `auth_token` is covered by a test, whose negative
  control is the token itself.

- The Install section's warning against the `v0.1.0` tag gave a reader two
  numbers and both were wrong. It said more than 40 commits had landed since
  the tag and that a third of them were in `src/`; measured at the parent
  commit the counts are 61 and 15, so the total understated the distance while
  the fraction overstated the share of source changes by half. That paragraph
  had already been corrected for this twice, once by dating the counts and
  once by removing them, and this is the third time: the figures are gone and
  the two `git rev-list --count` commands that measure them are named instead.

- The Shutdown section said both listeners unlink "the socket file" in a
  sentence about both of them. The loopback listener has no socket file: it
  removes the `.port` and `.token` files it wrote, and a Windows reader
  following the sentence would look for a file that never existed. Each
  listener's cleanup now names the files it actually removes.

- Five guards that had never fired under the suite are tested, found by
  reading line coverage rather than test names. The Unix listener's
  connection cap and its validation of a non-positive cap: both are
  implemented once per listener and only the loopback copies were driven, so
  the listener every POSIX deployment uses had a refusal body and a `raise`
  that had never executed. The ten-malformed-frame cutoff in
  the reader: the fuzz test's own comment said it was tested separately,
  and nothing did. The `OSError` branch of the peer check, which is the
  second fail-closed path beside the credential-unavailable one. And
  `serve_unix_forever`, the entry point the README shows, whose body no test
  had entered. Each test was confirmed to fail with its guard removed.
  `_serve.py` moves from 79% to 88% line coverage on CPython 3.12.

- Concurrency is measured, which no figure here did. `benchmarks/throughput.py
  --concurrency N` runs N clients in parallel against one listener; twelve of
  them, each calling a handler that sleeps 250 ms, finish in 0.260 s against
  3.000 s if the transport serialized them. Sessions therefore run concurrently
  and nothing queues between them, which matters to a consumer holding a
  single-writer resource: several clients share one process but not one
  writer's turn, so mutual exclusion has to live above the transport or in the
  store. The probe's first version reported a fake pass, reading the server's
  `-32602` rejection of an unhandshaken request as fast concurrency; every
  reply is now asserted to be a result, and removing the handshake fails the
  check with the server's own message. `asyncio.run(main())` also sat at module
  scope, so merely importing the script ran the benchmark.

- The module namespace holds exactly what `__all__` promises.
  `PackageNotFoundError` was imported at module scope for the version lookup
  and stayed bound, so `mcp_unix_socket.PackageNotFoundError` resolved while
  every intended public name was declared. The import is private to the
  module now. No behavior change: the same exception is caught, under a
  private name.
- `__version__` was public and documented nowhere. It reads the installed
  distribution's metadata, so a wheel built from a different source tree
  reports what it shipped with, and it is `"0.0.0"` when the package is not
  installed rather than raising. It is now in the README's constants table.

- The numbers the README prints are held to the code by a test.
  `tests/test_public_surface_is_documented.py` reads the frame ceiling, the
  connection formula with its three constants, and the path limit from the
  package and asserts each against the README line that documents it, so a
  constant changed without its prose fails the suite rather than a reader's
  deployment. Each assertion is scoped to the documenting line: `1024` also
  appears in a systemd example and `32 MiB` in two other rows, and a bare
  membership check passes on the wrong occurrence. A second test asserts the
  module namespace equals `__all__`, which is what found the leaked exception
  above. The throughput figures and the tag distance are left out on purpose,
  one being a spread from one machine and the other growing with every commit.

- Documentation claims the tree had outgrown are corrected. The Install
  section's tag distance, the collected test count in the project's local
  instruction file, the
  coverage figures and the line they named as never executed, and the
  `UDSReadStream` entry's silence about `receive()`. Socket activation now
  says that `max_connections` stays the transport's, since a manager's backlog
  bounds a different thing.

  The tag distance was written with a number twice and was wrong both times,
  which is why the README now states no number at all and gives
  `git rev-list --count v0.1.0..main` instead: the distance grows with every
  commit while the tag's content does not, so any figure printed there is
  stale by the next commit, including this one.

  The test count is dropped rather than corrected. It had been fixed three
  times, and the README stopped carrying it in `4d94c2c` for the same reason:
  the number is a property of the tree, and prose in an always-loaded file
  cannot track a tree. The command block now names the property that matters,
  that a skip beyond the platform-shaped ones is a gap.

- Three untested paths are covered: `serve_local`'s POSIX branch, which is the
  one every POSIX caller takes and which only its Windows refusal had ever
  exercised; the connection cap's non-positive validation; and the framing
  reader under random bytes. The fuzz test asserts resynchronization rather
  than rejection, since framing is newline-delimited and any byte sequence
  without a newline is one unterminated message.

  The `serve_local` test took three attempts to make honest. Its first version
  passed with the delegation to `serve_unix` stripped, because a
  request-response round trip fits under any ceiling; its second asserted a
  `ValueError` that comes from the client's own writer ceiling, so it fired
  whether or not the server was told anything. It now sends an over-limit frame
  over a raw connection and asserts the server's reader ended the session.

- The peer-uid refusal is tested. Coverage, measured for the first time on
  2026-09-25, put `_serve.py` at 75% and showed the `uid != os.getuid()` branch
  among the lines never executed: the suite proved a peer credential could be
  READ correctly and never that a wrong one is turned away. The
  credential-unavailable path is covered too, including that
  `require_same_uid=False` really opts out of it.
- `receive()` is covered by tests, which it was not when it was added. It is
  the method the SDK's `ReadStream` protocol names, and nothing in this package
  calls it: the server runner consumes by `async for`. So the method existed
  for consumers and was exercised by none of the suite, which is the shape that
  ships broken. The tests assert the payload, the `EndOfStream` ending the
  protocol's own implementations use, and that iteration still ends by
  stopping rather than by raising; both fail with `AttributeError` when the
  method is removed.
- Logging goes through lazy `%`-formatting rather than f-strings, so a call
  filtered out by level costs nothing to build. Ruff's logging rules were the
  ones that found this, and they were not on.
- Ruff runs an actual rule set. It had been on its defaults (`E4`, `E7`, `E9`,
  `F`), so the rules that catch what this package cares about were never
  enabled. Two `# noqa` comments in the tree suppressed `BLE001` and
  `ASYNC221`, neither of which any configuration enabled, which is the
  signature of checks intended and never wired.

- The package's type annotations are checked, and the six errors that
  checking found are fixed. It ships `py.typed`, which presents those
  annotations as authoritative for consumers, and nothing had ever checked
  them: no type-checker configuration and no CI step. The SDK's own
  `ReadStream` protocol names `receive()`, which `UDSReadStream` did not have,
  so a consumer driving the stream through the protocol rather than through
  `async for` would have raised `AttributeError`. It is implemented, ending
  with `anyio`'s `EndOfStream` as the protocol's own implementations do.
  `__aiter__` now returns the stream itself rather than a new async generator,
  which is what `anyio`'s memory streams do and what makes one queue serve both
  paths. Three `asyncio.current_task() is not None and
  current_task().cancelling()` guards became one helper: calling it twice
  cannot be narrowed by a checker and is a race besides.
- `mypy` is a pinned dev dependency with configuration in `pyproject.toml`,
  and the CI lint step runs it.

- The source distribution ships only the project's own files. Hatchling's
  sdist defaults to everything in the tree and does not read `.gitignore`, so
  an untracked local file was included: `.claude/settings.local.json`, which
  the global gitignore covers and git does not track. Measured by building the
  sdist and diffing its contents against `git ls-files`; it was the single
  file in one and not the other. The wheel was never affected, since it names
  one package.

- A read that exceeds the connection's limit now logs the limit and the
  direction rather than the reader's generic `Separator is not found`. The
  reading process is the only one that can state this cause: the peer's own
  ceiling was fixed at its own connect, so it cannot see this connection's and
  a write over it completes with no error anywhere. Measured against a real
  listener with a client limited to 64 KiB against a 300,000-byte reply, the
  caller sees only the SDK's `ExceptionGroup: unhandled errors in a TaskGroup`,
  so the number was previously nowhere in the failure. The limit is read from
  the reader itself, not taken as an argument, so a call site cannot report a
  value that disagrees with the one in force.
- The README states that each connection is a task on one event loop and that
  nothing here moves a call off it, so a blocking call in an `async def`
  handler starves every other session regardless of `max_connections`. A
  consumer hit this and fixed it on their side with `asyncio.to_thread`; the
  transport cannot fix it for them, and the cost of finding out otherwise is a
  measurement on a live server.

- The loopback listener cancels its open sessions when it shuts down, as the
  Unix-socket listener already did. It previously closed the socket and
  removed the port and token files while authenticated session tasks kept
  running, so a session outlived the credential that admitted it. Windows has
  no Unix domain socket and runs only this path.
- `serve_unix` and `serve_unix_forever` accept `sock=` in place of a path, to
  serve on a listening socket inherited from systemd (`LISTEN_FDS`, fd 3) or
  s6-ipcserver-socketbinder (fd 0). The path, mode and unlink are then the
  manager's; the peer check and token still apply.
- The Linux peer uid is read as unsigned. `struct ucred` carries `uid_t`, and
  reading it signed turned the overflow uid 4294967294 into -2, which could
  never match and was logged as a nonsense number.
- An abstract-namespace name (`\0name`) is refused before binding. It has no
  file and so no mode bits, so the 0600 guarantee cannot hold; previously the
  listener was left open when the `chmod` raised on the embedded null.
- A blank line on the wire is skipped rather than counted as a malformed
  frame, so a client sending newline keepalives no longer walks the session
  toward the ten-failure cutoff.
- The `mcp` floor is `>=1.8.0`, not `>=1.0`. `SessionMessage` first shipped
  in 1.8.0 and every earlier release failed at import.
- CI runs the wheel install smoke step under bash, since PowerShell does
  not expand `dist/*.whl` and the Windows legs failed on the literal.
- `serve_unix`, `serve_unix_forever` and `serve_local` no longer take
  `server_name` or `server_version`. They were reported to legacy clients
  during `initialize` and silently discarded for modern (2026-07-28) ones,
  which read `serverInfo` from the `Server`'s own constructor fields, so one
  server answered two different identities depending on the client's era. The
  `Server` is now the single source, via `create_initialization_options()`.
  Set the name and version on the `Server`; remove them from transport calls.
  Note that the SDK defaults `Server.version` to the empty string, so dropping
  the transport arguments without passing `version=` to the `Server` starts
  serving and reports a blank version to modern-era clients, raising nothing.
  A consumer hit exactly this while porting.
- `serve_local` on Windows now refuses any Unix-only argument, not only
  `auth_token` and `require_same_uid`. Those two were named individually, so
  a later addition to the Unix signature would have been dropped silently on
  the loopback path instead of refused.
- `cleanup_socket` is asked of the event loop rather than of
  `asyncio.start_unix_server`, which does not always name it. Where it is
  unnamed the parameter was never passed, the loop default of True applied,
  and the path of a socket handed over with `sock=` was unlinked at shutdown,
  though that file belongs to the systemd or s6 manager that bound it.
  Measured on Linux 3.13.14 and OpenBSD 7.9.
- The peer uid is read through `getpeereid(2)` wherever it resolves, and
  through `SO_PEERCRED` only on Linux. The branch was chosen by whether the
  option existed, then unpacked Linux's `struct ucred`, which OpenBSD defines
  as `struct sockpeercred` with the fields in another order. There the peer's
  gid was read as the uid, which refused the user's own connection on any
  account whose uid differs from its gid; measured on OpenBSD 7.9 as uid 2 /
  gid 5. `getpeereid` reports two integers and carries no layout to misread.
- Concurrent connections are capped, defaulting to a value derived from the
  process's `RLIMIT_NOFILE`. Nothing capped them before: each one costs two
  descriptors, so 508 idle connections, none of which sent a byte, exhausted
  a server under the 1024 soft limit a systemd unit gets by default and a
  legitimate client could no longer connect. It recovered once they were
  released, so the exposure is a window rather than a failure, but any
  process running as the same user could open it and the peer-uid check
  cannot prevent that. At the cap a new connection is closed rather than
  queued, so open sessions are never disturbed. `max_connections=None` is
  the sentinel for the derived default and does not remove the cap; a
  non-positive value is refused rather than read as unlimited.
- `UDSReadStream.__aexit__` no longer waits for room in its queue. It awaited
  `put(None)` against a bounded 100-message queue, so a client that
  authenticated, sent more than 100 messages and stopped reading left the
  handler blocked there forever, inside the `async with` in `_serve.py`. The
  read loop's own shutdown already used `put_nowait` with a `QueueFull`
  guard for exactly this reason; the exit path did not.
- `open_local_transport` returns an `mcp.Client` transport for a `serve_local`
  endpoint. The SDK ships no Unix-socket client, so a Python caller previously
  composed `open_local_connection` with the two stream classes by hand. One
  detail decided whether that composition worked: `max_message_bytes` is two
  independent ceilings governing opposite directions, so a value applied to one
  and defaulted on the other let a frame through that the peer rejected, ending
  the session. This applies one value to both.
- `UDSWriteStream.__aexit__` and `aclose` no longer propagate the
  `CancelledError` that `wait_closed()` raises when the surrounding task is
  being torn down, which is the ordinary case for a transport exiting. Both
  suppress it only when this task's own cancellation is not pending, matching
  `UDSReadStream.aclose`, so a caller canceling us is still never swallowed.
- The ruff findings that failed the first run of the CI lint step are
  cleared. No behavior change.

## 0.1.0

Initial release. Extracted from a memory server that had been running this
transport, then ported to `mcp` 2.x.

### Transport

- Newline-delimited JSON-RPC over `AF_UNIX`, the framing the specification
  asks a custom byte-stream transport to reuse.
- `serve_unix` / `serve_unix_forever` for POSIX, `serve_loopback` for Windows,
  `serve_local` for either.
- Mode 0600 socket, peer-uid check via `SO_PEERCRED` (Linux) or `getpeereid`
  (macOS, BSDs), optional shared-secret handshake.
- Recovery from a stale socket file left by a killed process; refusal to
  take over a socket another process is serving.
- 32 MiB message ceiling in both directions, configurable.

### SDK 2.x fixes

- `JSONRPCMessage` built through `pydantic.TypeAdapter` rather than the
  2.x union alias.
- `InitializationOptions` constructed without `client_capabilities`.
- Stream `aclose()` that drains, closes and waits, since the 2.x server
  runner closes streams itself.
- Tool registration via `Server.add_request_handler` rather than the
  removed `@server.list_tools()` decorator.

### Platform-specific behavior

- `getpeereid(2)` reached through `ctypes` and exercised on macOS, where a
  wrong call signature would have refused every connection rather than
  degrading.
- Stale-socket detection by file type, since the errno for connecting to a
  regular file is `ECONNREFUSED` on Linux and `ENOTSOCK` on macOS.
- Socket path length checked against `sun_path` (108 on Linux, 104 on
  macOS) before binding, since macOS's default temp dir is already about
  100 bytes deep.
- Windows loopback token file's ACL verified through `principals_with_access`
  rather than `st_mode`, since Windows reports 0o666 for a file `icacls` has
  locked to one account.

# Documentation reading record, 2026-12-31

The two reading tests in the studio's `docs/DOCUMENTATION.md` were run against
this repository on 2026-12-31, twice: once on the text as it stood, and once
after the first round's findings were fixed. This file records what each reader
actually answered, so a later session can tell a real pass from a lucky one. It
is a dated record and stays as it is.

Each reader ran on the cheapest model the session offers, was given only the
files its test names, and was told to answer "IT DOES NOT SAY" rather than
guess. Every citation below was opened at the line it names before anything was
written down, because a wrong answer shaped like a right one reads as a pass.

## Round 1: the text as it stood

Test 2, the working reader: **4 of 4**. Test 1, the front page: **8 of 8**, with
no question left unanswered.

Test 2 gives a reader `README.md`, `docs/README.md` and `AGENTS.md`, lets it
follow any link on those pages, and asks four jobs: find the file holding a
named behavior, run the tests and say what passing looks like, explain one
setting with its default, and recover from one failure the project can have.
Test 1 gives a reader `README.md` alone and asks nine questions about what the
project is, who it is for, how to start, and what to do when that fails.

### What the working reader answered

| Job | What it answered | Where, and what is actually there |
|---|---|---|
| Change one named behavior | the socket path limit is `MAX_SOCKET_PATH_BYTES`, set in `_serve.py` and enforced when the path is checked | `src/mcp_unix_socket/_serve.py` line 98, `MAX_SOCKET_PATH_BYTES = 107 if sys.platform.startswith("linux") else 103`, and `_check_socket_path_length` at line 155. The reader was told the constant's name by `README.md` line 48 and its value by `docs/api.md`. |
| Run the tests | the five commands in Part 2 of `AGENTS.md`, all of which must pass | `AGENTS.md` lines 137 to 141 for the commands, with "All five must pass" at 144. Measured in this tree on 2026-12-31: ruff clean, mypy clean on linux, win32 and darwin, 72 passed and 1 skipped. |
| Explain one setting | the read ceiling is 32 MiB, `DEFAULT_MAX_MESSAGE_BYTES` | `src/mcp_unix_socket/_streams.py` line 17, `DEFAULT_MAX_MESSAGE_BYTES = 32 * 1024 * 1024`. The comment above it says the same number is the server's reader ceiling. |
| Recover from one failure | `SocketInUse`, whose text is "`<path>` is already being served by another process; stop it first, or choose a different path" | `src/mcp_unix_socket/_serve.py` lines 190 to 193, raised after `_socket_is_live` answers yes. |

### What it complained about, and what was done

Two complaints, both real:

- **No page said which file holds a behavior.** Finding `_serve.py` line 98
  took following a link and then reading source. `CONTRIBUTING.md` now has a
  "Where the code is" table, one row per file, and says that two listeners carry
  their own copy of several checks.
- **"Stop it, or choose another path" named no way to find it.** Both failure
  tables now give `fuser <path>`, and `AGENTS.md` adds `lsof -U` for a system
  without psmisc. Checked here against a listening socket: `fuser` prints the
  pid and exits 0, and `lsof -U` names the command and the path.

### What the front page reader complained about, and what was done

Three places, all of which were fixed:

- **The State paragraph** described several incomplete measurements and said
  only "See docs/status.md", leaving a stranger unable to tell what was
  missing or why to care. It now says what is incomplete (measurement, not
  function) and points at the page that records which change each platform's
  row predates.
- **The Quick start's three unexplained lines**: why `serve_unix` runs as a
  task, why the loop waits for the socket file, why the task is canceled.
  Each now has a sentence saying what would happen without it.
- **The socket-location note** said to use `$XDG_RUNTIME_DIR` rather than
  `/tmp` without saying what `/tmp`'s mode 1777 costs. It now names the
  mechanism: another local user can put a file at the socket's name, and the
  recovery path then removes a file in a directory they can write to.

## Round 2: after the fixes

Test 1 was re-run on the fixed page by a reader that had not seen the earlier
version: **8 of 8** again, no question unanswered.

Its quick-start complaint was not repeated, which is the closest this test gets
to saying a fix worked. It named three hard places, and one of the three was
acted on:

- **The failure table**, which the reader called thirteen rows and is eleven,
  "overwhelms someone trying to diagnose their first issue". The number was
  copied from the reader here without counting it, and a later audit caught
  that. A lead-in now names the two rows that account for most first failures. The table itself stays: it is scanned by message, which is what a
  person in front of an error does.
- **The socket-location paragraph**, still the hardest, "because it requires
  understanding Unix filesystem semantics". Accepted as the subject's own
  complexity: the page states the modes, the mechanism and the consequence,
  and a reader who wants the background has `docs/security.md`.
- **The platform limits in Requirements**, where three constraints meet: 107
  bytes on Linux, 103 elsewhere, and Windows having no socket at all. Accepted:
  the paragraph is four bullets and names `docs/windows.md` for the fallback.
  Splitting a four-line answer onto another page costs a reader more than it
  saves.

## Round 3: AGENTS.md alone

An assistant meets this repository at `AGENTS.md`, and no earlier round had
tested that page by itself: both reading tests supply the README beside it.
So a third reader got `AGENTS.md` and nothing else, forbidden to open any
other file, and was asked to act on the page's own claim that "each command
works by itself".

It raised three complaints. One was false and two were not, which is why this
record gives answers rather than totals:

- **False: it said the page never says how to stop a server that stays up.**
  `AGENTS.md:104` says "End the server with `kill %1` when done", and the
  lines after it say what that leaves behind and how to clear it. Recorded
  because a finding reads the same whether or not it is right.
- **Real: it could not tell what a successful run prints.** The page said the
  script "runs a server and a client in one process and exits when both are
  done" and never said what appears on the terminal. It now names the tool
  list and `name='ping'`, which is what the run printed when executed in a
  folder that had never seen this code, installed from the released tag.
- **By design: it could not find what a test looks like.** `AGENTS.md` points
  at `CONTRIBUTING.md` for that, and the reader was forbidden to follow the
  pointer. That is the test's constraint rather than the page's gap.

Reading the same page against the others turned up a defect no reader named.
Both pages that show a server on its own built it as `Server("my-server")`,
and `docs/sdk-compatibility.md` warns in as many words that the SDK defaults
that version to the empty string, which a modern-era client then reports.
Measured on the released package: the version-less form reports
`{'name': 'my-server', 'version': ''}`, and with a version it reports `1.0.0`.
`AGENTS.md` and `docs/api.md` now pass one.

## Provenance

Readers ran as subagents in this session on 2026-12-31. Line numbers are as they
stand at the last commit of that day's documentation work; the quoted text sits
beside each one so the claim can be settled at the file even after the numbers
move.

An independent audit of the same pages against the five source files returned
FIX-FIRST on two findings and three more worth carrying, all five applied: a
Windows page requirement the code does not have, a missing `ValueError` in the
API's error table, a loopback log line given as colon-joined where only the Unix
listener's is, two stream-ending exceptions described as interchangeable, and an
`auth_token` argument that is inert on the loopback transport. One claim the
audit could not settle was settled here by probe: `docs/api.md` had called
`2025-03-26` the SDK's negotiated default, where this tree's SDK reports
`2026-07-28` as its latest and answers `server/discover` only to a request
stamped with the modern version.

A second audit, run after those fixes, returned FIX-FIRST on three, and all
three were wrong in text written during this same day's work:

- The README's `/tmp` paragraph said a squatter's file would be deleted by the
  recovery path. `/tmp` is mode 1777 with the sticky bit, so the unlink raises
  and the startup is refused instead. The page, and `docs/security.md` beside
  it, now give denial of startup as the cost.
- `docs/api.md` listed `clientInfo` as required in the discover envelope. It is
  optional; `clientCapabilities` is not. Settled by probe: without the first a
  `DiscoverResult` comes back, without the second the server answers `-32602`.
- This record said the failure table has thirteen rows. It has eleven. The
  number came from a reader and was not counted, which is the one mistake in
  this record that a rule already here would have caught.

## What to run again, and when

Both tests, before any later publication, after a page is split or the README
rewritten, and once a year. Expect a reader that cannot follow a link it can
see, or one that answers from the wrong file, because those are the two
failures the tests exist to find. Expect the line numbers here to be stale
first, and re-measure them rather than trusting them.

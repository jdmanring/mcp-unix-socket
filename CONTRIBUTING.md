# Contributing

## Tests

```sh
uv sync --all-extras --dev
uv run ruff check .
uv run mypy
uv run --no-project mypy --platform win32 --config-file pyproject.toml src/mcp_unix_socket
uv run pytest -q
```

The second mypy pass is not optional on a platform branch. The POSIX-only
members this package names (`socket.AF_UNIX`, `os.getuid`,
`asyncio.start_unix_server`) are absent from the Windows stubs, and a native
run cannot see that. Both Windows CI legs failed on exactly this after the
first real run.

CI fails on any ruff finding or mypy error, so run both before pushing. mypy
matters here because the package ships `py.typed`: those annotations are a
contract with consumers, not an internal note. Counted on Linux, 3.13 skips
one test and 3.12 skips two, and both are platform-shaped rather than a missing
dependency: the Windows-only `icacls` path on either version, plus the
`cleanup_socket` guard on 3.12, whose event loop does not name that parameter. A
skip beyond those is a real gap, so read the reason line before assuming a platform.

A test that adds a guard is not done until the guard's lines show as executed
in `uv run --with pytest-cov pytest -q --cov=mcp_unix_socket --cov-report=term-missing`.
Two listeners carry their own copy of several checks, and a test named for
one has driven the other copy, or none, before. Then break the guard and
confirm the test fails.

A change that adds or modifies platform-specific code should be exercised on
the platform it targets, not only on the one it was written on: this package
has shipped defects that every Linux run passed, and the Platform verification
section of [docs/status.md](docs/status.md) records which class of claim that is.

## Where the code is

Five files under `src/mcp_unix_socket`, and the seam between them is the design:

| You are changing | File |
|---|---|
| the wire format: newline-delimited frames, the read and write streams | `_streams.py` |
| which uid is on the other end of a connected socket, and how each platform answers | `_peercred.py` |
| the Unix listener: the socket file's life, the peer check, the connection cap | `_serve.py` |
| the cross-platform entry, the loopback fallback, and the client half | `_local.py` |
| what is exported | `__init__.py` |

`_streams.py` is the only file the SDK's stream contract touches, and it knows
nothing about peers or socket files. `serve_unix` hands `server.run` a stream
pair, and everything after that is the SDK's.

Two listeners carry their own copy of several checks, so a test named for a
guard must show the guard's lines executed in the file the guard lives in. A
test has driven the other copy, or none, before.

## Style

Match the existing code. Both `_serve.py` and `_local.py` prefer explaining
the reasoning inline over a comment that restates the line; copy that.

## Conduct

[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) is the project's code of conduct.

## Commits

One defect per commit, with a message that names the defect, the consequence
and the change. No AI attribution. No `#N` references in commit messages.

## Changelog

Add a line to `CHANGELOG.md` for any user-visible change. New entries go at
the top under `## Unreleased`, which the release that moves entries under a
dated version heading removes; create it if it is absent.

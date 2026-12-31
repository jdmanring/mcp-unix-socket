# Documentation reading record, 2026-12-31

The two reading tests in the studio's `docs/DOCUMENTATION.md` were run against
this repository before it went public. This file records what the reader
actually answered, so that a later session can tell a real pass from a lucky
one. It is a dated record and stays as it is.

## Score

Test 2, the working reader: **4 of 4**.

Test 2 gives a reader `README.md`, `docs/README.md` and `AGENTS.md`, lets it
follow any link on those pages, and asks four jobs: find the file holding a
named behaviour, run the tests and say what passing looks like, explain one
setting with its default, and recover from one failure the project can have.

Test 1, the front page, was also run. Its per-question answers were not kept,
so this record states no score for it rather than a score nobody can check. A
session that needs one re-runs it; that costs one reader and one page.

## What the reader answered

A wrong answer that is shaped like the right one reads as correct, and every
false part found in this project so far was found by opening the line the
reader cited. So each answer below was opened at the line it names, in this
repository, on 2026-12-31.

| Job | What the reader answered | Where, and what is actually there |
|---|---|---|
| Explain one setting with its default | the default read ceiling is 32 MiB, `DEFAULT_MAX_MESSAGE_BYTES = 32 * 1024 * 1024` | `src/mcp_unix_socket/_streams.py` line 17. The assignment is there, and the comment above it says the same number is the server's reader ceiling. |
| Find the socket path a program uses | the socket is built from `$XDG_RUNTIME_DIR`, falling back to `/tmp`, joined with the socket's file name | `README.md` line 92, `SOCKET = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "my-server.sock")`, in the Quick start block. |
| Run the tests and say what passing looks like | the five commands in `AGENTS.md` Part 2, all of which must pass | `AGENTS.md` lines 137 to 143: `uv sync --all-extras --dev`, `uv run ruff check .`, `uv run mypy`, the `--platform win32` mypy pass, `uv run pytest -q`, then "All five must pass". Measured on 2026-12-31 in this tree: ruff clean, mypy clean on linux, win32 and darwin, 72 passed and 1 skipped. |

The fourth job, recovering from a failure, was answered from the
"When it fails" table in `AGENTS.md`. That answer is not reproduced here: the
reader's own wording is not in this session's record, and inventing it would
make the record worth less than its absence.

## Gaps the reader named

None. The reader answered all four jobs from a page that exists, and named no
page as missing or unreadable.

## Provenance

Line numbers above are as they stood on the audit date. The README grew by five
lines the same day, when two of the reader's own findings were fixed there, so
a citation into it now points a few lines above its subject; the code text is
quoted beside each one so the claim can still be settled at the file.

The reader's report reached this session through the `studio-manager` session,
as the score and the three citations above. The answers were then checked here
against the files, which is the part that can be re-checked. The three checks
agree with the report. No gap was reported to this session, and none was found
when opening the lines.

## What to run again, and when

Both tests, before any later publication, after a page is split or the README
rewritten, and once a year. Expect the record to name a reader that cannot
follow a link it can see, or one that answers from the wrong file, because
those are the two failures the tests exist to find.

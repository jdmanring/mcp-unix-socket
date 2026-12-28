# SPDX-License-Identifier: Apache-2.0
"""
Every exported name appears in the README.

`__all__` is a promise: a name in it is public API someone may build on, and a
public name with no documentation is a promise nobody can use. Five of this
package's exports were undocumented until 2026-09-17, including the exception
that marks the one case where the peer check is allowed to pass.

This is a spelling check, not a quality one. It cannot tell whether the prose
is right, only that the name is mentioned somewhere, which is enough to stop a
new export from shipping silently.
"""

import sys
from pathlib import Path

import pytest

import mcp_unix_socket

README = Path(__file__).resolve().parent.parent / "README.md"


def test_every_export_is_mentioned_in_the_readme():
    text = README.read_text(encoding="utf-8")
    missing = sorted(name for name in mcp_unix_socket.__all__ if name not in text)
    assert not missing, (
        f"exported in __all__ and absent from README.md: {missing}. "
        "Either document it or stop exporting it."
    )


def test_nothing_public_escapes_all():
    # The check above only walks `__all__`, so a name that reaches the module
    # namespace without passing through it is invisible to it. One did:
    # `from importlib.metadata import PackageNotFoundError` at module scope left
    # the exception readable as `mcp_unix_socket.PackageNotFoundError` while
    # every intended public name lived in `__all__`. A module namespace is the
    # public surface regardless of what `__all__` claims, so the set of
    # non-underscore names is what this asserts against it.
    #
    # `__version__` is the one deliberate exception: public by convention,
    # documented in the README's constants table, and not an export.
    exported = set(mcp_unix_socket.__all__)
    public = {name for name in vars(mcp_unix_socket) if not name.startswith("_")}
    leaked = sorted(public - exported)
    assert not leaked, (
        f"readable on the module but not in __all__: {leaked}. "
        "Either export and document it, or keep it out of this namespace."
    )

    # And the exception is real rather than accidentally public: it must be
    # documented, since the test above cannot see a name outside `__all__`.
    assert "__version__" in README.read_text(encoding="utf-8")


def test_the_documented_path_limit_matches_the_code():
    # The README quotes both platform values. A constant that drifts from its
    # own documentation is worse than an undocumented one, because a reader
    # takes the number and stops checking.
    text = README.read_text(encoding="utf-8")
    assert str(mcp_unix_socket.MAX_SOCKET_PATH_BYTES) in text


def test_every_number_documented_in_prose_matches_the_code():
    """
    The other constants the README prints as literals.

    Same reason as the path limit, and the same failure this repository has now
    hit four times: a figure in prose is not tied to the value it describes, so
    it drifts silently and a reader takes it and stops checking. Each assertion
    below is a number the README states and the code defines, so changing the
    code without the prose fails here rather than in a reader's deployment.

    Deliberately NOT covered: the throughput figures (one machine, one date,
    reported as a spread and not a contract) and the tag distance (grows with
    every commit, so the README gives the command rather than a count).

    Each assertion is scoped to the line that documents the value rather than
    tested with `value in text`. A bare membership check is weak here in a way
    that is easy to miss: `1024` also appears in a systemd example and in a
    measurement, and `32 MiB` in two other rows, so `str(value) in text` passes
    on a wrong occurrence while the documented value sits broken. Each of these
    four assertions was verified to fail when its own number is changed.
    """
    from mcp_unix_socket._serve import (
        _FD_HEADROOM,
        _FDS_PER_CONNECTION,
        DEFAULT_MAX_CONNECTIONS,
        MIN_MAX_CONNECTIONS,
    )

    # The argument and constants tables live under docs/ after the README was
    # cut to a front page, so the search covers the README and every document
    # it links into. The quick start stays in the README and is checked there.
    lines = README.read_text(encoding="utf-8").splitlines()
    for page in sorted((README.parent / "docs").glob("*.md")):
        lines += page.read_text(encoding="utf-8").splitlines()

    def row(*fragments: str, exactly: int | None = None) -> str:
        """
        The one line containing every fragment, and only that many lines.

        A bare `value in text` is what this replaces: it passes on any
        occurrence, and several of these numbers appear more than once. The
        line count is asserted too, so a documented number duplicated into a
        new row fails here rather than being silently checked in the wrong
        place.
        """
        found = [ln for ln in lines if all(f in ln for f in fragments)]
        expected = exactly if exactly is not None else 1
        assert len(found) == expected, (
            f"expected {expected} line(s) containing {fragments!r}, found {len(found)}: {found}"
        )
        return found[0]

    # The frame ceiling, on the line that defines the constant and on the
    # argument-table row that applies it.
    mib = mcp_unix_socket.DEFAULT_MAX_MESSAGE_BYTES // (1024 * 1024)
    constant_row = row("`DEFAULT_MAX_MESSAGE_BYTES`", "frame ceiling")
    assert f"`{mcp_unix_socket.DEFAULT_MAX_MESSAGE_BYTES}`" in constant_row
    assert f"({mib} MiB)" in constant_row
    assert f"| {mib} MiB |" in row("| `max_message_bytes` |", "Largest single")

    # The connection formula, spelled with its own terms, rebuilt from the
    # constants so a change to any of the three fails here.
    formula = f"max({MIN_MAX_CONNECTIONS}, (limit - {_FD_HEADROOM}) // {_FDS_PER_CONNECTION})"
    cap_row = row("`default_max_connections()`", "connection ceiling")
    assert formula in cap_row, "the formula in the README is not the code's"

    # The ceiling used where no descriptor limit can be read, on the same row:
    # the bare number is not enough, and it appears on two other lines.
    assert f"`{DEFAULT_MAX_CONNECTIONS}` where the platform has no descriptor" in cap_row


@pytest.mark.skipif(
    sys.platform == "win32", reason="the quick start serves over a Unix domain socket"
)
def test_the_quick_start_block_runs():
    """
    The Quick start block is executed, not merely parsed.

    A README example is a promise that a reader can copy it and get a working
    program. Nothing checked that, and this block is the first thing a visitor
    meets. It builds a server, waits for the bind, connects a real SDK client
    over a real socket and lists tools.

    Run in a subprocess against a temporary socket path, because the block is
    written for `/run/user/1000` and a test uid is not 1000. The code is
    extracted from the README and run verbatim apart from that one path, so a
    change that breaks the example fails here rather than in a reader's first
    five minutes.
    """
    import os
    import re
    import subprocess
    import sys
    import tempfile

    text = README.read_text(encoding="utf-8")
    block = re.search(r"## Quick start.*?```python\n(.*?)```", text, re.S)
    assert block, "the Quick start python block is missing or is not fenced as python"

    code = block.group(1)
    assert "serve_unix" in code and "open_local_transport" in code, (
        "the quick start no longer shows both halves; it is the only place that does"
    )

    with tempfile.TemporaryDirectory() as tmp:
        # The block reads the directory from XDG_RUNTIME_DIR so the example
        # works for a uid other than 1000, so the redirect is an environment
        # variable rather than a literal. The code itself runs unmodified.
        env = {**os.environ, "XDG_RUNTIME_DIR": tmp}
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )

    assert result.returncode == 0, (
        f"the quick start block failed to run.\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    # The block prints the tool list. Assert the payload, not just the exit
    # code: a block that printed nothing would exit 0 and still be broken.
    assert "ping" in result.stdout, f"the quick start did not list the tool:\n{result.stdout}"

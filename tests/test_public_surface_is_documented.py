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

from pathlib import Path

import mcp_unix_socket

README = Path(__file__).resolve().parent.parent / "README.md"


def test_every_export_is_mentioned_in_the_readme():
    text = README.read_text(encoding="utf-8")
    missing = sorted(name for name in mcp_unix_socket.__all__ if name not in text)
    assert not missing, (
        f"exported in __all__ and absent from README.md: {missing}. "
        "Either document it or stop exporting it."
    )


def test_the_documented_path_limit_matches_the_code():
    # The README quotes both platform values. A constant that drifts from its
    # own documentation is worse than an undocumented one, because a reader
    # takes the number and stops checking.
    text = README.read_text(encoding="utf-8")
    assert str(mcp_unix_socket.MAX_SOCKET_PATH_BYTES) in text

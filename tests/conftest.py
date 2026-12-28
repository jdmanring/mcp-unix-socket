# SPDX-License-Identifier: Apache-2.0
"""Shared fixtures."""

import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from mcp_unix_socket import MAX_SOCKET_PATH_BYTES


@pytest.fixture
def tmp_path(tmp_path_factory, request):
    """
    A temporary directory short enough to hold a socket path.

    pytest's own `tmp_path` is built from the platform temporary directory plus
    the test's name, which on macOS runs to ~124 bytes before the filename:
    past the 104-byte sun_path limit, so every Unix-socket test failed there
    with no socket and no error. This overrides the builtin with a directory
    directly under the temporary root, and only when the default is actually
    too long, so on Linux the standard per-test path is kept.
    """
    default = tmp_path_factory.mktemp(request.node.name[:24], numbered=True)
    if len(str(default)) + len("/a-socket-name.sock") <= MAX_SOCKET_PATH_BYTES:
        yield default
        return
    short = Path(tempfile.mkdtemp(prefix="mus-", dir=_short_root()))
    try:
        yield short
    finally:
        shutil.rmtree(short, ignore_errors=True)


def _short_root() -> str:
    # macOS puts TMPDIR under /var/folders/<2>/<28>/T, which is the depth that
    # overruns sun_path. /tmp is a symlink to /private/tmp there and is short.
    return "/tmp" if sys.platform != "win32" else tempfile.gettempdir()

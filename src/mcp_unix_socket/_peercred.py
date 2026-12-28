# SPDX-License-Identifier: Apache-2.0
"""Resolving the uid of a connected peer, per platform."""

import ctypes
import ctypes.util
import logging
import socket
import struct
import sys
from typing import Any

# mypy also runs with --platform win32, where socket has no SO_PEERCRED. The
# alias binds it once through Any so one file checks on both platforms; it is
# None there, and peer_uid never selects this path on Windows.
SO_PEERCRED: Any = getattr(socket, "SO_PEERCRED", None)

logger = logging.getLogger("mcp_unix_socket")

__all__ = ["PeerCredentialUnavailable", "peer_uid"]


class PeerCredentialUnavailable(Exception):
    """The platform cannot report the peer's uid on this socket."""


def _linux_peer_uid(sock: socket.socket) -> int:
    # struct ucred is pid_t, uid_t, gid_t: the last two are unsigned. Reading
    # them signed turns uid 4294967294 (the overflow uid) into -2, which then
    # never matches os.getuid() and is refused with a nonsense number in the
    # log rather than the real one.
    #
    # This layout is Linux's. OpenBSD defines SO_PEERCRED as well but lays out
    # struct sockpeercred as (uid_t, gid_t, pid_t), so unpacking it here reads
    # the peer's gid and calls it the uid. That refused every connection from
    # an account whose uid differs from its gid, reproduced on OpenBSD 7.9 as
    # uid 2 / gid 5 logging "refused connection from uid 5, expected 2". The
    # option is only used where the layout is the one above; see peer_uid.
    creds = sock.getsockopt(socket.SOL_SOCKET, SO_PEERCRED, struct.calcsize("iII"))
    _pid, uid, _gid = struct.unpack("iII", creds)
    return uid


def _load_getpeereid():
    """
    getpeereid(2), which macOS and the BSDs provide.

    Resolved once at import. None is the ordinary result on Linux, where the
    symbol does not exist. Its presence is what selects the branch: it reports
    the credentials as two integers, so unlike SO_PEERCRED it carries no
    struct layout that a platform could define differently.
    """
    name = ctypes.util.find_library("c")
    if name is None:
        return None
    try:
        libc = ctypes.CDLL(name, use_errno=True)
    except OSError:
        return None
    fn = getattr(libc, "getpeereid", None)
    if fn is None:
        return None
    fn.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
    fn.restype = ctypes.c_int
    return fn


_GETPEEREID = _load_getpeereid()


def _bsd_peer_uid(sock: socket.socket) -> int:
    """
    The peer uid through `getpeereid(2)`.

    Carries its own `None` guard rather than leaving it to the caller. The one
    caller checks first, so this cannot fire today, but the check is the
    invariant this function depends on and a second caller would not know to
    repeat it: `_GETPEEREID` is None wherever `libc` has no `getpeereid`, and
    calling it there raises `TypeError` rather than the
    `PeerCredentialUnavailable` that `peer_uid` promises.
    """
    if _GETPEEREID is None:
        raise PeerCredentialUnavailable("getpeereid is not available in libc")
    uid = ctypes.c_uint32()
    gid = ctypes.c_uint32()
    if _GETPEEREID(sock.fileno(), ctypes.byref(uid), ctypes.byref(gid)) != 0:
        raise OSError(ctypes.get_errno(), "getpeereid failed")
    return uid.value


def peer_uid(sock: socket.socket) -> int:
    """
    The uid owning the process at the other end of `sock`.

    Raises PeerCredentialUnavailable where the platform offers no interface,
    which the caller treats as a refusal rather than a pass.

    getpeereid(2) is preferred wherever it resolves, because it reports the
    credentials as two integers and has no struct layout to get wrong. It
    covers macOS and the BSD libc family. Resolving and returning the right
    uid was measured on macOS 26.5.2, FreeBSD 15.1 and OpenBSD 7.9.

    SO_PEERCRED is the fallback for Linux, where struct ucred is the layout
    `_linux_peer_uid` unpacks. The option's presence is not evidence of that
    layout: OpenBSD defines SO_PEERCRED too, with a different struct.
    """
    if _GETPEEREID is not None:
        return _bsd_peer_uid(sock)
    if sys.platform.startswith("linux") and hasattr(socket, "SO_PEERCRED"):
        return _linux_peer_uid(sock)
    raise PeerCredentialUnavailable(
        "no peer credential interface on this platform (tried SO_PEERCRED, getpeereid)"
    )

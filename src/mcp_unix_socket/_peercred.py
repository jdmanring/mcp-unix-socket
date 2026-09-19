"""Resolving the uid of a connected peer, per platform."""

import ctypes
import ctypes.util
import logging
import socket
import struct

logger = logging.getLogger("mcp_unix_socket")

__all__ = ["PeerCredentialUnavailable", "peer_uid"]


class PeerCredentialUnavailable(Exception):
    """The platform cannot report the peer's uid on this socket."""


def _linux_peer_uid(sock: socket.socket) -> int:
    # struct ucred is pid_t, uid_t, gid_t: the last two are unsigned. Reading
    # them signed turns uid 4294967294 (the overflow uid) into -2, which then
    # never matches os.getuid() and is refused with a nonsense number in the
    # log rather than the real one.
    creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"))
    _pid, uid, _gid = struct.unpack("iII", creds)
    return uid


def _load_getpeereid():
    """
    getpeereid(2) on the BSDs and macOS, which have no SO_PEERCRED.

    Resolved once at import. Returning None here is the ordinary result on
    Linux, where the symbol does not exist.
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
    uid = ctypes.c_uint32()
    gid = ctypes.c_uint32()
    if _GETPEEREID(sock.fileno(), ctypes.byref(uid), ctypes.byref(gid)) != 0:
        raise OSError(ctypes.get_errno(), "getpeereid failed")
    return uid.value


def peer_uid(sock: socket.socket) -> int:
    """
    The uid owning the process at the other end of `sock`.

    Raises PeerCredentialUnavailable where the platform offers no interface,
    which the caller treats as a refusal rather than a pass. Linux answers
    through SO_PEERCRED; macOS and the BSDs have no such option and answer
    through getpeereid(2) instead.
    """
    if hasattr(socket, "SO_PEERCRED"):
        return _linux_peer_uid(sock)
    if _GETPEEREID is not None:
        return _bsd_peer_uid(sock)
    raise PeerCredentialUnavailable(
        "no peer credential interface on this platform (tried SO_PEERCRED, getpeereid)"
    )

# SPDX-License-Identifier: Apache-2.0
"""Stream adapters presenting a Unix socket as MCP read/write streams."""

import asyncio
import json
import logging
from types import TracebackType
from typing import Self

from anyio import BrokenResourceError
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage
from pydantic import TypeAdapter

# Same default as the server's reader ceiling: 32 MiB. Inline rather than
# imported to keep _streams free of a cycle through _serve.
DEFAULT_MAX_MESSAGE_BYTES = 32 * 1024 * 1024

# JSONRPCMessage is a union alias in the 2.x SDK rather than a model, so a
# validating adapter is the supported way to build one from decoded JSON.
_MESSAGE_ADAPTER: TypeAdapter = TypeAdapter(JSONRPCMessage)

logger = logging.getLogger("mcp_unix_socket")

__all__ = ["UDSReadStream", "UDSWriteStream"]


def _our_cancellation_is_pending() -> bool:
    """
    Whether the task running this code is itself being cancelled.

    Read once into a local rather than as `current_task() is not None and
    current_task().cancelling()`, which calls it twice: the type checker cannot
    narrow the first call to the second, and between them the task can end, so
    the guard is also a race. There is no running task to ask about outside a
    task, which is what the `None` case covers.
    """
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


class UDSReadStream:
    """
    UDS Read Stream that satisfies the MCP BaseSession interface.
    Uses an asyncio.Queue to buffer messages read from an asyncio.StreamReader.
    """

    def __init__(self, reader: asyncio.StreamReader) -> None:
        self._reader = reader
        self._queue: asyncio.Queue[SessionMessage | None] = asyncio.Queue(maxsize=100)
        self._read_task: asyncio.Task | None = None
        # End of stream is a state, not an event. The queue carries one
        # `None` sentinel and the first reader to take it consumes it, while
        # the SDK's runner iterates this stream twice: once to find the
        # opening request, then again to relay the rest. A connection that
        # closed before sending a request ended the first iteration and left
        # the second waiting on an empty queue forever, so every such
        # connection leaked its session task and held a slot under
        # `max_connections`. `anyio`'s own streams keep raising at the end.
        self._ended = False

    async def __aenter__(self) -> Self:
        """Start the background read loop upon entering the context, ensuring it only runs once."""
        if self._read_task is None or self._read_task.done():
            self._read_task = asyncio.create_task(self._read_loop())
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Ensure the background task is cancelled and queue is closed."""
        if self._read_task:
            self._read_task.cancel()
            try:
                await self._read_task
            except asyncio.CancelledError:
                pass
        # Signal EOF to the consumer without waiting for room. This was an
        # `await self._queue.put(None)`, which never returns once the bounded
        # queue is full and nothing is draining it: a client that authenticates,
        # sends more than the 100 messages and stops reading leaves the handler
        # blocked here forever, inside the `async with` in _serve.py. The read
        # loop's own finally below already used put_nowait for exactly this
        # reason; this path did not, and that asymmetry was the defect.
        try:
            self._queue.put_nowait(None)
        except asyncio.QueueFull:
            # The consumer has stopped and the queue holds its last 100
            # messages. Nothing will read the sentinel, so dropping it loses
            # nothing that was not already unreachable.
            logger.debug("queue full at close; consumer already stopped")

    async def _read_loop(self) -> None:
        """
        Background loop that reads raw bytes from the UDS socket,
        deserializes them into SessionMessages, and pushes them into the queue.
        """
        try:
            # A run of bad frames means we are reading garbage rather than
            # the tail of a message we have not found the boundary of yet.
            # The same end-the-session rule applies: the next good line, if
            # there is one, is past bytes we cannot trust, and continuing
            # would parse unrelated input as the whole of a reply.
            consecutive_failures = 0
            while True:
                # Read until newline as per the serialization requirement
                try:
                    line = await self._reader.readline()
                except ValueError as error:
                    # asyncio raises rather than truncating when a line exceeds
                    # the stream limit, and the reader is then positioned mid
                    # message with no way to find the next boundary. Ending the
                    # session is the honest response; continuing would parse
                    # the tail of one message as the whole of the next.
                    #
                    # The cause is stated here and nowhere else. The peer is a
                    # separate process and its own `max_message_bytes` was set
                    # at its own connect, so this ceiling is not visible to it
                    # and it has no way to know it overshot one. A client author
                    # in particular sees only the SDK's ExceptionGroup, so the
                    # limit and the direction have to be in this line.
                    #
                    # Read from the reader rather than taken as a constructor
                    # argument: a call site that forgot to pass it would print
                    # a limit that is not the one in force, which is the same
                    # silent-disagreement shape as the two ceilings this
                    # package's transport exists to couple.
                    limit = getattr(self._reader, "_limit", None)
                    logger.error(
                        "read limit exceeded, ending session: the peer sent a line "
                        "longer than this connection's %s-byte ceiling, and the "
                        "reader is now mid-message with no boundary to resync on "
                        "(%s)",
                        limit if limit is not None else "unknown",
                        error,
                    )
                    break
                if not line:
                    # Socket closed
                    break
                if not line.strip():
                    # A bare newline is not a frame. A client sending one as a
                    # keepalive must not walk the session toward the
                    # ten-failure cutoff below.
                    continue
                if line[:15].lower() == b"content-length:":
                    # A client framing as LSP does. Every frame after this
                    # header is a body glued to the next header, so decoding
                    # on would log one meaningless JSON error per message and
                    # never answer. One line naming the mismatch is the useful
                    # report.
                    logger.warning(
                        "peer sent a Content-Length header; this transport "
                        "expects newline-delimited JSON-RPC, one message per "
                        "line, as the stdio binding does. Ending session."
                    )
                    break

                try:
                    # Decode and parse the JSON wire format
                    data = json.loads(line.decode("utf-8"))
                    # Wrap in SessionMessage to avoid AttributeError in consumer
                    rpc_message = _MESSAGE_ADAPTER.validate_python(data)
                    message = SessionMessage(message=rpc_message)
                    await self._queue.put(message)
                    consecutive_failures = 0
                except (
                    json.JSONDecodeError,
                    UnicodeDecodeError,
                    TypeError,
                    ValueError,
                    # Depth past sys.getrecursionlimit() is the one malformed
                    # frame the JSON parser answers with RecursionError rather
                    # than JSONDecodeError, and it is a RuntimeError subclass.
                    # Outside this tuple it reached the outer handler as an
                    # "unexpected error" and logged an internal crash for a
                    # peer's hostile frame. Counted here, it is one more bad
                    # frame and the ten-frame cutoff ends the session.
                    RecursionError,
                ) as e:
                    logger.error("failed to deserialize MCP message: %s", e)
                    consecutive_failures += 1
                    if consecutive_failures >= 10:
                        logger.error("too many malformed frames, ending session")
                        break
                    continue
        except asyncio.CancelledError:
            # Normal shutdown via __aexit__
            raise
        except ConnectionError as error:
            # A peer that closes with replies still unread in its receive
            # buffer makes the kernel send a reset, so the next read raises
            # instead of returning b"". Same end of session as EOF.
            logger.debug("peer disconnected: %s", error)
        except (OSError, RuntimeError):
            logger.exception("unexpected error in UDS read loop")
        finally:
            # Signal the receiver that no more messages are coming. put_nowait
            # because a bounded queue that is already full would otherwise make
            # shutdown wait on a consumer that may itself be shutting down.
            try:
                self._queue.put_nowait(None)
            except asyncio.QueueFull:
                logger.debug("queue full at shutdown; consumer already stopped")

    async def aclose(self) -> None:
        """
        Stop the read loop. The 2.x server runner closes streams itself.

        Awaiting a task we cancelled raises CancelledError from that task, which
        is expected and is not this coroutine being cancelled. It is suppressed
        only when our own cancellation is not also pending, so a caller
        cancelling us is never swallowed.
        """
        task = self._read_task
        self._read_task = None
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            if _our_cancellation_is_pending():
                raise
        except (OSError, RuntimeError) as error:
            logger.debug("read loop ended with %s", error)

    def __aiter__(self) -> "UDSReadStream":
        """
        Return self, so the stream is its own async iterator.

        This matches the protocol the SDK declares, `def __aiter__(self) ->
        ReadStream[T_co]`, and the way `anyio`'s own memory streams implement
        it. It was an async generator before, which consumed the queue a second
        time and could not satisfy the protocol's return type.
        """
        return self

    async def _next(self) -> SessionMessage | None:
        """The next message, or None at end of stream and on every call after."""
        if self._ended:
            return None
        item = await self._queue.get()
        if item is None:
            self._ended = True
        return item

    async def __anext__(self) -> SessionMessage:
        """Implementation for compatibility with older async iterator patterns."""
        item = await self._next()
        if item is None:
            raise StopAsyncIteration
        return item

    async def receive(self) -> SessionMessage | Exception:
        """
        Next item, or raise at end of stream.

        The SDK's `ReadStream` protocol names this method, and the server
        runner does not use it today: it consumes the stream with
        `async for`, which reaches `__anext__`. It is implemented anyway
        because the protocol is a published contract, this package ships
        `py.typed` and therefore presents its annotations as authoritative,
        and a consumer that drives the stream through `receive()` is written
        against the protocol rather than against this class.

        `StopAsyncIteration` is not raised here: the protocol's own
        implementations (`anyio`'s memory streams) end with `EndOfStream`, and
        a caller looping on `receive()` would not catch an iteration protocol
        exception. `anyio` is a transitive dependency through `mcp`, so its
        exception type is reused rather than a new one invented.
        """
        from anyio import EndOfStream

        item = await self._next()
        if item is None:
            raise EndOfStream
        return item


class UDSWriteStream:
    """
    UDS Write Stream that satisfies the MCP BaseSession interface.
    Handles serialization of SessionMessages to JSON-lines format.
    """

    def __init__(
        self,
        writer: asyncio.StreamWriter,
        max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
    ) -> None:
        self._writer = writer
        # Same ceiling as the reader, enforced on the write side too: a
        # payload over the limit raises rather than getting truncated into a
        # frame the peer cannot read.
        self._max_message_bytes = max_message_bytes

    async def __aenter__(self) -> Self:
        """Enter context; essentially a no-op but required for symmetry."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Ensure the writer is properly closed."""
        try:
            if self._writer:
                self._writer.close()
                await self._writer.wait_closed()
        except asyncio.CancelledError:
            # wait_closed raises this when the surrounding task is being torn
            # down, which is the ordinary case for a transport exiting: the
            # client cancels its task group and every stream closes inside it.
            # Suppressed only when our own cancellation is not pending, so a
            # caller cancelling us is never swallowed. Same rule as
            # UDSReadStream.aclose.
            if _our_cancellation_is_pending():
                raise
        except ConnectionError as e:
            # The peer left first, so the close flushed into a dead socket.
            # That is the ordinary end of a session whose client did not wait
            # for the last reply, not a fault here.
            logger.debug("peer gone at close: %s", e)
        except (OSError, RuntimeError) as e:
            logger.error("error closing UDS write stream: %s", e)

    async def aclose(self) -> None:
        """Drain, close and wait for the underlying writer."""
        try:
            if not self._writer.is_closing():
                await self._writer.drain()
                self._writer.close()
                await self._writer.wait_closed()
        except asyncio.CancelledError:
            if _our_cancellation_is_pending():
                raise
        except (OSError, RuntimeError, ConnectionError):
            pass

    async def send(self, message: SessionMessage) -> None:
        """
        Serializes the SessionMessage to JSON and writes it to the socket.

        Raises ValueError if the frame exceeds `max_message_bytes`, and
        `anyio.BrokenResourceError` if the peer has gone. The split is
        deliberate: an oversized frame is the caller asking for something the
        transport will not do, and the connection is still usable afterwards,
        while a broken resource means there is no one left to write to.

        The broken-resource type is the SDK's, not ours. Its dispatcher catches
        exactly that type around every response it writes and drops the reply
        at DEBUG, which is the right outcome for a client that left before
        reading. Raised as `ConnectionError` instead, the same hangup was a
        handler crash: logged at ERROR, answered with a second write that also
        failed, and escaping `Server.run` as an ExceptionGroup. A client that
        kills its connection the moment it has its answer made that happen on
        every connection.
        """
        try:
            # `SessionMessage.message` is the dataclass's only required field
            # and is typed `JSONRPCMessage`, all four members of which are
            # pydantic models carrying `model_dump_json`. The three-way
            # extraction this replaced (`hasattr`, then a dict branch, then a
            # fallback) guarded shapes the annotation forbids: every SDK call
            # site passes a `SessionMessage`, so the branches were unreachable
            # and they only widened the type until the checker rejected the
            # serializer call. Measured: `jsonrpc_dispatcher.py:778` and
            # `streamable_http.py:458` are the only two, and both pass one.
            serialized = message.message.model_dump_json()

            payload = (serialized + "\n").encode("utf-8")

            if len(payload) > self._max_message_bytes:
                # Refuse to write a frame the peer's reader would reject,
                # rather than write it and let the peer end the session.
                raise ValueError(
                    f"outbound message is {len(payload)} bytes; "
                    f"limit is {self._max_message_bytes}"
                )

            self._writer.write(payload)
            await self._writer.drain()
        except ConnectionError as e:
            # BrokenPipeError and ConnectionResetError: the peer closed. Not a
            # fault in this process, so not an ERROR in its log.
            logger.debug("peer disconnected before a write: %s", e)
            raise BrokenResourceError("UDS peer disconnected") from e
        except (OSError, RuntimeError, AttributeError) as e:
            logger.error("failed to send MCP message: %s", e)
            raise ConnectionError(f"UDS write failure: {e}") from e



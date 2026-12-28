# SPDX-License-Identifier: Apache-2.0
"""
Throughput and latency of the socket transport.

Run with `uv run python benchmarks/throughput.py`. Kept in the repository
rather than in a scratch directory because the numbers in README.md are only
checkable if the thing that produced them is checkable too, and an
un-reproduced probe number belongs in no permanent document.

Measured 2026-09-25 on Linux 7.2.6-artix2-1, 24 CPUs, CPython 3.12.13. Any
figure here is one run on one machine, which is why README.md carries the
spread across four runs and this docstring does not duplicate it: a range
kept in two places drifts, and the copy in the artifact the README cites as
the check is the one a reader trusts.

Throughput and concurrency are different questions, and the numbers above
answer only the first. One connection with one call in flight measures a
session's rate; it cannot say what happens when several sessions share the
listener. `--concurrency N` measures that instead, for the reason a consumer
needed it (2026-09-26): a single-writer store behind this transport had to
know whether N clients serialize at the transport, and the answer decides
whether the store needs its own lock. It does not: each connection is its own
task on one loop event loop, so N sessions run concurrently and the transport
imposes no queueing between them.

This is a probe, not a load test. It reports what the transport does at a
client count, on one machine, with a handler that does no work.
"""
import argparse
import asyncio
import json
import os
import statistics
import tempfile
import time

from mcp import types
from mcp.server import Server

from mcp_unix_socket import default_max_connections, serve_unix

N_SMALL = 2000      # small echo calls
N_LARGE = 30        # 1 MiB replies
LARGE = 1024 * 1024


def build(handler_delay: float = 0.0):
    s = Server("bench", version="0.1.0")

    async def lt(_r, _p):
        return types.ListToolsResult(tools=[types.Tool(
            name="echo", description="e",
            inputSchema={"type": "object", "properties": {"x": {"type": "string"}}})])

    async def ct(_r, p):
        if handler_delay:
            # A handler that yields, so overlapping calls are observable by
            # wall time rather than only by the absence of an error.
            await asyncio.sleep(handler_delay)
        return types.CallToolResult(content=[types.TextContent(
            type="text", text=p.arguments.get("x", ""))])

    s.add_request_handler("tools/list", types.PaginatedRequestParams, lt)
    s.add_request_handler("tools/call", types.CallToolRequestParams, ct)
    return s


async def rpc(reader, writer, i, text):
    msg = {"jsonrpc": "2.0", "id": i, "method": "tools/call",
           "params": {"name": "echo", "arguments": {"x": text}}}
    t0 = time.perf_counter()
    writer.write((json.dumps(msg) + "\n").encode())
    await writer.drain()
    await reader.readline()
    return time.perf_counter() - t0


async def handshake(reader, writer) -> None:
    """
    The initialize/initialized exchange, which every session needs first.

    Not optional and not decoration: without it `tools/call` answers
    `-32602 Invalid request parameters` in microseconds, and a concurrency
    probe that does not check for that reads a rejection as a fast success.
    Measured 2026-09-26, which is how this helper came to exist.
    """
    for msg in (
        {"jsonrpc": "2.0", "id": 0, "method": "initialize",
         "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                    "clientInfo": {"name": "bench", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ):
        writer.write((json.dumps(msg) + "\n").encode())
        await writer.drain()
    await reader.readline()


def assert_ok(line: bytes) -> None:
    """Raise unless the reply is a result, so a rejection cannot pass as work."""
    reply = json.loads(line)
    if "error" in reply:
        raise RuntimeError(f"request rejected, so this measurement is not work: {reply['error']}")


async def serve_temp(handler_delay: float = 0.0):
    """Start a server on a temp socket and return (path, task)."""
    path = os.path.join(tempfile.mkdtemp(), "b.sock")
    task = asyncio.create_task(serve_unix(build(handler_delay), path))
    for _ in range(200):
        if os.path.exists(path):
            break
        await asyncio.sleep(0.02)
    return path, task


async def concurrency(n: int, handler_delay: float = 0.25) -> None:
    """
    N clients, one call each, in parallel. Serialized or overlapped?

    Each client is a separate connection doing one call whose handler sleeps,
    so the wall time answers the question directly: N * delay means the
    transport serialized them, about one delay means it did not.
    """
    path, task = await serve_temp(handler_delay)
    try:
        async def one(i):
            r, w = await asyncio.open_unix_connection(path, limit=8 * 1024 * 1024)
            try:
                await handshake(r, w)
                msg = {"jsonrpc": "2.0", "id": i + 1, "method": "tools/call",
                       "params": {"name": "echo", "arguments": {"x": "x"}}}
                w.write((json.dumps(msg) + "\n").encode())
                await w.drain()
                assert_ok(await r.readline())
            finally:
                w.close()
        t0 = time.perf_counter()
        await asyncio.gather(*(one(i) for i in range(n)))
        elapsed = time.perf_counter() - t0
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    serialized = n * handler_delay
    print(f"concurrency (n={n}, handler sleeps {handler_delay * 1e3:,.0f} ms)")
    print(f"  wall       : {elapsed:.3f} s")
    print(f"  serialized : {serialized:.3f} s   (n * handler delay)")
    print(f"  per call   : {elapsed / n * 1e3:,.1f} ms")
    print(f"  verdict    : {'CONCURRENT' if elapsed < serialized * 0.7 else 'SERIALIZED'}")
    print(f"  max_connections on this host: {default_max_connections():,}")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--concurrency", type=int, metavar="N",
        help="instead of throughput, measure N parallel clients")
    args = parser.parse_args()

    if args.concurrency:
        await concurrency(args.concurrency)
        return

    path, task = await serve_temp()

    reader, writer = await asyncio.open_unix_connection(path, limit=8 * 1024 * 1024)
    await handshake(reader, writer)        # not counted in the measurements

    print(f"configuration: {len(os.sched_getaffinity(0))} CPUs available, "
          f"load average {os.getloadavg()[0]:.2f}")
    print("  Recorded because these were measured on a shared machine. The")
    print("  README's range came from a quiet run: measured here at load ~1.05")
    print("  the same code reported about 10,200 calls/s against that floor of")
    print("  12,200, so a lower figure is not by itself a regression.")

    # Small-message sequential latency.
    lat = []
    for i in range(N_SMALL):
        lat.append(await rpc(reader, writer, i + 1, "x" * 64))
    lat.sort()
    total = sum(lat)
    print(f"small (64 B payload), sequential, n={N_SMALL}")
    print(f"  throughput : {N_SMALL / total:,.0f} calls/s")
    print(f"  median     : {statistics.median(lat) * 1e6:,.0f} us")
    print(f"  p99        : {lat[int(len(lat) * 0.99)] * 1e6:,.0f} us")

    # Large-message throughput.
    t0 = time.perf_counter()
    for i in range(N_LARGE):
        await rpc(reader, writer, 10000 + i, "z" * LARGE)
    dt = time.perf_counter() - t0
    print(f"large (1 MiB payload), sequential, n={N_LARGE}")
    print(f"  throughput : {N_LARGE / dt:,.0f} calls/s")
    print(f"  bytes/s    : {N_LARGE * LARGE / dt / 1e6:,.0f} MB/s")
    print(f"  per call   : {dt / N_LARGE * 1e3:,.2f} ms")

    writer.close()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

if __name__ == "__main__":
    asyncio.run(main())

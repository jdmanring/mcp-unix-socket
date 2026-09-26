"""
Throughput and latency of the socket transport.

Run with `uv run python benchmarks/throughput.py`. Kept in the repository
rather than in a scratch directory because the numbers in README.md are only
checkable if the thing that produced them is checkable too, and the local notes' claims rule
forbids an un-reproduced probe number in a permanent document.

Measured 2026-09-25 on Linux 7.2.6-artix2-1, 24 CPUs, CPython 3.12.13. Any
figure here is one run on one machine, which is why README.md carries the
spread across four runs and this docstring does not duplicate it: a range
kept in two places drifts, and the copy in the artifact the README cites as
the check is the one a reader trusts.
"""
import asyncio
import json
import os
import statistics
import tempfile
import time

from mcp import types
from mcp.server import Server

from mcp_unix_socket import serve_unix

N_SMALL = 2000      # small echo calls
N_LARGE = 30        # 1 MiB replies
LARGE = 1024 * 1024

def build():
    s = Server("bench", version="0.1.0")
    async def lt(_r, _p):
        return types.ListToolsResult(tools=[types.Tool(
            name="echo", description="e",
            inputSchema={"type": "object", "properties": {"x": {"type": "string"}}})])
    async def ct(_r, p):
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

async def main():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "b.sock")
    task = asyncio.create_task(serve_unix(build(), path))
    for _ in range(200):
        if os.path.exists(path):
            break
        await asyncio.sleep(0.02)

    reader, writer = await asyncio.open_unix_connection(path, limit=8 * 1024 * 1024)
    await rpc(reader, writer, 0, "init")   # warm up / handshake not counted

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

asyncio.run(main())

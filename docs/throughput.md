# Throughput

Measured on one machine on the dates named. An order of magnitude, not a benchmark, and
the figures do not reproduce without a pinned CPU frequency.

Measured on 2026-09-25, because nothing had ever put a number on this and a
consumer sizing a deployment has no other basis. One client, sequential calls,
over `serve_unix` on Linux 7.2.6, CPython 3.12.13, 24 CPUs:

| Payload | Calls/s | Latency | Bytes/s |
| --- | --- | --- | --- |
| 64 B | 12,200 to 13,200 | 73 to 80 us median, 107 to 130 us p99 | 2.1 MB/s |
| 1 MiB | 349 to 373 | 2.68 to 2.81 ms per call | 366 to 391 MB/s |

The small row's throughput is small because the work per call is fixed rather
than because anything is slow: the frame is about 168 bytes on the wire, so
12,700 calls/s is one call every 79 us regardless of how little is in it.

The configuration is part of the number: one connection, one call in flight at
a time, so this is per-session rate and not a concurrency figure. Frames are
newline-delimited JSON, so the cost is dominated by JSON encode and decode
rather than by the socket: the 1 MiB row moves about 370 MB/s, and the small
row's 75 us is far above the syscall cost of a 64-byte write. A server that
answers with large results, as a search or a file read does, is paying for
serialization.

Concurrency is a separate question and the table above does not answer it.
Measured 2026-09-26 with `benchmarks/throughput.py --concurrency 12`, twelve
clients sending one call each whose handler sleeps 250 ms, all issued in
parallel: wall time 0.260 s against 3.000 s if the transport serialized them.
So each connection is its own task on one event loop and the transport imposes
no queueing between sessions. That matters to a consumer only if it holds a
resource with a single-writer rule: several clients through one listener share
one process but not one writer's turn, so any mutual exclusion has to live
above the transport or in the store. This package cannot supply it, because it
sees a byte stream and never an individual call.

The probe is a measurement, not a load test. It reports what the transport does
at a client count on one machine with a handler that does no work. Its first
version reported a fake pass: without the `initialize` handshake the server
answers `-32602` in microseconds, and the probe read that rejection as
fast concurrency. It now asserts every reply is a result rather than an error,
which is the check that would have caught it.

These are single-host numbers on one machine and are here to give an order of
magnitude, not to be a benchmark. Nothing in the transport is tuned: there is
no buffer pooling and no size threshold that changes the write path.

Re-running them reproduces lower figures, and that is not a regression.
Measured 2026-09-26, four runs of the same code on the same host reported
10,485 to 12,802 calls/s where the floor above is 12,200, and 243 to 311
calls/s at 1 MiB where the floor is 349. Two candidate causes were checked and
neither explains it alone: the figures did not track load average (a run at
load 12.36 reported 11,047, within the range of runs at load 1.05), and this
host scales CPU frequency between roughly 3000 and 4800 MHz, which was not
held constant for either the published range or the re-runs. Until the
frequency is pinned, treat the range as the figure from one quiet session
rather than as an envelope, and read the script's own configuration line for
the conditions of any new run.

`benchmarks/throughput.py` produced them and is in the repository, so the
numbers above can be checked rather than taken on trust. It runs in seconds:
`uv run python benchmarks/throughput.py`, or `--concurrency N` for the second
measurement. It prints its CPU count and load average, because a figure
without its conditions cannot be compared against these.

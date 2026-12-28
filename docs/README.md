# Documents

Each document answers one question. The README is the front page; these go deeper.

| Question | Document |
|---|---|
| How do I serve a server and connect a client? | [api.md](api.md) |
| What is every exported name, and what does it take? | [api.md](api.md) |
| What is the message size limit, and the connection cap? | [limits.md](limits.md) |
| How is a connection authenticated, and what does the socket mode do? | [security.md](security.md) |
| What happens on Windows, where there is no Unix socket? | [windows.md](windows.md) |
| Which SDK versions work, and what broke in the 2.x port? | [sdk-compatibility.md](sdk-compatibility.md) |
| How does it run under systemd or s6, and how does shutdown work? | [lifecycle.md](lifecycle.md) |
| What works today, and what has actually been run on which platform? | [status.md](status.md) |
| How fast is it, and does the number reproduce? | [throughput.md](throughput.md) |
| What does it log, and at which level? | [logging.md](logging.md) |
| Why a Unix socket rather than stdio or HTTP, and why this name? | [why-a-socket.md](why-a-socket.md) |

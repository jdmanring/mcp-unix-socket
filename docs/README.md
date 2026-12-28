# Documents

Each document answers one question. The README is the front page; these go deeper.

| Question | Document |
|---|---|
| How do I serve a server and connect a client? | [api.md](api.md) |
| What is every exported name, what does it take, and what does it raise? | [api.md](api.md) |
| What is the message size limit, and the connection cap? | [limits.md](limits.md) |
| How is a connection authenticated, and what does the socket mode do? | [security.md](security.md) |
| What happens on Windows, where there is no Unix socket? | [windows.md](windows.md) |
| Which SDK versions work, and what broke in the 2.x port? | [sdk-compatibility.md](sdk-compatibility.md) |
| How does it run under systemd or s6, and how does shutdown work? | [lifecycle.md](lifecycle.md) |
| What works today, and what has actually been run on which platform? | [status.md](status.md) |
| How fast is it, and does the number reproduce? | [throughput.md](throughput.md) |
| What does it log, and at which level? | [logging.md](logging.md) |
| Why a Unix socket rather than stdio or HTTP, and why this name? | [why-a-socket.md](why-a-socket.md) |

Outside this folder:

| Document | What it is for |
|---|---|
| [../README.md](../README.md) | The front page: what it is for, the quick start, and what to read when it fails. |
| [../AGENTS.md](../AGENTS.md) | The same instructions written for an AI assistant: install, serve, probe by hand, and the failure table. |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | The build, test and format commands, and what a change must come with. |
| [../SECURITY.md](../SECURITY.md) | How to report a problem privately. |
| [../CHANGELOG.md](../CHANGELOG.md) | What changed in each release. |
| [../.github/PULL_REQUEST_TEMPLATE.md](../.github/PULL_REQUEST_TEMPLATE.md) | The checks a pull request must pass. |
| [../.github/ISSUE_TEMPLATE/bug_report.md](../.github/ISSUE_TEMPLATE/bug_report.md) | What a bug report must include. |

A reader who wants one thing: the README's Quick start runs as written, and
[api.md](api.md) is the reference for everything below it. A reader rewriting
the transport itself wants [security.md](security.md) and
[sdk-compatibility.md](sdk-compatibility.md) first, because those are the two
places the design differs from the obvious implementation.

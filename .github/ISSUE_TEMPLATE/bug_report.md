---
name: Bug report
about: Something in the transport did not behave as the README says it should
title: ""
labels: ""
assignees: ""
---

## Environment

- Platform: (Linux distribution and version, macOS version, or Windows build)
- Python version: (`python --version`)
- `mcp` version: (`uv pip show mcp` or `pip show mcp`)
- `mcp-unix-socket` version: (`uv pip show mcp-unix-socket` or `pip show mcp-unix-socket`)
- Install method: (`uv add`, `pip install`, source checkout, ...)

## Reproduction

The smallest reproduction: the three opening messages from the `socat`
example in `docs/api.md`, or a Python snippet using `open_local_connection`.

## Expected

What the README says should happen.

## Actual

What happened. Include any error text, and the level and message of any log
output from the `mcp_unix_socket` logger.

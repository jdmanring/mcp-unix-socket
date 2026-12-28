## What

One paragraph: the change and why.

## Checks

- [ ] `uv run ruff check .` reports no findings
- [ ] `uv run pytest -q` passes locally with only the platform-shaped skips:
      3.13 skips the `icacls` test alone, 3.12 skips that and the
      `cleanup_socket` guard, whose event loop does not name that parameter.
      Any other skip is a gap; read the reason line before assuming a platform.
- [ ] A new test's guard shows as executed in
      `uv run --with pytest-cov pytest -q --cov=mcp_unix_socket --cov-report=term-missing`.
      A test named for a guard can drive a different copy of it, or none.
- [ ] Platform-specific code has been exercised on the platform it targets;
      the README's platform verification section records what has run where
- [ ] `CHANGELOG.md` mentions the change under the current heading
- [ ] README updated if the public API changed

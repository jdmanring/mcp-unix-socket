## What

One paragraph: the change and why.

## Checks

- [ ] `uv run ruff check .` reports no findings
- [ ] `uv run mypy` reports no issues
- [ ] `uv run --no-project mypy --platform win32 --config-file pyproject.toml src/mcp_unix_socket`
      reports no issues. The Windows stubs lack the POSIX-only members this package
      names, so a native run cannot see those errors, and both Windows CI legs failed
      on exactly that after the first real run
- [ ] `uv run pytest -q` passes locally with only the platform-shaped skips:
      3.13 skips the `icacls` test alone, 3.12 skips that and the
      `cleanup_socket` guard, whose event loop does not name that parameter.
      Any other skip is a gap; read the reason line before assuming a platform.
- [ ] A new test's guard shows as executed in
      `uv run --with pytest-cov pytest -q --cov=mcp_unix_socket --cov-report=term-missing`.
      A test named for a guard can drive a different copy of it, or none.
- [ ] Platform-specific code has been exercised on the platform it targets;
      the Platform verification section of `docs/status.md` records what has
      run where, and that table is updated in the same commit
- [ ] `CHANGELOG.md` mentions the change under the current heading
- [ ] README updated if the public API changed

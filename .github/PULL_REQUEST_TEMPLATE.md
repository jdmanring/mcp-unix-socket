## What

One paragraph: the change and why.

## Checks

- [ ] `uv run ruff check .` reports no findings
- [ ] `uv run pytest -q` passes locally with only the platform-shaped skips:
      3.13 skips the `icacls` test alone, 3.12 skips that and the
      `cleanup_socket` guard, whose event loop does not name that parameter.
      Any other skip is a gap; read the reason line before assuming a platform.
- [ ] Platform-specific code has been exercised on the relevant guest
      (`the Windows guest`, `the macOS guest`, `the FreeBSD guest`, `the OpenBSD guest`); see the maintainer's local notes
- [ ] `CHANGELOG.md` mentions the change under the current heading
- [ ] README updated if the public API changed

## What

One paragraph: the change and why.

## Checks

- [ ] `uv run ruff check .` reports no findings
- [ ] `uv run pytest -q` passes locally with only the Windows-only `icacls` skip
- [ ] Platform-specific code has been exercised on the relevant guest
      (`the Windows guest`, `the macOS guest`, `the FreeBSD guest`, `the OpenBSD guest`); see the maintainer's local notes
- [ ] `CHANGELOG.md` mentions the change under the current heading
- [ ] README updated if the public API changed

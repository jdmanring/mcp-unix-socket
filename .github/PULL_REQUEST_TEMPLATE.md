## What

One paragraph: the change and why.

## Checks

- [ ] `uv run ruff check .` reports no findings
- [ ] `uv run pytest -q` passes locally (24 passed, 1 skipped)
- [ ] Platform-specific code has been exercised on the relevant guest
      (`the Windows guest` and/or `the macOS guest`); see the maintainer's local notes
- [ ] `CHANGELOG.md` mentions the change under the current heading
- [ ] README updated if the public API changed

# Contributing

## Tests

```sh
uv sync --all-extras --dev
uv run ruff check .
uv run pytest -q
```

CI fails on any ruff finding, so run it before pushing. The full Linux suite is 24 passed, 1 skipped (the skip is the Windows-only
`icacls` path). A change that adds or modifies platform-specific code should
also be exercised on the relevant guest from the verification fleet
(`the Windows guest`, `the macOS guest`); see the maintainer's local notes for the per-guest caveats.

## Style

Match the existing code. Both `_serve.py` and `_local.py` prefer explaining
the reasoning inline over a comment that restates the line; copy that.

## Commits

One defect per commit, with a message that names the defect, the consequence
and the change. No AI attribution. No `#N` references in commit messages.

## Changelog

Add a line to `CHANGELOG.md` for any user-visible change. The current section
is the unreleased heading; bump it to a version on release.

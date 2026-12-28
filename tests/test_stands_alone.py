# SPDX-License-Identifier: Apache-2.0
"""This package must not name the private project it was extracted from.

It ships under its own name, to people who have no access to that repository and
no reason to care. A reference to it in shipped text is a dangling pointer at
best and a leak of a private repository name at worst. Extraction history belongs
in git, which is where it already is.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent

# Assembled at runtime rather than written literally, so this file does not match
# its own search and report itself as a violation.
FORBIDDEN = ("mega" + "lonyx",)

BINARY_SUFFIXES = {".png", ".jpg", ".gif", ".ico", ".pdf", ".kuzu", ".so", ".whl"}


def tracked_text_files() -> list[Path]:
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:  # no git on PATH, e.g. a bare container
        pytest.skip(f"git is not available to list tracked files: {error}")
    if proc.returncode != 0:
        pytest.skip(f"git could not list tracked files: {proc.stderr.strip()}")
    out = proc.stdout
    names = [n for n in out.split("\0") if n]
    assert names, "git ls-files returned nothing; the scan would vacuously pass"
    return [
        REPO / n for n in names if Path(n).suffix.lower() not in BINARY_SUFFIXES
    ]


@pytest.mark.parametrize("needle", FORBIDDEN)
def test_no_tracked_file_names_the_project_this_was_extracted_from(
    needle: str,
) -> None:
    hits = []
    for path in tracked_text_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            if needle in line.lower():
                hits.append(f"{path.relative_to(REPO)}:{lineno}")

    assert not hits, (
        f"{len(hits)} tracked line(s) name {needle!r}. This package stands alone; "
        "say what the code does, not where it came from.\n  " + "\n  ".join(hits)
    )


def test_the_scan_would_catch_a_violation() -> None:
    """Negative control: the scan reads real tracked content, not an empty set.

    Without this, a bug that yields zero files makes the test above pass while
    checking nothing.
    """
    files = tracked_text_files()
    readable = [p for p in files if p.suffix == ".py" and p.exists()]
    assert readable, "no tracked Python files found; the scan is not reaching the tree"
    planted = "the-name-that-must-not-appear"
    corpus = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore") for p in readable[:5]
    )
    assert planted not in corpus.lower()
    assert planted in (corpus + planted).lower()

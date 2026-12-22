#!/usr/bin/env python3
"""
Build the documentation and fail on any warning in the pages held to zero.

The older pages still carry warnings (missing pages, duplicate autodoc
entries), so the whole build cannot be strict yet. ``STRICT`` names the pages
that are; add a page or folder when it is clean, and never remove one.

Usage::

    python scripts/check_docs.py --out build-docs
"""

import argparse
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import List

SOURCE = Path(__file__).resolve().parents[1] / "docs" / "source"
#: Paths under ``docs/source`` where a warning fails the check.
STRICT = ("index.rst", "software-building.md", "work-on-marcus.md", "build-on-marcus/")
#: Files outside ``docs/source`` that strict pages include.
INCLUDED = (
    "docs/architecture/kernel-contract.md",
    "docs/architecture/extension-contract.md",
)


def strict_warnings(log: str) -> List[str]:
    """
    Return the warning lines that belong to strict pages.

    Parameters
    ----------
    log : str
        Everything Sphinx wrote to stderr.

    Returns
    -------
    List[str]
        The offending lines, in order.
    """
    marks = [str(SOURCE / name) for name in STRICT] + list(INCLUDED)
    return [
        line
        for line in log.splitlines()
        if ("WARNING" in line or "ERROR" in line)
        and any(mark in line for mark in marks)
    ]


def main() -> int:
    """Build, report, and return 1 when a strict page has a warning."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build = subprocess.run(  # nosec B603
        [
            sys.executable,
            "-m",
            "sphinx",
            "-b",
            "html",
            "-q",
            str(SOURCE),
            str(args.out),
        ],
        capture_output=True,
        text=True,
    )
    if build.returncode != 0:
        print(build.stderr[-4000:])
        print("the documentation did not build")
        return 1
    found = strict_warnings(build.stderr)
    print("\n".join(found))
    print(f"{len(found)} warnings in the strict pages")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())

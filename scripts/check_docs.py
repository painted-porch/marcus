#!/usr/bin/env python3
"""
Build the documentation and fail on a broken link or a strict-page warning.

A link or menu entry that points nowhere fails the check on every page. Other
warnings (docstring formatting) still exist in the generated code reference, so
they fail only on the hand-written pages, listed in ``STRICT``. Add a new page
or folder there, and never remove one.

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
STRICT = (
    "index.rst",
    "gallery.md",
    "build-with-marcus/",
    "concepts/",
    "developer/",
    "getting-started/",
    "software-building/",
    "work-on-marcus/",
)
#: Warning types that mean a dead link, which fail the check on any page.
DEAD_LINKS = (
    "[myst.xref_missing]",
    "[toc.not_readable]",
    "[ref.doc]",
    "[ref.ref]",
    "[download.not_readable]",
    "[image.not_readable]",
)
#: Files outside ``docs/source`` that strict pages include.
INCLUDED = (
    "docs/architecture/kernel-contract.md",
    "docs/architecture/extension-contract.md",
)


def strict_warnings(log: str) -> List[str]:
    """
    Return the dead links anywhere and every warning on a strict page.

    Parameters
    ----------
    log : str
        Everything Sphinx wrote to stderr.

    Returns
    -------
    List[str]
        The offending lines, in order.
    """
    marks = [str(SOURCE / name) for name in STRICT] + list(INCLUDED + DEAD_LINKS)
    return [
        line
        for line in log.splitlines()
        if ("WARNING" in line or "ERROR" in line)
        and any(mark in line for mark in marks)
    ]


def main() -> int:
    """Build, report, and return 1 when anything was found."""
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
            # A cached page prints no warning, so a second run would pass.
            "--fresh-env",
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
    print(f"{len(found)} broken links or strict-page warnings")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())

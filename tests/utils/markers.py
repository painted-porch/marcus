"""
Checks on the markers a collected test carries.

The pull-request unit job selects tests with ``pytest -m unit``. A test under
``tests/unit/`` without that marker is silently left out of it, which is how
2,173 tests came to run only in the nightly job (#1017).
"""

from pathlib import Path
from typing import Any, Iterable, List


def unmarked_unit_test_files(items: Iterable[Any], unit_root: Path) -> List[str]:
    """List the files under ``unit_root`` that hold a test without ``unit``.

    Parameters
    ----------
    items : Iterable[pytest.Item]
        Collected test items. Each needs ``path`` and ``get_closest_marker``.
    unit_root : Path
        The ``tests/unit`` directory. Items outside it are ignored.

    Returns
    -------
    List[str]
        Each offending file once, as a POSIX path relative to ``unit_root``,
        sorted.
    """
    root = Path(unit_root)
    files = set()
    for item in items:
        path = Path(item.path)
        if not path.is_relative_to(root):
            continue
        if item.get_closest_marker("unit") is None:
            files.add(path.relative_to(root).as_posix())
    return sorted(files)

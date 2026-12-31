"""
Common test fixtures for unit tests using real implementations.
"""

import sys
from pathlib import Path
from typing import Any

import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from tests.utils.hermetic_fixtures import (  # noqa: F401  (autouse fixtures)
    model_off_default_config,
)

# Domain-specific fixtures are now imported in the root conftest.py


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: Any, items: Any) -> None:
    """Refuse a collection that holds an unmarked test under ``tests/unit/``.

    The pull-request unit job runs ``pytest -m unit``, so an unmarked unit
    test never runs on a pull request. This runs before ``-m`` deselects
    anything, so the job that would have skipped the test fails instead and
    names the file (#1017).

    Parameters
    ----------
    config : pytest.Config
        The pytest config (unused).
    items : list[pytest.Item]
        Every collected item in the session.

    Raises
    ------
    pytest.UsageError
        If any collected test under ``tests/unit/`` lacks the ``unit`` marker.
    """
    from tests.utils.markers import unmarked_unit_test_files

    unmarked = unmarked_unit_test_files(items, Path(__file__).parent)
    if unmarked:
        listing = "\n".join(f"  tests/unit/{f}" for f in unmarked)
        raise pytest.UsageError(
            "Every test under tests/unit/ needs the unit marker, or the "
            "pull-request job (pytest -m unit) never runs it. Add "
            "`pytestmark = pytest.mark.unit` to:\n" + listing
        )

"""
Common test fixtures for unit tests using real implementations.
"""

import inspect
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, Union
from unittest.mock import AsyncMock

import pytest

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from tests.utils.hermetic_fixtures import (  # noqa: F401  (autouse fixtures)
    model_off_default_config,
    no_embedding_model,
)


def make_analyze_mock(
    side_effect: Optional[Callable[..., Union[str, Awaitable[str]]]] = None,
    return_value: Optional[str] = None,
) -> AsyncMock:
    """Build an AsyncMock that satisfies :class:`LLMAnalyzeClient`.

    The Protocol defined in ``src.ai.providers.protocols`` exposes the
    ``async def analyze(prompt, context, *, operation)`` signature.
    Production code may add new keyword arguments to ``analyze`` over
    time; tests historically broke whenever this happened because each
    bespoke mock had a pinned signature.

    This helper centralizes the workaround: it returns an AsyncMock
    whose ``side_effect`` absorbs any extra kwargs (``operation`` and
    anything added later) and forwards just ``(prompt, context)`` to
    the caller-provided function. Test authors keep their fakes
    minimal and don't need to chase signature evolution per-mock.

    Parameters
    ----------
    side_effect : callable, optional
        Sync or async function ``(prompt, context) -> str``. When
        provided, the mock invokes it (awaiting if needed) and returns
        the result. Extra kwargs are silently discarded.
    return_value : str, optional
        Constant return value. Mutually exclusive with ``side_effect``
        — pass one or the other.

    Returns
    -------
    AsyncMock
        Configured async mock. Wire onto a fake LLM client with
        ``client.analyze = make_analyze_mock(side_effect=fn)``.

    Examples
    --------
    >>> mock = make_analyze_mock(side_effect=lambda p, c: f"echo:{p}")
    >>> # Internally Marcus calls: await mock(prompt="hi", context=ctx,
    >>> #                                       operation="decompose_prd")
    >>> # The ``operation`` kwarg is dropped before reaching ``side_effect``.
    """
    if side_effect is not None and return_value is not None:
        raise ValueError("Pass either side_effect or return_value, not both")

    if side_effect is not None:

        async def _absorb_kwargs(prompt: Any, context: Any, **_kwargs: Any) -> str:
            result = side_effect(prompt, context)
            if inspect.isawaitable(result):
                return await result
            return result

        return AsyncMock(side_effect=_absorb_kwargs)

    return AsyncMock(return_value=return_value or "")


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

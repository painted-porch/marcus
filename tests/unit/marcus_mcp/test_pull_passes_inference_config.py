"""
Unit test for the configured inference limits reaching the pull (issue #1027).

``hybrid_inference.max_tasks_for_inference`` is the setting that caps how
large a board dependency inference will look at. The pull's ranking built its
own inferer with the defaults, so the setting did nothing there.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.marcus_mcp.tools.task import _hybrid_inference_config

pytestmark = pytest.mark.unit


class TestHybridInferenceConfigForThePull:
    """The limits the pull hands to its ranking."""

    def test_configured_cap_is_the_one_returned(self) -> None:
        """A configured cap of 7 is what the ranking's inferer will use."""
        from src.config.marcus_config import HybridInferenceSettings

        settings = HybridInferenceSettings(max_tasks_for_inference=7)
        with patch(
            "src.config.marcus_config.get_config",
            return_value=SimpleNamespace(hybrid_inference=settings),
        ):
            config = _hybrid_inference_config()

        assert config.max_tasks_for_inference == 7

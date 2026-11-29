"""
Shared fixtures for the end-to-end tests.

Every end-to-end test runs on the suite's model-off config, never on a local
``config_marcus.json``. CI has neither that file nor an AI key, so a test that
reads the developer's file passes on their machine and fails every night
(#1017).
"""

from typing import Iterator

import pytest

from tests.utils.base import installed_config, mock_marcus_config


@pytest.fixture(autouse=True)
def model_off_config() -> Iterator[None]:
    """Install the model-off config process-wide for each end-to-end test.

    A test that needs different settings overrides this fixture by name.

    Yields
    ------
    None
    """
    with installed_config(mock_marcus_config()):
        yield

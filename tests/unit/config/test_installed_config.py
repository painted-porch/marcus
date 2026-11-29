"""
Unit tests for ``installed_config``, the test helper that makes one config the
process-wide Marcus config for the length of a ``with`` block.

Patching ``get_config`` by name in one module misses every other module that
imported it, which is how the nightly end-to-end test came to read the
developer's local ``config_marcus.json`` (#1017).
"""

import pytest

import src.config.marcus_config as marcus_config
from src.config.marcus_config import AISettings, MarcusConfig, get_config
from tests.utils.base import installed_config

pytestmark = pytest.mark.unit


def _model_off_config() -> MarcusConfig:
    """Build a config with the model off and no AI key."""
    return MarcusConfig(ai=AISettings(enabled=False, anthropic_api_key=""))


class TestInstalledConfig:
    """Test suite for the installed_config helper."""

    def test_get_config_returns_installed_config_inside_block(self) -> None:
        """Every get_config() caller sees the installed config inside the block."""
        # Arrange
        config = _model_off_config()

        # Act
        with installed_config(config):
            seen = get_config()

        # Assert
        assert seen is config

    def test_module_that_imported_get_config_sees_installed_config(self) -> None:
        """A module holding its own get_config name (the #1017 miss) sees it too."""
        # Arrange
        import src.core.project_context_manager as pcm

        config = _model_off_config()

        # Act
        with installed_config(config):
            seen = pcm.get_config()

        # Assert
        assert seen is config

    def test_previous_global_config_restored_after_block(self) -> None:
        """The global config in place before the block is put back after it."""
        # Arrange
        before = marcus_config._config
        config = _model_off_config()

        # Act
        with installed_config(config):
            pass

        # Assert
        assert marcus_config._config is before

    def test_previous_global_config_restored_when_block_raises(self) -> None:
        """The global config is put back even when the block raises."""
        # Arrange
        before = marcus_config._config
        config = _model_off_config()

        # Act
        with pytest.raises(RuntimeError):
            with installed_config(config):
                raise RuntimeError("boom")

        # Assert
        assert marcus_config._config is before

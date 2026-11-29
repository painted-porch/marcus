"""
Unit tests for the process-wide config cache behind ``get_config()`` and
``reload_config()``.

A config that fails validation must never be cached. Before #1017 the loaded
config was stored before it was validated, so the first call raised and every
later call returned the invalid config without an error.
"""

import json
from pathlib import Path

import pytest

import src.config.marcus_config as marcus_config
from src.config.marcus_config import get_config, reload_config

pytestmark = pytest.mark.unit

_KEY_VARS = ("CLAUDE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY")


@pytest.fixture
def invalid_config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point Marcus at a config that names Anthropic but carries no key.

    The cache starts empty and every AI key variable is unset.
    """
    path = tmp_path / "config_marcus.json"
    path.write_text(json.dumps({"ai": {"enabled": True, "provider": "anthropic"}}))
    monkeypatch.setenv("MARCUS_CONFIG", str(path))
    for var in _KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(marcus_config, "_config", None)
    return path


class TestConfigCache:
    """Test suite for the get_config / reload_config cache."""

    def test_get_config_raises_again_after_failed_validation(
        self, invalid_config_file: Path
    ) -> None:
        """A second get_config() call after a failed one raises too."""
        # Arrange
        with pytest.raises(ValueError):
            get_config()

        # Act / Assert
        with pytest.raises(ValueError, match="anthropic_api_key is not set"):
            get_config()

    def test_get_config_leaves_cache_empty_after_failed_validation(
        self, invalid_config_file: Path
    ) -> None:
        """A config that fails validation is not stored in the cache."""
        # Act
        with pytest.raises(ValueError):
            get_config()

        # Assert
        assert marcus_config._config is None

    def test_reload_config_keeps_previous_config_after_failed_validation(
        self, invalid_config_file: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A failed reload leaves the last good config in place."""
        # Arrange
        good = marcus_config.MarcusConfig(ai=marcus_config.AISettings(enabled=False))
        monkeypatch.setattr(marcus_config, "_config", good)

        # Act
        with pytest.raises(ValueError):
            reload_config()

        # Assert
        assert marcus_config._config is good

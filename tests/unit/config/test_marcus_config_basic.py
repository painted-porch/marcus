"""Unit tests for basic MarcusConfig functionality.

This test file verifies the core configuration loading and structure.
"""

import json
import os
from pathlib import Path

import pytest

from src.config.marcus_config import (
    AISettings,
    KanbanSettings,
    MarcusConfig,
    MCPSettings,
    get_config,
    reload_config,
)

pytestmark = pytest.mark.unit


class TestMarcusConfigBasic:
    """Test suite for basic MarcusConfig operations."""

    def test_default_config_creation(self) -> None:
        """Test that default config can be created."""
        config = MarcusConfig()

        assert config.ai.provider == "anthropic"
        assert config.kanban.provider == "sqlite"
        assert config.features.events is True
        assert config.log_level == "INFO"

    def test_dataclass_structure(self) -> None:
        """Test that dataclass structure works with type hints."""
        config = MarcusConfig()

        # Test that we can access nested configs
        assert isinstance(config.ai, AISettings)
        assert isinstance(config.kanban, KanbanSettings)
        assert isinstance(config.mcp, MCPSettings)

        # Test that we have type-safe attribute access
        assert hasattr(config.ai, "anthropic_api_key")
        assert hasattr(config.kanban, "planka_base_url")
        assert hasattr(config.mcp, "timeout")

    def test_load_config_from_file(self, tmp_path: Path) -> None:
        """Test loading config from JSON file."""
        # Create test config
        config_file = tmp_path / "test_config.json"
        config_data = {
            "ai": {"provider": "openai", "openai_api_key": "test-key-123"},
            "kanban": {"provider": "github", "board_name": "Test Board"},
            "log_level": "DEBUG",
        }

        with open(config_file, "w") as f:
            json.dump(config_data, f)

        # Load config
        config = MarcusConfig.from_file(str(config_file))

        # Verify
        assert config.ai.provider == "openai"
        assert config.ai.openai_api_key == "test-key-123"
        assert config.kanban.provider == "github"
        assert config.kanban.board_name == "Test Board"
        assert config.log_level == "DEBUG"

    def test_env_var_substitution(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that ${ENV_VAR} syntax works."""
        # Set environment variable
        monkeypatch.setenv("TEST_API_KEY", "secret-key-from-env")

        # Create config with env var reference
        config_file = tmp_path / "test_config.json"
        config_data = {
            "ai": {"provider": "anthropic", "anthropic_api_key": "${TEST_API_KEY}"}
        }

        with open(config_file, "w") as f:
            json.dump(config_data, f)

        # Load config
        config = MarcusConfig.from_file(str(config_file))

        # Verify env var was substituted
        assert config.ai.anthropic_api_key == "secret-key-from-env"

    def test_backward_compatibility_planka(self, tmp_path: Path) -> None:
        """Test that old 'planka' config key still works."""
        config_file = tmp_path / "test_config.json"
        config_data = {
            "planka": {
                "base_url": "http://localhost:3333",
                "email": "test@test.com",
                "password": "testpass",  # pragma: allowlist secret
            },
            "ai": {"provider": "anthropic", "anthropic_api_key": "test-key"},
        }

        with open(config_file, "w") as f:
            json.dump(config_data, f)

        config = MarcusConfig.from_file(str(config_file))

        # Should map to kanban.planka_* fields
        assert config.kanban.planka_base_url == "http://localhost:3333"
        assert config.kanban.planka_email == "test@test.com"
        assert config.kanban.planka_password == "testpass"

    def test_nonexistent_config_returns_defaults(self, tmp_path: Path) -> None:
        """Test that missing config file returns defaults."""
        nonexistent_file = tmp_path / "does_not_exist.json"

        config = MarcusConfig.from_file(str(nonexistent_file))

        # Should return default config
        assert config.ai.provider == "anthropic"
        assert config.kanban.provider == "sqlite"

    def test_nested_transport_config(self, tmp_path: Path) -> None:
        """Test that nested transport config loads correctly."""
        config_file = tmp_path / "test_config.json"
        config_data = {
            "transport": {
                "type": "http",
                "http": {"host": "127.0.0.1", "port": 9999, "path": "/api"},
            },
            "ai": {"provider": "anthropic", "anthropic_api_key": "test-key"},
            "kanban": {
                "provider": "planka",
                "planka_base_url": "http://localhost:3333",
                "planka_email": "test@test.com",
                "planka_password": "testpass",  # pragma: allowlist secret
            },
        }

        with open(config_file, "w") as f:
            json.dump(config_data, f)

        config = MarcusConfig.from_file(str(config_file))

        assert config.transport.http_host == "127.0.0.1"
        assert config.transport.http_port == 9999
        assert config.transport.http_path == "/api"

    def test_default_project_name_loaded_from_config(self, tmp_path: Path) -> None:
        """Test that default_project_name is loaded from JSON config."""
        config_file = tmp_path / "test_config.json"
        config_data = {
            "default_project_name": "My Project",
            "ai": {"provider": "anthropic", "anthropic_api_key": "test-key"},
            "kanban": {
                "provider": "planka",
                "planka_base_url": "http://localhost:3333",
                "planka_email": "test@test.com",
                "planka_password": "testpass",  # pragma: allowlist secret
            },
        }

        with open(config_file, "w") as f:
            json.dump(config_data, f)

        config = MarcusConfig.from_file(str(config_file))

        # Verify default_project_name is loaded correctly
        assert config.default_project_name == "My Project"

    def test_default_project_name_defaults_to_none(self, tmp_path: Path) -> None:
        """Test that default_project_name defaults to None when not provided."""
        config_file = tmp_path / "test_config.json"
        config_data = {
            "ai": {"provider": "anthropic", "anthropic_api_key": "test-key"},
            "kanban": {
                "provider": "planka",
                "planka_base_url": "http://localhost:3333",
                "planka_email": "test@test.com",
                "planka_password": "testpass",  # pragma: allowlist secret
            },
        }

        with open(config_file, "w") as f:
            json.dump(config_data, f)

        config = MarcusConfig.from_file(str(config_file))

        # Verify default_project_name defaults to None
        assert config.default_project_name is None

    def test_default_project_name_in_from_dict(self) -> None:
        """Test _from_dict extracts default_project_name correctly."""
        # Test with default_project_name set
        data_with_name = {
            "default_project_name": "Test Project",
            "log_level": "INFO",
        }
        config = MarcusConfig._from_dict(data_with_name)
        assert config.default_project_name == "Test Project"

        # Test with default_project_name omitted
        data_without_name = {"log_level": "DEBUG"}
        config_no_name = MarcusConfig._from_dict(data_without_name)
        assert config_no_name.default_project_name is None

    def test_retired_use_v2_predictions_key_is_accepted_and_ignored(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A config that still carries ``memory.use_v2_predictions`` loads.

        The flag was retired with the module it switched on (#948). Every
        example config shipped it, so existing files must keep loading:
        the key is dropped with a warning instead of raising.
        """
        data = {
            "memory": {
                "learning_rate": 0.2,
                "min_samples": 5,
                "use_v2_predictions": True,
            }
        }

        with caplog.at_level("WARNING", logger="src.config.marcus_config"):
            config = MarcusConfig._from_dict(data)

        assert config.memory.learning_rate == 0.2
        assert config.memory.min_samples == 5
        assert not hasattr(config.memory, "use_v2_predictions")
        assert "use_v2_predictions" in caplog.text

    def test_all_top_level_settings_extracted(self, tmp_path: Path) -> None:
        """Test that all top-level settings are extracted correctly."""
        config_file = tmp_path / "test_config.json"
        config_data = {
            "auto_find_board": True,
            "single_project_mode": False,
            "default_project_name": "Marcus Development",
            "log_level": "DEBUG",
            "data_dir": "~/.custom/data",
            "cache_dir": "~/.custom/cache",
            "ai": {"provider": "anthropic", "anthropic_api_key": "test-key"},
            "kanban": {
                "provider": "planka",
                "planka_base_url": "http://localhost:3333",
                "planka_email": "test@test.com",
                "planka_password": "testpass",  # pragma: allowlist secret
            },
        }

        with open(config_file, "w") as f:
            json.dump(config_data, f)

        config = MarcusConfig.from_file(str(config_file))

        # Verify all top-level settings
        assert config.auto_find_board is True
        assert config.single_project_mode is False
        assert config.default_project_name == "Marcus Development"
        assert config.log_level == "DEBUG"
        assert config.data_dir == "~/.custom/data"
        assert config.cache_dir == "~/.custom/cache"

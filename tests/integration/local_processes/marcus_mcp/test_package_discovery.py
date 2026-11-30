"""
The tests from ``tests/unit/marcus_mcp/test_package_discovery.py`` that
start real processes (``git``, ``bash``, a shell). A unit test may not start
one, so they live here, where the pull-request job ``Internal Integration
Tests`` runs them (#1020).

Tests for package discovery and import structure.

Verifies that marcus_mcp is importable as a top-level module
and that the CLI entry point is correctly configured.
"""

import subprocess
import sys

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.internal]


class TestPackageDiscovery:
    """Test suite for package import paths."""

    def test_cli_entry_point_resolves(self) -> None:
        """Test that the marcus CLI entry point module is importable."""
        result = subprocess.run(
            [sys.executable, "-c", "from src.marcus_mcp.server import main"],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            f"CLI entry point src.marcus_mcp.server:main should be importable. "
            f"stderr: {result.stderr}"
        )

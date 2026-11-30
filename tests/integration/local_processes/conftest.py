"""
Shared setup for integration tests that run local programs and nothing else.

The tests under this directory start real processes (``git``, ``bash``, a
shell) but reach no service: no network, no board, no AI provider. They used
to sit in ``tests/unit/`` and moved here when unit tests stopped being allowed
to start processes (#1020). Their files mirror the ``tests/unit/`` paths they
came from.

They keep the unit suite's protections (telemetry off, the model-off config),
and each runs with a fresh ``HOME`` so neither the developer's shell startup
files nor their ``~/.gitconfig`` can change the result: a developer with
``commit.gpgsign`` set, for example, would otherwise see every commit in these
tests fail, and sourcing a large ``~/.zshrc`` cost each session-script test
about half a second.
"""

import sys
from pathlib import Path
from typing import Iterator

import pytest

from tests.utils.hermetic_fixtures import (  # noqa: F401  (autouse fixtures)
    model_off_default_config,
    no_embedding_model,
)

# The experiment runners live under ``dev-tools/experiments/runners``; the
# hyphen in ``dev-tools`` keeps them out of the package tree, so their tests
# import ``runners.*`` with this directory on the path, as
# ``tests/unit/experiments/conftest.py`` does for the unit side.
_RUNNERS_PARENT = str(Path(__file__).resolve().parents[3] / "dev-tools" / "experiments")
if _RUNNERS_PARENT not in sys.path:
    sys.path.insert(0, _RUNNERS_PARENT)


@pytest.fixture(autouse=True)
def isolated_home(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """Give each test an empty ``HOME`` and no system git config.

    Git then reads no user or system settings, as on a CI runner, and a
    script that sources ``~/.zshrc`` or ``~/.bashrc`` finds nothing.

    Yields
    ------
    Path
        The temporary home directory.
    """
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    yield home

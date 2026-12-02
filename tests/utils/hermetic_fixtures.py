"""
Autouse fixtures that keep a test off the network and off local config.

``tests/conftest.py`` applies ``_no_real_telemetry`` to every test: before
#1020 the integration tests sent real events to the product's PostHog
project on every run. The unit suite (``tests/unit/conftest.py``) and the
integration tests that run only local programs
(``tests/integration/local_processes/conftest.py``) also import the other
two, so a test keeps the same protections when it moves between the trees.
"""

import sys
from typing import Any, Iterator

import pytest


@pytest.fixture(autouse=True)
def _no_real_telemetry(monkeypatch: pytest.MonkeyPatch) -> Any:
    """No test may reach PostHog (Codex review of #416/#546; #1020).

    Telemetry is opt-out (enabled by default), so a test that
    calls any ``fire_*`` helper through the real client singleton
    would make a live HTTP POST — failing with 401 noise and, worse,
    leaking background-thread posts into an unrelated test's
    ``httpx.post`` patch (the 28-vs-1 ``captured_posts`` flake).

    This autouse fixture forces ``MARCUS_TELEMETRY=off`` so
    ``TelemetryClient.capture`` is a hard no-op for every test, and resets the process-wide client singleton before and
    after every test so no client (or its thread pool) survives
    across tests.

    Tests that exercise telemetry itself opt back in: the telemetry
    package's own ``isolated_home`` fixtures ``delenv`` this var, and
    they patch ``httpx.post`` / mock ``get_telemetry_client`` so they
    still never touch the network.
    """
    from src.telemetry import reset_telemetry_client

    monkeypatch.setenv("MARCUS_TELEMETRY", "off")
    reset_telemetry_client()
    yield
    reset_telemetry_client()


@pytest.fixture(autouse=True)
def model_off_default_config() -> Iterator[Any]:
    """Run every unit test on a built-in config with the model off.

    The config is installed process-wide, so ``get_config()`` returns it
    from any module and never reads a local ``config_marcus.json`` or the
    environment's AI keys. Before #1017 a unit test that reached
    ``get_config()`` read the developer's file on their machine, and in CI
    silently got an invalid default config that an earlier test had cached.

    It is the built-in defaults with the model turned off. In CI those
    tests used to get the built-in defaults with the model on and no key,
    which worked only because an earlier test's failed ``get_config()``
    had left that invalid config cached. A test that needs other settings
    installs its own with ``tests.utils.base.installed_config`` or patches
    ``_config``.

    Yields
    ------
    MarcusConfig
        The installed config.
    """
    from src.config.marcus_config import AISettings, MarcusConfig
    from tests.utils.base import installed_config

    with installed_config(MarcusConfig(ai=AISettings(enabled=False))) as config:
        yield config


@pytest.fixture(autouse=True)
def no_embedding_model(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test as if the optional embeddings extra were not installed.

    ``sentence-transformers`` comes with ``pip install -e ".[embeddings]"``
    and CI does not install it. Where it is installed, the first test that
    reaches ``MarcusServer.refresh_project_state`` loads a real model from
    disk, about 2 s, and the test that pays depends on test order. Hiding
    the package gives every machine CI's path (#1020).

    Only the one ``sys.modules`` entry is replaced and restored.
    ``patch.dict(sys.modules, ...)`` would restore the whole table on exit,
    dropping every module the test imported, so the next import builds a
    second copy and singletons such as the telemetry client split in two.

    Yields
    ------
    None
    """
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    yield

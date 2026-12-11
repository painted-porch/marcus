"""
Test helpers for projects that declare their task types (ADR-0013 K2).

From issue #941 the kernel applies a card-type rule (the evidence gate,
the self-check exclusion, the verifier's cut-down context, evidence
recording and handoff) only to a type the card's project declares.  A
unit test that exercises one of those rules therefore needs server state
whose project declares the types, exactly as a real extension sends
``options.task_type_registrations`` to ``create_project``.  These helpers
build that state with a real :class:`ProjectRegistry`, usable from both
synchronous and ``async`` tests.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict

from src.core.persistence import MemoryPersistence, Persistence
from src.core.project_registry import ProjectConfig, ProjectRegistry

#: The find -> verify -> synthesize chain most kernel tests use, declared
#: with exactly the rules the kernel's old built-in fallback applied to
#: those names: every type is evidence-gated, ``verify`` checks ``find``,
#: and no field is required beyond what a card's own ``output_schema``
#: names (with none, any non-empty evidence passes).  The citation
#: verifier's real declaration (``TASK_TYPE_REGISTRATIONS`` in
#: ``citation_verifier/runner.py`` in painted-porch/citation-verifier) also
#: names required fields; tests here pin the kernel's rules, not its.
FIND_VERIFY_SYNTHESIZE: Dict[str, Dict[str, Any]] = {
    "find": {"evidence_schema": {"type": "object", "required": []}},
    "verify": {
        "evidence_schema": {"type": "object", "required": []},
        "verifies_task_type": "find",
    },
    "synthesize": {"evidence_schema": {"type": "object", "required": []}},
}


def declaring_registry(
    registrations: Dict[str, Dict[str, Any]],
    project_id: str = "proj-1",
) -> ProjectRegistry:
    """Build an in-memory registry whose active project declares ``registrations``.

    ``ProjectRegistry.add_project`` is a coroutine; it runs here on its own
    event loop in a worker thread, so a synchronous test and a test already
    inside a running loop can both call this.  The kernel's card-type rules
    read only the registry's in-memory cache, which is what this fills.

    Parameters
    ----------
    registrations : Dict[str, Dict[str, Any]]
        The project's task-type declaration.
    project_id : str
        The registered (and active) project's id.

    Returns
    -------
    ProjectRegistry
        The registry, with that one project registered and active.
    """
    registry = ProjectRegistry(Persistence(MemoryPersistence()))
    now = datetime.now(timezone.utc)
    config = ProjectConfig(
        id=project_id,
        name=f"{project_id}-board",
        provider="sqlite",
        provider_config={},
        created_at=now,
        last_used=now,
        task_type_registrations=registrations,
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, registry.add_project(config)).result()
    return registry

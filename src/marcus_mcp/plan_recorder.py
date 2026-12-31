"""What the kernel does for the planner while it plans (issue #987).

The planner is given a :class:`ServerPlanRecorder` and no server state. Its two
methods are all it can ask for; ``src/integrations/plan_recorder.py`` says what
they promise.
"""

import logging
from typing import Any, Dict, Optional, Sequence

from src.core.models import Task

logger = logging.getLogger(__name__)


class ServerPlanRecorder:
    """
    The planner's way to the event system and to the design cards' records.

    Parameters
    ----------
    state : Any
        Marcus server state. It is the kernel's, and the planner has no
        business with it: a unit test fails if the planner reaches for it.

    Attributes
    ----------
    cards : Optional[Sequence[Task]]
        The cards that were just written, when they joined a project that has
        others: it may not be the active one, and may have an older card of
        the same name. None stands for the active project's cards.
    """

    def __init__(self, state: Any) -> None:
        self._state = state
        self.cards: Optional[Sequence[Task]] = None

    async def publish(self, event_type: str, source: str, data: Dict[str, Any]) -> bool:
        """Publish an event, or return False when the server has no events."""
        events = getattr(self._state, "events", None)
        if not events:
            return False
        await events.publish_nowait(event_type, source, data)
        return True

    async def record_design(
        self, design_content: Dict[str, Dict[str, Any]], project_root: Optional[str]
    ) -> Dict[str, Any]:
        """Read the board again, and record the design on the cards found there.

        Without the refresh the new project's cards might not have been read
        yet, and nothing would be recorded (Codex on PR #326).
        """
        if self.cards is None and hasattr(self._state, "refresh_project_state"):
            try:
                await self._state.refresh_project_state()
            except Exception as e:  # noqa: BLE001 - it may still find them
                logger.warning(
                    f"[design_autocomplete] Pre-Phase-B state refresh "
                    f"failed: {e}. Phase B may see stale project_tasks."
                )
        return await register_design(
            state=self._state,
            design_content=design_content,
            project_root=project_root,
            cards=self.cards,
        )


async def register_design(
    state: Any,
    design_content: Dict[str, Dict[str, Any]],
    project_root: Optional[str] = None,
    cards: Optional[Sequence[Task]] = None,
) -> Dict[str, Any]:
    """
    Register a project's design documents and decisions on their cards.

    Runs AFTER state.refresh_project_state() so we have real kanban
    UUIDs. Calls log_artifact and log_decision through the proper
    codepaths so state.task_artifacts and state.context.decisions are
    populated for get_task_context.

    Parameters
    ----------
    state : Any
        MCP server state (fully initialized after refresh).
    design_content : Dict[str, Dict]
        From Phase A: task name → {artifacts, decisions}.
    project_root : Optional[str]
        Project root for log_artifact.
    cards : Optional[Sequence[Task]]
        The cards to look for the designs' own among; the active project's
        when None.

    Returns
    -------
    Dict[str, Any]
        Summary counts.
    """
    from src.marcus_mcp.tools.attachment import log_artifact
    from src.marcus_mcp.tools.context import log_decision

    result = {
        "tasks_completed": 0,
        "artifacts_registered": 0,
        "decisions_logged": 0,
    }

    cards = state.project_tasks if cards is None else cards
    if not design_content or not cards:
        return result

    # Match the cards to Phase A content by name
    for task in cards:
        name = getattr(task, "name", "")
        if name not in design_content:
            continue

        content = design_content[name]
        task_id = task.id  # Real kanban UUID

        # Register artifacts via MCP tool
        if project_root:
            for art in content.get("artifacts", []):
                art_result = await log_artifact(
                    task_id=task_id,
                    filename=art["filename"],
                    content=art["content"],
                    artifact_type=art["artifact_type"],
                    project_root=project_root,
                    description=art.get("description", ""),
                    artifact_role=art.get("artifact_role"),
                    state=state,
                )
                if art_result.get("success"):
                    result["artifacts_registered"] += 1
                    loc = art_result["data"]["location"]
                    logger.info(f"[design_autocomplete] Phase B: " f"registered {loc}")

        # Register decisions via MCP tool
        for dec in content.get("decisions", []):
            required = ("what", "why", "impact")
            if not all(k in dec for k in required):
                continue
            dec_text = (
                f"{dec['what']} because {dec['why']}. " f"This affects {dec['impact']}"
            )
            dec_result = await log_decision(
                agent_id="Marcus",
                task_id=task_id,
                decision=dec_text,
                state=state,
            )
            if dec_result.get("success"):
                result["decisions_logged"] += 1
                logger.info(
                    f"[design_autocomplete] Phase B: " f"decision \"{dec['what']}\""
                )

        result["tasks_completed"] += 1

    return result

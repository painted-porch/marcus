"""What the kernel does for the planner while it plans (issue #987).

The planner is given a :class:`ServerPlanRecorder` and no server state. Its two
methods are all it can ask for; ``src/integrations/plan_recorder.py`` says what
they promise.
"""

import logging
from typing import Any, Dict, Optional

from src.marcus_mcp.card_project import ProjectView

logger = logging.getLogger(__name__)


class ServerPlanRecorder:
    """
    The planner's way to the event system and to the design cards' records.

    Parameters
    ----------
    state : Any
        Marcus server state. It is the kernel's, and the planner has no
        business with it: a unit test fails if the planner reaches for it.
    """

    def __init__(self, state: Any) -> None:
        self._state = state
        self._added: Optional[ProjectView] = None

    def adds_to(self, project: ProjectView) -> None:
        """
        Say that the cards were added to a project that has others.

        It may not be the active one, whose cards the server has in memory, and
        may have an older card of a design's name.

        Parameters
        ----------
        project : ProjectView
            The server's state with that project open and the new cards in it.
        """
        self._added = project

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
        if self._added is None and hasattr(self._state, "refresh_project_state"):
            try:
                await self._state.refresh_project_state()
            except Exception as e:  # noqa: BLE001 - it may still find them
                logger.warning(
                    f"[design_autocomplete] Pre-Phase-B state refresh "
                    f"failed: {e}. Phase B may see stale project_tasks."
                )
        return await register_design(
            state=self._added or self._state,
            design_content=design_content,
            project_root=project_root,
        )


async def register_design(
    state: Any,
    design_content: Dict[str, Dict[str, Any]],
    project_root: Optional[str] = None,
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

    if not design_content or not state.project_tasks:
        return result

    # Match state tasks to Phase A content by name
    for task in state.project_tasks:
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

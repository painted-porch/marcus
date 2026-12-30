"""What the server's event log says about the making of a project (issue #986).

Nine events, from the moment the planning starts to the moment the project is
the open one. They go to ``logs/conversations/realtime_*.jsonl``, which is part
of the kernel contract (section 8), so their names and fields stay as they are.

The planner turns a description into cards and writes none of them itself: it
is to leave the kernel, and has no log to write to then.
"""

from typing import Any, Dict


class CreationLog:
    """
    The event log's account of one project being made.

    Parameters
    ----------
    state : Any
        Marcus server state, which keeps the event log.
    project_name : str
        The project, named in every event.
    """

    def __init__(self, state: Any, project_name: str) -> None:
        self._state = state
        self._project_name = project_name

    def _write(self, event: str, **facts: Any) -> None:
        """Write one event. No other line writes to the event log here."""
        self._state.log_event(
            f"create_project_{event}", {"project_name": self._project_name, **facts}
        )

    def planning_starts(self) -> None:
        """Write that the planner is asked; it may take a minute or two."""
        self._write("calling")

    def planning_failed(self, error: BaseException) -> None:
        """Write what the planner raised."""
        self._write("exception", error=str(error), error_type=type(error).__name__)

    def planning_returned(self, result: Any) -> None:
        """
        Write what the planner came back with.

        Parameters
        ----------
        result : Any
            The planner's reply, a dictionary unless something is wrong.
        """
        reply: Dict[str, Any] = result if isinstance(result, dict) else {}
        success = reply.get("success", False)
        self._write(
            "returned", success=success, task_count=reply.get("tasks_created", 0)
        )
        self._write(
            "returning_to_mcp",
            result_keys=list(result) if isinstance(result, dict) else "not_dict",
            success=success,
        )

    def registration_done(self, result: Any) -> None:
        """Write that the reply is ready, before the project is opened."""
        self._write("final_return", returning=True, result_type=type(result).__name__)

    def opening(self, project_id: str) -> None:
        """Write that the new project is about to be opened."""
        self._write("auto_select_starting", project_id=project_id)

    def opened(self, project_id: str) -> None:
        """Write that the new project is the open one."""
        self._write("auto_select_succeeded", project_id=project_id)

    def not_opened(self, project_id: str, error: Any) -> None:
        """Write why the new project could not be opened."""
        self._write("auto_select_failed", project_id=project_id, error=error)

    def nothing_to_open(self, result: Any) -> None:
        """Write that no project came of it, and what is missing."""
        self._write(
            "auto_select_skipped",
            has_success=result.get("success") if isinstance(result, dict) else False,
            has_project_id=isinstance(result, dict) and "project_id" in result,
            result_type=type(result).__name__,
        )

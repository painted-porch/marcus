"""What the planner may ask of the server that runs it (issue #987).

The planner turns a description into cards. It is to run in a repository of
its own, so it is given no server state: only something with these two
methods. Today the kernel hands it ``ServerPlanRecorder``
(``src/marcus_mcp/plan_recorder.py``); outside the kernel, the same two calls
go over the wire.
"""

from typing import Any, Dict, Optional, Protocol


class PlanRecorder(Protocol):
    """Where the planner leaves what is not a card."""

    async def publish(self, event_type: str, source: str, data: Dict[str, Any]) -> bool:
        """
        Publish an event about the planning.

        Parameters
        ----------
        event_type : str
            What happened.
        source : str
            Which part of the planner says so.
        data : Dict[str, Any]
            The facts.

        Returns
        -------
        bool
            False when there is nobody to publish it to.
        """
        ...

    async def record_design(
        self, design_content: Dict[str, Dict[str, Any]], project_root: Optional[str]
    ) -> Dict[str, Any]:
        """
        Record the documents and decisions of the design cards.

        Once they are recorded, an agent finds them from the cards that depend
        on a design card. The planner asks for it when the cards are on the
        board, and before anybody is told of the project.

        Parameters
        ----------
        design_content : Dict[str, Dict[str, Any]]
            By the design card's name, its ``artifacts`` and ``decisions``.
        project_root : Optional[str]
            The folder the documents are in. Without it only the decisions are
            recorded.

        Returns
        -------
        Dict[str, Any]
            ``tasks_completed``, ``artifacts_registered`` and
            ``decisions_logged``, each a count.
        """
        ...

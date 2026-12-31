"""Base class for Natural Language task creation.

Provides shared functionality for create_project and add_feature tools.
"""

import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, FrozenSet, List

from src.core.models import Task
from src.core.task_graph_validator import TaskGraphValidator
from src.integrations.enhanced_task_classifier import EnhancedTaskClassifier
from src.integrations.nlp_task_utils import SafetyChecker, TaskType

logger = logging.getLogger(__name__)


class NaturalLanguageTaskCreator(ABC):
    """
    Base class for natural language task creation tools.

    Provides what planning a project and planning a feature share: the safety
    checks, the repair of a graph and the kinds of cards. The kernel writes the
    cards on the board (``src/integrations/card_writer.py``).
    """

    #: Ids of the project's cards that new ones may depend on, when a creator
    #: adds to a board that has some.
    cards_on_the_board: FrozenSet[str] = frozenset()

    def __init__(
        self,
        ai_engine: Any = None,
        complexity: str = "standard",
    ) -> None:
        """
        Initialize the base task creator.

        Parameters
        ----------
        ai_engine : Any, optional
            Optional AI engine for enhanced processing
        complexity : str, default="standard"
            Project complexity level: "prototype", "standard", "enterprise"
        """
        self.ai_engine = ai_engine
        self.complexity = complexity
        self.task_classifier = EnhancedTaskClassifier()
        self.safety_checker = SafetyChecker()

    def repair_graph(self, tasks: List[Task]) -> List[Task]:
        """
        Put right what is wrong with the planner's dependencies.

        A link to a card that does not exist is dropped, a circle is broken,
        and a README card that waits for nothing waits for the builds. Each
        repair is a line in the log.

        Parameters
        ----------
        tasks : List[Task]
            The planner's cards.

        Returns
        -------
        List[Task]
            The same cards, repaired.
        """
        fixed_tasks, user_warnings = TaskGraphValidator.validate_and_fix(
            tasks, self.cards_on_the_board
        )
        if user_warnings:
            logger.warning(
                f"Task graph auto-fixed: {len(user_warnings)} issues corrected"
            )
            for warning in user_warnings:
                logger.info(f"  • {warning}")

        # Also run legacy safety checker (diagnostic warnings)
        errors = self.safety_checker.validate_dependencies(
            fixed_tasks, self.cards_on_the_board
        )
        if errors:
            logger.warning(f"Dependency validation errors: {errors}")
        return fixed_tasks

    async def apply_safety_checks(self, tasks: List[Task]) -> List[Task]:
        """
        Apply safety checks to ensure logical task ordering.

        This method can be overridden by subclasses for custom safety logic.

        Parameters
        ----------
        tasks : List[Task]
            List of tasks to check

        Returns
        -------
        List[Task]
            List of tasks with updated dependencies
        """
        # Import phase dependency enforcer
        from src.core.phase_dependency_enforcer import PhaseDependencyEnforcer

        # First apply phase-based dependencies for proper ordering
        phase_enforcer = PhaseDependencyEnforcer()
        tasks = phase_enforcer.enforce_phase_dependencies(tasks)

        # Then apply legacy safety checks for additional constraints
        # These may add extra dependencies but won't conflict with phase ordering

        # Apply implementation dependencies (implementation depends on design)
        tasks = self.safety_checker.apply_implementation_dependencies(tasks)

        # Apply testing dependencies (testing depends on implementation)
        tasks = self.safety_checker.apply_testing_dependencies(tasks)

        # Apply deployment dependencies (deployment depends on everything)
        tasks = self.safety_checker.apply_deployment_dependencies(tasks)

        return tasks

    def classify_tasks(self, tasks: List[Task]) -> Dict[TaskType, List[Task]]:
        """
        Classify tasks by their type.

        Parameters
        ----------
        tasks : List[Task]
            List of tasks to classify

        Returns
        -------
        Dict[TaskType, List[Task]]
            Dictionary mapping task types to lists of tasks
        """
        classified: Dict[TaskType, List[Task]] = {
            task_type: [] for task_type in list(TaskType)
        }

        for task in tasks:
            task_type = self.task_classifier.classify(task)
            classified[task_type].append(task)

        return classified

    @abstractmethod
    async def process_natural_language(
        self, description: str, **kwargs: Any
    ) -> List[Task]:
        """
        Process natural language description into tasks.

        This method must be implemented by subclasses.

        Parameters
        ----------
        description : str
            Natural language description
        **kwargs : Any
            Additional parameters specific to the implementation

        Returns
        -------
        List[Task]
            List of generated tasks
        """
        pass

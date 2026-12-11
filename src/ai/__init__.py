"""Marcus AI Integration Package.

Holds the language-model provider layer and the request and reply types
the task-assignment ranking shares with it.
"""

from .providers.llm_abstraction import LLMAbstraction
from .types import AssignmentContext

__all__ = [
    "LLMAbstraction",
    "AssignmentContext",
]

"""
Unit test: the kernel reaches for the planner in a few known places only.

The planner moves to marcus-software (issue #992). Until its files are deleted
here, nothing else in the kernel may come to need them. This test leaves with
them.
"""

import ast
from pathlib import Path
from typing import Iterator, Set, Tuple

import pytest

ROOT = Path(__file__).parents[3]

#: What moves, as in the comment of 2026-12-31 on issue #992. A name stands for
#: the module or the package with everything in it.
PLANNER = (
    "src.ai",
    "src.utils.structured_llm",
    "src.integrations.nlp_tools",
    "src.integrations.nlp_base",
    "src.integrations.nlp_task_utils",
    "src.integrations.planned_cards",
    "src.integrations.plan_recorder",
    "src.integrations.composition_synthesis",
    "src.integrations.contract_validation",
    "src.integrations.documentation_tasks",
    "src.integrations.adaptive_documentation",
    "src.integrations.integration_verification",
    "src.integrations.spec_coverage",
    "src.integrations.enhanced_task_classifier",
    "src.marcus_mcp.coordinator.graph_augmentation",
    "src.marcus_mcp.coordinator.outcome_coverage",
    "src.marcus_mcp.coordinator.outcome_coverage_augmenter",
    "src.marcus_mcp.coordinator.spec_coverage_augmenter",
    "src.core.phase_dependency_enforcer",
    "src.core.task_graph_validator",
    "src.intelligence",
    "src.config.hybrid_inference_config",
    "src.config.decomposer_config",
    "src.config.outcome_coverage_config",
    "src.detection",
    "src.modes.enricher",
)

#: Where it is used: to plan from a description, and by the planner itself.
KNOWN = {
    ("src.marcus_mcp.tools.nlp", "_strategy_asked_for"),
    ("src.marcus_mcp.tools.nlp", "_planner"),
    ("src.marcus_mcp.tools.nlp", "add_feature"),
    ("src.integrations.ai_analysis_engine", "generate_structured_response"),
}


def _is_planner(module: str) -> bool:
    return any(module == name or module.startswith(f"{name}.") for name in PLANNER)


def _imports(
    node: ast.AST, package: str, inside: str = ""
) -> Iterator[Tuple[str, str]]:
    """Yield every module a file imports, with the function it does so in."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        inside = node.name
    if isinstance(node, ast.Import):
        yield from ((alias.name, inside) for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        above = package.split(".")[: len(package.split(".")) - node.level + 1]
        base = ".".join([*(above if node.level else []), *filter(None, [node.module])])
        yield from ((f"{base}.{alias.name}", inside) for alias in node.names)
        yield base, inside
    for child in ast.iter_child_nodes(node):
        yield from _imports(child, package, inside)


@pytest.mark.unit
def test_nothing_new_in_the_kernel_needs_the_planner() -> None:
    """And no known place is forgotten when it goes."""
    found: Set[Tuple[str, str]] = set()
    for path in ROOT.glob("src/**/*.py"):
        parts = path.relative_to(ROOT).with_suffix("").parts
        module = ".".join(parts).removesuffix(".__init__")
        if _is_planner(module):
            continue
        package = ".".join(parts[:-1])
        for wanted, inside in _imports(ast.parse(path.read_text()), package):
            if _is_planner(wanted):
                found.add((module, inside))

    assert found == KNOWN

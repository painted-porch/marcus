"""
Contract tests: every contract tool's arguments, as a real server lists them.

Section 3 of ``docs/architecture/kernel-contract.md`` gives each contract tool
a table of arguments: name, type, whether it is required, and its default.
Each test here compares one tool's table with what a server started with
``--http --all-tools`` advertises. A server that renames, drops, adds,
retypes or re-defaults an argument fails its tool's test, and so does a
document edited without the server.
"""

from typing import Any, Dict

import pytest

from src.marcus_mcp.kernel_contract import CONTRACT_TOOLS
from tests.contract.contract_doc import (
    CONTRACT_DOC,
    advertised_arguments,
    argument_table,
    tool_sections,
)

_SECTIONS = tool_sections(CONTRACT_DOC.read_text())


def test_the_server_lists_every_contract_tool(
    advertised: Dict[str, Dict[str, Any]],
) -> None:
    """A contract tool the server does not list is a door that is gone."""
    assert sorted(CONTRACT_TOOLS - set(advertised)) == []


@pytest.mark.parametrize("tool", sorted(CONTRACT_TOOLS))
def test_the_advertised_arguments_are_the_documented_ones(
    tool: str, advertised: Dict[str, Dict[str, Any]]
) -> None:
    """Names, types, the required set and defaults match the document's table."""
    documented = argument_table(_SECTIONS[tool])
    served = advertised_arguments(advertised[tool])

    differences = {
        name: {"document": documented.get(name), "server": served.get(name)}
        for name in sorted(set(documented) | set(served))
        if documented.get(name) != served.get(name)
    }

    assert differences == {}, (
        f"{tool}: the server and kernel-contract.md disagree on {sorted(differences)}. "
        "A change to a contract tool's arguments is a contract change: update "
        "the table, then bump the version (section 1 of kernel-contract.md)."
    )

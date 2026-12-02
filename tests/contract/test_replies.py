"""
Contract tests: every contract tool's reply, case by case, from a real server.

``tests/contract/reply_shapes.py`` holds the reply shapes of section 3 of
``docs/architecture/kernel-contract.md`` as data. The scenario calls every
contract tool against a real server; each test here checks one reply case
against its shape. Two more tests hold the shapes and the document to each
other, so neither can change alone.
"""

from typing import Set

import pytest

from src.marcus_mcp.kernel_contract import CONTRACT_TOOLS
from tests.contract.contract_doc import (
    CONTRACT_DOC,
    numbered_section,
    reply_tokens,
    section_names,
    shape_keys,
    tool_sections,
    unmet_shape,
)
from tests.contract.reply_shapes import (
    DOCUMENTED_IN_SECTION,
    NOT_REPLY_KEYS,
    REPLY_SHAPES,
)
from tests.contract.scenario import Record

_DOC = CONTRACT_DOC.read_text()
_SECTIONS = tool_sections(_DOC)
_CASES = [
    (tool, case)
    for tool, cases in sorted(REPLY_SHAPES.items())
    for case in sorted(cases)
]


def test_every_contract_tool_has_a_reply_shape() -> None:
    """A contract tool with no shape has a reply nothing checks."""
    assert set(REPLY_SHAPES) == set(CONTRACT_TOOLS)


@pytest.mark.parametrize(("tool", "case"), _CASES, ids=[f"{t}-{c}" for t, c in _CASES])
def test_the_reply_carries_its_documented_shape(
    tool: str, case: str, record: Record
) -> None:
    """The scenario's reply in this case carries every documented key and value."""
    assert (tool, case) in record.replies, f"the scenario never produced {tool} {case}"

    problems = unmet_shape(REPLY_SHAPES[tool][case], record.replies[(tool, case)])

    assert problems == [], (
        f"{tool} ({case}) no longer carries its documented reply: {problems}. "
        "A change to a contract reply is a contract change: update "
        "kernel-contract.md and tests/contract/reply_shapes.py, then bump the "
        "version (section 1 of kernel-contract.md)."
    )


@pytest.mark.parametrize("tool", sorted(CONTRACT_TOOLS))
def test_every_shape_key_is_in_the_document(tool: str) -> None:
    """The shapes assert nothing the document does not say."""
    keys: Set[str] = set().union(*(shape_keys(s) for s in REPLY_SHAPES[tool].values()))
    documented = section_names(_SECTIONS[tool])
    if tool in DOCUMENTED_IN_SECTION:
        documented |= section_names(numbered_section(_DOC, DOCUMENTED_IN_SECTION[tool]))

    assert sorted(keys - documented) == []


@pytest.mark.parametrize("tool", sorted(CONTRACT_TOOLS))
def test_every_documented_reply_field_is_in_a_shape(tool: str) -> None:
    """Every name on the document's reply lines is checked against the server."""
    keys: Set[str] = set().union(*(shape_keys(s) for s in REPLY_SHAPES[tool].values()))
    named = reply_tokens(_SECTIONS[tool]) - NOT_REPLY_KEYS.get(tool, frozenset())

    assert sorted(named - keys) == []

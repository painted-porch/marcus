"""
Unit tests for the helpers that read the kernel contract document (#940).

The contract suite in ``tests/contract/`` holds a live server to
``docs/architecture/kernel-contract.md``. These helpers turn the document's
argument tables and reply lines into data, turn a server's advertised JSON
schema into the same form, and fingerprint the written contract so a change
without a version bump fails. They are pure functions, tested here without a
server.
"""

from typing import Any, Dict

import pytest

from tests.contract.contract_doc import (
    MISSING,
    Argument,
    advertised_arguments,
    argument_table,
    fingerprint,
    numbered_section,
    reply_tokens,
    section_names,
    shape_keys,
    stated_version,
    tool_sections,
    unmet_shape,
)

pytestmark = pytest.mark.unit

_DOC = """# The kernel contract

**Contract version: 3.1.4**

## 3. The tools

##### `ping`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `echo` | string | no | `""` |

**Reply:** `success`, `status` (`"online"`), `server_info.instance_id`.

##### `report`

| Argument | Type | Required | Default |
| --- | --- | --- | --- |
| `agent_id` | string | yes |  |
| `skills` | array of string | no | `[]` |
| `content` | string or object or array | yes |  |
| `epoch` | integer | no | `null` |

**Reply when accepted:** `success: true`, `message`, plus `marker` when a `subject` was given.
**Reply when refused:** `success: false`, `error: "typed_evidence_missing"`, `drain` (`drained`, `reason`).

**Rules.**
`status` is `"in_progress"`.

### 3.2 Outside the door

Nothing here.
"""


class TestToolSections:
    """The document is split into one section per contract tool."""

    def test_sections_are_keyed_by_tool_and_stop_at_the_next_heading(self) -> None:
        """A section ends at the next tool or at a higher heading."""
        sections = tool_sections(_DOC)

        assert (sorted(sections), "Nothing here" in sections["report"]) == (
            ["ping", "report"],
            False,
        )


class TestArgumentTable:
    """A tool's argument table becomes name -> Argument."""

    def test_types_required_and_defaults_are_read(self) -> None:
        """Defaults are JSON literals; a required argument has none."""
        table = argument_table(tool_sections(_DOC)["report"])

        assert table == {
            "agent_id": Argument("string", True, MISSING),
            "skills": Argument("array of string", False, []),
            "content": Argument("string or object or array", True, MISSING),
            "epoch": Argument("integer", False, None),
        }


class TestAdvertisedArguments:
    """A server's JSON schema becomes the document's vocabulary."""

    def test_optional_null_union_reads_as_the_non_null_type(self) -> None:
        """``anyOf [integer, null]`` with default null is an optional integer."""
        schema: Dict[str, Any] = {
            "properties": {
                "epoch": {
                    "anyOf": [{"type": "integer"}, {"type": "null"}],
                    "default": None,
                }
            },
        }

        assert advertised_arguments(schema) == {
            "epoch": Argument("integer", False, None)
        }

    def test_arrays_unions_and_required_are_named_as_the_document_names_them(
        self,
    ) -> None:
        """String-item arrays, typed arrays and unions keep their document names."""
        schema: Dict[str, Any] = {
            "properties": {
                "skills": {"type": "array", "items": {"type": "string"}, "default": []},
                "checks": {
                    "anyOf": [
                        {"type": "array", "items": {"type": "object"}},
                        {"type": "null"},
                    ],
                    "default": None,
                },
                "content": {
                    "anyOf": [
                        {"type": "string"},
                        {"type": "object"},
                        {"type": "array", "items": {}},
                    ]
                },
            },
            "required": ["content"],
        }

        assert advertised_arguments(schema) == {
            "skills": Argument("array of string", False, []),
            "checks": Argument("array", False, None),
            "content": Argument("string or object or array", True, MISSING),
        }


class TestReplyTokens:
    """The names a tool's reply lines mention."""

    def test_names_are_read_and_quoted_values_are_not(self) -> None:
        """``status: "x"`` names ``status``; ``"online"`` names nothing."""
        tokens = reply_tokens(tool_sections(_DOC)["ping"])

        assert tokens == {"success", "status", "server_info", "instance_id"}

    def test_every_reply_line_counts_and_the_rules_do_not(self) -> None:
        """Both reply lines are read; ``status`` in the rules is not."""
        tokens = reply_tokens(tool_sections(_DOC)["report"])

        assert tokens == {
            "success",
            "message",
            "marker",
            "subject",
            "error",
            "drain",
            "drained",
            "reason",
        }


class TestNumberedSection:
    """A ``## N. Title`` section, up to the next ``##`` heading."""

    def test_the_section_runs_to_the_next_level_two_heading(self) -> None:
        """Its subsections are included; the next section is not."""
        doc = "## 6. Rules\n\nA `drain`.\n\n### 6.1 More\n\nB.\n\n## 7. Cost\n\nC.\n"

        assert (
            numbered_section(doc, "6. Rules")
            == "\n\nA `drain`.\n\n### 6.1 More\n\nB.\n\n"
        )

    def test_an_unknown_section_is_an_error(self) -> None:
        """A shape that points at a section the document lacks must fail loudly."""
        with pytest.raises(KeyError):
            numbered_section(_DOC, "9. Nowhere")


class TestSectionNames:
    """Every name a tool's whole section mentions, rules included."""

    def test_rules_and_reply_lines_both_count(self) -> None:
        """``status`` in the rules is named; a quoted value is not."""
        names = section_names(tool_sections(_DOC)["report"])

        assert {"status", "agent_id", "marker", "drained"} <= names and (
            "in_progress" not in names
        )


class TestShapes:
    """A reply shape is the keys a reply must carry, nested."""

    _SHAPE: Dict[str, Any] = {
        "success": {"$value": True},
        "drain": {"drained": None, "stranded": {"$each": {"id": None}}},
    }

    def test_shape_keys_lists_every_key_at_every_depth(self) -> None:
        """Markers such as ``$value`` and ``$each`` are not keys."""
        assert shape_keys(self._SHAPE) == {
            "success",
            "drain",
            "drained",
            "stranded",
            "id",
        }

    def test_a_reply_that_carries_the_shape_has_nothing_unmet(self) -> None:
        """Extra fields are allowed; a reply may carry more than the door."""
        reply = {
            "success": True,
            "extra": 1,
            "drain": {"drained": False, "stranded": [{"id": "a", "x": 2}]},
        }

        assert unmet_shape(self._SHAPE, reply) == []

    def test_a_missing_key_a_wrong_value_and_a_bad_list_entry_are_named(self) -> None:
        """Each problem names the path to it."""
        reply = {"success": False, "drain": {"stranded": [{"id": "a"}, {}]}}

        assert unmet_shape(self._SHAPE, reply) == [
            "success: expected True, got False",
            "drain.drained: missing",
            "drain.stranded[1].id: missing",
        ]

    def test_a_list_where_a_mapping_is_expected_is_named(self) -> None:
        """A wrong container type is a shape change too."""
        assert unmet_shape({"drain": {"drained": None}}, {"drain": []}) == [
            "drain: expected an object, got list"
        ]


class TestVersionAndFingerprint:
    """The stated version, and a fingerprint of everything written down."""

    def test_stated_version_is_the_line_at_the_top(self) -> None:
        """The version is the bold line the unit surface test also reads."""
        assert stated_version(_DOC) == "3.1.4"

    def test_the_fingerprint_ignores_the_version_line(self) -> None:
        """Bumping the version alone does not change what was written."""
        bumped = _DOC.replace("3.1.4", "3.1.5", 1)

        assert fingerprint(_DOC, {}) == fingerprint(bumped, {})

    def test_the_fingerprint_changes_with_the_document(self) -> None:
        """Any edit to the document is a contract change."""
        edited = _DOC.replace("Nothing here.", "Something here.")

        assert fingerprint(_DOC, {}) != fingerprint(edited, {})

    def test_the_fingerprint_changes_with_the_reply_shapes(self) -> None:
        """The reply shapes are the contract's second written form."""
        assert fingerprint(_DOC, {"ping": {}}) != fingerprint(
            _DOC, {"ping": {"default": {"success": None}}}
        )

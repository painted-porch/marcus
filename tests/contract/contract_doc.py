"""
Read the kernel contract document as data (issue #940, Track A2).

``docs/architecture/kernel-contract.md`` is the door between the kernel and
its extensions. The contract suite holds a live server to it, and these
helpers are how: they turn the document's argument tables and reply lines
into data, turn a server's advertised JSON schema into the same vocabulary,
check a reply against a reply shape, and fingerprint the written contract so
that a change without a version bump fails.

Two written forms make up the contract:

* the document, whose argument tables are regular enough to be the machine
  source for arguments;
* ``tests/contract/reply_shapes.py``, the reply shapes as data, because the
  document's reply lines carry nesting and conditional fields that prose
  cannot express without ambiguity. The suite holds the two to each other.

A reply shape is a mapping from key to one of:

``None``
    the key must be present, with any value;
a mapping
    the key must hold an object carrying that shape;
``{"$value": v}``
    the key must hold exactly ``v``;
``{"$each": shape}``
    the key must hold a list, and every entry must carry ``shape``.
"""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, NamedTuple, Set

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_DOC = REPO_ROOT / "docs" / "architecture" / "kernel-contract.md"

_VERSION_LINE = re.compile(r"^\*\*Contract version: (\S+)\*\*$", re.MULTILINE)
_TOOL_HEADING = re.compile(r"^##### `([a-z_]+)`$", re.MULTILINE)
_HIGHER_HEADING = re.compile(r"^#{2,4} ", re.MULTILINE)
_REPLY_LINE = re.compile(r"^\*\*Reply[^*]*\*\*(.*)$", re.MULTILINE)
_TABLE_ROW = re.compile(r"^\| `([a-z_]+)` \| ([^|]+?) \| (yes|no) \| ([^|]*?) ?\|$")
_NAME_TOKEN = re.compile(r"^([a-z_][a-z0-9_.]*)(?::.*)?$")
_MARKERS = ("$value", "$each")


class _Missing:
    """The default of a required argument: there is none."""

    def __repr__(self) -> str:
        return "MISSING"


#: The default of an argument that has none.
MISSING: Any = _Missing()


class Argument(NamedTuple):
    """One argument, in the document's vocabulary.

    Attributes
    ----------
    type : str
        ``string``, ``integer``, ``boolean``, ``object``, ``array``,
        ``array of string``, or several joined by `` or ``.
    required : bool
        Whether a call must carry it.
    default : Any
        Its default, or :data:`MISSING` when it has none.
    """

    type: str
    required: bool
    default: Any


def stated_version(text: str) -> str:
    """Return the contract version the document states.

    Parameters
    ----------
    text : str
        The document.

    Returns
    -------
    str
        The version on the ``**Contract version: X**`` line.

    Raises
    ------
    ValueError
        When the document states no version.
    """
    match = _VERSION_LINE.search(text)
    if match is None:
        raise ValueError("the contract document states no version")
    return match.group(1)


def tool_sections(text: str) -> Dict[str, str]:
    """Split the document into one section per contract tool.

    Parameters
    ----------
    text : str
        The document.

    Returns
    -------
    Dict[str, str]
        Tool name to the text under its ``#####`` heading, up to the next
        tool heading or the next higher heading.
    """
    sections: Dict[str, str] = {}
    headings = list(_TOOL_HEADING.finditer(text))
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[heading.end() : end]
        higher = _HIGHER_HEADING.search(body)
        sections[heading.group(1)] = body[: higher.start()] if higher else body
    return sections


def numbered_section(text: str, title: str) -> str:
    """Return one ``## <title>`` section of the document.

    Parameters
    ----------
    text : str
        The document.
    title : str
        The heading's text, such as ``"7. Cost on task completion"``.

    Returns
    -------
    str
        The text after the heading, up to the next ``##`` heading.

    Raises
    ------
    KeyError
        When the document has no such section.
    """
    match = re.search(rf"^## {re.escape(title)}$", text, re.MULTILINE)
    if match is None:
        raise KeyError(f"the contract document has no section {title!r}")
    following = re.search(r"^## ", text[match.end() :], re.MULTILINE)
    end = match.end() + following.start() if following else len(text)
    return text[match.end() : end]


def argument_table(section: str) -> Dict[str, Argument]:
    """Read a tool section's argument table.

    Parameters
    ----------
    section : str
        One tool's section, from :func:`tool_sections`.

    Returns
    -------
    Dict[str, Argument]
        Argument name to its type, whether it is required, and its default.
    """
    table: Dict[str, Argument] = {}
    for line in section.splitlines():
        row = _TABLE_ROW.match(line.strip())
        if row is None:
            continue
        name, kind, required, default = row.groups()
        cell = default.strip().strip("`")
        table[name] = Argument(
            kind.strip(), required == "yes", json.loads(cell) if cell else MISSING
        )
    return table


def _type_name(schema: Mapping[str, Any]) -> str:
    """Name one JSON-schema type the way the document does."""
    kind = str(schema.get("type", ""))
    if kind == "array" and schema.get("items", {}).get("type") == "string":
        return "array of string"
    return kind


def advertised_arguments(schema: Mapping[str, Any]) -> Dict[str, Argument]:
    """Turn a tool's advertised input schema into the document's vocabulary.

    Parameters
    ----------
    schema : Mapping[str, Any]
        The ``inputSchema`` a server lists for the tool.

    Returns
    -------
    Dict[str, Argument]
        Argument name to its type, whether it is required, and its default.
        ``null`` in a union is how an optional argument is advertised, so it
        is dropped from the type.
    """
    required = set(schema.get("required", []))
    arguments: Dict[str, Argument] = {}
    for name, prop in schema.get("properties", {}).items():
        options = prop.get("anyOf", [prop])
        kinds = [_type_name(o) for o in options if o.get("type") != "null"]
        arguments[name] = Argument(
            " or ".join(kinds), name in required, prop.get("default", MISSING)
        )
    return arguments


def reply_tokens(section: str) -> Set[str]:
    """Return every name a tool section's reply lines mention.

    Parameters
    ----------
    section : str
        One tool's section, from :func:`tool_sections`.

    Returns
    -------
    Set[str]
        Each backticked name on a ``**Reply...**`` line. ``status: "x"``
        names ``status``, a dotted path names each part, and a quoted value
        such as ``"online"`` names nothing.
    """
    tokens: Set[str] = set()
    for line in _REPLY_LINE.finditer(section):
        tokens |= _names_in(line.group(1))
    return tokens


def _names_in(text: str) -> Set[str]:
    """Return the names in a text's backticked spans.

    ``status: "x"`` names ``status``, a dotted path names each part, and a
    quoted value such as ``"online"`` names nothing.
    """
    names: Set[str] = set()
    for quoted in re.findall(r"`([^`]+)`", text):
        name = _NAME_TOKEN.match(quoted)
        if name is not None:
            names.update(name.group(1).split("."))
    return names


def section_names(section: str) -> Set[str]:
    """Return every name a tool section mentions anywhere.

    Parameters
    ----------
    section : str
        One tool's section, from :func:`tool_sections`.

    Returns
    -------
    Set[str]
        Each backticked name in the section, read as :func:`reply_tokens`
        reads them: the argument table, the reply lines and the rules.
    """
    return _names_in(section)


def shape_keys(shape: Mapping[str, Any]) -> Set[str]:
    """Return every key a reply shape names, at every depth.

    Parameters
    ----------
    shape : Mapping[str, Any]
        A reply shape.

    Returns
    -------
    Set[str]
        The keys, without the ``$value`` and ``$each`` markers.
    """
    keys: Set[str] = set()
    for key, inner in shape.items():
        if key in _MARKERS:
            if key == "$each":
                keys |= shape_keys(inner)
            continue
        keys.add(key)
        if isinstance(inner, Mapping):
            keys |= shape_keys(inner)
    return keys


def unmet_shape(shape: Mapping[str, Any], reply: Any, path: str = "") -> List[str]:
    """Return every way a reply fails to carry a shape.

    Parameters
    ----------
    shape : Mapping[str, Any]
        A reply shape.
    reply : Any
        The reply, or the part of it at ``path``.
    path : str
        Where ``reply`` sits in the whole reply, for the messages.

    Returns
    -------
    List[str]
        One message per problem, naming its path; empty when the reply
        carries the shape. Keys the shape does not name are allowed.
    """
    if "$value" in shape:
        expected = shape["$value"]
        return (
            []
            if reply == expected
            else [f"{path}: expected {expected!r}, got {reply!r}"]
        )
    if "$each" in shape:
        if not isinstance(reply, list):
            return [f"{path}: expected a list, got {type(reply).__name__}"]
        return [
            problem
            for index, entry in enumerate(reply)
            for problem in unmet_shape(shape["$each"], entry, f"{path}[{index}]")
        ]
    if not isinstance(reply, Mapping):
        return [f"{path}: expected an object, got {type(reply).__name__}"]
    problems: List[str] = []
    for key, inner in shape.items():
        where = f"{path}.{key}" if path else key
        if key not in reply:
            problems.append(f"{where}: missing")
        elif inner is not None:
            problems.extend(unmet_shape(inner, reply[key], where))
    return problems


def fingerprint(text: str, shapes: Mapping[str, Any]) -> str:
    """Fingerprint the written contract: the document and the reply shapes.

    Parameters
    ----------
    text : str
        The document.
    shapes : Mapping[str, Any]
        The reply shapes, tool to case to shape.

    Returns
    -------
    str
        A SHA-256 hex digest. The version line is left out, so a bump alone
        does not change it; every other byte of the document, and every key
        and value of the shapes, does.
    """
    body = _VERSION_LINE.sub("", text, count=1)
    digest = hashlib.sha256(body.encode())
    digest.update(json.dumps(shapes, sort_keys=True).encode())
    return digest.hexdigest()

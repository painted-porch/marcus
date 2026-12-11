"""
Unit tests for the runner's MCP-over-HTTP client (issue #595 Fix 3, chunk 3b).

parse_mcp_tool_result is pure and fully tested here. MarcusMCPClient is
network I/O; its tool-call path is exercised with urllib mocked so the
session/parse wiring is covered without a live server.
"""

import json
import urllib.error
from email.message import Message
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

# conftest.py puts dev-tools/experiments/ on sys.path so `runners` imports.
from runners.marcus_client import MarcusMCPClient, parse_mcp_tool_result

pytestmark = pytest.mark.unit


def _sse(envelope: dict) -> bytes:
    """Encode a JSON-RPC envelope as a one-line SSE response body."""
    return f"data: {json.dumps(envelope)}\n".encode()


class TestParseMcpToolResult:
    """parse_mcp_tool_result extracts the structured tool result."""

    def test_extracts_structured_result(self) -> None:
        """The tool's dict at result.structuredContent.result is returned."""
        raw = _sse(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "result": {
                    "structuredContent": {
                        "result": {"desired_agent_count": 3, "unclaimed_tasks": 2}
                    }
                },
            }
        )

        assert parse_mcp_tool_result(raw) == {
            "desired_agent_count": 3,
            "unclaimed_tasks": 2,
        }

    def test_returns_none_when_no_structured_content(self) -> None:
        """A response without structuredContent yields None."""
        raw = _sse({"jsonrpc": "2.0", "id": 2, "result": {"content": []}})

        assert parse_mcp_tool_result(raw) is None

    def test_returns_none_on_non_data_lines(self) -> None:
        """Lines that are not SSE `data:` frames are ignored."""
        assert parse_mcp_tool_result(b": keep-alive\n\n") is None

    def test_returns_none_on_malformed_json(self) -> None:
        """A `data:` line with broken JSON is skipped, not raised."""
        assert parse_mcp_tool_result(b"data: {not json\n") is None

    def test_returns_none_on_empty_body(self) -> None:
        """An empty response body yields None."""
        assert parse_mcp_tool_result(b"") is None


def _response(session_id: str = "", body: bytes = b"") -> MagicMock:
    """Build a stand-in for an open HTTP response."""
    resp = MagicMock()
    resp.headers = {"mcp-session-id": session_id} if session_id else {}
    resp.read.return_value = body
    resp.__enter__ = lambda s: s
    resp.__exit__ = lambda s, *a: False
    return resp


def _redirect(url: str, location: str, code: int = 307) -> urllib.error.HTTPError:
    """Build the error urllib raises for a POST the server redirects."""
    headers = Message()
    headers["Location"] = location
    return urllib.error.HTTPError(url, code, "Temporary Redirect", headers, None)


class TestMarcusMCPClientAddress:
    """The server's address works in either form, whichever way it redirects.

    Web-server libraries disagree on which of ``/mcp`` and ``/mcp/`` is the
    real address and redirect the other one (issue #1075). urllib will not
    repeat a POST after a redirect, so the client does it itself.
    """

    def test_address_is_used_as_given(self) -> None:
        """No slash is added or removed before the first request."""
        client = MarcusMCPClient("http://localhost:4298/mcp")
        with patch(
            "runners.marcus_client.urllib.request.urlopen",
            side_effect=[_response("sess-1"), _response()],
        ) as urlopen:
            client.connect()

        assert urlopen.call_args_list[0].args[0].full_url == "http://localhost:4298/mcp"

    @pytest.mark.parametrize(
        ("given", "location"),
        [
            ("http://localhost:4298/mcp/", "http://localhost:4298/mcp"),
            ("http://localhost:4298/mcp", "http://localhost:4298/mcp/"),
        ],
    )
    def test_connect_follows_a_redirect_in_either_direction(
        self, given: str, location: str
    ) -> None:
        """A 307 to the other form of the address still gives a session."""
        client = MarcusMCPClient(given)
        with patch(
            "runners.marcus_client.urllib.request.urlopen",
            side_effect=[_redirect(given, location), _response("sess-1"), _response()],
        ):
            assert client.connect() is True

    def test_redirected_request_is_a_post_with_the_same_body(self) -> None:
        """The repeat carries the method and payload the first request did."""
        client = MarcusMCPClient("http://localhost:4298/mcp/")
        with patch(
            "runners.marcus_client.urllib.request.urlopen",
            side_effect=[
                _redirect("http://localhost:4298/mcp/", "http://localhost:4298/mcp"),
                _response("sess-1"),
                _response(),
            ],
        ) as urlopen:
            client.connect()

        first, second = (call.args[0] for call in urlopen.call_args_list[:2])
        assert (second.get_method(), second.data) == ("POST", first.data)

    def test_redirected_address_is_remembered_for_later_calls(self) -> None:
        """Only the first request pays for the redirect."""
        client = MarcusMCPClient("http://localhost:4298/mcp/")
        call_body = _sse(
            {"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": {"ok": True}}}
        )
        with patch(
            "runners.marcus_client.urllib.request.urlopen",
            side_effect=[
                _redirect("http://localhost:4298/mcp/", "http://localhost:4298/mcp"),
                _response("sess-1"),
                _response(),
                _response(body=call_body),
            ],
        ) as urlopen:
            client.connect()
            client.call_tool("ping", {})

        assert urlopen.call_args_list[3].args[0].full_url == "http://localhost:4298/mcp"

    def test_relative_location_is_resolved_against_the_address(self) -> None:
        """A server may name the new address as a path only."""
        client = MarcusMCPClient("http://localhost:4298/mcp/")
        with patch(
            "runners.marcus_client.urllib.request.urlopen",
            side_effect=[
                _redirect("http://localhost:4298/mcp/", "/mcp", code=308),
                _response("sess-1"),
                _response(),
            ],
        ) as urlopen:
            client.connect()

        assert urlopen.call_args_list[1].args[0].full_url == "http://localhost:4298/mcp"

    def test_redirect_to_another_host_is_not_followed(self) -> None:
        """The session, and every later call, stays with the server it was given."""
        client = MarcusMCPClient("http://localhost:4298/mcp")
        with patch(
            "runners.marcus_client.urllib.request.urlopen",
            side_effect=[
                _redirect("http://localhost:4298/mcp", "http://elsewhere.example/mcp")
            ],
        ):
            assert client.connect() is False

    def test_second_redirect_in_a_row_is_not_followed(self) -> None:
        """Two servers pointing at each other must not loop the client."""
        client = MarcusMCPClient("http://localhost:4298/mcp")
        with patch(
            "runners.marcus_client.urllib.request.urlopen",
            side_effect=[
                _redirect("http://localhost:4298/mcp", "http://localhost:4298/mcp/"),
                _redirect("http://localhost:4298/mcp/", "http://localhost:4298/mcp"),
            ],
        ):
            assert client.connect() is False


class TestMarcusMCPClient:
    """MarcusMCPClient connects once and reuses the session per call."""

    def test_not_connected_before_connect(self) -> None:
        """A fresh client is not connected and call_tool returns None."""
        client = MarcusMCPClient()

        assert client.connected is False
        assert client.call_tool("get_desired_agent_count", {"max_agents": 5}) is None

    def test_connect_then_call_tool(self) -> None:
        """After connect(), call_tool posts a tools/call and parses the result."""
        client = MarcusMCPClient()

        # initialize response: carries the mcp-session-id header
        init_resp = MagicMock()
        init_resp.headers = {"mcp-session-id": "sess-123"}
        init_resp.read.return_value = b""
        init_resp.__enter__ = lambda s: s
        init_resp.__exit__ = lambda s, *a: False

        # notifications/initialized + tools/call responses
        note_resp = MagicMock()
        note_resp.read.return_value = b""
        note_resp.__enter__ = lambda s: s
        note_resp.__exit__ = lambda s, *a: False

        call_resp = MagicMock()
        call_resp.read.return_value = _sse(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {"structuredContent": {"result": {"desired_agent_count": 4}}},
            }
        )
        call_resp.__enter__ = lambda s: s
        call_resp.__exit__ = lambda s, *a: False

        with patch(
            "runners.marcus_client.urllib.request.urlopen",
            side_effect=[init_resp, note_resp, call_resp],
        ):
            assert client.connect() is True
            assert client.connected is True
            result = client.call_tool("get_desired_agent_count", {"max_agents": 6})

        assert result == {"desired_agent_count": 4}

    def test_connect_fails_without_session_header(self) -> None:
        """No mcp-session-id header → connect returns False, stays disconnected."""
        client = MarcusMCPClient()

        init_resp = MagicMock()
        init_resp.headers = {}
        init_resp.read.return_value = b""
        init_resp.__enter__ = lambda s: s
        init_resp.__exit__ = lambda s, *a: False

        with patch(
            "runners.marcus_client.urllib.request.urlopen",
            return_value=init_resp,
        ):
            assert client.connect() is False

        assert client.connected is False

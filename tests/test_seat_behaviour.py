"""What a finished turn did beyond its policy is a warning, never a refusal.

Seats are trusted: the jail and the policy keep an opinion independent and
a seat on its task. A closed door the seat used anyway changes how its
answer is read, so it is named on a kept answer. Only delegation fails the
turn, because the receipt could no longer name the model that answered.
"""

import pytest

from quirework.providers import harness


def policy(**fields):
    return {"tools": "read", "web": False, "read_roots": [], **fields}


def test_a_seat_that_kept_to_its_policy_has_nothing_to_report():
    calls = [{"name": "Read", "input": {"file_path": "/tmp/work/materials/a.md"}}]
    assert harness.behaviour("claude", policy(), calls, []) == []


def test_tools_under_a_no_tools_policy_are_a_warning():
    calls = [{"name": "Read", "input": {}}, {"name": "Read", "input": {}}]
    (warning,) = harness.behaviour("claude", policy(tools="none"), calls, [])
    assert warning.startswith("Used tools under a no-tools policy (Read)")


def test_codex_native_calls_count_when_the_stream_shows_none():
    native = [{"type": "response_item", "payload": {"type": "function_call"}}]
    (warning,) = harness.behaviour("codex", policy(tools="none"), [], native)
    assert "function_call" in warning


def test_the_web_while_closed_is_a_warning_naming_the_tool():
    calls = [{"name": "WebSearch", "input": {"query": "kettles"}}]
    (warning,) = harness.behaviour("claude", policy(), calls, [])
    assert warning.startswith("Used the web while it was closed (WebSearch)")


def test_a_network_command_counts_as_the_web():
    calls = [{"name": "run_command", "parameters": {"cmd": "curl https://x.test"}}]
    warnings = harness.behaviour("agy", policy(tools="write"), calls, [])
    assert any(w.startswith("Used the web while it was closed") for w in warnings)


def test_the_web_while_open_is_no_warning():
    calls = [{"name": "WebFetch", "input": {"url": "https://x.test"}}]
    assert harness.behaviour("claude", policy(web=True), calls, []) == []


def test_web_tools_under_no_tools_with_the_web_open_are_no_warning():
    calls = [{"name": "WebSearch", "input": {"query": "kettles"}}]
    assert harness.behaviour("claude", policy(tools="none", web=True), calls, []) == []


def test_a_connected_service_is_a_warning():
    calls = [{"name": "mcp__mail__send_email", "input": {}}]
    (warning,) = harness.behaviour("claude", policy(), calls, [])
    assert "connected-service" in warning and "mcp__mail__send_email" in warning


def test_agy_reading_outside_its_material_is_a_warning():
    calls = [
        {"name": "view_file", "parameters": {"AbsolutePath": "/tmp/work/a.md"}},
        {"name": "view_file", "parameters": {"AbsolutePath": "/etc/hosts"}},
    ]
    (warning,) = harness.behaviour("agy", policy(), calls, [])
    assert warning.startswith("Read outside its material (/etc/hosts)")


@pytest.mark.parametrize("tool", ["invoke_subagent", "spawn_agent"])
def test_delegation_fails_the_turn(tool):
    with pytest.raises(RuntimeError, match="cannot name"):
        harness.behaviour("agy", policy(), [{"name": tool}], [])

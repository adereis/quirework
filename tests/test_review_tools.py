"""A reviewer's web: open by default, closed by --no-web, honoured everywhere."""

from quirework.providers import canary as canaries
from quirework.sops import review

CODEX = {
    "harness": "codex",
    "model": "demo-model",
    "effort": "high",
    "max_context_window": 400_000,
}
CLAUDE = {"harness": "claude", "model": "demo-model", "effort": "high"}
CLOSED = {"web": False}


def _claude_tools(args):
    return args[args.index("--tools") + 1], args[args.index("--allowedTools") + 1]


def test_a_review_that_closes_the_web_gets_none(tmp_path):
    args, _ = review.command({**CODEX, **CLOSED}, "run", None, tmp_path)
    assert 'web_search="disabled"' in args
    assert 'web_search="live"' not in args
    listed, allowed = _claude_tools(
        review.command({**CLAUDE, **CLOSED}, "run", None, tmp_path)[0]
    )
    assert listed == allowed == "Bash,Read,Glob,Grep,Write"


def test_a_review_gets_each_harness_its_web_tools_by_default(tmp_path):
    for mode, session in (("run", None), ("resume", "s-1"), ("fork", "s-1")):
        args, _ = review.command(CODEX, mode, session, tmp_path)
        assert 'web_search="live"' in args
        assert 'web_search="disabled"' not in args
        listed, allowed = _claude_tools(
            review.command(CLAUDE, mode, session, tmp_path)[0]
        )
        assert listed == allowed == "Bash,Read,Glob,Grep,Write,WebSearch,WebFetch"


def test_the_canary_proves_the_web_the_run_records(tmp_path, monkeypatch):
    seen = {}

    def require(label, runner, build, contract=canaries.BLIND, **_):
        seen[runner] = (contract, build("prompt", "canary-model", tmp_path, "s").argv)

    monkeypatch.setattr(canaries, "require", require)
    review.canary(CODEX, "review x")
    contract, argv = seen["codex"]
    assert contract.web and contract.tree and contract.context
    assert 'web_search="live"' in argv
    review.canary({**CODEX, **CLOSED}, "review y")
    contract, argv = seen["codex"]
    assert not contract.web and not contract.web_audited
    assert 'web_search="disabled"' in argv


def test_an_agy_reviewer_with_the_web_closed_is_audited_not_refused(monkeypatch):
    seen = {}

    def require(label, runner, build, contract=canaries.BLIND, **_):
        seen[runner] = contract

    monkeypatch.setattr(canaries, "require", require)
    review.canary({"harness": "agy", "model": "m", "effort": "high", **CLOSED}, "r")
    assert not seen["agy"].web and seen["agy"].web_audited


def test_an_agy_search_with_the_web_closed_is_a_warning_on_a_kept_report():
    rows = [
        {"conversation_id": "c1"},
        {
            "step_update": {
                "step_type": "tool",
                "state": "ACTIVE",
                "tool_name": "search_web",
            }
        },
        {
            "event": "result",
            "result": {"status": "SUCCESS", "response": "report", "model": "m"},
        },
    ]
    config = {"harness": "agy", "model": "m", "effort": "high"}
    out = review._answer("agy", {**config, **CLOSED}, rows, None)
    assert out["answer"] == "report"
    assert any("search_web" in w for w in out["warnings"])
    assert review._answer("agy", config, rows, None)["warnings"] == []


def test_the_launch_line_names_the_web():
    assert "web=open" in review.launch_summary(CODEX, True)
    assert "web=closed" in review.launch_summary({**CODEX, **CLOSED}, True)


def test_a_closed_web_is_told_in_the_prompt():
    assert "Use no web search" in review.NO_WEB

"""Which turn a review's next one continues, and what a stopped turn banks.

Every record here is fiction written for the test, and no model is called:
each turn's event stream is written by hand, as a harness would leave it.
"""

import json
import subprocess
import time

import pytest

from quirework.project import Project, project_scope
from quirework.providers import pacing
from quirework.sops import review

RUN = "2026-01-01-review-a-fictional-edit"
CODEX = {
    "harness": "codex",
    "model": "demo-model",
    "effort": "high",
    "max_context_window": 400_000,
}
TREE = {"head": "0" * 40, "status": "", "reviewed_hashes": {}}

TURNS = {
    "turns": [
        {"turn": "01", "mode": "run", "session_id": "s-1"},
        {"turn": "02", "mode": "resume", "session_id": "s-1"},
        {"turn": "03", "mode": "fork", "session_id": "s-2"},
    ]
}


def test_a_fork_never_becomes_the_trunk():
    """A fork exists so a disagreement can be pressed while the first answer
    stays intact and quotable. Defaulting to the last turn would move the
    trunk onto the branch the moment anyone argued."""
    assert review._parent_turn(TURNS) == ("02", "s-1")


def test_a_branch_is_continued_by_naming_it():
    assert review._parent_turn(TURNS, "03") == ("03", "s-2")


def test_a_turn_that_never_got_a_session_is_not_a_parent():
    state = {
        "turns": [
            {"turn": "01", "mode": "run", "session_id": "s-1"},
            {"turn": "02", "mode": "resume", "session_id": None},
        ]
    }
    assert review._parent_turn(state) == ("01", "s-1")


def test_an_unknown_turn_is_refused_rather_than_defaulted():
    with pytest.raises(ValueError, match="no completed turn '09'"):
        review._parent_turn(TURNS, "09")


@pytest.mark.parametrize("jailed", [True, False])
def test_a_dry_run_allocates_no_turn(tmp_path, monkeypatch, jailed):
    """`review prompt` launches nothing, so it must create nothing either.

    The next turn's number is counted from the turn directories, so a dry
    run that made one would push the first real turn to 02 and leave an
    empty 01, which reads as a turn that produced no report.
    """
    monkeypatch.setattr(review.blind, "backend_error", lambda: None)
    monkeypatch.setattr(review.blind, "runner_binds", lambda names: ([], []))
    # The jail's own preflight reads the range; a..b names no real commits.
    monkeypatch.setattr(review, "preflight", lambda *a: None)
    repo = tmp_path / "book"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    delta = {"kind": "range", "spec": "a..b", "commits": ["abc1234 Add the kettle"]}
    with project_scope(Project.from_settings(repo, {})):
        out = review._turn(
            RUN,
            "run",
            "Check the kettle.",
            store=tmp_path / "state",
            jailed=jailed,
            dry_run=True,
            config=CODEX,
            delta=delta,
        )
    assert out["prompt"] and out["argv"]
    record = tmp_path / "state" / RUN
    assert not (record / "turns").exists()
    assert review._next_turn(record) == "01"


# --------------------------------------------------------------------------- #
# a turn a provider limit cut short
# --------------------------------------------------------------------------- #
def _events(*rows):
    return "".join(json.dumps(row) + "\n" for row in rows)


@pytest.fixture
def stopped(tmp_path):
    """A run whose first turn met a usage limit with its report half written.

    Call it with ``produced=False`` for a turn the limit refused before the
    reviewer did anything.
    """
    settings = {"runs": {"reviews": "records"}}
    (tmp_path / "book" / "records" / RUN).mkdir(parents=True)
    record = tmp_path / "state" / RUN

    def build(produced=True):
        turn = record / "turns" / "01"
        (turn / "report").mkdir(parents=True)
        (turn / "report" / "report.md").write_text(
            "STATUS: partial\nPROGRESS: chapters 2/5\n\n### F1 The kettle boils dry\n"
        )
        rows = [{"type": "thread.started", "thread_id": "th-7"}]
        if produced:
            item = {"type": "agent_message", "text": "Reading the kettle chapter."}
            rows.append({"type": "item.completed", "item": item})
        error = {
            "code": "rate_limit_exceeded",
            "message": "usage limit reached",
            "resets_at": 4_000_000_000,
        }
        rows.append({"type": "turn.failed", "error": error})
        (turn / "events.jsonl").write_text(_events(*rows))
        (turn / "prompt.md").write_text("The original frame, brief and delta.")
        review.write_json(
            record / "run.json",
            {
                "run": RUN,
                "config": CODEX,
                "jailed": False,
                # Named files, so the find-only check hashes them rather
                # than asking git about a range that names no real commits.
                "delta": {
                    "kind": "worktree",
                    "spec": "HEAD",
                    "commits": [],
                    "paths": ["chapters/kettle.md"],
                },
                "turns": [],
            },
        )
        return record, turn

    with project_scope(Project.from_settings(tmp_path / "book", settings)):
        yield build


def _bank(record, **kwargs):
    return review._collect(
        RUN, "01", TREE, TREE, 0.0, store=record.parent, jailed=False, **kwargs
    )


def test_a_stopped_turn_banks_the_session_it_never_returned(stopped):
    """A continuation needs the session id, and a failed turn has no receipt.

    The id survives only in the event stream, so a driver that read it from
    a successful receipt alone banked none, and left the review unresumable.
    """
    record, _ = stopped()
    out = _bank(record)
    assert out["session_id"] == "th-7"
    assert out["status"] == "quota-stopped"
    (banked,) = review.read_json(record / "run.json")["turns"]
    assert banked["quota_stop"] == "interrupted"
    assert banked["quota_scope"] == "rate_limit_exceeded"
    # The half-written report is still the turn's product.
    assert out["findings"] == 1
    assert review.status(RUN, store=record.parent)["continuable"] == ["01"]


def test_a_refused_turn_is_reported_as_refused_not_interrupted(stopped):
    """A different recovery: nothing ran, so there is nothing to continue."""
    record, _ = stopped(produced=False)
    assert _bank(record)["status"] == "quota-refused"
    assert review.status(RUN, store=record.parent)["continuable"] == []


def test_a_continuation_sends_only_the_notice_and_keeps_the_same_report(stopped):
    """The brief, the delta and the persona are already in the session.

    Sending them again is how a continuation turns back into the restart it
    exists to avoid, and a fresh report would renumber banked findings.
    """
    record, turn = stopped()
    _bank(record)
    out = review._turn(
        RUN, "continue", "", store=record.parent, jailed=False, dry_run=True
    )
    prompt = out["prompt"]
    assert "quota limit" in prompt
    assert "Add the kettle" not in prompt, "the delta must not be sent again"
    assert "original frame" not in prompt
    assert str(turn / "report" / "report.md") in prompt
    assert "do not disturb or renumber existing findings" in prompt
    assert out["argv"][:4] == ["codex", "exec", "resume", "th-7"]
    assert not (record / "turns" / "02").exists()


def test_a_continuation_without_a_session_says_so(stopped):
    record, _ = stopped()
    review.write_json(
        record / "run.json",
        {
            **review.read_json(record / "run.json"),
            "turns": [{"turn": "01", "status": "failed", "session_id": None}],
        },
    )
    with pytest.raises(ValueError, match="no recorded session id to continue"):
        review._turn(
            RUN, "continue", "", store=record.parent, jailed=False, dry_run=True
        )
    assert not (record / "turns" / "02").exists()


@pytest.mark.parametrize(
    "mode, status",
    [("resume", "wrong-session"), ("continue", "wrong-session"), ("fork", "completed")],
)
def test_a_turn_that_lands_in_another_session_is_banked_and_said(
    stopped, capsys, mode, status
):
    """Banked, not raised: by then a foreign session may have written into
    the report, and the operator needs the record. A fork is exempt, since a
    new session is its whole purpose."""
    record, turn = stopped()
    (turn / "events.jsonl").write_text(
        _events(
            {"type": "thread.started", "thread_id": "th-9"},
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "Hi."},
            },
            {"type": "turn.completed", "usage": {}},
        )
    )
    out = _bank(record, mode=mode, expect_session="th-7")
    assert out["status"] == status
    (banked,) = review.read_json(record / "run.json")["turns"]
    assert banked["status"] == status and banked["session_id"] == "th-9"
    said = capsys.readouterr()
    if status == "wrong-session":
        assert "not a continuation" in out["error"]
        assert f"{mode} landed in session th-9, not th-7" in said.err
    else:
        assert out["error"] is None
    assert said.out == ""


# --------------------------------------------------------------------------- #
# pacing and the hand-back
# --------------------------------------------------------------------------- #
class Clock:
    def __init__(self):
        self.now = time.time()

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture
def pace(tmp_path, monkeypatch):
    """The command's pacer, and every other one, reading the test's directory."""
    monkeypatch.setattr(
        pacing, "default_state_dir", lambda harness: tmp_path / "pacing" / harness
    )
    clock = Clock()
    pacer = pacing.Pacer({}, clock=clock, sleep=clock.sleep, probe=lambda: None)
    token = pacing.activate(pacer)
    yield pacer
    pacing.deactivate(token)


def account_at(tmp_path, percent):
    pacing.save(
        tmp_path / "pacing" / "codex",
        "codex",
        pacing.Reading({"five_hour": (percent, time.time() + 3600)}, time.time()),
    )


def test_a_stopped_turn_is_handed_back_with_its_continue_command(stopped, pace):
    record, _ = stopped()
    out = review._after_limit(
        _bank(record), RUN, "run", "", dict(store=record.parent, jailed=False)
    )
    assert out["quota"]["kind"] == "interrupted"
    assert out["quota"]["until"] == 4_000_000_000
    assert out["quota"]["resume"] == f"quirework sop review continue {RUN}"
    shown = review.status(RUN, store=record.parent)["quota"]
    assert shown["kind"] == "interrupted" and shown["turn"] == "01"
    assert shown["next"] == f"quirework sop review continue {RUN}"
    assert "(in " in shown["resets"]


def test_waiting_is_asked_for_and_then_the_turn_is_continued(
    stopped, pace, monkeypatch
):
    record, _ = stopped()
    pace.settings["on_pause"] = "wait"
    taken = []
    monkeypatch.setattr(
        review,
        "_turn",
        lambda name, mode, brief, **kw: (
            taken.append((mode, kw.get("from_turn"))) or {"status": "completed"}
        ),
    )
    out = review._after_limit(
        _bank(record), RUN, "run", "", dict(store=record.parent, jailed=False)
    )
    assert out == {"status": "completed"}
    assert taken == [("continue", "01")]
    assert pace.clock() >= 4_000_000_000 + 120


def test_a_continuation_past_a_pacing_line_launches_nothing(
    stopped, pace, tmp_path, capsys
):
    record, _ = stopped()
    _bank(record)
    account_at(tmp_path, 97)
    argv = ["continue", RUN, "--store", str(record.parent), "--no-jail"]
    assert review.main(argv) == pacing.EXIT_QUOTA
    said = capsys.readouterr().err
    assert "the reviewer's continue was not started" in said
    assert "quirework sop review continue" in said
    assert not (record / "turns" / "02").exists()
    shown = review.status(RUN, store=record.parent)["quota"]
    assert shown["kind"] == "paced"


# --------------------------------------------------------------------------- #
# what a finished turn tells the next gate
# --------------------------------------------------------------------------- #
def _rollout_at(home, session, percent):
    """A Codex rollout, as a reviewer's home keeps it, at ``percent`` of the week."""
    day = home / "sessions" / "2026" / "01" / "01"
    day.mkdir(parents=True, exist_ok=True)
    row = {
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "rate_limits": {
                "limit_id": "codex",
                "primary": {
                    "used_percent": 10.0,
                    "window_minutes": 300,
                    "resets_at": time.time() + 3600,
                },
                "secondary": {
                    "used_percent": percent,
                    "window_minutes": 10080,
                    "resets_at": time.time() + 90 * 3600,
                },
            },
        },
    }
    (day / f"rollout-2026-01-01T00-00-00-{session}.jsonl").write_text(
        json.dumps(row) + "\n"
    )


def test_a_finished_codex_turn_is_what_the_next_gate_reads(
    stopped, pace, tmp_path, monkeypatch
):
    """Pacing has no live probe for Codex: it knows the account only from
    what finished turns reported. A driver that banked a turn without telling
    the pacer let a second review start past the weekly line."""
    record, turn = stopped()
    (turn / "events.jsonl").write_text(
        _events(
            {"type": "thread.started", "thread_id": "th-9"},
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "Done."},
            },
            {"type": "turn.completed", "usage": {}},
        )
    )
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    _rollout_at(tmp_path / "codex-home", "th-9", 97.0)
    assert _bank(record)["status"] == "completed"
    with pytest.raises(pacing.Stop) as held:
        pace.gate("codex", CODEX["model"])
    assert held.value.kind == "paced"


def test_a_stopped_codex_turn_hands_its_rollout_to_the_pacer(
    stopped, pace, tmp_path, monkeypatch
):
    """The stop says why the turn ended; the rollout says where the account
    stands, and only the two together are the reading the next gate needs."""
    record, _ = stopped()
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    _rollout_at(tmp_path / "codex-home", "th-7", 96.0)
    review._after_limit(
        _bank(record), RUN, "run", "", dict(store=record.parent, jailed=False)
    )
    saved = pacing.load(tmp_path / "pacing" / "codex", "codex")
    assert saved.windows["seven_day"][0] == 96.0


def test_a_finished_claude_turn_is_what_the_next_gate_reads(stopped, pace, monkeypatch):
    record, turn = stopped()
    claude = {**CODEX, "harness": "claude"}
    state = review.read_json(record / "run.json")
    review.write_json(record / "run.json", {**state, "config": claude})
    (turn / "events.jsonl").write_text(
        _events(
            {
                "type": "rate_limit_event",
                "rate_limit_info": {
                    "status": "allowed",
                    "unifiedWindows": {
                        "five_hour": {
                            "utilization": 0.97,
                            "resetsAt": time.time() + 3600,
                        }
                    },
                },
            }
        )
    )
    monkeypatch.setattr(
        review,
        "_answer",
        lambda *a, **k: {
            "session_id": "cl-1",
            "model": "demo-model",
            "effort": "high",
            "answer": "Done.",
            "usage": None,
            "native_transcripts": [],
            "sandbox": None,
        },
    )
    monkeypatch.setattr(review.quota, "classify", lambda *a: None)
    monkeypatch.setattr(review.quota, "auth_stop", lambda *a: None)
    assert _bank(record)["status"] == "completed"
    with pytest.raises(pacing.Stop):
        pace.gate("claude", "demo-model")


def test_the_tracked_record_says_whether_the_report_finished(stopped, pace):
    """The tracked record is what a later audit reads coverage from, so it
    keeps whether the reviewer's own report finished and whether the turn
    compacted: a partial report covers less than its range."""
    record, _ = stopped()
    state = review.read_json(record / "run.json")
    review.write_json(record / "run.json", {**state, "persona": {"id": "demo"}})
    _bank(record)
    assignment = review.read_json(review.run_dir_for(RUN) / "_assignment.json")
    (turn,) = assignment["turns"]
    assert turn["report_status"] == "partial"
    assert turn["compaction_observed"] is False
    assert turn["delta"]["paths"] == ["chapters/kettle.md"]

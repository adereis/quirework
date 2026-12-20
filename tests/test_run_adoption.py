"""A prepared record adopts the installed engine, and keeps the one it froze.

A record runs the engine it froze, so a fix the installed Quirework has
made since never reaches it, and a refusal the installed Quirework has
dropped stops it for good. Adopting is the operator's explicit way on.
These tests pin what makes it safe: nothing the record froze changes, the
adoption is a dated entry naming both engines, every later command and
receipt runs under and names the new engine, and a record being run, or
one that fails its own checks, is never moved.
"""

import json
import os

import pytest

from quirework.runs import commands as run_commands
from quirework.runs import engine
from quirework.runs.storage import digest
from quirework.runs.storage import hashes
from quirework.runs.storage import lock
from quirework.runs.storage import process_identity

REASON = "the harness updated itself from 1.2.3 to 1.2.4"


@pytest.fixture
def plan(tmp_path):
    (tmp_path / "scene.md").write_text("A kite caught the fence.\n")
    plan = dict(
        title="Fictitious scene",
        seats=[
            dict(
                id="reader",
                harness="codex",
                model="fixture-model",
                effort="high",
                turns=[
                    dict(
                        id="first",
                        prompt="Read this scene.",
                        materials=[dict(source="scene.md", delivery="text")],
                    )
                ],
            )
        ],
    )
    path = tmp_path / "input.json"
    path.write_text(json.dumps(plan))
    return path


def older(monkeypatch, mark="older"):
    """Freeze engines that differ from the installed one by a comment line.

    A record's engine is a copy of the installed package, so a record
    prepared in a test runs the very engine it would adopt. Marking the copy
    makes it another engine, still runnable, as one frozen by an earlier
    Quirework would be.
    """
    real = engine.freeze_engine

    def freeze(target, project):
        real(target, project)
        source = target / "src/quirework/runs/engine.py"
        source.write_text(source.read_text() + f"\n# frozen by an {mark} engine\n")
        return hashes(target)

    monkeypatch.setattr(engine, "freeze_engine", freeze)
    return real


@pytest.fixture
def record(plan, monkeypatch):
    """A record whose frozen engine is not the installed one."""
    real = older(monkeypatch)
    engine.prepare(plan, plan.parent / "record", resolve=False)
    monkeypatch.setattr(engine, "freeze_engine", real)
    return plan.parent / "record"


def test_adopting_freezes_the_installed_engine_beside_the_old_one(record):
    frozen = {name: digest(record / name) for name in ("plan.json", "plan-digest.json")}
    executor = hashes(record / "executor")
    plan = json.loads((record / "plan.json").read_text())

    result = engine.adopt(record, REASON)

    assert {name: digest(record / name) for name in frozen} == frozen
    assert hashes(record / "executor") == executor == plan["executor_hashes"]
    (entry,) = json.loads((record / "adoptions.json").read_text())["adoptions"]
    assert entry["number"] == result["number"] == 1
    assert entry["reason"] == REASON
    assert entry["at"].endswith("+00:00")
    assert entry["from"] == dict(
        engine="executor",
        version=engine.frozen_version(record / "executor"),
        commit=None,
        modified=None,
        digest=engine.tree_identity(plan["executor_hashes"]),
    )
    adopted = record / "engines" / "1"
    assert entry["to"]["engine"] == "engines/1"
    assert entry["to"]["digest"] == engine.tree_identity(hashes(adopted))
    assert entry["hashes"] == hashes(adopted)
    assert "hashes" not in result
    # The record's own settings, never the operator's current ones.
    assert digest(adopted / "project.json") == digest(record / "executor/project.json")
    assert engine.current_engine(record) == adopted
    engine.Run(record).verify()
    assert not list((record / "engines").glob(".adopt-*"))


def test_every_later_command_runs_and_shows_the_adopted_engine(record, capfd):
    """`inspect` goes through the bootstrap to the record's current engine,
    which is the adopted one, and that engine names the adoption."""
    engine.adopt(record, REASON)
    capfd.readouterr()
    assert run_commands.main(["inspect", str(record)]) == 0
    shown = json.loads(capfd.readouterr().out)["engine"]
    assert shown["current"] == "engines/1"
    assert shown["frozen"]["engine"] == "executor"
    (adoption,) = shown["adoptions"]
    assert adoption["reason"] == REASON and "hashes" not in adoption
    assert run_commands.main(["verify", str(record)]) == 0


def test_a_receipt_names_the_engine_that_wrote_it(record, monkeypatch):
    engine.adopt(record, REASON)
    plan = json.loads((record / "plan.json").read_text())

    def written_from(directory):
        monkeypatch.setattr(
            engine, "__file__", str(record / directory / "src/quirework/runs/engine.py")
        )
        return engine.serving_engine(record)

    adopted = written_from("engines/1")
    assert adopted["engine"] == "engines/1" and adopted["adopted"] == 1
    assert adopted["digest"] == engine.adoptions(record)[0]["to"]["digest"]
    assert written_from("executor") == dict(
        engine="executor",
        version=engine.frozen_version(record / "executor"),
        digest=engine.tree_identity(plan["executor_hashes"]),
    )
    monkeypatch.undo()
    assert engine.serving_engine(record)["engine"] == "installed"


def test_a_second_adoption_follows_the_first(record, monkeypatch):
    engine.adopt(record, REASON)
    older(monkeypatch, mark="unreleased")
    engine.adopt(record, "a second fix the record needs")
    first, second = engine.adoptions(record)
    assert second["from"] == first["to"]
    assert engine.current_engine(record) == record / "engines" / "2"
    engine.Run(record).verify()

    ledger = record / "adoptions.json"
    ledger.write_text(json.dumps(dict(adoptions=[second])))
    with pytest.raises(RuntimeError, match="does not follow"):
        engine.Run(record).verify()


def test_an_adopted_engine_that_changed_stops_the_record(record):
    engine.adopt(record, REASON)
    source = record / "engines/1/src/quirework/runs/engine.py"
    source.write_text(source.read_text() + "\n# edited after adoption\n")
    with pytest.raises(RuntimeError, match="adopted engine engines/1 changed"):
        engine.Run(record).verify()
    with pytest.raises(RuntimeError, match="adopted engine engines/1 changed"):
        engine.frozen_dispatch(record, ["inspect", str(record)])


def unchanged(record):
    """Nothing an adoption would write exists."""
    return not (record / "adoptions.json").exists() and not any(
        (record / "engines").glob("*")
    )


def test_a_seat_another_operator_holds_is_not_moved(record):
    with lock(record / "locks" / "reader.lock"):
        with pytest.raises(engine.Held):
            engine.adopt(record, REASON)
    assert unchanged(record)


def test_a_seat_whose_turn_is_still_running_is_not_moved(record):
    run = engine.Run(record)
    state = run.state("reader")
    state["pending"] = dict(
        turn="first", pid=os.getpid(), process_identity=process_identity(os.getpid())
    )
    run.save("reader", state)
    with pytest.raises(RuntimeError, match="reader has a turn's process still running"):
        engine.adopt(record, REASON)
    assert unchanged(record)


def test_a_record_that_fails_its_checks_is_not_moved(record):
    source = record / "executor/src/quirework/runs/engine.py"
    source.write_text(source.read_text() + "\n# edited\n")
    with pytest.raises(RuntimeError, match="frozen executor changed"):
        engine.adopt(record, REASON)
    assert unchanged(record)


def test_an_older_installed_release_is_not_adopted(record, monkeypatch):
    monkeypatch.setattr(
        engine,
        "installed_revision",
        lambda: dict(version="0.0.1", commit=None, modified=None),
    )
    with pytest.raises(RuntimeError, match="0.0.1 is older than the engine"):
        engine.adopt(record, REASON)
    assert unchanged(record)


def test_adopting_needs_a_reason_and_something_to_adopt(plan):
    engine.prepare(plan, plan.parent / "record", resolve=False)
    record = plan.parent / "record"
    with pytest.raises(ValueError, match="--reason"):
        engine.adopt(record, "  ")
    with pytest.raises(ValueError, match="already runs the installed engine"):
        engine.adopt(record, REASON)
    assert unchanged(record)


def test_adopt_is_never_handed_to_the_engine_it_replaces(record, monkeypatch):
    monkeypatch.setattr(
        engine, "frozen_dispatch", lambda *a: pytest.fail("dispatched to the record")
    )
    assert run_commands.main(["adopt", str(record), "--reason", REASON]) == 0
    assert engine.current_engine(record) == record / "engines" / "1"

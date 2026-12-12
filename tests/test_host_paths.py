"""A seat is not sent to look for a file its jail does not hold.

A jailed seat sees the system trees and what its procedure binds, and
nothing else of the machine. A prompt, brief or note naming a diff in a
scratch directory sends it looking for a file it cannot open: it spends its
turn searching and then answers without the material. The caller's text is
therefore read before any turn, and a host path the seat could not see is
refused by name, with the fix, at no model's cost.
"""

import json

import pytest

from quirework.providers import blind
from quirework.runs import engine
from quirework.sops import review


@pytest.fixture
def scratch(tmp_path):
    """A file on the host, outside anything a seat is given."""
    path = tmp_path / "scratch" / "change.diff"
    path.parent.mkdir()
    path.write_text("-old\n+new\n")
    return path


def test_a_host_file_outside_the_jail_is_named(scratch, tmp_path):
    text = f"Review the change in {scratch}, then say what moved."
    assert blind.unseen(text, ()) == [str(scratch)]
    # Under a root the procedure binds at its own path, it is seen.
    assert blind.unseen(text, [tmp_path / "scratch"]) == []


def test_only_a_real_host_path_outside_the_system_trees_counts(tmp_path):
    text = (
        "Use /usr/bin/env, see https://example.org/a/b and $HOME/x, "
        "read src/quirework/x.py and the /tools/ folder, or A/B."
    )
    assert blind.unseen(text, ()) == []


def test_a_directory_the_jail_mounts_empty_is_there_but_not_its_files(tmp_path):
    held = tmp_path / "held.txt"
    held.write_text("x")
    text = f"Scratch goes in /tmp or ~/, never in {held}."
    assert blind.unseen(text, ()) == [str(held)]


def test_a_directory_above_what_the_seat_sees_is_there_too(tmp_path):
    book = tmp_path / "shelf" / "book"
    book.mkdir(parents=True)
    text = (
        f"Write `// a note` in code; the book is under {tmp_path / 'shelf'}, or /var."
    )
    assert blind.unseen(text, [book]) == []
    assert blind.unseen(text, ()) == [str(tmp_path / "shelf")]


def test_a_home_path_and_a_glob_are_read_as_the_host_would(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "tmp").mkdir(parents=True)
    (home / "tmp" / "one.png").write_bytes(b"\x89PNG")
    (home / "tmp" / "two.png").write_bytes(b"\x89PNG")
    monkeypatch.setenv("HOME", str(home))
    said = "Look at ~/tmp/one.png, and then at every ~/tmp/*.png."
    assert blind.unseen(said, ()) == ["~/tmp/one.png", "~/tmp/*.png"]
    assert blind.unseen(said, [home / "tmp"]) == []


def test_the_roots_are_read_from_the_binds_at_their_own_paths(tmp_path):
    argv = [
        "--ro-bind",
        "/srv/book",
        "/srv/book",
        "--bind",
        str(tmp_path / "report"),
        "/tmp/report",
        "--ro-bind",
        str(tmp_path),
        str(tmp_path),
    ]
    assert blind.seen_roots(argv) == [blind.Path("/srv/book"), tmp_path]


def test_the_refusal_names_each_path_and_the_fix(scratch):
    said = blind.unseen_refusal(
        f"See {scratch}.", (), "the brief", "Quote it in the brief."
    )
    assert said == (
        f"the brief names a host path its seat cannot see inside the jail: "
        f"{scratch}. Quote it in the brief. Nothing was launched."
    )
    assert blind.unseen_refusal("Nothing named.", (), "the brief", "x") is None


def run_plan(tmp_path, prompt):
    book = tmp_path / "book"
    book.mkdir(exist_ok=True)
    (book / "chapter.md").write_text("A fictitious chapter.\n")
    plan = dict(
        title="Fictitious read",
        seats=[
            dict(
                id="reader",
                harness="codex",
                model="fixture-model",
                effort="high",
                policy=dict(tools="write", read_roots=[str(book)]),
                turns=[dict(id="read", prompt=prompt, outputs=["drafts/notes.md"])],
            )
        ],
    )
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    return path, book


def test_a_run_prompt_naming_a_file_outside_its_read_roots_is_refused(
    tmp_path, scratch
):
    path, book = run_plan(tmp_path, f"Read {tmp_path}/book/chapter.md and {scratch}.")
    with pytest.raises(ValueError) as refused:
        engine.prepare(path, tmp_path / "record", resolve=False)
    said = str(refused.value)
    assert said.startswith("seat reader, turn read: the prompt names a host path")
    assert str(scratch) in said and "chapter.md" not in said
    assert "read_roots" in said
    assert not (tmp_path / "record").exists(), "nothing was prepared"


def test_a_run_prompt_naming_only_its_read_roots_prepares(tmp_path):
    path, book = run_plan(tmp_path, f"Read {tmp_path}/book/chapter.md in full.")
    engine.prepare(path, tmp_path / "record", resolve=False)


def test_a_jailed_reviewer_is_not_briefed_with_a_file_outside_the_repository(
    tmp_path, scratch, monkeypatch
):
    repository = tmp_path / "repository"
    (repository / "docs").mkdir(parents=True)
    (repository / "docs" / "guide.md").write_text("A guide.\n")
    monkeypatch.setattr(
        review,
        "repository_binds",
        lambda: ["--ro-bind", str(repository), str(repository)],
    )
    config = {"harness": "codex"}
    inside = f"Check {repository}/docs/guide.md against the delta."
    assert review.brief_refusal(inside, config, jailed=True) is None
    outside = f"The diff is at {scratch}."
    said = review.brief_refusal(outside, config, jailed=True)
    assert said.startswith("the brief names a host path") and str(scratch) in said
    # Unjailed, the reviewer opens host paths as the operator does.
    assert review.brief_refusal(outside, config, jailed=False) is None


def test_a_workshop_assignment_naming_a_file_outside_the_packet_is_refused(
    tmp_path, scratch
):
    from quirework.sops import workshop

    path = tmp_path / "workshop.json"
    path.write_text(
        json.dumps(
            {
                "assignment": f"Rewrite the paragraph in {scratch}.",
                "brief": "A fictitious notebook.",
                "files": [],
                "outputs": [{"path": "drafts/out.md"}],
                "writers": [{"id": "one", "harness": "codex", "model": "m"}],
            }
        )
    )
    with pytest.raises(ValueError, match="the workshop's assignment names a host"):
        workshop.prepare(path, tmp_path / "run", resolve_models=False)
    assert not (tmp_path / "run").exists()

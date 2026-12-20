"""What a range review reads, stated before it runs; a synthetic repository."""

import subprocess
from pathlib import Path

import pytest

from quirework.project import Project, project_scope
from quirework.sops import review


def commit(repo, name):
    (repo / f"{name}.md").write_text(f"A fictional note called {name}.\n")
    for argv in (["add", "."], ["commit", "-qm", f"Add {name}"]):
        subprocess.run(
            ["git", "-C", str(repo), *argv],
            check=True,
            env={
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.invalid",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.invalid",
                "HOME": str(repo),
                "PATH": "/usr/bin:/bin",
            },
        )


def test_a_range_names_its_commits_and_the_base_it_leaves_out(tmp_path):
    repo = tmp_path / "book"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for name in ("first", "second", "third"):
        commit(repo, name)
    with project_scope(Project.from_settings(repo, {})):
        base = review.git("rev-parse", "HEAD~2").strip()
        delta = review.resolve_range("HEAD~2..HEAD")
        lines = review.describe_range(delta)
        # `A..B` excludes `A`: two commits, and the one named first is the base.
        assert lines[0] == "range HEAD~2..HEAD: 2 commit(s)"
        assert [line.split(" ", 3)[-1] for line in lines[1:3]] == [
            "Add third",
            "Add second",
        ]
        assert lines[-1] == f"  base, not reviewed: {base[:9]}"
        assert "base" not in review.resolve_range("HEAD~2...HEAD")


def test_a_review_needs_a_delta():
    for spec in ("", None):
        with pytest.raises(ValueError, match="a review needs a delta"):
            review.resolve_range(spec)


def test_a_ref_that_is_not_a_range_is_refused_before_a_model_is_paid_for():
    with pytest.raises(ValueError, match="not a git range: 'HEAD~2'"):
        review.resolve_range("HEAD~2")


def test_a_range_that_covers_no_commits_is_refused(tmp_path):
    repo = tmp_path / "book"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    commit(repo, "first")
    with (
        project_scope(Project.from_settings(repo, {})),
        pytest.raises(ValueError, match="covers no commits"),
    ):
        review.resolve_range("HEAD..HEAD")


@pytest.mark.parametrize("kind", ["consistency", "procedure"])
def test_the_brief_the_delta_and_the_report_path_reach_the_reviewer(kind):
    delta = {"kind": "range", "spec": "a1..b2", "commits": ["abc1234 Add the kettle"]}
    report = Path("/report/report.md")
    prompt = review.compose("Check the kettle's whistle.", delta, report, kind=kind)
    assert "Check the kettle's whistle." in prompt
    assert "git diff a1..b2" in prompt and "abc1234 Add the kettle" in prompt
    assert str(report) in prompt
    worktree = {"kind": "worktree", "spec": "HEAD", "commits": []}
    prompt = review.compose("Check the tide.", worktree, report, kind=kind)
    assert "Check the tide." in prompt and "uncommitted working tree" in prompt


def _book(tmp_path, *names):
    repo = tmp_path / "book"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for name in names:
        commit(repo, name)
    return repo


def test_a_clean_tree_is_refused_unless_files_are_named(tmp_path):
    """A clean tree has nothing uncommitted to review, so the refusal says
    how to review a file anyway, rather than leaving the operator stuck."""
    repo = _book(tmp_path, "kettle")
    with (
        project_scope(Project.from_settings(repo, {})),
        pytest.raises(ValueError, match="name the files to review with --paths-file"),
    ):
        review.resolve_range("HEAD")


def test_named_files_make_a_clean_tree_reviewable_ignored_ones_included(tmp_path):
    """A draft kept out of history, in an ignored scratch file, is material
    a reviewer can be asked to read before anyone decides on it. The record
    says how git saw each file, so it never implies a diff that was not
    there."""
    repo = _book(tmp_path, "kettle")
    (repo / ".gitignore").write_text("drafts/\n")
    commit(repo, "ignore")
    (repo / "drafts").mkdir()
    (repo / "drafts" / "tide.md").write_text("A draft about the tide.\n")
    with project_scope(Project.from_settings(repo, {})):
        delta = review.resolve_range("HEAD", ["drafts/tide.md", "kettle.md"])
        assert delta["paths"] == ["drafts/tide.md", "kettle.md"]
        assert delta["states"] == {
            "drafts/tide.md": "ignored",
            "kettle.md": "unchanged",
        }
        prompt = review.compose("Read the draft.", delta, Path("/r/report.md"))
    assert "drafts/tide.md (ignored)" in prompt
    assert "kettle.md (unchanged)" in prompt
    assert "uncommitted working tree" not in prompt


def test_a_named_file_the_policy_hides_is_refused(tmp_path):
    """The reviewer would read nothing there, and the record would still say
    the file had been reviewed."""
    repo = _book(tmp_path, "kettle")
    (repo / "notes").mkdir()
    (repo / "notes" / "earlier.md").write_text("An earlier review.\n")
    (repo / "review.toml").write_text('hidden = ["notes"]\n')
    settings = {"sops": {"review_policy": "review.toml"}}
    with (
        project_scope(Project.from_settings(repo, settings)),
        pytest.raises(ValueError, match="hidden from the reviewer"),
    ):
        review.resolve_range("HEAD", ["notes/earlier.md"])


def _commit_at(repo, path, message):
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(f"A line for {message}.\n")
    for argv in (["add", "."], ["commit", "-qm", message]):
        subprocess.run(
            ["git", "-C", str(repo), *argv],
            check=True,
            env={
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.invalid",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.invalid",
                "HOME": str(repo),
                "PATH": "/usr/bin:/bin",
            },
        )


def test_paths_filter_a_range_and_record_what_they_leave_out(tmp_path):
    """Another session's commits can land inside a range. A filter reviews
    only the commits touching the named prefixes, and the record and the
    prompt both name the commits it left out, so nobody reads the review as
    covering them."""
    repo = _book(tmp_path, "start")
    _commit_at(repo, "chapters/kettle.md", "Revise the kettle")
    _commit_at(repo, "tools/build.py", "Add a build script")
    _commit_at(repo, "chapters/tide.md", "Add the tide")
    with project_scope(Project.from_settings(repo, {})):
        delta = review.resolve_range("HEAD~3..HEAD", ["chapters/"])
        assert [c.split(" ", 1)[1] for c in delta["commits"]] == [
            "Add the tide",
            "Revise the kettle",
        ]
        assert [c.split(" ", 1)[1] for c in delta["excluded"]] == ["Add a build script"]
        lines = review.describe_range(delta)
        assert lines[0] == "range HEAD~3..HEAD: 2 commit(s) touching chapters"
        assert any("outside the paths, not reviewed" in x for x in lines)
        assert review.delta_paths(delta) == ["chapters/kettle.md", "chapters/tide.md"]
        prompt = review.compose("Check the chapters.", delta, Path("/r/report.md"))
    assert "git diff HEAD~3..HEAD -- chapters" in prompt
    assert "Add a build script" in prompt.split("not under review", 1)[1]


def test_a_filter_naming_nothing_the_range_changed_is_refused(tmp_path):
    """A mistyped prefix would otherwise review nothing and look clean."""
    repo = _book(tmp_path, "start")
    _commit_at(repo, "chapters/kettle.md", "Revise the kettle")
    with (
        project_scope(Project.from_settings(repo, {})),
        pytest.raises(ValueError, match="names nothing"),
    ):
        review.resolve_range("HEAD~1..HEAD", ["chapter/"])

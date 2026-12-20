"""Which reviewable commits carry no review; a synthetic repository.

The history is fiction: a book of kettles and tides whose review policy
declares its chapters reviewable, and whose tools directory is not.
"""

import json
import subprocess

import pytest

from quirework.project import Project, project_scope
from quirework.sops import review

ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "PATH": "/usr/bin:/bin",
}
TRAILER = "Reviewed-by: demo-model (2026-01-01-review-kettle)"


def _git(repo, *args):
    out = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env={**ENV, "HOME": str(repo)},
    )
    return out.stdout.strip()


def _commit(repo, message, *paths):
    for path in paths:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        with (repo / path).open("a") as out:
            out.write(f"A line for {message!r}.\n")
    _git(repo, "add", *paths)
    _git(repo, "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def history(tmp_path):
    """Four commits: one unreviewed, one reviewed, then tooling, then prose."""
    repo = tmp_path / "book"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "review.toml").write_text('reviewable = ["chapters/"]\n')
    commits = {
        "first": _commit(repo, "Add the kettle", "chapters/kettle.md"),
        "reviewed": _commit(
            repo, f"Revise the kettle\n\n{TRAILER}", "chapters/kettle.md"
        ),
        "tooling": _commit(repo, "Add a build script", "tools/build.py"),
        "prose": _commit(
            repo,
            "Add the tide",
            "chapters/tide.md",
            "chapters/kettle.md",
            "tools/build.py",
        ),
    }
    settings = {"sops": {"review_policy": "review.toml"}}
    with project_scope(Project.from_settings(repo, settings)):
        yield commits


def test_the_audit_starts_from_the_last_reviewed_commit(history):
    """The natural question is what has landed since the last review, so
    that is the default rather than a ref the operator must remember."""
    out = review.audit(by="trailers")
    assert out["range"] == f"{history['reviewed']}..HEAD"
    assert out["commits"] == 2
    assert [row["commit"] for row in out["unreviewed"]] == [history["prose"][:8]]


def test_the_audit_counts_only_reviewable_paths(history):
    """A tooling commit is not unreviewed prose, and a commit touching both
    counts only the files a reviewer of the work would check."""
    (row,) = review.audit(by="trailers")["unreviewed"]
    assert row == {
        "commit": history["prose"][:8],
        "subject": "Add the tide",
        "files": 2,
    }


def test_a_commit_that_carries_the_trailer_is_not_reported(history):
    out = review.audit(f"{history['first']}..HEAD", by="trailers")
    assert out["commits"] == 3
    reported = [row["commit"] for row in out["unreviewed"]]
    assert history["reviewed"][:8] not in reported
    assert reported == [history["prose"][:8]]


def test_a_bare_ref_is_read_as_a_range_to_head(history):
    assert review.audit("HEAD~3", by="trailers")["range"] == "HEAD~3..HEAD"
    spec = f"{history['first']}..{history['tooling']}"
    assert review.audit(spec, by="trailers")["range"] == spec


RECORD = "Review-Record: 2026-01-02-review-tide"


def test_the_record_trailer_marks_a_commit_reviewed(history, tmp_path):
    """Today's trailer names the review's record, and a model is credited
    with Assisted-by beside it; the older Reviewed-by still reads, so the
    history written before the change stays legible."""
    repo = tmp_path / "book"
    newer = _commit(
        repo,
        f"Revise the tide\n\n{RECORD}\nAssisted-by: Demo CLI (demo-model-1)",
        "chapters/tide.md",
    )
    out = review.audit(by="trailers")
    assert out["range"] == f"{newer}..HEAD"
    assert out["commits"] == 0
    since_first = review.audit(f"{history['first']}..HEAD", by="trailers")
    reported = [row["commit"] for row in since_first["unreviewed"]]
    assert newer[:8] not in reported and history["reviewed"][:8] not in reported


# --------------------------------------------------------------------------- #
# coverage read from the review records
# --------------------------------------------------------------------------- #
def _record(repo, run, commits, **turn):
    """A review record as the driver writes it, covering ``commits``."""
    path = repo / "reviews" / run / "_assignment.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "turn": "01",
        "delta": {
            "spec": "x..y",
            "kind": "range",
            "commits": [f"{c} A subject" for c in commits],
        },
        "model": "demo-model-2",
        "selected_model": "demo",
        "status": "completed",
        "report_status": "complete",
        "compaction_observed": False,
        **turn,
    }
    path.write_text(json.dumps({"persona": {}, "turns": [entry]}))


@pytest.fixture
def records(history, tmp_path):
    """The same history, with a records directory and no review yet."""
    repo = tmp_path / "book"
    (repo / "reviews").mkdir()
    settings = {
        "sops": {"review_policy": "review.toml"},
        "runs": {"reviews": "reviews"},
    }
    with project_scope(Project.from_settings(repo, settings)):
        yield repo, history


def test_a_record_covers_exactly_the_commits_it_lists(records):
    """One review of one commit clears that commit and nothing before it,
    which a trailer counted from the last reviewed commit could not say."""
    repo, history = records
    _record(repo, "2026-01-03-review-tide", [history["prose"]])
    out = review.audit(f"{history['first']}..HEAD")
    assert out["by"] == "records"
    # The reviewed commit carries a trailer and no record holds it, so by
    # records it is uncovered: a trailer is not a review.
    assert [row["commit"] for row in out["uncovered"]] == [history["reviewed"][:8]]
    (covered,) = out["covered"]
    assert covered["commit"] == history["prose"][:8]
    assert covered["records"] == [
        {
            "run": "2026-01-03-review-tide",
            "turn": "01",
            "model": "demo-model-2",
            "selected_model": "demo",
        }
    ]


@pytest.mark.parametrize(
    "turn, why",
    [
        ({"report_status": "partial"}, "report says partial"),
        ({"compaction_observed": True}, "compacted"),
        ({"status": "quota-stopped"}, "status quota-stopped"),
    ],
)
def test_an_unfinished_or_compacted_turn_covers_nothing(records, turn, why):
    """A turn that stopped early, compacted or never finished its report is
    named with the reason it did not count, and its commits stay uncovered."""
    repo, history = records
    _record(repo, "2026-01-03-review-tide", [history["prose"]], **turn)
    out = review.audit(f"{history['first']}..HEAD")
    assert history["prose"][:8] in [row["commit"] for row in out["uncovered"]]
    assert out["not_counted"] == [
        {"run": "2026-01-03-review-tide", "turn": "01", "why": [why]}
    ]


def test_an_older_record_counts_with_its_missing_fields_named(records):
    """A record written before the report status and the compaction flag
    were kept says neither; it counts, and says what it could not show."""
    repo, history = records
    _record(repo, "2026-01-03-review-tide", [history["prose"]])
    path = repo / "reviews" / "2026-01-03-review-tide" / "_assignment.json"
    data = json.loads(path.read_text())
    del data["turns"][0]["report_status"], data["turns"][0]["compaction_observed"]
    path.write_text(json.dumps(data))
    (covered,) = review.audit(f"{history['first']}..HEAD")["covered"]
    assert covered["records"][0]["unchecked"] == [
        "report_status",
        "compaction_observed",
    ]


def test_a_cherry_picked_commit_is_covered_through_its_x_line(records):
    """A branch rebuilt after its review keeps the reviewed id in the line
    `git cherry-pick -x` writes, so the rebuilt commit stays covered."""
    repo, history = records
    _record(repo, "2026-01-03-review-tide", ["0123456789abcdef"])
    picked = _commit(
        repo,
        "Revise the tide\n\n(cherry picked from commit 0123456789abcdef)",
        "chapters/tide.md",
    )
    out = review.audit(f"{history['prose']}..HEAD")
    assert [row["commit"] for row in out["covered"]] == [picked[:8]]


def test_without_an_upstream_the_records_reading_asks_for_a_range(records):
    with pytest.raises(ValueError, match="pass --since REF"):
        review.audit()


def test_the_records_reading_needs_a_records_directory(history):
    with pytest.raises(ValueError, match="runs.reviews"):
        review.audit("HEAD~1")

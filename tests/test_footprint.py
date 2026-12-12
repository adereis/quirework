"""Where the work lives, asked once and answered the same for every tool.

A book keeps its spec and marks inside its source; a site keeps them outside
the tree its generator renders. The tools that ask "is this the work?" used
to answer from the source directory alone, which was right for the first and
wrong for the second: a site's spec edits counted as tooling and escaped
review. Every fixture here is fiction.
"""

import json
import os
import subprocess

import pytest

from quirework.manuscript.footprint import footprint
from quirework.project import Project, project_scope
from quirework.provenance import coldread, metrics
from quirework.sops import review
from quirework.text import jargon

SITE = {
    "manuscript": {
        "format": "pages",
        "source": "content",
        "pages": "posts/*/index.md",
        "marks": "specs/{slug}/marks.md",
        "spec": "specs/_site.md",
        "unit_spec": "specs/{slug}/spec.md",
        "noncanonical_roots": ["ideas/"],
    }
}

BOOK = {
    "manuscript": {
        "source": "manuscript",
        "chapters": "manuscript/sections",
        "quarto": "manuscript/_quarto.yml",
        "spec": "manuscript/sections/_spec.md",
        "supplements": [{"path": "companion", "role": "expressions"}],
        "noncanonical_roots": ["scratchpad"],
    }
}


def _site(root):
    post = root / "content" / "posts" / "the-kettle"
    post.mkdir(parents=True)
    (post / "index.md").write_text(
        "+++\ntitle = 'The Kettle'\ndate = 2031-04-02\n+++\n\n"
        "The kettle whistles when the water boils.\n"
    )
    (root / "specs" / "the-kettle").mkdir(parents=True)
    (root / "specs" / "_site.md").write_text("# Site\n")
    return root


def test_a_site_s_spec_and_marks_are_the_work_though_outside_the_source(tmp_path):
    fp = footprint(Project.from_settings(tmp_path, SITE))
    for path in (
        "content/posts/the-kettle/index.md",
        "content/posts/the-kettle/whistle.svg",  # a bundle's figure is the post's
        "specs/the-kettle/marks.md",
        "specs/the-kettle/spec.md",
        "specs/_site.md",
    ):
        assert fp.covers(path), path
    for path in ("layouts/_default/single.html", "hugo.toml", "content/about.md"):
        assert not fp.covers(path), path


def test_working_material_is_writing_but_not_authority(tmp_path):
    fp = footprint(Project.from_settings(tmp_path, SITE))
    assert not fp.covers("ideas/the-kettle/brief.md")
    assert fp.covers("ideas/the-kettle/brief.md", working=True)


def test_a_book_s_footprint_is_its_source_and_supplements(tmp_path):
    fp = footprint(Project.from_settings(tmp_path, BOOK))
    assert fp.covers("manuscript/sections/opening.qmd")
    assert fp.covers("manuscript/sections/_marks/opening.md")
    assert fp.covers("companion/a-kettle-exercise.md")
    assert not fp.covers("tools/build.sh")
    assert fp.covers("scratchpad/draft.md", working=True)


def test_a_project_without_a_manuscript_has_no_footprint(tmp_path):
    fp = footprint(Project.from_settings(tmp_path, {}))
    assert fp.patterns(working=True) == ()
    assert not fp.covers("anything.md")


def test_authorship_counts_a_site_s_spec_edit_as_writing(tmp_path, monkeypatch):
    """The catalog and triage call a session's edits "doc" or "meta". A post's
    spec is the work, wherever the site keeps it."""
    monkeypatch.setattr(coldread, "_repo_relative", lambda fp: fp)
    with project_scope(Project.from_settings(tmp_path, SITE)):
        assert coldread._classify_edit("specs/the-kettle/spec.md") == "doc"
        assert coldread._classify_edit("ideas/the-kettle/brief.md") == "doc"
        assert coldread._classify_edit("scripts/publish.sh") == "meta"


def test_a_declared_document_policy_replaces_the_footprint(tmp_path, monkeypatch):
    (tmp_path / "coldread.toml").write_text('doc_dirs = ["drafts/"]\n')
    settings = {
        **SITE,
        "provenance": {"coldread_policy": "coldread.toml"},
    }
    monkeypatch.setattr(coldread, "_repo_relative", lambda fp: fp)
    with project_scope(Project.from_settings(tmp_path, settings)):
        assert coldread._classify_edit("drafts/kettle.md") == "doc"
        assert coldread._classify_edit("specs/the-kettle/spec.md") == "meta"


def test_a_reviewer_must_see_a_site_s_spec_edit(tmp_path):
    with project_scope(Project.from_settings(tmp_path, SITE)):
        reviewable = review._options().REVIEWABLE
        assert reviewable("specs/the-kettle/spec.md")
        assert reviewable("content/posts/the-kettle/index.md")
        # Working material has no authority, so no reviewer is owed it.
        assert not reviewable("ideas/the-kettle/brief.md")


def test_declared_reviewable_prefixes_still_win(tmp_path):
    (tmp_path / "review.toml").write_text('reviewable = ["essays/"]\n')
    settings = {**SITE, "sops": {"review_policy": "review.toml"}}
    with project_scope(Project.from_settings(tmp_path, settings)):
        reviewable = review._options().REVIEWABLE
        assert reviewable("essays/kettle.md")
        assert not reviewable("specs/the-kettle/spec.md")


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def test_metrics_measure_a_site_without_a_chapters_directory(tmp_path):
    """`manuscript.chapters` is the Quarto layout's key. A site's history and
    word count come from its pages, through the same footprint."""
    root = _site(tmp_path / "site")
    git(root, "init", "-q")
    git(root, "-c", "user.name=Keeper", "-c", "user.email=k@example.org", "add", ".")
    git(
        root,
        "-c",
        "user.name=Keeper",
        "-c",
        "user.email=k@example.org",
        "commit",
        "-qm",
        "The kettle",
    )
    (root / "hugo.toml").write_text("title = 'Kettles'\n")
    git(root, "add", ".")
    git(
        root,
        "-c",
        "user.name=Keeper",
        "-c",
        "user.email=k@example.org",
        "commit",
        "-qm",
        "Configure the site",
    )
    with project_scope(Project.from_settings(root, SITE)):
        assert metrics.git_metrics()["commits_sot"] == 1
        assert metrics.output_metrics()["essay_words"] == 7


def test_the_terminology_check_reads_the_prose_by_default(tmp_path):
    root = _site(tmp_path / "site")
    (root / "terms.toml").write_text('[retired]\n"whistles" = "sings"\n')
    settings = {**SITE, "text": {"terminology": "terms.toml"}}
    with project_scope(Project.from_settings(root, settings)):
        hits = jargon.retired()
    assert [h.term for h in hits] == ["whistles"]


@pytest.mark.parametrize(
    "path, pattern, expected",
    [
        ("content/posts/a/index.md", "content/**/*.md", True),
        ("content/index.md", "content/**/*.md", True),
        ("content/posts/a/index.md", "content/*.md", False),
        ("specs/a/b/marks.md", "specs/**", True),
    ],
)
def test_one_glob_dialect(path, pattern, expected):
    from quirework.core import globs

    assert globs.matches(path, pattern) is expected


def _dated(root, when, message, files=(), gone=(), spec=None, policy=None):
    """Commit at a fixed time, so a session can fall between two commits."""
    for name, text in dict(files).items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    for name in gone:
        (root / name).unlink()
    if spec is not None:
        settings = {**SITE["manuscript"], "spec": spec}
        if policy:
            settings["chapter_policy"] = policy
        lines = [f"{k} = {json.dumps(v)}" for k, v in settings.items() if v is not None]
        (root / "quirework.toml").write_text(
            "schema = 2\n\n[manuscript]\n" + "\n".join(lines) + "\n"
        )
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    for args in (["add", "-A"], ["commit", "-qm", message]):
        subprocess.run(
            ["git", "-C", str(root), "-c", "user.name=Keeper"]
            + ["-c", "user.email=k@example.org", *args],
            check=True,
            capture_output=True,
            env=env,
        )


def _session(path, when, *edited):
    """A Claude Code session that edits ``edited`` and ends at ``when``."""
    rows = [
        {
            "type": "assistant",
            "timestamp": when,
            "message": {
                "content": [
                    {"type": "tool_use", "name": "Edit", "input": {"file_path": fp}}
                ]
            },
        }
        for fp in edited
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


@pytest.fixture
def renamed_spec(tmp_path, monkeypatch):
    """A site whose shared spec a later commit renamed, and a session that
    edited it under its old name between the two commits."""
    monkeypatch.setattr(coldread, "_repo_relative", lambda fp: fp)
    root = _site(tmp_path / "site")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    _dated(root, "2031-04-01T09:00:00Z", "The site", spec="specs/_site.md")
    session = _session(
        tmp_path / "s.jsonl",
        "2031-04-02T10:00:00Z",
        "specs/_site.md",
        "specs/_site.md",
        "scripts/publish.sh",
    )
    (root / "specs" / "_shared.md").write_text("# Site\n")
    _dated(
        root,
        "2031-04-03T09:00:00Z",
        "Rename the shared spec",
        gone=["specs/_site.md"],
        spec="specs/_shared.md",
    )
    return root, session


def test_a_past_edit_keeps_its_kind_when_a_later_commit_renames_the_file(
    renamed_spec,
):
    """The catalog and triage count each session's edits of the work. Judged
    by today's settings alone, the rename turned two edits of the spec into
    tooling, though nothing about the session changed."""
    root, session = renamed_spec
    settings = {"manuscript": {**SITE["manuscript"], "spec": "specs/_shared.md"}}
    with project_scope(Project.from_settings(root, settings)):
        assert coldread._classify_edit("specs/_site.md") == "meta", "today's name"
        assert coldread._edit_targets(session) == (
            2,
            1,
            {"_site.md": 2, "publish.sh": 1},
        )


def test_a_file_split_into_a_directory_was_the_work_if_what_it_became_is(
    renamed_spec, monkeypatch
):
    root, session = renamed_spec
    # A single spec file becoming a list is a move the configuration cannot
    # pair, so the map records both steps, and is followed through them.
    (root / "policy.toml").write_text(
        "[moved_paths]\n"
        '"specs/_site.md" = "specs/_shared.md"\n'
        '"specs/_shared.md" = "specs/shared/"\n'
    )
    split = ["specs/shared/flash.md", "specs/shared/horn.md"]
    _dated(
        root,
        "2031-04-04T09:00:00Z",
        "Give each part a file",
        files={name: "# Part\n" for name in split},
        gone=["specs/_shared.md"],
        spec=split,
        policy="policy.toml",
    )
    settings = {
        "manuscript": {
            **SITE["manuscript"],
            "spec": split,
            "chapter_policy": "policy.toml",
        }
    }
    judged = []
    path = coldread._classify_path
    monkeypatch.setattr(
        coldread,
        "_classify_path",
        lambda rel, options: judged.append(rel) or path(rel, options),
    )
    with project_scope(Project.from_settings(root, settings)):
        assert coldread._edit_targets(session)[:2] == (2, 1)
    assert split[0] in judged, "judged by the files it became"


def test_a_session_no_commit_places_is_judged_by_today_s_names_and_said_once(
    renamed_spec, capsys
):
    root, _ = renamed_spec
    early = _session(
        root.parent / "early.jsonl", "2031-03-01T00:00:00Z", "specs/_shared.md"
    )
    settings = {"manuscript": {**SITE["manuscript"], "spec": "specs/_shared.md"}}
    with project_scope(Project.from_settings(root, settings)):
        assert coldread._edit_targets(early)[:2] == (1, 0)
        assert coldread._edit_targets(early)[:2] == (1, 0)
    said = capsys.readouterr().err
    assert said.count("note: edits are counted by today's paths") == 1
    assert "no commit on HEAD's first-parent line was made by then" in said

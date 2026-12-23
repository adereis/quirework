"""A setting of a removed feature is set aside with a warning, never refused.

The key is spelled right, so read as unknown it would send its owner looking
for a typing mistake. Refused, it would stop a capture nobody is watching, and
the session that capture was saving may have no other copy.
"""

import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from quirework import project as project_module
from quirework import settings
from quirework.cli import main
from quirework.project import (
    REMOVED,
    ConfigurationError,
    Project,
    _named,
    translate_renamed,
)

PATTERNS = [pattern for patterns in REMOVED.values() for pattern in patterns]
KETTLE = "c1a0de00-0000-4000-8000-000000000001"
# Features no release had, so these tests hold whatever one removes.
TIDES = {
    "tide tables": ("publish.tides", "publish.targets.*.tides"),
    "harbor bells": ("sops.bells",),
}


@pytest.fixture(autouse=True)
def warned_of_nothing(monkeypatch):
    monkeypatch.setattr(project_module, "_WARNED", set())


@pytest.fixture
def tides(monkeypatch):
    monkeypatch.setattr(project_module, "REMOVED", TIDES)


def _written(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_a_removed_setting_is_warned_of_once_and_ignored(tmp_path, capsys, tides):
    values = {
        "publish": {
            "tides": {"high": "x", "low": "y"},
            "build": "out",
            "targets": {"book": {"tides": 1}},
        }
    }
    project = Project.from_settings(tmp_path, values)
    said = capsys.readouterr().err
    assert said.count("\n") == 1 and "since release 0.4.1" in said
    assert "publish.tides (tide tables)" in said
    assert "publish.targets.book.tides (tide tables)" in said
    kept = project.describe()["settings"]["publish"]
    assert kept == {"build": "out", "targets": {"book": {}}}
    assert not [key for key in project.origins if "tides" in key]
    assert not settings.unknown(project)
    Project.from_settings(tmp_path, values)
    assert capsys.readouterr().err == "", "said once in a process"


def test_each_file_is_named_with_its_own_leftovers(tmp_path, capsys, tides):
    path = _written(tmp_path / "quirework.toml", "schema = 2\n[publish]\ntides = 1\n")
    local = _written(tmp_path / "quirework.local.toml", "[sops]\nbells = 1\n")
    assert main(["--project", str(path), "config", "check"]) == 0
    out, err = capsys.readouterr()
    assert "Configuration is valid." in out
    first, second = err.splitlines()
    assert first.startswith(f"quirework: warning: {path}: ") and "tides" in first
    assert second.startswith(f"quirework: warning: {local}: ") and "bells" in second
    assert "bells" not in first and "tides" not in second


def test_a_key_that_never_existed_is_still_refused(tmp_path, capsys, tides):
    with pytest.raises(ConfigurationError, match="unknown provenance keys"):
        Project.from_settings(tmp_path, {"provenance": {"tides": "x"}})
    path = _written(tmp_path / "quirework.toml", "schema = 2\n[sops]\nbels = 1\n")
    assert main(["--project", str(path), "config", "check"]) == 1
    assert "sops.bels" in capsys.readouterr().err


def test_a_hook_set_up_before_the_upgrade_still_saves_its_session(
    tmp_path, monkeypatch, capsys, tides
):
    """A machine set up under the release before: leftovers in the project's
    file, a named store under the person's home, and one session ending."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.delenv("QUIREWORK_PROVENANCE_HOME", raising=False)
    home, book, sessions = tmp_path / "home", tmp_path / "book", tmp_path / "claude"
    _written(
        tmp_path / "config" / "quirework" / "config.toml",
        f'[provenance]\nhome = "{home}"\n',
    )
    config = _written(
        book / "quirework.toml",
        'schema = 2\n[provenance]\nenabled = true\nroot = "ledger"\n'
        'store = "harbor"\n[publish]\ntides = "tides"\n[sops]\nbells = "bells"\n'
        f'[providers.claude]\nsessions = "{sessions}"\n',
    )
    (book / ".git").mkdir()
    said = {"type": "user", "cwd": str(book), "message": {"content": "Boil it."}}
    transcript = _written(
        sessions / re.sub(r"[/.]", "-", str(book.resolve())) / f"{KETTLE}.jsonl",
        json.dumps(said) + "\n",
    )

    def run(*args):
        return main(["--project", str(config), *args])

    assert run("provenance", "store", "init") == 0
    payload = {"session_id": KETTLE, "transcript_path": str(transcript)}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    assert not run("provenance", "ingest", "claude", "--hook")
    saved = home / "harbor" / "pending" / "cc-sessions" / f"{KETTLE}.jsonl"
    assert "Boil it." in saved.read_text()
    assert not run("provenance", "store", "verify")
    assert not run("provenance", "store", "status")
    assert not (tmp_path / "data").exists(), "no other home is ever tried"
    assert capsys.readouterr().err.count("warning") == 1


def test_an_earlier_revision_is_read_without_its_removed_settings(tides):
    then = {"manuscript": {"source": "book"}, "publish": {"tides": "tides"}}
    assert translate_renamed(then) == {"manuscript": {"source": "book"}, "publish": {}}


def test_a_star_stands_for_every_name_the_project_chose():
    values = {"targets": {"book": {"old": 1}, "site": {"old": 2, "new": 3}}}
    assert list(_named(values, "targets.*.old")) == [
        "targets.book.old",
        "targets.site.old",
    ]
    assert list(_named(values, "targets.*.gone")) == []


@pytest.mark.parametrize("pattern", PATTERNS)
def test_every_setting_a_release_removed_is_set_aside(tmp_path, capsys, pattern):
    key = pattern.replace("*", "chosen")
    values = "x"
    for part in reversed(key.split(".")):
        values = {part: values}
    project = Project.from_settings(tmp_path, values)
    assert f"{key} (" in capsys.readouterr().err
    assert not list(_named(project.describe()["settings"], key))
    assert not any(
        k == pattern or k.startswith(pattern + ".") for k in settings.SETTINGS
    )


def test_the_guide_saves_what_a_person_wrote_in_an_old_catalog(tmp_path):
    """No procedure file holds an entry's note or its follow-ups, so the guide
    says to save them before the catalog goes. Its script is run as printed."""
    guide = Path(__file__).parents[1] / "docs" / "configuration.md"
    after = guide.read_text(encoding="utf-8").split("## Removed since 0.4.1", 1)[1]
    script = after.split("```python\n", 1)[1].split("```", 1)[0]
    plain = {"note": "", "requires": [], "mechanics": [], "followups": []}
    entries = {
        "tidy": {
            **plain,
            "note": "Mind the whistle.",
            "requires": ["care"],
            "followups": [{"sop": "care", "when": "the kettle is cold"}],
        },
        "care": plain,
    }
    (tmp_path / "catalog.json").write_text(json.dumps({"entries": entries}))
    done = subprocess.run(
        [sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True
    )
    assert done.stdout.splitlines() == [
        "tidy",
        "  note: Mind the whistle.",
        "  requires: ['care']",
        "  followup: care, when the kettle is cold",
        "care",
    ]

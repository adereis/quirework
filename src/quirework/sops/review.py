"""Cross-model editorial reviews; procedure: docs/workflows.md.

A review is a reviewer, a delta and a brief. The reviewer runs *inside* the
repository with the whole instruction stack visible, because a reviewer that
cannot read the project guide, the spec, and the marks cannot check a claim
against what the book holds. That is the opposite of a confined workshop,
whose confinement to a frozen packet is its experiment; here the same
confinement would be a defect, so only `blind.jail_argv`'s **home-blanking** is
reused and none of its packet.

The home-blanking is not incidental. Claude Code's auto-memory is keyed on the
exact working-directory string, under `~/.claude/projects/<slug>/memory/`, and
it holds the operator's own conclusions about this project: closed rulings,
standing "do not re-propose" notes, prior verdicts. A reviewer that loads it
starts from the priors the review exists to be independent of. Blanking `$HOME`
and binding a private `~/.claude` back removes that store and the global
`CLAUDE.md` with it, while the project's own guidance still arrives from the
repository files. `--setting-sources` is a different surface and does not do
this.

The checkout can hold the same kind of material in git-ignored corners: an
operator's scratch notes with rulings in them, or the record of an earlier
review of the same range. `sops.review_policy.hidden` names those paths, and
the jail masks each one after binding the checkout, so the independence the
brief asks for is the jail's to enforce rather than the reviewer's to honour.
The review records directory is always among them when it lies inside the
checkout: no reviewer needs another run's verdicts.

Running unjailed stays available and is the SOP's disclosed fallback rather
than a silent one: `jailed: false` is recorded in the run record and printed,
because the write-up has to say what the reviewer had.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path

from quirework.core import usage as usage_records
from quirework.providers import blind
from quirework.providers import claude_login
from quirework.providers import exits
from quirework.providers import output_ceiling
from quirework.providers import pacing
from quirework.providers import preload
from quirework.sops import personas
from quirework.sops import quotes
from quirework.providers import quota
from quirework.providers import replies
from quirework.providers import models as drivers
from quirework.providers.harness import WEB_TOOLS as harness_web
from quirework.project import current_project
from quirework.runs import feed
from quirework.runs import storage
from quirework.runs.storage import shown

# Records split the way a panel seat's do: the reviewer's own words are
# evidence and are tracked; the runner's log wrapped around them is not.


# Where the reviewer's growing report is bound inside the jail. `/tmp` is
# already a private tmpfs there (blind.BLANKED), so a subdirectory of it is
# namespace-local: nothing is created on the real filesystem and no other
# process shares the path. That is why the repository's "never /tmp" rule does
# not reach in here.
JAILED_REPORT = "/tmp/quirework-review"

RUN_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-review-[a-z0-9][a-z0-9-]*$")
SCOPE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _options():
    """Read policy from the selected project for this operation."""
    from types import SimpleNamespace

    OWN_OUTPUT = (
        current_project()
        .data("sops.review_policy", {})
        .get("own_output", ".quirework/reviews/*")
    )
    FRAME = (
        current_project()
        .data("sops.review_policy", {})
        .get(
            "frame",
            "{preloaded}\n\nReview the supplied material. Report findings with evidence. Put anything noticed outside the delta in a separate section, as a lead rather than a finding.\n\n{brief}\n\n{delta}\n\nWrite the report to {report}.",
        )
    )
    PROCEDURE_FRAME = (
        current_project()
        .data("sops.review_policy", {})
        .get(
            "procedure_frame",
            "{preloaded}\n\nReview the supplied changes and their procedures. Report concrete findings. Put anything noticed outside the delta in a separate section, as a lead rather than a finding.\n\n{brief}\n\n{delta}\n\nWrite the report to {report}.",
        )
    )
    # Declared, `reviewable` is a list of path prefixes. Undeclared, it is the
    # work's footprint without its working roots: the prose, the marks, the
    # spec and the supplements, wherever the format keeps them.
    declared = current_project().data("sops.review_policy", {}).get("reviewable")
    if declared is not None:
        prefixes = tuple(declared)

        def REVIEWABLE(path):
            return path.startswith(prefixes)
    else:
        from quirework.manuscript.footprint import footprint

        REVIEWABLE = footprint(current_project()).covers
    return SimpleNamespace(
        FRAME=FRAME,
        OWN_OUTPUT=OWN_OUTPUT,
        PROCEDURE_FRAME=PROCEDURE_FRAME,
        REVIEWABLE=REVIEWABLE,
    )


def _settings():
    """Resolve paths from the current operation, without import-time state."""
    from types import SimpleNamespace

    ROUNDS = current_project().path("runs.reviews")
    DEFAULT_STORE = current_project().state_root
    return SimpleNamespace(DEFAULT_STORE=DEFAULT_STORE, ROUNDS=ROUNDS)


def _fail(message):
    raise ValueError(message)


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, value):
    """Write a record by rename, never in place.

    `status` reads these records while a turn runs. A file rewritten in place
    is empty and then partial between the truncation and the last write, and
    a reader that lands there finds a record that is not JSON. A rename
    replaces it whole, as every other procedure's records are written.
    """
    storage.write(path, value)


def git(*args, check=True):
    p = subprocess.run(
        ["git", "-C", str(current_project().root), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if check and p.returncode:
        _fail(f"git {' '.join(args)} failed: {p.stderr.strip()[:300]}")
    return p.stdout


# What the driver itself writes into the repository, and therefore the only
# thing the find-only checksum must not count. It is a glob and not this run's
# own directory: two reviews launched together accused each other, because the
# second saw the first's run directory appear and reported a violation neither
# reviewer had committed. The reviewer cannot write here in any case -- the
# jail binds the repository read-only and gives it one writable mount -- so
# excluding the family costs nothing a jailed run was relying on.


def worktree_state():
    """HEAD plus the porcelain status: the find-only checksum, both halves.

    Status alone would miss a reviewer that committed, and HEAD alone would
    miss one that edited. A review changes neither.

    The later verdict separates changes in reviewed files from unrelated
    concurrent activity. This snapshot alone assigns no authorship.
    """
    return {
        "head": git("rev-parse", "HEAD").strip(),
        # No `glob` magic: with it, `*` stops at a path separator and the
        # exclusion drops the directory entry while still reporting every
        # file inside it.
        "status": git(
            "status", "--porcelain", "--", ".", f":(exclude){_options().OWN_OUTPUT}"
        ).rstrip("\n"),
    }


def delta_paths(delta):
    """The files the reviewed delta actually touches.

    A change to one of these DURING the run matters whoever made it: the
    report's `file:line` citations and quotations may then describe a state
    that no longer exists.
    """
    if not delta or delta.get("kind") != "range":
        if delta and delta.get("paths"):
            return delta["paths"]
        return [f for f in git("diff", "--name-only", "HEAD").split() if f]
    limit = ["--", *delta["paths"]] if delta.get("paths") else []
    return [f for f in git("diff", "--name-only", delta["spec"], *limit).split() if f]


def reviewed_hashes(delta):
    return {
        p: hashlib.sha256((current_project().root / p).read_bytes()).hexdigest()
        if (current_project().root / p).is_file()
        else None
        for p in delta_paths(delta)
    }


def _moved_paths(before, after):
    """Paths whose porcelain status differs between the two snapshots."""

    def index(state):
        out = {}
        for line in state["status"].splitlines():
            if len(line) > 3:
                out[line[3:].strip().strip('"')] = line[:2]
        return out

    b, a = index(before), index(after)
    moved = {p for p in set(b) | set(a) if b.get(p) != a.get(p)}
    if before["head"] != after["head"]:
        moved.add("HEAD")
    return sorted(moved)


def _find_only_verdict(moved, in_scope, jailed):
    """Separate "the reviewer wrote" from "the workspace moved".

    The two were conflated and the checksum cried wolf twice: once at its own
    run directory, and then at a concurrent agent's tooling commits. Neither
    was the reviewer, and a jailed reviewer CANNOT be: the jail binds the
    repository read-only and gives it one writable mount outside it. So the
    verdict follows from what the jail guarantees rather than from the mere
    fact of movement.

    What still deserves a loud line, jailed or not, is movement in the files
    under review, because then the report may cite a state that is gone.
    """
    if not moved:
        return {"find_only": True, "workspace": "unchanged", "note": ""}
    if in_scope:
        return {
            # The jail is what settles authorship; staleness is a
            # separate worry and gets the loud line either way.
            "find_only": jailed,
            "workspace": "reviewed-files-moved",
            "note": (
                "the FILES UNDER REVIEW changed during the run, so this "
                "report may cite a state that no longer exists. Re-check "
                "every finding against the current files before acting:"
            ),
        }
    if jailed:
        return {
            "find_only": True,
            "workspace": "concurrent-activity",
            "note": (
                "the workspace moved during the run, outside the reviewed "
                "files. The reviewer was jailed with the repository "
                "read-only, so this was somebody else; no finding is "
                "affected. Moved:"
            ),
        }
    return {
        "find_only": False,
        "workspace": "unjailed-and-moved",
        "note": (
            "FIND-ONLY UNVERIFIABLE -- the workspace moved and this "
            "reviewer was NOT jailed, so it is a candidate author. "
            "Inspect before using this review:"
        ),
    }


def _log(spec, paths=()):
    """`git log --format='%H %s'` over ``spec``, limited to ``paths``."""
    p = subprocess.run(
        ["git", "-C", str(current_project().root), "log", "--format=%H %s", spec]
        + (["--", *paths] if paths else []),
        capture_output=True,
        text=True,
        check=False,
    )
    if p.returncode:
        _fail(f"git cannot resolve {spec!r}: {p.stderr.strip()[:200]}")
    return [line for line in p.stdout.splitlines() if line.strip()]


def _relative(path):
    """A checkout-relative path from a paths file, or a refusal."""
    p = Path(path)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        _fail(f"review path must be relative to the checkout: {path}")
    return p


def _target_files(paths):
    """The named files of a working-tree review, checked one by one.

    Each must be a file inside the checkout, or one that git tracked and the
    tree has since deleted. An ignored file is allowed: a draft a person keeps
    out of history is still material a reviewer can be asked to read. A file
    the review policy hides is refused, since the reviewer would read nothing
    there and the record would claim it had been reviewed.
    """
    root = current_project().root
    hidden = hidden_paths()
    selected = []
    for path in paths:
        p = _relative(path)
        if p.as_posix() in selected:
            _fail(f"duplicate review path: {path}")
        target = root / p
        if (
            target.is_symlink()
            or target.is_dir()
            or not target.resolve().is_relative_to(root.resolve())
        ):
            _fail(f"review target must be a file: {path}")
        if not target.exists() and not git("ls-files", "--", p.as_posix()).strip():
            _fail(f"review target is absent and was not tracked: {path}")
        if any(target.resolve().is_relative_to(h) for h in hidden):
            _fail(
                f"review target is hidden from the reviewer by the review "
                f"policy: {path}"
            )
        selected.append(p.as_posix())
    return selected


def _path_state(path):
    """How git sees one named file: modified, untracked, ignored or unchanged."""
    line = git("status", "--porcelain", "--ignored", "--", path).splitlines()
    code = line[0][:2] if line else ""
    if code == "!!":
        return "ignored"
    if code == "??":
        return "untracked"
    return "modified" if code.strip() else "unchanged"


def resolve_range(spec, paths=None):
    """Validate the delta and return it with the commits it actually covers.

    ``paths`` narrows the delta. For the working tree (``HEAD``) they are the
    files to review, read in full whatever git thinks of them, so a named
    file makes a review possible on a clean tree. For a range they are path
    prefixes: only the commits touching them are reviewed, and the range's
    other commits are recorded as left out.
    """
    if spec in ("", None):
        _fail(
            "a review needs a delta: pass --range A..B, or --range HEAD for the "
            "working tree"
        )
    paths = [p.strip() for p in paths or [] if p.strip()]
    if spec == "HEAD":
        delta = {"spec": "HEAD", "kind": "worktree", "commits": []}
        if paths:
            delta["paths"] = _target_files(paths)
            delta["states"] = {p: _path_state(p) for p in delta["paths"]}
        elif not git("status", "--porcelain").strip():
            _fail(
                "--range HEAD means the uncommitted working tree, and it is "
                "clean; name the files to review with --paths-file"
            )
        return delta
    if ".." not in spec:
        _fail(f"not a git range: {spec!r} (expected A..B)")
    every = _log(spec)
    if not every:
        _fail(f"{spec!r} covers no commits; there is nothing to review")
    delta = {"spec": spec, "kind": "range", "commits": every}
    if paths:
        prefixes = []
        for path in paths:
            p = _relative(path).as_posix()
            if p in prefixes:
                _fail(f"duplicate review path: {path}")
            if not git("diff", "--name-only", spec, "--", p).strip():
                _fail(f"review path {path} names nothing {spec!r} changed")
            prefixes.append(p)
        kept = _log(spec, prefixes)
        if not kept:
            _fail(f"no commit in {spec!r} touches the review paths")
        delta["paths"] = prefixes
        delta["commits"] = kept
        delta["excluded"] = [c for c in every if c not in kept]
    # `A..B` excludes `A`, so the commit a person names first is the one
    # review does not read. Recording it lets the run say so up front. A
    # three-dot range has no single base, so none is claimed for it.
    left = spec.split("..", 1)[0]
    if "..." not in spec:
        base = git("rev-parse", "--verify", f"{left or 'HEAD'}^{{commit}}").strip()
        if base:
            delta["base"] = base
    return delta


def _kept_paths(name, store, spec):
    """The paths a run opened with, when a resume names a delta of their kind.

    A run's paths are part of what it reviews, so a resume keeps them: the
    same named files for a working-tree review, the same filter for a range.
    """
    path = store_dir_for(name, store) / "run.json"
    prior = read_json(path).get("delta", {}) if path.exists() else {}
    kind = "worktree" if spec == "HEAD" else "range"
    return prior.get("paths") if prior.get("kind") == kind else None


def describe_range(delta):
    """The lines that show an operator what a range review will read."""
    if delta.get("kind") != "range":
        return []
    lines = [f"range {delta['spec']}: {len(delta['commits'])} commit(s)"]
    if delta.get("paths"):
        lines[0] += f" touching {', '.join(delta['paths'])}"
    for line in delta["commits"]:
        sha, _, subject = line.partition(" ")
        lines.append(f"  {sha[:9]} {subject}")
    for line in delta.get("excluded", []):
        sha, _, subject = line.partition(" ")
        lines.append(f"  outside the paths, not reviewed: {sha[:9]} {subject}")
    if delta.get("base"):
        lines.append(f"  base, not reviewed: {delta['base'][:9]}")
    return lines


# The frame is what every review carries; the brief names the range and any
# necessary working-tree context. Commit bodies carry the reasoning.
# The frame does not restate the SOP's rules, because
# the reviewer can read the SOP: it is in the repository the reviewer is
# standing in, and one owner for a rule beats a copy that drifts.


DELTA_RANGE = """\
The commits in `git log {spec}` and their net diff, `git diff {spec}`:

{commits}
"""

DELTA_WORKTREE = """\
The uncommitted working tree: `git status` and `git diff`, plus any staged
change in `git diff --cached`. Nothing is committed yet.
"""

DELTA_RANGE_PATHS = """\
The commits in `git log {spec} -- {pathspec}` and their net diff over those
paths, `git diff {spec} -- {pathspec}`:

{commits}
"""

DELTA_EXCLUDED = """\
The range also holds these commits, which touch none of those paths. They
are not under review:

{commits}
"""

DELTA_MATERIAL = """\
The named files below, each read in full. A file git ignores or does not
track shows in no diff, so read it as it stands in the checkout. Beside
each file, how git sees it now.
"""


def compose(
    brief_text, delta, report_path, *, persona=None, kind="consistency", harness=None
):
    """The prompt a reviewer receives: the frame, filled in, and its persona.

    A frame may name `{preloaded}`, which says what ``harness`` already put in
    the reviewer's context before the prompt (`preload.sentence`), so the
    frame never has to ask for a file the harness loaded, nor assume one it
    did not.
    """
    if delta["kind"] == "range":
        listed = "\n".join("  " + c for c in delta["commits"])
        if delta.get("paths"):
            block = DELTA_RANGE_PATHS.format(
                spec=delta["spec"],
                pathspec=" ".join(delta["paths"]),
                commits=listed,
            )
            if delta.get("excluded"):
                block += "\n" + DELTA_EXCLUDED.format(
                    commits="\n".join("  " + c for c in delta["excluded"])
                )
        else:
            block = DELTA_RANGE.format(spec=delta["spec"], commits=listed)
    elif delta.get("paths") and delta.get("states"):
        block = DELTA_MATERIAL + "\n".join(
            f"  {p} ({delta['states'][p]})" for p in delta["paths"]
        )
        block += "\n\nReview only these target paths and their necessary dependencies."
    else:
        block = DELTA_WORKTREE
        if delta.get("paths"):
            block += (
                "\n\nReview only these target paths and their necessary dependencies.\n"
            )
            block += "New untracked files are part of the review; read them in full.\n"
            block += "\n".join("  " + p for p in delta["paths"])
    if kind not in ("consistency", "procedure"):
        _fail("review kind must be consistency or procedure")
    text = (
        _options().PROCEDURE_FRAME if kind == "procedure" else _options().FRAME
    ).format(
        root=current_project().root,
        delta=block.rstrip(),
        report=report_path,
        brief=brief_text.strip(),
        preloaded=preload.sentence(harness, current_project().root),
    )
    return personas.compose(text, persona) if persona else text


def run_dir_for(name):
    return _settings().ROUNDS / name


def store_dir_for(name, store=None):
    return Path(store or _settings().DEFAULT_STORE) / name


def resolve_run(name, store=None):
    """Accept a full run directory name or a unique scope token."""
    if RUN_NAME.match(name):
        run = run_dir_for(name)
        if not run.is_dir():
            _fail(f"no such review run: {run}")
        return name
    if not SCOPE.match(name):
        _fail(f"not a run name or scope token: {name!r}")
    hits = sorted(
        p.name for p in _settings().ROUNDS.glob(f"*-review-{name}") if p.is_dir()
    )
    if not hits:
        _fail(f"no review run with scope {name!r} under {_settings().ROUNDS}")
    if len(hits) > 1:
        _fail(
            f"scope {name!r} matches {len(hits)} runs: {', '.join(hits)}; "
            "name the run directory"
        )
    return hits[0]


def codex_sandbox(jailed):
    """The sandbox a codex reviewer runs its own commands and edits under.

    Jailed, none: the jail is the sandbox. It binds the repository
    read-only and the report directory writable, and codex's own
    `workspace-write` cannot start inside it. In Codex 0.160.1 that sandbox
    masks protected directories such as `.git`, `.agents` and `.aws` in
    every writable root, a missing one needs a mount point created for it,
    and the jail's read-only checkout refuses the file. Every shell command
    and every file write then failed, the report included, and the turn
    still completed with nothing reviewed. `danger-full-access` leaves confinement to the jail, which is
    where a Claude reviewer's has always been. A shell reaches the same
    network either way, the one the jail leaves open for the provider.

    Unjailed, `workspace-write`, never `read-only`: read-only refuses the
    report too, which costs the reviewer the write-as-you-go protection and
    leaves a killed turn with nothing. `command` adds the report directory
    as a writable root, since it lies in the record store outside the
    checkout and outside temp, the only places this sandbox lets codex write.
    """
    return "danger-full-access" if jailed else "workspace-write"


# A review is contextual, never a blind read: it has the whole repository,
# and nothing it might find on the web is a first impression to protect. So
# a new run gets the harness's web search and page fetch unless it asks for
# `--no-web`, and a reviewer that wants context, or a source checked, can
# look it up. agy holds its web tools under any flags, so a closed web is
# told to it in the prompt and its stream is read afterwards (`_answer`).
NO_WEB = (
    "\n\nUse no web search or page fetch. Work only with the repository and "
    "the material named above.\n"
)


def web_open(config):
    """Whether a review's web is open: on unless its run closed it."""
    return config.get("web", True)


def command(config, mode, session_id, report_dir, *, jailed=True):
    """Return argv and stdin bytes for a review turn.

    The prompt never passes through a shell, and never through argv either:
    every harness takes it on stdin, so a brief carrying quotes, backticks or
    a diff cannot be reinterpreted on the way in.
    """
    harness, model, effort = (config[k] for k in ("harness", "model", "effort"))
    # A resumed session names the version it began on; see `_turn`.
    model = config.get("model_pinned") or model
    research = web_open(config)
    if mode == "fork" and harness == "agy":
        _fail("agy exposes no native fork; resume the session or start a new run")
    if mode in ("resume", "fork") and not session_id:
        _fail(f"a {mode} needs a session id")
    if harness == "codex":
        head = {
            "run": ["exec"],
            "resume": ["exec", "resume", session_id],
            "fork": ["exec", "fork", session_id],
        }[mode]
        sandbox = codex_sandbox(jailed)
        args = [
            "codex",
            *head,
            "--ignore-user-config",
            "--ignore-rules",
            "-m",
            model,
            "-c",
            f'model_reasoning_effort="{effort}"',
            "-c",
            'personality="none"',
            "-c",
            'model_verbosity="high"',
            "-c",
            'web_search="live"' if research else 'web_search="disabled"',
            "-c",
            "features.multi_agent=false",
            *blind.CODEX_SEAT,
            # The whole window, and no compaction. Shared with the workshop so
            # the two launchers cannot drift from providers/harness.py again: this
            # module built its own argv and omitted both, so every review ran
            # at the model's session default and could compact. The resume
            # inherits the prior transcript, so it compacts first.
            *drivers.window_flags(config),
            # NOT project_doc_max_bytes=0. The workshop zeroes it to keep the
            # instruction stack out of a blind writer; a reviewer needs it,
            # and needs it whole. Codex's own limit is 32 KiB of the joined
            # guides, cut mid-word without a word to the seat, so a run sizes
            # the limit to the chain when it opens (`preload.codex_doc_bytes`).
            # A record from before that carries none and keeps Codex's.
            *(
                ["-c", f"project_doc_max_bytes={config['codex_doc_bytes']}"]
                if config.get("codex_doc_bytes")
                else []
            ),
            # The sandbox travels as config as well as `-s`, because a resume
            # refuses `-s` and `--add-dir` alike; see `codex_sandbox`.
            "-c",
            f'sandbox_mode="{sandbox}"',
            *(
                []
                if jailed
                else [
                    "-c",
                    "sandbox_workspace_write.writable_roots="
                    + json.dumps([str(report_dir)]),
                ]
            ),
            "--skip-git-repo-check",
            "--json",
            "-",
        ]
        if mode == "run":
            args.insert(args.index("--json"), "-s")
            args.insert(args.index("--json"), sandbox)
        return args, None
    if harness == "claude":
        settings = json.loads(blind.BLIND_SETTINGS[1])
        # Keep project guidance, but leave lifecycle side effects to the
        # driver. The repository's SessionEnd capture hook otherwise tries
        # to write into the read-only checkout after a successful review.
        settings["disableAllHooks"] = True
        tools = "Bash,Read,Glob,Grep,Write" + (
            ",WebSearch,WebFetch" if research else ""
        )
        args = [
            "claude",
            "--model",
            model,
            "--effort",
            effort,
            # Bash is load-bearing: the delta is a git range and the reviewer
            # reads it with git. Write is scoped by the jail to the report dir.
            "--tools",
            tools,
            "--allowedTools",
            tools,
            "--disable-slash-commands",
            "--dangerously-skip-permissions",
            *drivers.window_flags(config),
            "--settings",
            json.dumps(settings),
            *blind.NO_MCP,
            # A resume lands in the session the private home already holds, so
            # the reviewer keeps its reading, its reasoning and the report it
            # was part-way through. `chapter_experiment` has driven this flag
            # against a private Claude home since the forked-chapter runs, and
            # `_collect` below checks the returned session id against the one
            # asked for, which is what turns "the flag exists" into a receipt.
            *(
                quota.resume_argv("claude", session_id)
                if mode in ("resume", "fork")
                else []
            ),
            *(["--fork-session"] if mode == "fork" else []),
            # Deliberately NO --setting-sources: the project's own CLAUDE.md and
            # AGENTS.md are exactly what this reviewer is supposed to have. The
            # operator's memory is kept out by the private home, not by this.
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
        ]
        return args, None
    if harness == "agy":
        return [
            "agy",
            "--model",
            model,
            "--effort",
            effort,
            "--disable-slash-commands",
            "--dangerously-skip-permissions",
            *(quota.resume_argv("agy", session_id) if mode == "resume" else []),
            "--output-format",
            "stream-json",
            "--print-timeout",
            "60m",
        ], None
    _fail(f"unknown harness: {harness}")


def canary(config, label, *, jailed=True):
    """Prove a reviewer's flags on the installed runner (``canary``).

    A reviewer is a contextual audit, not a blind seat: it stands in the
    repository and is meant to read it and its guidance. What it may never
    hold is the operator's connected services or Codex's injected
    personality, nor the web where its run closed it (agy's is audited
    instead), and that is what its canary proves, under this module's own
    command with the canary's prompt, model and effort.

    ``jailed`` builds the command the reviewer will actually run, since a
    jailed and an unjailed codex reviewer ask for different sandboxes. The
    canary cannot stand where the reviewer stands, in a read-only checkout,
    so it cannot see whether the runner's own sandbox starts there; that is
    why a jailed reviewer runs none (``codex_sandbox``).
    """
    from quirework.providers import canary as canaries

    harness = config["harness"]

    def build(prompt, model, workdir, session):
        twin = {
            "harness": harness,
            "model": model,
            "effort": canaries.EFFORT,
            "max_context_window": canaries.WINDOW,
            "web": web_open(config),
            "codex_doc_bytes": config.get("codex_doc_bytes"),
        }
        args, _ = command(twin, "run", None, workdir, jailed=jailed)
        return canaries.Twin(args, prompt.encode())

    contract = canaries.Contract(
        tree=True, context=True, web=web_open(config), web_audited=harness == "agy"
    )
    return canaries.require(label, harness, build, contract)


def launch_context(
    config, record, report_dir, *, jailed=True, probe=False, bus=None, canary=None
):
    """Environment and jail for a reviewer standing in the repository.

    Returns ``(argv_prefix, env, private, report_path)``. ``report_path`` is
    where the reviewer is told to write, which differs inside the jail because
    the real path is bound to a fixed mount point there.

    ``probe=True`` builds the same jail for inspection without reading
    credentials. It still creates the private runner home, because that is
    where ``jail_argv`` puts it and a later real run wants the same one.
    """
    harness = config["harness"]
    allowed = (
        "PATH",
        "LANG",
        "LC_ALL",
        "TERM",
        "COLORTERM",
        "TZ",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    )
    env = {k: os.environ[k] for k in allowed if k in os.environ}
    env.update(
        HOME=str(Path.home()),
        USER=os.environ.get("USER", ""),
        DISABLE_AUTOUPDATER="1",
        DISABLE_COMPACT="1",
    )
    env.update(drivers.compaction_env(harness))
    if harness == "claude":
        # The ceiling frozen into the review when it was prepared; one
        # prepared before reviews carried it runs at the CLI's default.
        output_ceiling.apply(env, config.get("output_ceiling"))
    if not jailed:
        if harness == "claude":
            # Say it plainly rather than letting the record imply otherwise.
            print(
                "review: unjailed Claude reviewer carries the operator's "
                "MEMORY.md and the global CLAUDE.md; recorded as jailed=false",
                file=sys.stderr,
            )
        return [], env, None, report_dir

    if error := blind.backend_error():
        raise RuntimeError(error)
    _, missing = blind.runner_binds([harness])
    if missing:
        raise RuntimeError("missing harness prerequisites: " + "; ".join(missing))
    if harness == "claude" and not probe:
        # The access token alone, with LAUNCH_MARGIN of life left, so the host
        # does not renew the login out from under the reviewer (``claude_login``).
        env["CLAUDE_CODE_OAUTH_TOKEN"], _ = claude_login.host_login()

    # The private homes hang off the RUN's record directory, never a turn's:
    # `codex exec resume` looks for the session under ~/.codex/sessions, so a
    # per-turn state root would hand turn two an empty home and lose the very
    # session it was asked to resume.
    private = blind.state_root(record) / harness
    jail = blind.jail_argv(
        record,
        runners=[harness],
        bind_credentials=harness != "claude",
        expose_run_dir=False,
        bus=bus,
        # A probe builds the jail to show it, and starts nothing inside it.
        canary=blind.PROBE if probe else canary,
    )
    if harness == "claude":
        runtime = private / "runtime-config.json"
        if not runtime.exists():
            runtime.write_text(
                json.dumps({"hasCompletedOnboarding": True, "theme": "dark"}) + "\n"
            )
        jail += ["--bind", str(runtime), str(Path.home() / ".claude.json")]
    # The repository, read-only, at its real path: the reviewer's own quoted
    # `file:line` citations have to be the operator's paths. Then the report
    # directory, writable, at the one place the reviewer may write. Both go
    # after jail_argv's own binds, and the chdir last, because bwrap applies
    # operations in sequence and the working directory is the repository, not
    # the record.
    jail += repository_binds()
    jail += provenance_binds(config)
    jail += ["--bind", str(report_dir), JAILED_REPORT]
    jail += [
        "--chdir",
        str(current_project().root),
        "--setenv",
        "PWD",
        str(current_project().root),
    ]
    return jail, env, private, Path(JAILED_REPORT)


def git_dirs():
    """The repository's git directories that lie outside the checkout.

    In an ordinary checkout `.git` is inside the root, and binding the root
    carries it. A linked worktree's `.git` is a *file* naming
    `<main>/.git/worktrees/<name>`, which names the shared `<main>/.git` in
    turn, and neither is under the worktree. A jail that bound only the root
    handed the reviewer a checkout whose history did not exist: no log, no
    commit bodies, no diff, so a delta review became a read of final text,
    and a worktree is the ordinary way to run a review beside ongoing work.
    Git is asked rather than `.git` parsed, which also covers
    `--separate-git-dir` and submodules. A directory nested in another is
    carried by the outer one, so the worktree's own directory collapses into
    the shared one and one bind serves both.
    """
    root = Path(current_project().root).resolve()
    listed = git(
        "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"
    ).split("\n")
    found = []
    for line in filter(None, (x.strip() for x in listed)):
        path = Path(line).resolve()
        if path == root or root in path.parents:
            continue
        if any(path == d or d in path.parents for d in found):
            continue
        found = [d for d in found if path not in d.parents] + [path]
    return found


def hidden_paths():
    """The checkout paths a reviewer must not read, as they exist now.

    Globs from `sops.review_policy.hidden`, relative to the checkout, plus the
    review records directory when it lies inside the checkout. A path inside
    another hidden one is covered by it and dropped. A symlink is refused: a
    mask over the link would leave its target in view.
    """
    root = current_project().root
    patterns = list(current_project().data("sops.review_policy", {}).get("hidden", []))
    found = []
    for pattern in patterns:
        if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
            _fail(f"review_policy.hidden must name checkout paths: {pattern!r}")
        found += sorted(root.glob(pattern))
    if current_project().get("runs.reviews") is not None:
        rounds = _settings().ROUNDS
        if rounds.is_dir() and rounds.resolve().is_relative_to(root):
            found.append(rounds)
    paths = []
    for path in found:
        if path.is_symlink():
            _fail(f"review_policy.hidden: {path} is a symlink; hide its target")
        path = path.resolve()
        if path == root or not path.is_relative_to(root):
            _fail(f"review_policy.hidden must name paths inside the checkout: {path}")
        if path not in paths:
            paths.append(path)
    return [p for p in paths if not any(p != q and p.is_relative_to(q) for q in paths)]


def repository_binds():
    """The repository and its history, read-only, at their real paths.

    The shared git directory holds every branch's refs and the other
    worktrees' bookkeeping as well as this one's. A reviewer in an ordinary
    checkout already sees all of that through `.git`, so a worktree's
    reviewer gains nothing a clone's would not have, and read-only keeps the
    find-only guarantee: it can read history, never write a ref or an index.
    """
    root = str(current_project().root)
    argv = ["--ro-bind", root, root]
    for path in git_dirs():
        argv += ["--ro-bind", str(path), str(path)]
    # After the checkout, so each mask lands on top of what it hides: an empty
    # tmpfs over a directory, the null device over a file.
    for path in hidden_paths():
        argv += (
            ["--tmpfs", str(path)]
            if path.is_dir()
            else ["--ro-bind", "/dev/null", str(path)]
        )
    return argv


def provenance_store():
    """This project's provenance store, as a run that binds it records it.

    Resolved once, when the run opens, and kept in its config, so every later
    turn binds the store the first one did. ``open_store`` refuses a store that
    is missing or belongs to another project, which is the check a reviewer
    would otherwise fail inside the jail after the model was paid for.

    A store named by ``provenance.store`` is found under the provenance home,
    and inside the jail ``$HOME`` and the per-user file that names that home
    are gone. The record therefore carries the home as well, and the jail sets
    ``$QUIREWORK_PROVENANCE_HOME`` to it, which only points at the store
    already bound: the other stores under the same home stay out of view. A
    store named by ``provenance.store_dir`` is found from the project's own
    configuration and needs nothing set.
    """
    from quirework.provenance import store as provenance

    try:
        opened = provenance.open_store()
    except ValueError as exc:
        _fail(f"--provenance: {exc}")
    root = Path(opened.root).resolve()
    bound = {"store": str(root)}
    if current_project().get("provenance.store_dir") is None:
        name = current_project().get("provenance.store")
        if root.name != name:
            _fail(
                f"--provenance: the store {name!r} resolves to {root}, through a "
                "link, so a jail that named its home could not find it there"
            )
        bound["home"] = str(root.parent)
    project_root = Path(current_project().root).resolve()
    if root.is_relative_to(project_root):
        for path in hidden_paths():
            if root.is_relative_to(path):
                _fail(
                    f"--provenance: the store lies inside {_shown(path)}, which "
                    "review_policy.hidden keeps from the reviewer"
                )
    return bound


def brief_refusal(brief_text, config, jailed):
    """Why a brief cannot go to a jailed reviewer, or ``None``.

    A reviewer sees the repository, its history and the provenance store when
    asked for, and none of the operator's other files. A brief naming a diff
    in a scratch directory sends it looking for a file that is not there.
    """
    # The repository's binds ask git, so they are read only for a brief that
    # names a host file outside the system trees at all.
    if not jailed or not blind.unseen(brief_text or "", ()):
        return None
    return blind.unseen_refusal(
        brief_text or "",
        blind.seen_roots(repository_binds() + provenance_binds(config)),
        "the brief",
        "The reviewer sees the repository, its history and the delta; put what "
        "it needs in the repository, or quote it in the brief.",
    )


def provenance_binds(config):
    """The run's provenance store, read-only, when the run asked for it.

    After the repository's binds and masks, so a later bind wins and nothing
    the reviewer may write can shadow it. Read-only is what keeps a reviewer
    find-only here too: it can read every session the store holds, and accept,
    reject or remove none.
    """
    bound = (config or {}).get("provenance")
    if not bound:
        return []
    from quirework.provenance.store import IDENTITY

    root = Path(bound["store"])
    if not (root / IDENTITY).is_file():
        _fail(
            f"the provenance store this run binds is gone: {root} holds no "
            f"{IDENTITY}. Nothing was launched."
        )
    argv = ["--ro-bind", str(root), str(root)]
    if bound.get("home"):
        argv += ["--setenv", "QUIREWORK_PROVENANCE_HOME", bound["home"]]
    return argv


def preflight(delta, record, env, config=None):
    """Prove, inside a jail built like the reviewer's, that git reads the delta.

    Run before a model is paid for, because the failure it catches is quiet:
    a reviewer that cannot run `git log` does not stop, it reviews what it
    can see and says so in a line the operator may not read until the run is
    over. The jail here carries no runner, so it needs no credentials and
    creates nothing, which lets `review prompt` run it too; its repository
    binds are the reviewer's own, from the same function, so passing here
    means the reviewer can read the same commits. A range must list exactly
    the commits the host listed; a working-tree review must see the host's
    HEAD.
    """
    root = str(current_project().root)
    jail = blind.jail_argv(record, expose_run_dir=False) + repository_binds()
    jail += provenance_binds(config)
    jail += ["--chdir", root]
    if delta.get("kind") == "range":
        probe = ["git", "--no-optional-locks", "log", "--format=%H", delta["spec"]]
        if delta.get("paths"):
            probe += ["--", *delta["paths"]]
        expected = [c.split(" ", 1)[0] for c in delta["commits"]]
    else:
        probe = ["git", "--no-optional-locks", "rev-parse", "HEAD"]
        expected = [git("rev-parse", "HEAD").strip()]
    try:
        p = subprocess.run(
            jail + probe,
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _fail(f"the review jail's git preflight could not run: {exc}")
    seen = p.stdout.split()
    if p.returncode or seen != expected:
        why = (
            p.stderr.strip()[:300]
            if p.returncode
            else f"it read {len(seen)} commit(s) where the host reads {len(expected)}"
        )
        _fail(
            "inside the review jail, git cannot read the delta: "
            f"{why}. A reviewer launched now would see the final text but "
            "not the history it was asked to review. Nothing was launched; "
            "--no-jail runs outside the jail and is recorded as jailed=false."
        )
    hidden = hidden_paths()
    if hidden:
        # The masks are proved the same way: from inside, before a model is
        # paid for. A directory must list nothing, a file must hold nothing.
        dirs = [str(h) for h in hidden if h.is_dir()]
        files = [str(h) for h in hidden if not h.is_dir()]
        leaks = []
        for probe in (
            ["find", *dirs, "-mindepth", "1", "-print", "-quit"] if dirs else None,
            ["find", *files, "-maxdepth", "0", "-size", "+0c"] if files else None,
        ):
            if probe is None:
                continue
            p = subprocess.run(
                jail + probe, capture_output=True, text=True, timeout=120, env=env
            )
            if p.returncode:
                _fail(f"the review jail's hidden-path check failed: {p.stderr[:300]}")
            leaks += p.stdout.split()
        if leaks:
            _fail(
                f"inside the review jail, a hidden path is still readable: "
                f"{leaks[0]}. Nothing was launched."
            )
    bound = (config or {}).get("provenance")
    if bound:
        # The store is proved by its identity: the file that ties it to this
        # project's ledger reads inside the jail exactly as it reads here.
        from quirework.provenance.store import IDENTITY

        identity = Path(bound["store"]) / IDENTITY
        p = subprocess.run(
            jail + ["cat", str(identity)],
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            check=False,
        )
        if p.returncode or p.stdout != identity.read_text(encoding="utf-8"):
            _fail(
                "inside the review jail, the provenance store does not read as "
                f"it does here: {(p.stderr.strip() or 'its identity differs')[:300]}. "
                "Nothing was launched."
            )
    return {
        "git_dirs": [str(d) for d in git_dirs()],
        "commits_readable": len(seen) if delta.get("kind") == "range" else None,
        "hidden": [_shown(h) for h in hidden],
        "provenance": bound["store"] if bound else None,
    }


def _shown(path):
    return path.relative_to(current_project().root).as_posix()


def _tracked(paths):
    """The hidden paths git still carries: masked in the tree, not in history."""
    return [
        _shown(p)
        for p in paths
        if git("ls-files", "--", _shown(p), check=False).strip()
    ]


def _answer(harness, config, rows, private):
    """The reviewer's final message plus a model/effort receipt from the harness.

    Deliberately not `drivers.receipt`: that one demands a single native
    transcript for the session, which is right for a one-shot writer and wrong
    here, because a resumed or forked review legitimately has more than one.
    The compaction warning and the served-model check are the same, and are
    reused rather than restated.
    """
    compactions = drivers.compaction_events(rows)
    out = {
        "session_id": None,
        "model": None,
        "effort": config["effort"],
        "answer": "",
        "usage": None,
        "native_transcripts": [],
        "sandbox": None,
        "output_limit": None,
        "harness_text": [],
        "warnings": [],
    }
    if harness == "codex":
        ids = {r["thread_id"] for r in rows if r.get("type") == "thread.started"}
        if len(ids) != 1 or not any(r.get("type") == "turn.completed" for r in rows):
            _fail("codex has no unique completed turn; inspect events.jsonl and stderr")
        out["session_id"] = ids.pop()
        messages = [
            r["item"]["text"]
            for r in rows
            if r.get("type") == "item.completed"
            and r.get("item", {}).get("type") == "agent_message"
        ]
        out["answer"] = messages[-1] if messages else ""
        out["usage"] = next(
            (
                r.get("usage")
                for r in reversed(rows)
                if r.get("type") == "turn.completed"
            ),
            None,
        )
    elif harness == "claude":
        results = [r for r in rows if r.get("type") == "result"]
        if (
            len(results) != 1
            or results[0].get("is_error")
            or results[0].get("subtype") != "success"
        ):
            said = (results[0].get("result") or "").strip() if results else ""
            _fail(
                "claude has no successful completed result"
                + (f": {said[:300]}" if said else "; inspect events and stderr")
            )
        result = results[0]
        # The result row holds only the last response, so a reply the output
        # ceiling cut is rebuilt from every part. Only a jailed reviewer's
        # home is at hand to say why each response stopped.
        native = (
            [
                r
                for p in (private / "projects").rglob(f"*{result['session_id']}*.jsonl")
                for r in drivers.json_rows(p)
            ]
            if private is not None
            else []
        )
        answer, reply = replies.claude(rows, native)
        out.update(
            session_id=result["session_id"],
            answer=answer,
            usage=result.get("modelUsage"),
            warnings=replies.flags(reply, config.get("output_ceiling")),
            **reply,
        )
        served = {
            r.get("message", {}).get("model")
            for r in rows
            if r.get("type") == "assistant"
            and r.get("message", {}).get("model") not in (None, "<synthetic>")
        }
        if len(served) != 1 or not drivers._model_matches(
            config.get("model_pinned") or config["model"], next(iter(served))
        ):
            _fail(f"claude served model mismatch: {served}")
        out["model"] = served.pop()
    else:
        results = [r["result"] for r in rows if r.get("event") == "result"]
        if len(results) != 1:
            _fail("agy has no unique final result; inspect events and stderr")
        result = results[0]
        if refused := drivers.agy_refused(rows):
            _fail(refused)
        if result.get("status") not in ("SUCCESS", "COMPLETED", "DONE"):
            _fail(f"agy result status: {result.get('status')}")
        ids = {r["conversation_id"] for r in rows if r.get("conversation_id")}
        if len(ids) != 1:
            _fail("agy has no unique conversation ID")
        out.update(
            session_id=ids.pop(),
            answer=result.get("response", ""),
            usage=result.get("usage"),
            model=result.get("model"),
        )
        # agy cannot be told which tools to hold, so a closed web is read
        # back from its stream: a search is a warning on a kept report.
        if not web_open(config):
            searched = [
                su.get("tool_name")
                for r in rows
                if (su := r.get("step_update") or {}).get("step_type") == "tool"
                and su.get("state") == "ACTIVE"
                and harness_web.search(su.get("tool_name") or "")
            ]
            if searched:
                out["warnings"].append(
                    "Used the web while it was closed ("
                    + ", ".join(dict.fromkeys(searched))
                    + "); the report may draw on what it found there."
                )
    if harness == "codex" and private is not None:
        contexts = []
        for path in (private / "sessions").rglob(f"*{out['session_id']}*.jsonl"):
            out["native_transcripts"].append(str(path))
            native = drivers.json_rows(path)
            compactions += drivers.compaction_events(native)
            contexts += [
                (r.get("timestamp", ""), r["payload"])
                for r in native
                if r.get("type") == "turn_context"
            ]
        models = {c.get("model") for _, c in contexts}
        efforts = {c.get("effort") for _, c in contexts}
        if models and (models != {config["model"]} or efforts != {config["effort"]}):
            _fail(f"codex model/effort mismatch: {models}, {efforts}")
        out["model"] = config["model"] if models else None
        # A private home means a jailed reviewer, and the sandbox it ran under
        # is checked the way its model is, because a release can ignore a
        # setting without rejecting it. Only the newest context is this turn's.
        # A resumed session carries every earlier turn's, and those may
        # predate a change in what the driver asks for, as the move off
        # codex's own sandbox inside the jail did.
        if contexts:
            newest = max(contexts, key=lambda c: c[0])[1]
            served = (newest.get("sandbox_policy") or {}).get("type")
            if served != codex_sandbox(jailed=True):
                _fail(
                    f"codex served sandbox {served!r} inside the jail, not "
                    f"{codex_sandbox(jailed=True)!r}; its own sandbox may not "
                    "start in a read-only checkout"
                )
            out["sandbox"] = served
    # A compacted review is kept, as every procedure keeps a compacted
    # answer, and says so: its findings may not rest on the whole diff.
    out["compaction_observed"] = bool(compactions)
    if compactions:
        out["warnings"] = [drivers.COMPACTED] + out["warnings"]
    return out


def _parent_turn(state, from_turn=None):
    """Which turn a resume or fork continues, and its session.

    A fork is a side branch: it exists so a disagreement can be pressed while
    the first answer stays intact and quotable. So the default parent is the
    latest turn that is NOT a fork, and continuing a fork is something the
    operator asks for by turn. Defaulting to "the last turn" would silently
    move the trunk onto the branch the moment anyone argued, which is the one
    property forking is for.
    """
    turns = [t for t in state.get("turns", []) if t.get("session_id")]
    if from_turn:
        hit = [t for t in turns if t["turn"] == from_turn]
        if not hit:
            _fail(f"no completed turn {from_turn!r} with a session id")
        return hit[-1]["turn"], hit[-1]["session_id"]
    trunk = [t for t in turns if t.get("mode") != "fork"]
    chosen = (trunk or turns)[-1] if turns else None
    return (chosen["turn"], chosen["session_id"]) if chosen else (None, None)


def _next_turn(record):
    turns = record / "turns"
    existing = (
        sorted(p.name for p in turns.glob("[0-9][0-9]")) if turns.is_dir() else []
    )
    return f"{int(existing[-1]) + 1:02d}" if existing else "01"


def launch_summary(config, jailed):
    """One line naming the reviewer, ahead of the argv that says it at length.

    The jail alone is about a hundred lines of mounts, and the settings an
    operator checks before paying for a turn (model, effort, the context it
    may use, whether it is jailed) sat at the end of them.
    """
    harness = config["harness"]
    window = {
        "codex": config.get("max_context_window"),
        "claude": drivers.CLAUDE_MAX_WINDOW,
    }.get(harness)
    # agy's window is pinned by `compaction_env`; its stream is still read for
    # a compaction afterwards, as every harness's is.
    guard = (
        "prevented" if drivers.window_assurance(harness) == "enforced" else "detected"
    )
    return (
        f"harness={harness} model={config.get('model_pinned') or config['model']} "
        f"effort={config['effort']} "
        f"web={'open' if web_open(config) else 'closed'} "
        f"context={window or 'default'} "
        f"compaction={guard} jailed={str(bool(jailed)).lower()} "
        f"provenance={_provenance_reach(config, jailed)}"
    )


def _provenance_reach(config, jailed):
    """What the launch line says of the provenance store.

    Unjailed, the reviewer stands in the operator's own home, store included,
    whatever the run asked for, so the line says that rather than a policy.
    """
    if not jailed:
        return "unjailed"
    return "read-only" if config.get("provenance") else "none"


def _gate(config, who, record=None):
    """Refuse a turn the account cannot afford now, keeping why in the run."""
    try:
        pacing.current().gate(
            config["harness"],
            config.get("model"),
            who=who,
            resume=pacing.current().again,
        )
    except pacing.Stop as stop:
        if record is not None and (record / "run.json").exists():
            state = read_json(record / "run.json")
            state["paced"] = stop.record()
            write_json(record / "run.json", state)
        raise


def _rollout(harness, private, session_id):
    """The rollout a Codex turn wrote, which carries its account's windows.

    A jailed reviewer's Codex home is its private one; an unjailed reviewer
    writes to the operator's own, wherever ``CODEX_HOME`` puts it.
    """
    if harness != "codex" or not session_id:
        return None
    if private is None:
        from quirework.provenance.ingestion.codex import codex_home

        private = codex_home()
    return pacing.codex_rollout(private, session_id)


def _after_limit(result, name, mode, brief_text, again):
    """A quota-stopped or refused turn: wait it out and take it, or hand back.

    ``again`` takes the turn once more: a continuation for one the provider
    interrupted, the same turn for one it refused before the model ran.
    """
    status = result.get("status")
    if status not in ("quota-stopped", "quota-refused"):
        return result
    record = store_dir_for(name, again.get("store"))
    state = read_json(record / "run.json")
    entry = next(t for t in state["turns"] if t["turn"] == result["turn"])
    config = state["config"]
    continuable = status == "quota-stopped" and bool(result.get("session_id"))
    resume = (
        f"quirework sop review continue {name}"
        if continuable
        else (pacing.current().again if mode != "continue" else None)
    )
    detail = dict(
        phase=entry.get("quota_stop"),
        scope=entry.get("quota_scope"),
        resets_at=entry.get("quota_resets_at"),
        detail=result.get("error") or "",
    )
    private = (
        blind.state_root(record) / config["harness"]
        if again.get("jailed", True)
        else None
    )
    try:
        pacing.current().stopped(
            config["harness"],
            config.get("model"),
            detail,
            who=f"the reviewer's turn {result['turn']}",
            resume=resume,
            record=record / "turns" / result["turn"],
            rollout=_rollout(config["harness"], private, result.get("session_id")),
        )
    except pacing.Stop as stop:
        return {**result, "quota": stop.record()}
    if continuable:
        return _turn(name, "continue", "", from_turn=result["turn"], **again)
    if mode == "continue":
        # A continuation the provider refused: the interrupted turn it was
        # carrying on is still the one to continue.
        return _turn(name, "continue", "", from_turn=entry.get("parent_turn"), **again)
    return _turn(name, mode, brief_text, **again)


def start(
    scope,
    *,
    range_spec,
    brief,
    harness="codex",
    model,
    effort="xhigh",
    store=None,
    jailed=True,
    timeout=None,
    dry_run=False,
    persona="default",
    kind="consistency",
    paths=None,
    web=True,
    provenance=False,
):
    """Open a review run and take its first turn."""
    if not SCOPE.match(scope):
        _fail(f"scope must be a lowercase slug: {scope!r}")
    # The kind is supplied here, so a scope that repeats it names the run
    # twice: `--scope review-foo` produced `2026-09-10-review-review-foo`.
    # Refused rather than absorbed, because silently rewriting what the
    # operator typed makes the directory hard to find again.
    if scope.startswith("review-"):
        _fail(
            f"scope must not repeat the kind: use {scope[len('review-') :]!r}, "
            f"not {scope!r}; the run is named <date>-review-<scope>"
        )
    name = run_name(scope)
    run = run_dir_for(name)
    if run.exists() and not dry_run:
        _fail(f"{run} already exists; resume it or pick another scope")
    config = drivers.resolve(harness, model, effort)
    config = {**config, "web": web}
    if config["harness"] == "codex":
        config = {
            **config,
            "codex_doc_bytes": preload.codex_doc_bytes(current_project().root),
        }
    if provenance:
        config = {**config, "provenance": provenance_store()}
    profile = personas.resolve(persona)
    if kind not in ("consistency", "procedure"):
        _fail("review kind must be consistency or procedure")
    if paths is not None and not any(p.strip() for p in paths):
        _fail("review path list is empty")
    delta = resolve_range(range_spec, paths)
    # Printed before the reviewer starts, because a range one commit short is
    # found otherwise only by a reviewer who notices and says so.
    for line in describe_range(delta):
        print(f"review: {line}", file=sys.stderr)
    if refusal := brief_refusal(Path(brief).read_text(), config, jailed):
        _fail(refusal)
    record = store_dir_for(name, store)
    if not dry_run:
        # Before the run exists, so a paced first turn leaves nothing behind
        # and the same command starts it later.
        _gate(config, "the reviewer's first turn")
        run.mkdir(parents=True)
        record.mkdir(parents=True, exist_ok=True)
        write_json(
            record / "run.json",
            {
                "run": name,
                "scope": scope,
                "created_at": time.time(),
                "config": config,
                "delta": delta,
                "jailed": jailed,
                "brief_source": str(Path(brief).resolve()),
                "harness_version": blind.runner_version(harness),
                "persona": profile,
                "kind": kind,
                "turns": [],
            },
        )
    return _turn(
        name,
        "run",
        Path(brief).read_text(),
        store=store,
        jailed=jailed,
        timeout=timeout,
        dry_run=dry_run,
        config=config,
        delta=delta,
        persona=profile,
        kind=kind,
    )


# What a continued reviewer is told on top of the standard quota notice. It
# names the one file that carries its work, because the report -- not the
# transcript -- is what the operator reads, and a reviewer that starts a fresh
# report renumbers findings the round has already banked.
CONTINUE_NOTE = """\
Your report is at {report} and is unchanged. Keep writing to that same file.
Re-read it first: its PROGRESS line is where you stopped. Do not redo work it
already records, do not disturb or renumber existing findings, and number new
ones from where its numbering left off. Set STATUS: complete when the declared
review is finished."""


def count_findings(body):
    """How many findings a report carries, read from how it numbers them.

    The frame does not dictate a format, so this reads the common ones, in
    order: headings that number findings by id (`### F3 ...`), then headings
    that number them plainly (`### 3. ...`, `### 3) ...`), then, in a report
    with neither, numbered list items. A finding counts once however often
    its number recurs."""
    for pattern in (r"^#{2,4}\s+F(\d+)\b", r"^#{2,4}\s+(\d+)[.)]\s"):
        found = re.findall(f"(?m){pattern}", body)
        if found:
            return len(set(found))
    return len(re.findall(r"(?m)^\d+\.\s", body))


def _turn(
    name,
    mode,
    brief_text,
    *,
    store=None,
    jailed=True,
    timeout=None,
    dry_run=False,
    config=None,
    delta=None,
    from_turn=None,
    persona=None,
    kind=None,
):
    record = store_dir_for(name, store)
    state = read_json(record / "run.json") if (record / "run.json").exists() else None
    if state is None:
        if config is None:
            _fail(f"no run record at {record / 'run.json'}")
        state = {
            "run": name,
            "config": config,
            "delta": delta,
            "turns": [],
            "persona": persona,
            "kind": kind or "consistency",
        }
    config = config or state["config"]
    delta = delta or state["delta"]
    if (
        delta.get("kind") == "worktree"
        and "paths" not in delta
        and state["delta"].get("kind") == "worktree"
        and state["delta"].get("paths")
    ):
        delta = {
            **delta,
            **{
                k: state["delta"][k] for k in ("paths", "states") if k in state["delta"]
            },
        }
    elif (
        delta.get("kind") == "range"
        and "paths" not in delta
        and state["delta"].get("kind") == "range"
        and state["delta"].get("paths")
    ):
        # A resume names the new commits; the run's filter still decides
        # which of them are its business.
        delta = resolve_range(delta["spec"], state["delta"]["paths"])
    persona = state.get("persona", persona)
    if persona:
        personas.verify(persona)
    kind = state.get("kind", kind or "consistency")
    harness = config["harness"]
    if mode in ("resume", "fork") and (
        refusal := brief_refusal(brief_text, config, jailed)
    ):
        _fail(refusal)

    parent, session_id = _parent_turn(state, from_turn)
    if mode in ("resume", "fork", "continue") and not session_id:
        _fail(
            f"{name} has no recorded session id to {mode}"
            + (f" at turn {from_turn}" if from_turn else "")
        )
    # A Claude reviewer stores its family alias, and a resume naming the
    # alias runs whatever is newest now. Name the version the parent turn was
    # served instead, so a release between turns cannot switch the reviewer
    # mid-conversation. An exact id in the plan needs no pin.
    served = next(
        (t.get("model") for t in reversed(state["turns"]) if t["turn"] == parent),
        None,
    )
    if mode in ("resume", "fork", "continue") and served and served != config["model"]:
        config = {**config, "model_pinned": served}
    # A jailed reviewer's session lives in the run's private home; an
    # unconfined one's in the operator's own. Checked before a turn number is
    # allocated, so a home that is gone leaves the run exactly as it was.
    if jailed and not dry_run and mode in ("resume", "fork", "continue"):
        blind.require_session(record, harness, session_id)

    if not dry_run:
        _gate(
            config,
            "the reviewer's first turn" if mode == "run" else f"the reviewer's {mode}",
            record,
        )
    turn = _next_turn(record)
    turn_dir = record / "turns" / turn
    # A continuation writes into the INTERRUPTED turn's report directory. The
    # turn record is new, because it is a separate submission with its own
    # events, argv and find-only checksum; the report is not, because it is
    # one document the reviewer was part-way through and the whole point of
    # continuing is to keep it.
    report_dir = (
        record / "turns" / parent / "report"
        if mode == "continue"
        else turn_dir / "report"
    )
    # A dry run launches nothing, so it creates nothing. Creating the
    # directory here anyway made `review prompt` allocate a turn: _next_turn
    # counts directories, so the next real turn skipped past an empty 01 and
    # the run's own evidence then showed a first turn that produced no report.
    if not dry_run:
        turn_dir.mkdir(parents=True, exist_ok=True)
        report_dir.mkdir(parents=True, exist_ok=True)

    # Jailed or not, a reviewer that will actually start is proven first: its
    # flags are what keep the web and the operator's services out of it.
    proven = None if dry_run else canary(config, f"review {record.name}", jailed=jailed)
    # The bus a runner such as agy needs is opened around the whole launch:
    # the jail's argv names its socket, and the proxy must outlive the
    # reviewer's process and no longer.
    with blind.session_bus([config["harness"]] if jailed else []) as bus:
        prefix, env, private, report_path = launch_context(
            config,
            record,
            report_dir,
            jailed=jailed,
            probe=dry_run,
            bus=bus,
            canary=proven,
        )
        if jailed and not dry_run:
            # A review is never finished: any turn can be continued, resumed
            # or forked later, so nothing releases this.
            blind.hold(
                record,
                f"review {record.name} can be continued, resumed or forked at any time",
            )
        history = preflight(delta, record, env, config) if jailed else None
        if history and history["commits_readable"] is not None:
            print(
                f"review: inside the jail git reads all "
                f"{history['commits_readable']} commit(s) of the range",
                file=sys.stderr,
            )
        if history and history.get("provenance"):
            print(
                f"review: inside the jail the provenance store reads, "
                f"read-only: {history['provenance']}",
                file=sys.stderr,
            )
        hidden = hidden_paths()
        tracked = _tracked(hidden)
        if hidden:
            print(
                f"review: hidden from the reviewer: "
                f"{', '.join(_shown(h) for h in hidden)}"
                + ("" if jailed else " -- NOT hidden: the reviewer is unjailed"),
                file=sys.stderr,
            )
        if tracked and jailed:
            print(
                f"review: {', '.join(tracked)} is tracked; the mask hides the "
                f"checkout's copy, and git history still carries it",
                file=sys.stderr,
            )
        if mode == "continue":
            # No brief, no delta, no persona frame: all three are already in the
            # session. Re-sending them is how a continuation turns back into a
            # restart, which is the thing this path exists to avoid.
            stopped = next(
                (t for t in state.get("turns", []) if t.get("turn") == parent), {}
            )
            prompt = quota.continuation(
                CONTINUE_NOTE.format(report=report_path / "report.md"),
                cause="auth" if stopped.get("quota_scope") == "auth" else "quota",
            )
        else:
            prompt = compose(
                brief_text,
                delta,
                report_path / "report.md",
                persona=persona,
                kind=kind,
                harness=harness,
            ) + ("" if web_open(config) else NO_WEB)
        # A lead for the operator, never a refusal: whether a line asks for a
        # second read is the frame author's to judge.
        asked = (
            []
            if mode == "continue"
            else preload.frame_leads(
                prompt,
                harness,
                current_project().root,
                skip=preload.sentence(harness, current_project().root),
            )
        )
        for lead in asked:
            print(
                f"review: the prompt asks for {lead['file']}, which {harness} "
                f"loads whole before it (prompt line {lead['line']}: "
                f"{lead['text'][:80]})",
                file=sys.stderr,
            )
        args, _ = command(
            config,
            "resume" if mode == "continue" else mode,
            session_id,
            report_dir,
            jailed=jailed,
        )
        print(f"review: {launch_summary(config, jailed)}", file=sys.stderr)
        if dry_run:
            return {
                "run": name,
                "mode": mode,
                "argv": prefix + args,
                "prompt": prompt,
                "history": history,
                "frame_leads": asked,
            }

        (turn_dir / "prompt.md").write_text(prompt)
        write_json(
            turn_dir / "launch.json",
            {
                "argv": args,
                "jail": prefix,
                "mode": mode,
                "jailed": jailed,
                "resumed_from": session_id
                if mode in ("resume", "fork", "continue")
                else None,
                "parent_turn": parent
                if mode in ("resume", "fork", "continue")
                else None,
                "private_runtime": str(private) if private else None,
                "report_mount": str(report_path),
                "history": history,
                "hidden": [_shown(h) for h in hidden] if jailed else [],
                "hidden_tracked": tracked if jailed else [],
                "persona_sha256": persona["sha256"] if persona else None,
                "canary": proven,
            },
        )
        before = worktree_state()
        before["reviewed_hashes"] = reviewed_hashes(delta)
        started = time.time()
        usage_records.seat("review", config)
        with (
            (turn_dir / "events.jsonl").open("xb") as out,
            (turn_dir / "stderr.log").open("xb") as err,
        ):
            proc = blind.popen(
                prefix + args,
                bus,
                stdin=subprocess.PIPE,
                stdout=out,
                stderr=err,
                cwd=str(current_project().root),
                env=env,
                start_new_session=True,
            )
            why = exits.wait(
                proc,
                prompt.encode(),
                harness=config["harness"],
                events=turn_dir / "events.jsonl",
                timeout=timeout,
            )
            if why:
                # Killed, not abandoned: whatever the reviewer had already written
                # to its report is the point of the write-as-you-go rule, and it
                # is collected below exactly as a completed turn's would be.
                exits.stop(proc)
                proc.communicate()
            if why == exits.ANSWERED:
                exits.record(
                    turn_dir,
                    harness=config["harness"],
                    grace=exits.EXIT_GRACE,
                    exit_code=proc.returncode,
                )
    after = worktree_state()
    after["reviewed_hashes"] = reviewed_hashes(delta)
    result = _collect(
        name,
        turn,
        before,
        after,
        started,
        store=store,
        jailed=jailed,
        mode=mode,
        parent=parent,
        delta=delta,
        report_dir=report_dir,
        expect_session=session_id,
        model_pinned=config.get("model_pinned"),
    )
    return _after_limit(
        result,
        name,
        mode,
        brief_text,
        dict(store=store, jailed=jailed, timeout=timeout),
    )


def _collect(
    name,
    turn,
    before,
    after,
    started,
    *,
    store=None,
    jailed=True,
    mode="run",
    parent=None,
    delta=None,
    report_dir=None,
    expect_session=None,
    model_pinned=None,
):
    """Bank the turn: the reviewer's words to the run, everything else here."""
    record = store_dir_for(name, store)
    state = read_json(record / "run.json")
    config = state["config"]
    if model_pinned:
        config = {**config, "model_pinned": model_pinned}
    harness = config["harness"]
    turn_dir = record / "turns" / turn
    private = (blind.state_root(record) / harness) if jailed else None

    events = turn_dir / "events.jsonl"
    rows = drivers.json_rows(events) if events.exists() else []
    # A quota stop, or a Claude login renewed under the reviewer mid-turn,
    # which `continue` carries on the same way once the host's login has room.
    stop = (
        (quota.classify(harness, turn_dir) or quota.auth_stop(harness, turn_dir))
        if rows
        else None
    )
    try:
        receipt = _answer(harness, config, rows, private)
        status = "completed"
        error = None
    except (ValueError, RuntimeError) as exc:
        # A dead turn still banks its report. That is the whole reason the
        # reviewer is told to write as it goes, and a partial report that
        # names three real defects is worth more than a clean failure.
        receipt = {
            "session_id": None,
            "model": None,
            "effort": config["effort"],
            "answer": "",
            "usage": None,
            "native_transcripts": [],
            "sandbox": None,
        }
        status, error = "failed", str(exc)
        # The session id is the one thing a continuation needs, and reading it
        # only out of a SUCCESSFUL receipt is what made a quota-stopped review
        # unresumable: the id existed all along, inside the event stream.
        recovered = quota.session_id(harness, rows)
        if recovered:
            receipt["session_id"] = recovered
        if stop:
            cause = "login" if stop["scope"] == "auth" else "quota"
            status = (
                f"{cause}-refused" if stop["phase"] == "refused" else f"{cause}-stopped"
            )
            error = f"{stop['scope']}: {stop['detail']}".strip(": ")
            if stop["scope"] == "auth":
                error += (
                    "; the host's Claude login was renewed or lapsed under the "
                    f"reviewer. Once `claude` on the host is signed in, "
                    f"`quirework sop review continue {name}` carries the turn on"
                )
    # A resume that silently opened a new conversation would look identical to
    # one that continued the old, and every later turn would then branch off
    # evidence nobody read. A FORK is the one mode where a different session is
    # the point, so it is exempt; `_answer` already checks that a fork is
    # distinct. Banked rather than raised, because by this point a foreign
    # session may have written into the report and the operator needs to see
    # the record, not an exception where the turn should have been.
    if (
        mode in ("resume", "continue")
        and expect_session
        and receipt["session_id"]
        and receipt["session_id"] != expect_session
    ):
        status = "wrong-session"
        error = (
            f"{mode} landed in session {receipt['session_id']}, not "
            f"{expect_session}; this is not a continuation of the same "
            "reviewer, and anything it wrote to the report is suspect"
        )
        print(f"review: turn {turn}: {error}", file=sys.stderr)

    written = (report_dir or (turn_dir / "report")) / "report.md"
    body = written.read_text() if written.exists() else ""
    if not body.strip():
        body = receipt["answer"]
        source = "final message"
    else:
        source = "report file"
    if not body.strip():
        body = ""

    findings = count_findings(body)
    progress = re.findall(r"(?m)^\s*PROGRESS:.*$", body)
    report_status = _report_status(body)
    moved = _moved_paths(before, after)
    delta = delta or state.get("delta")
    reviewed = set(delta_paths(delta))
    old_hashes, new_hashes = (
        before.get("reviewed_hashes", {}),
        after.get("reviewed_hashes", {}),
    )
    moved = sorted(
        set(moved)
        | {
            p
            for p in old_hashes.keys() | new_hashes.keys()
            if old_hashes.get(p) != new_hashes.get(p)
        }
    )
    in_scope = sorted(p for p in moved if p in reviewed)
    verdict = _find_only_verdict(moved, in_scope, jailed)

    quotations = _quotations(body, delta)
    loads = _preload(harness, receipt, private)

    out_name = f"{turn}-{harness}-{config['model']}.md"
    if body.strip():
        (run_dir_for(name) / out_name).write_text(
            body if body.endswith("\n") else body + "\n"
        )

    entry = {
        "turn": turn,
        "mode": mode,
        "parent_turn": parent,
        "delta": delta,
        "quota_stop": stop["phase"] if stop else None,
        "quota_scope": stop["scope"] if stop else None,
        "quota_resets_at": stop["resets_at"] if stop else None,
        "report_dir": str(report_dir) if report_dir else None,
        "prompt_sha256": hashlib.sha256(
            (turn_dir / "prompt.md").read_bytes()
        ).hexdigest()
        if (turn_dir / "prompt.md").exists()
        else None,
        "status": status,
        "error": error,
        "session_id": receipt["session_id"],
        "model": receipt["model"],
        "selected_model": config["model"],
        **({"model_pinned": model_pinned} if model_pinned else {}),
        "model_evidence": (
            "harness turn context"
            if receipt["model"]
            else "explicit CLI selection; no served receipt"
        ),
        "effort": config["effort"],
        "sandbox": receipt["sandbox"],
        "answer_source": source,
        "report": out_name if body.strip() else None,
        "findings": findings,
        "progress": progress[-1:] and progress[-1] or None,
        "report_status": report_status,
        "usage": receipt["usage"],
        "native_transcripts": receipt["native_transcripts"],
        "output_limit": receipt.get("output_limit"),
        "harness_text": receipt.get("harness_text", []),
        "warnings": receipt.get("warnings", []),
        "compaction_observed": receipt.get("compaction_observed", False),
        "quotations": quotations,
        "preload": loads,
        "stopped_after_answer": exits.recorded(turn_dir),
        "seconds": round(time.time() - started, 1),
        "find_only": verdict["find_only"],
        "workspace": verdict["workspace"],
        "workspace_note": verdict["note"],
        "moved_paths": moved,
        "moved_in_scope": in_scope,
        "worktree_before": before,
        "worktree_after": after,
    }
    state.setdefault("turns", []).append(entry)
    # A turn went out, so whatever pace held the run before it no longer does.
    state.pop("paced", None)
    state["delta"] = delta
    state["jailed"] = jailed
    write_json(record / "run.json", state)
    if status not in ("quota-stopped", "quota-refused"):
        # What the turn spent, so the next gate reads the account as it now
        # stands. A Claude stream and a Codex rollout report both windows on
        # every turn and nothing else does; agy is probed live, and observing
        # it only drops the probe this turn made stale. A quota stop is
        # observed by `_after_limit`, together with the stop itself.
        pacing.current().observe(
            harness,
            config.get("model"),
            record=turn_dir if harness == "claude" else None,
            rollout=_rollout(harness, private, receipt["session_id"]),
        )
    if state.get("persona"):
        write_json(
            run_dir_for(name) / "_assignment.json",
            {
                "persona": state["persona"],
                "kind": state.get("kind", "consistency"),
                "turns": [
                    {
                        k: t.get(k)
                        for k in (
                            "turn",
                            "delta",
                            "model",
                            "selected_model",
                            "model_evidence",
                            "effort",
                            "status",
                            "report",
                            "report_status",
                            "compaction_observed",
                            "find_only",
                            "workspace",
                            "prompt_sha256",
                        )
                    }
                    for t in state["turns"]
                ],
            },
        )
    if status == "completed" and _unfinished(report_status):
        print(
            f"review: turn {turn}: the report ends at STATUS: {report_status}; "
            "the reviewer did not finish the review it was given",
            file=sys.stderr,
        )
    if status == "completed" and source == "final message":
        print(
            f"review: turn {turn}: the reviewer never wrote its report file; "
            "what is banked is its final message",
            file=sys.stderr,
        )
    if quotations and (quotations.get("leads") or quotations.get("error")):
        print(f"review: turn {turn}: {quotes.summary(quotations)}", file=sys.stderr)
        for lead in quotations.get("leads", [])[:8]:
            print(
                f"  report line {lead['line']}: {lead['why']}: {lead['quote'][:90]}",
                file=sys.stderr,
            )
        if len(quotations.get("leads", [])) > 8:
            print(
                f"  … and {len(quotations['leads']) - 8} more: "
                f"`quirework sop review quotes {name}`",
                file=sys.stderr,
            )
    if verdict["workspace"] != "unchanged":
        # Never quietly, and never louder than the evidence warrants.
        print(f"review: turn {turn}: {verdict['note']}", file=sys.stderr)
        for path in moved[:8]:
            print(
                f"  {path}" + ("   <-- UNDER REVIEW" if path in in_scope else ""),
                file=sys.stderr,
            )
        if len(moved) > 8:
            print(f"  … and {len(moved) - 8} more", file=sys.stderr)
    return (
        {
            k: entry[k]
            for k in (
                "turn",
                "status",
                "error",
                "session_id",
                "model",
                "report",
                "findings",
                "progress",
                "report_status",
                "seconds",
                "find_only",
                "workspace",
                "moved_in_scope",
            )
        }
        | {"run": name}
        | handoff(entry, name, harness, record)
    )


def _quotations(body, delta):
    """The report's quotations, looked for in the tree the reviewer read.

    Text not there now is looked for as it stood before the delta: the range's
    base, or HEAD for a working-tree review. Advisory, so a fault in it is
    recorded and printed rather than allowed to cost the turn its record.
    """
    if not body.strip():
        return None
    delta = delta or {}
    base = delta.get("base") if delta.get("kind") == "range" else "HEAD"
    try:
        return quotes.check(body, current_project().root, base=base)
    except Exception as exc:  # noqa: BLE001 -- the turn's record comes first
        return {"error": f"{type(exc).__name__}: {exc}"}


def _natives(harness, receipt, private):
    """The harness's own session records for this turn's session.

    A turn that failed has no receipt listing them, and a quota stop is
    exactly the turn whose reading an operator wants to see, so a Codex
    record is then found by the session id the event stream still carried.
    """
    if harness == "codex" and receipt.get("native_transcripts"):
        return list(receipt["native_transcripts"])
    if harness == "codex" and private is not None and receipt.get("session_id"):
        return sorted(
            str(p)
            for p in (private / "sessions").rglob(f"*{receipt['session_id']}*.jsonl")
        )
    if harness == "claude" and private is not None and receipt.get("session_id"):
        return sorted(
            str(p)
            for p in (private / "projects").rglob(f"*{receipt['session_id']}*.jsonl")
        )
    return []


def _preload(harness, receipt, private):
    """What the harness's record says it loaded before the prompt, and how
    often the reviewer read those files again. Advisory, as quotations are."""
    try:
        root = current_project().root
        natives = _natives(harness, receipt, private)
        files = preload.receipt(harness, natives, root)
        counts = preload.rereads(
            natives,
            [f["path"] for f in files or [] if f.get("when", "start") == "start"],
            root,
        )
        return {"files": files, "reread": counts}
    except Exception as exc:  # noqa: BLE001 -- the turn's record comes first
        return {"error": f"{type(exc).__name__}: {exc}"}


def _preload_line(harness, loads):
    """A turn's preload receipt as one line, or None for a turn without one."""
    if not loads:
        return None
    if loads.get("error"):
        return f"PRELOAD NOT CHECKED: {loads['error']}"
    return preload.summary(harness, loads["files"], loads["reread"])


def requote(name, *, turn=None, at=None, store=None):
    """Check a run's banked reports' quotations again (``quotes``).

    Against the working tree by default, which may have moved since the turn
    was banked; ``at`` reads every cited file at that revision instead, such
    as the commit the review read, so later edits do not read as misquotes.
    """
    state = read_json(store_dir_for(name, store) / "run.json")
    out = []
    for entry in state.get("turns", []):
        if (turn and entry["turn"] != turn) or not entry.get("report"):
            continue
        delta = entry.get("delta") or state.get("delta") or {}
        base = (
            delta.get("base")
            if delta.get("kind") == "range"
            else (entry.get("worktree_before") or {}).get("head") or "HEAD"
        )
        body = (run_dir_for(name) / entry["report"]).read_text()
        result = quotes.check(body, current_project().root, at=at, base=base)
        out.append(
            {
                "turn": entry["turn"],
                "report": entry["report"],
                "summary": quotes.summary(result),
            }
            | result
        )
    if turn and not out:
        _fail(f"{name} has no banked report for turn {turn}")
    return {"run": name, "read_at": at or "the working tree", "turns": out}


def _report_status(body):
    """The last `STATUS:` line the reviewer wrote, or None if it wrote none."""
    found = re.findall(r"(?m)^\s*STATUS:[ \t]*(.*)$", body or "")
    if not found:
        return None
    return found[-1].strip() or None


def _unfinished(report_status):
    """Whether the reviewer's own status says the declared review is not done.

    The harness's `completed` means the process ended cleanly with an answer,
    not that the answer covers what was asked. A reviewer that could not
    read the delta ended cleanly too, with `STATUS: partial` and a scope
    limitation on its first lines, and it was banked like any finished
    review. `complete` is the word the continuation note asks for; a report
    with no status line makes no claim either way and is not flagged.
    """
    if not report_status:
        return False
    return report_status.lower().strip(" .*`") not in ("complete", "completed")


def handoff(entry, name, harness, record):
    """Where the report is, what the receipt already proved, what to do next.

    Without this the operator re-derives all three from the record: lists
    directories to find the banked report, parses the event stream to
    confirm there was no compaction, and looks up the trailer format. The
    checks are ones `_answer` has already enforced for a completed turn, so
    stating them here repeats a verdict rather than inventing one. A check
    the harness did not supply is said to be missing, never implied.
    """
    root = current_project().root
    report = None
    if entry.get("report"):
        path = run_dir_for(name) / entry["report"]
        try:
            report = str(path.relative_to(root))
        except ValueError:
            report = str(path)
    status = entry["status"]
    checks = []
    if status == "completed":
        if entry.get("model") and harness == "codex":
            checks.append(
                f"model {entry['model']} at effort {entry['effort']}"
                + (f", sandbox {entry['sandbox']}" if entry.get("sandbox") else "")
                + ", as the harness turn context recorded them"
            )
        elif entry.get("model"):
            checks.append(
                f"served model {entry['model']}, as the harness reported it; "
                f"effort {entry['effort']} was requested, not confirmed"
            )
        else:
            checks.append(
                f"model {entry['selected_model']} by explicit selection only; "
                "the harness returned no served receipt"
            )
        checks.append(
            "COMPACTED: the session rewrote part of its context mid-turn, so "
            "the report may not rest on everything it was handed"
            if entry.get("compaction_observed")
            else "no compaction"
        )
    unfinished = status == "completed" and _unfinished(entry.get("report_status"))
    if unfinished:
        checks.append(
            f"REVIEW NOT FINISHED: the report ends at STATUS: "
            f"{entry['report_status']}"
            + (f" ({entry['progress'].strip()})" if entry.get("progress") else "")
        )
    # Every frame tells the reviewer where to write. One that never did may
    # have had no working tools at all, and then it read nothing either: a
    # reviewer whose sandbox could not start completed this way, with no
    # findings and no status line, and every other check passed.
    unwritten = status == "completed" and entry.get("answer_source") == "final message"
    if unwritten:
        checks.append(
            "REPORT FILE NOT WRITTEN: what is banked is the reviewer's final message"
        )
    checks.append(
        ("find-only" if entry["find_only"] else "FIND-ONLY NOT ESTABLISHED")
        + f" (workspace: {entry['workspace']})"
    )
    quoted = entry.get("quotations")
    if quoted:
        checks.append(quotes.summary(quoted))
    loads = _preload_line(harness, entry.get("preload"))
    if loads:
        checks.append(loads)
    leads = len((quoted or {}).get("leads") or [])
    turn_dir = record / "turns" / entry["turn"]
    if status == "completed":
        step = (
            f"Read {report} and verify every finding against the current files "
            "before acting on it."
            if report
            else "The reviewer wrote no report; read its final message in "
            f"{turn_dir / 'events.jsonl'}."
        )
        if unfinished:
            step = (
                "The reviewer's own report says it did not finish the review "
                "it was given. Read its opening for the reason before counting "
                "its findings as the answer: a blocked reviewer needs the cause "
                "fixed and a new turn, and one that stopped short can be asked "
                f"to finish with `quirework sop review resume {name} --brief "
                "FILE`. " + step
            )
        if unwritten:
            step = (
                "The reviewer never wrote the report file it was told to "
                "write, which is how a reviewer whose tools all failed ends. "
                "Read its final message for the cause before counting it as "
                "a review. " + step
            )
        if leads:
            step += (
                f" Start with the {leads} quotation{'s' if leads > 1 else ''} the "
                "report carries that are not in the sources it cites "
                f"(`quirework sop review quotes {name}`): a finding resting on "
                "one is judged on the text that is there."
            )
        if entry["workspace"] == "reviewed-files-moved":
            step += " The files under review changed during the run."
        step += " " + _trailer_step(entry, name, harness)
    elif status == "quota-stopped" and entry.get("session_id"):
        step = f"quirework sop review continue {name}" + (
            f" (the quota resets {pacing.when(entry['quota_resets_at'])})"
            if isinstance(entry.get("quota_resets_at"), (int, float))
            else f" (the quota resets {entry['quota_resets_at']})"
            if entry.get("quota_resets_at")
            else ""
        )
    elif status == "login-stopped" and entry.get("session_id"):
        step = (
            "The host's Claude login was renewed or lapsed under the reviewer. "
            f"Once `claude` on the host is signed in, `quirework sop review "
            f"continue {name}` carries the turn on in its own session"
        )
    elif status == "login-refused":
        step = (
            "The Claude login failed before the reviewer ran, so nothing was "
            "generated; once `claude` on the host is signed in, launch a "
            "replacement run."
        )
    elif status == "quota-refused":
        step = (
            "Nothing was generated, so there is nothing to continue; launch a "
            "replacement run once the quota resets"
            + (
                f" ({pacing.when(entry['quota_resets_at'])})"
                if isinstance(entry.get("quota_resets_at"), (int, float))
                else f" ({entry['quota_resets_at']})"
                if entry.get("quota_resets_at")
                else ""
            )
            + "."
        )
    else:
        step = (
            f"Inspect {turn_dir / 'events.jsonl'} and {turn_dir / 'stderr.log'}"
            + (f"; the report so far is banked at {report}" if report else "")
            + ". Do not launch a duplicate before reading them."
        )
    return {"report_path": report, "checks": checks, "next": step}


# Where an edit is reviewable: the work, its spec and the supplements that
# reason from it. Tooling and records are outside, not because they matter
# less, but because the reviewer this procedure describes checks claims against
# what the work holds.


def _trailer(rev, key):
    return git("log", "-1", f"--format=%(trailers:key={key},valueonly)", rev).strip()


# The trailer a commit that uses a review's finding carries, naming the
# review's record. Earlier releases asked for `Reviewed-by: <model> (<record>)`
# instead. That key is a person's statement that they vouch for a change, so
# it no longer names a model; the reviewing model is credited with an
# `Assisted-by` line beside the record. Older history keeps its trailers, so
# the audit still reads both keys.
REVIEW_TRAILER = "Review-Record"
REVIEW_TRAILERS = (REVIEW_TRAILER, "Reviewed-by")


def _reviewed(rev):
    """Whether ``rev`` carries a review trailer, under either key."""
    return any(_trailer(rev, key) for key in REVIEW_TRAILERS)


def _trailer_step(entry, name, harness):
    """What a commit using a finding of this turn ends its trailers with: the
    review's record, and the reviewing model credited by the versioned id
    its receipt recorded. Where the receipt recorded no served model, the
    selection is not that id, so the step says so rather than writing a
    trailer that would credit an alias."""
    from quirework.sops.roundtable import HARNESS_NAMES

    tool = HARNESS_NAMES.get(harness, harness)
    record = f"`{REVIEW_TRAILER}: {name}`"
    served = entry.get("model")
    if served:
        return (
            f"A commit that uses a finding ends its trailer block with {record} "
            f"and `Assisted-by: {tool} ({served})`."
        )
    return (
        f"A commit that uses a finding ends its trailer block with {record} and "
        f"an `Assisted-by: {tool} (<model-id>)` line. The receipt recorded no "
        f"served model, and {entry['selected_model']} is the selection, not a "
        "versioned id: find the id the harness served before writing the line."
    )


def last_reviewed():
    """The most recent commit that carried a review trailer."""
    for rev in git("log", "--format=%H", "-500").split():
        if _reviewed(rev):
            return rev
    return None


def _touched(rev):
    return [
        f
        for f in git("show", "--name-only", "--format=", rev).split()
        if _options().REVIEWABLE(f)
    ]


def _row(rev, touched):
    return {
        "commit": rev[:8],
        "subject": git("log", "-1", "--format=%s", rev).strip(),
        "files": len(touched),
    }


CHERRY_PICKED = re.compile(r"\(cherry picked from commit ([0-9a-f]{7,40})\)")


def _review_turns():
    """Every turn the review records list, with what it covered and whether
    it counts.

    A turn counts when it completed, its report says it finished and it did
    not compact. A record written before those two fields were kept says
    neither, so its turn counts with the fields named as unchecked rather
    than being silently trusted or silently dropped. Only a range turn
    covers commits: a working-tree review read changes that had no commit
    yet. A range filtered by paths covers only the commits it kept.
    """
    if current_project().get("runs.reviews") is None:
        _fail(
            "reading coverage from the review records needs runs.reviews in "
            "quirework.toml; pass --by trailers for the older reading"
        )
    rounds = _settings().ROUNDS
    turns = []
    for path in sorted(rounds.glob("*-review-*/_assignment.json")):
        try:
            record = read_json(path)
        except (OSError, ValueError):
            continue
        for t in record.get("turns", []):
            delta = t.get("delta") or {}
            if delta.get("kind") != "range":
                continue
            why = []
            unchecked = []
            if t.get("status") != "completed":
                why.append(f"status {t.get('status')}")
            if "report_status" not in t:
                unchecked.append("report_status")
            elif _unfinished(t.get("report_status")):
                why.append(f"report says {t.get('report_status') or 'nothing'}")
            if "compaction_observed" not in t:
                unchecked.append("compaction_observed")
            elif t.get("compaction_observed"):
                why.append("compacted")
            turns.append(
                {
                    "run": path.parent.name,
                    "turn": t.get("turn"),
                    "model": t.get("model"),
                    "selected_model": t.get("selected_model"),
                    "commits": {c.split(" ", 1)[0] for c in delta.get("commits", [])},
                    "why": why,
                    "unchecked": unchecked,
                }
            )
    return turns


def _covering(rev, turns):
    """The turns whose recorded commits hold ``rev``, or the commit it was
    cherry-picked from, since a branch rebuilt after its review keeps the
    reviewed id in its `-x` line."""
    ids = {rev}
    body = git("log", "-1", "--format=%B", rev)
    ids |= set(CHERRY_PICKED.findall(body))

    def holds(turn):
        return any(
            c.startswith(i) or i.startswith(c) for c in turn["commits"] for i in ids
        )

    return [t for t in turns if holds(t)]


def audit(since=None, by="records"):
    """Reviewable commits in a range that no review covers.

    ``by="records"`` reads the review records: a commit is covered when a
    counted turn's recorded range holds it (`_review_turns`). With no range
    it reads what is about to be pushed, the commits after the branch's
    upstream. ``by="trailers"`` is the older reading: commits since the last
    one carrying a review trailer (`Review-Record:`, or `Reviewed-by:` in
    older history) that carry none themselves. It counts from that one
    commit, so a single trailer after a partial review clears everything
    before it, which is why records are the default.

    An advisory, and it stays one. Whether a given edit needed a foreign
    reviewer is a judgment about the edit, and a script that answered it would
    be certifying the thing the procedure exists to make someone look at. The
    covering turns' models are reported so a caller can compare them with
    whoever made the edit; nothing here knows which models are kin.
    """
    if by not in ("records", "trailers"):
        _fail("audit reads by records or by trailers")
    if by == "records":
        return _audit_records(since)
    if since is None:
        since = last_reviewed()
        if since is None:
            _fail(
                "no commit in the last 500 carries a Review-Record: or "
                "Reviewed-by: trailer; "
                "pass --since REF to say where to start"
            )
        since = f"{since}..HEAD"
    elif ".." not in since:
        since = f"{since}..HEAD"
    revs = git("log", "--format=%H", since).split()
    unreviewed = []
    for rev in revs:
        touched = _touched(rev)
        if touched and not _reviewed(rev):
            unreviewed.append(_row(rev, touched))
    return {
        "by": "trailers",
        "range": since,
        "commits": len(revs),
        "unreviewed": unreviewed,
    }


def _audit_records(since):
    if since is None:
        upstream = subprocess.run(
            [
                "git",
                "-C",
                str(current_project().root),
                "rev-parse",
                "--abbrev-ref",
                "--symbolic-full-name",
                "@{upstream}",
            ],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        if not upstream:
            _fail(
                "the branch has no upstream to read what is about to be pushed "
                "from; pass --since REF"
            )
        since = f"{upstream}..HEAD"
    elif ".." not in since:
        since = f"{since}..HEAD"
    revs = git("log", "--format=%H", since).split()
    turns = _review_turns()
    counted = [t for t in turns if not t["why"]]
    covered, uncovered, not_counted = [], [], []
    for rev in revs:
        touched = _touched(rev)
        if not touched:
            continue
        hits = _covering(rev, counted)
        if hits:
            covered.append(
                {
                    **_row(rev, touched),
                    "records": [
                        {k: h[k] for k in ("run", "turn", "model", "selected_model")}
                        | ({"unchecked": h["unchecked"]} if h["unchecked"] else {})
                        for h in hits
                    ],
                }
            )
            continue
        uncovered.append(_row(rev, touched))
        for h in _covering(rev, [t for t in turns if t["why"]]):
            entry = {"run": h["run"], "turn": h["turn"], "why": h["why"]}
            if entry not in not_counted:
                not_counted.append(entry)
    return {
        "by": "records",
        "range": since,
        "commits": len(revs),
        "uncovered": uncovered,
        "covered": covered,
        "not_counted": not_counted,
    }


def _live_rows(path):
    """Complete records of a stream that may still be being written.

    The last line of a running turn's stream is often half-written, so it is
    left for the next poll rather than read as damage. A complete line that
    does not parse is counted, never skipped in silence.
    """
    if not path.is_file():
        return [], 0
    rows, damaged = [], 0
    for line in path.read_text(errors="replace").split("\n")[:-1]:
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            damaged += 1
    return rows, damaged


def _live_progress(config, turn_dir, private):
    """What a running turn's own streams say: compaction, context, activity.

    The run protocol asks the operator to watch for compaction while a turn
    is active, and the report says nothing about it. The obvious hand check
    is a trap: grepping the stream for "compact" matched five times in one
    run, every one of them the word inside a file the reviewer had read.
    """
    harness = config["harness"]
    rows, damaged = _live_rows(turn_dir / "events.jsonl")
    native = []
    if harness == "codex" and private:
        # Codex reports per-request usage, and some compactions, only in its
        # native transcript, which lives in the run's private home.
        sessions = {
            r.get("thread_id") for r in rows if r.get("type") == "thread.started"
        }
        for sid in sorted(sessions - {None}):
            for path in sorted((Path(private) / "sessions").rglob(f"*{sid}*.jsonl")):
                more, bad = _live_rows(path)
                native += more
                damaged += bad
    window = {
        "codex": config.get("max_context_window"),
        "claude": drivers.CLAUDE_MAX_WINDOW,
    }.get(harness)
    context = {"last_request": None, "window": window}
    if harness == "codex" and not private:
        context["evidence"] = "unjailed: the native transcript is not in the record"
    else:
        stream = native if harness == "codex" else rows
        sizes = [drivers.request_size(harness, r) for r in stream]
        context["last_request"] = next(
            (n for n in reversed(sizes) if n is not None), None
        )
        if context["last_request"] is None:
            # Unmeasured, not small: a turn that has sent no request yet, or
            # a harness that stopped reporting its requests.
            context["evidence"] = f"{harness} has reported no request yet"
    if context["last_request"] and window:
        context["share"] = f"{context['last_request'] / window:.0%}"
    return {
        "events": len(rows),
        "compaction_events": drivers.compaction_events(rows + native),
        "context": context,
        "unreadable_lines": damaged,
    }


def _uncollected_turns(record, state):
    """Expose saved progress without claiming that an unfinished process is live."""
    collected = {t["turn"] for t in state.get("turns", [])}
    pending = []
    for folder in sorted((record / "turns").glob("[0-9]*")):
        if not folder.is_dir() or not folder.name.isdigit() or folder.name in collected:
            continue
        launch = folder / "launch.json"
        launched = read_json(launch) if launch.is_file() else {}
        # A continuation keeps writing the interrupted turn's report, so its
        # own report directory stays empty; the progress is in the parent's.
        owner = (
            launched["parent_turn"]
            if launched.get("mode") == "continue" and launched.get("parent_turn")
            else folder.name
        )
        report = record / "turns" / owner / "report" / "report.md"
        body = report.read_text() if report.exists() else ""
        progress = re.findall(r"(?m)^PROGRESS:.*$", body)
        pending.append(
            {
                "turn": folder.name,
                "report_status": _report_status(body),
                "progress": progress[-1] if progress else None,
                **_live_progress(
                    state["config"], folder, launched.get("private_runtime")
                ),
                "report_path": str(report),
                "events_path": str(folder / "events.jsonl"),
                "stderr_path": str(folder / "stderr.log"),
                "process_state": "unknown; uncollected does not mean stopped",
            }
        )
    return pending


def short_status(full):
    """What an operator checks while a run is in flight, and nothing else.

    The full status repeats the configuration and the delta on every poll,
    and the questions asked of it mid-run are only these: which turns ended
    and how, how far the running one has got, and which can be continued.
    """
    if "turns" not in full:
        return full
    return {
        "run": full["run"],
        "turns": [
            {
                k: t.get(k)
                for k in ("turn", "mode", "status", "report_status", "findings")
            }
            for t in full["turns"]
        ],
        "uncollected_turns": [
            {k: v for k, v in t.items() if not k.endswith("_path")}
            for t in full["uncollected_turns"]
        ],
        "continuable": full["continuable"],
        "quota": full.get("quota"),
    }


def status(name=None, store=None):
    if name is None:
        runs = sorted(
            p.name for p in _settings().ROUNDS.glob("*-review-*") if p.is_dir()
        )
        return {"runs": runs}
    name = resolve_run(name, store)
    record = store_dir_for(name, store)
    if not (record / "run.json").exists():
        return {"run": name, "record": str(record), "note": "no run record here"}
    state = read_json(record / "run.json")
    continued = {
        t.get("parent_turn")
        for t in state.get("turns", [])
        if t.get("mode") == "continue"
    }
    return {
        "run": name,
        "record": str(record),
        "jailed": state.get("jailed"),
        "config": state["config"],
        "delta": state["delta"],
        "persona": personas.identity(state.get("persona")),
        "kind": state.get("kind", "consistency"),
        "uncollected_turns": _uncollected_turns(record, state),
        "turns": [
            {
                k: t.get(k)
                for k in (
                    "turn",
                    "mode",
                    "parent_turn",
                    "status",
                    "session_id",
                    "quota_stop",
                    "quota_scope",
                    "quota_resets_at",
                    "findings",
                    "progress",
                    "report_status",
                    "answer_source",
                    "find_only",
                    "report",
                    "warnings",
                )
            }
            # One line each: the leads themselves are in the record, and in
            # `quotes`, where they can be checked again at another revision.
            | {
                "quotations": quotes.summary(t["quotations"])
                if t.get("quotations")
                else None,
                "preload": _preload_line(state["config"]["harness"], t.get("preload")),
            }
            for t in state.get("turns", [])
        ],
        # Named here rather than left for the operator to infer, because the
        # recovery differs: an interrupted turn is continued in its session,
        # a refused one never ran and is relaunched. A turn a later `continue`
        # already took up is not offered again: listing it read as work still
        # owed, and continuing it twice pays for the same reading twice.
        "continuable": [
            t["turn"]
            for t in state.get("turns", [])
            if t.get("quota_stop") == "interrupted"
            and t.get("session_id")
            and t["turn"] not in continued
        ],
        # The run's latest turn, when a provider's limit stopped it, or the
        # turn pacing kept from starting: why, until when, and what goes on.
        "quota": _quota_status(name, state, continued),
    }


def _quota_status(name, state, continued):
    if paced := state.get("paced"):
        return {
            "kind": paced.get("kind"),
            "reason": paced.get("reason"),
            "resets": pacing.when(paced.get("until"))
            if paced.get("kind") != "budget"
            else "not by time; a new command starts a new budget",
            "next": paced.get("resume") or "the same `quirework sop review` command",
        }
    turns = state.get("turns", [])
    last = turns[-1] if turns else None
    if not last or last.get("status") not in ("quota-stopped", "quota-refused"):
        return None
    if last["turn"] in continued:
        return None
    resets = last.get("quota_resets_at")
    continuable = last.get("status") == "quota-stopped" and last.get("session_id")
    return {
        "kind": "interrupted" if continuable else "refused",
        "turn": last["turn"],
        "harness": state["config"]["harness"],
        "reason": f"{last.get('quota_scope')}: provider limit",
        "resets": pacing.when(resets)
        if isinstance(resets, (int, float))
        else (str(resets) if resets else "the provider stated no reset"),
        "next": f"quirework sop review continue {name}"
        if continuable
        else "launch a replacement run once the quota resets",
    }


# What each kind of review turn is doing, as a feed says it.
TURN_MODES = {
    "run": "a first reading",
    "resume": "resuming turn {parent} with the new commits",
    "fork": "a fork of turn {parent}",
    "continue": "continuing turn {parent} after a provider limit",
}


class Feed:
    """A review told as it runs: each turn's reading, and its report as written.

    A review keeps no trail, so its progress is read from what it already
    writes: a turn has started once its record holds a launch, and has ended
    once the run's own record lists it. The report is the review's side of
    the conversation. The reviewer writes it as it goes, and each change is
    printed as what that change added, so a side terminal reads the findings
    as they are found rather than when the turn is banked.
    """

    def __init__(self, name, store=None, *, history="all", show=None, width=None):
        self.name = name
        self.record = store_dir_for(name, store)
        self.repository = current_project().root
        self.history, self.show = history, show or feed.Show()
        self.page = feed.Page(width, who=len("reviewer"))
        self.active, self.seen, self.first, self.reports = {}, set(), True, {}
        if history == "none":
            # Taken now, not at the first poll: `run` creates the record after
            # following begins, and its first turn is not history.
            self.seen = {
                folder.name
                for folder in (self.record / "turns").glob("[0-9][0-9]")
                if (folder / "launch.json").is_file()
            }

    def header(self):
        return [
            f"following review {self.name}",
            f"  {shown(self.record)}  (interrupt to stop)",
        ]

    @staticmethod
    def _settled(path):
        """A record file's value, or None while it is missing or mid-write.

        A review writes its records by rename, but one run by a Quirework
        from before that rewrote them in place, and a poll can land between
        the truncation and the write. The next poll reads the whole file,
        as `room status` does a half-written line.
        """
        try:
            return read_json(path)
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    def poll(self):
        # None until `run` writes the record: it names the review first.
        state = self._settled(self.record / "run.json")
        if state is None:
            return []
        catching_up, self.first = self.first, False
        stamp = None if catching_up else time.time()
        done = {entry["turn"]: entry for entry in state.get("turns", [])}
        lines = []
        for follower, report in self.active.values():
            lines += follower.poll(stamp) + self._report(report)
        for folder in sorted((self.record / "turns").glob("[0-9][0-9]")):
            number = folder.name
            launch = (
                None if number in self.seen else self._settled(folder / "launch.json")
            )
            if launch is None:
                continue
            self.seen.add(number)
            lines += self._start(state, folder, launch)
            follower, report = self.active[number]
            lines += follower.poll(None if catching_up else stamp) + self._report(
                report
            )
        for number in [n for n in self.active if n in done]:
            follower, report = self.active.pop(number)
            lines += follower.finish(stamp) + self._report(report)
            lines += self._finished(done[number])
        return lines

    def _start(self, state, folder, launch):
        config = state["config"]
        mode, parent = launch.get("mode", "run"), launch.get("parent_turn")
        owner = parent if mode == "continue" and parent else folder.name
        reports = self.record / "turns" / owner / "report"
        follower = feed.Turn(
            self.page,
            "reviewer",
            config["harness"],
            folder / "events.jsonl",
            places=[
                (JAILED_REPORT, "report/", reports),
                (reports, "report/", reports),
                (self.repository, "", self.repository),
            ],
            private=launch.get("private_runtime"),
            show=self.show,
        )
        # A continuation writes on into the report its stopped turn began, so
        # it carries on from what that turn showed. A stopped turn this feed
        # never followed has shown nothing here, and its report is where the
        # continuation starts.
        path = reports / "report.md"
        if path not in self.reports:
            self.reports[path] = feed.Growing(path, at_end=mode == "continue")
        report = self.reports[path]
        self.active[folder.name] = (follower, report)
        doing = TURN_MODES.get(mode, mode).format(parent=parent)
        persona = (state.get("persona") or {}).get("profile", {}).get("label")
        who = f"reviewer ({persona})" if persona else "reviewer"
        return self.page.event(
            (folder / "launch.json").stat().st_mtime,
            f"{who} [{config['harness']}/{config.get('model')}] starts turn "
            f"{folder.name}: {doing}",
        )

    def _report(self, report):
        added = report.poll()
        if not added or not self.show.words:
            return []
        return self.page.block("reviewer, report.md", "\n".join(added))

    def _finished(self, entry):
        took = feed.duration(entry.get("seconds"))
        text = (
            f"reviewer finished turn {entry['turn']}: {entry.get('status')} in {took}"
        )
        if entry.get("findings") is not None:
            text += f", {entry['findings']} findings"
        if entry.get("report_status"):
            text += f", report says {entry['report_status']}"
        if entry.get("quota_stop"):
            text += f"; stopped on a provider limit ({entry['quota_stop']})"
        if entry.get("error"):
            text += f"; {entry['error']}"
        return self.page.event(None, text)


def run_name(scope):
    """The run a scope opens today, as `start` names it."""
    return f"{datetime.date.today().isoformat()}-review-{scope}"


HELP = """\
usage: quirework sop review [run | resume | continue | fork | status | watch | quotes | audit | prompt] ...

Cross-model editorial review of a delta. Procedure: docs/workflows.md.

  quirework sop review run SCOPE --range A..B --brief FILE --model M
      Open a dated review record under `runs.reviews` and take the first turn.
      --range HEAD reviews the uncommitted working tree instead.
  quirework sop review resume RUN --brief FILE [--range A..B]
      Hand the same reviewer the new commits and let it re-derive whether
      its findings are closed. Do NOT hand it the argument for why it was
      wrong: a reversal after that is not evidence.
  quirework sop review continue RUN [--from TURN]
      Continue a turn a provider quota limit cut in half, or one a Claude
      login renewed under the reviewer stopped (quota_scope: auth). It
      resumes that turn's own session with a short notice and no brief, and
      the reviewer keeps writing the SAME report: a quota stop costs the
      wall-clock wait, never the reading and reasoning already banked in the
      session. Use it whenever `status` shows a turn with quota_stop:
      interrupted; a restart pays for that work twice.
  quirework sop review fork RUN --brief FILE
      Branch the session to press a disagreement, leaving the first answer
      intact and quotable. A fork is a side branch: later resumes stay on
      the trunk unless you name the branch with --from TURN.
  quirework sop review status [RUN] [--short]
      Show collected turns and saved progress from uncollected turns.
      An uncollected turn may still be running; do not launch a duplicate.
      --short keeps only turn states, progress and what can be continued.
  quirework sop review watch RUN [--thinking]
      Follow a turn as it runs, from a second terminal: what the reviewer
      reads and runs, and each part of the report as it is written. Reads
      the record and changes nothing.
  quirework sop review quotes RUN [--turn TURN] [--at REV]
      Look for every quotation in the run's banked reports in the sources
      its paragraph cites, and list those not found: leads to read before
      weighing a finding, never verdicts. --at reads the cited files at a
      revision, such as the one reviewed, instead of the working tree.
  quirework sop review audit [--since REF] [--by records|trailers]
      Commits touching the configured reviewable paths that no review covers.
      By records (the default), a commit is covered when a completed,
      finished, uncompacted review turn's recorded range holds it, and the
      default range is what is about to be pushed (the upstream..HEAD); each
      covered commit names its reviews and their models. By trailers, the
      older reading: commits since the last one carrying a Review-Record:
      trailer (or Reviewed-by:, in older history) that carry none
      themselves. Advisory: whether an edit needed a foreign reviewer is a
      judgment, not a gate.
  quirework sop review prompt SCOPE --range A..B --brief FILE --model M
      Print the composed prompt and argv, launch nothing.

Every turn, and every prompt, first prints one line naming the harness, model,
effort, tools, context window, whether compaction is prevented or only
detected, and whether the reviewer is jailed.

--model takes a family (opus, terra, neon), resolved to the newest the
harness's own catalog lists, or a version that pins. Without --harness, a Claude
name goes to claude and anything else to codex; agy is always named, and takes
the efforts its catalog lists for the model. --effort defaults to xhigh.

Every turn prints where its report was banked, the receipt checks it already
passed (served model and effort, no compaction, find-only), the quotations the
report carries that are not in the sources it cites, what the harness loaded
into the reviewer's context before the prompt and how often the reviewer read
it again, and the next step, including the Review-Record: trailer and the
Assisted-by: line for the reviewing model that a commit using a finding
carries.

A frame may name {preloaded}, which tells the reviewer what its harness
already loaded, so the frame need not ask for it; the prompt prints any line
that still asks for such a file. A Codex run sizes Codex's limit on loaded
guides to the project's own, so they arrive whole rather than cut at 32 KiB.

New runs accept --persona ID (default: the configured project persona), --kind
consistency|procedure, and --paths-file FILE. With --range HEAD the file names
the files to review, read in full: new, untracked or git-ignored files
included, and on a clean tree too. With --range A..B it names path prefixes:
only the range's commits touching them are reviewed, and the rest are recorded
as left out. A resume keeps the run's paths. The persona is frozen; resume and
fork cannot select another one.

A new run gets the harness's web search and page fetch by default, since a
review is contextual and has no first impression to protect; --no-web closes
them, and the launch line names web=open or web=closed. The choice is recorded
and kept on every later turn. agy holds its web tools under any flags, so a
closed web is said in its brief and its stream is audited: a search there is a
warning on a report that is kept.

A new run also accepts --provenance, which binds this project's provenance
store into the jail read-only, so a reviewer can open the sessions a spec
trail points at with `quirework provenance show`. The store is resolved once
and kept on every later turn, and the preflight proves from inside the jail
that it reads as the host's before a model is paid for. Without it the jail
blanks $HOME, and the store and the per-user file naming it are out of view.

The reviewer must not be the model that made the edit. It runs read-only
with the whole repository visible, and jailed by default so a Claude
reviewer does not carry the operator's MEMORY.md; --no-jail is recorded and
announced, never silent.

All three harnesses resume their own session: codex by subcommand, claude by
--resume, agy by --conversation. Every resumed turn checks the session it
landed in against the one it asked for, so a harness that quietly opened a
new conversation fails loudly instead of branching the round off evidence
nobody read.
"""


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="quirework sop review",
        add_help=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=HELP,
    )
    parser.add_argument("-h", "--help", action="store_true")
    sub = parser.add_subparsers(dest="action")

    def common(p, *, needs_delta):
        p.add_argument(
            "--brief",
            required=True,
            help="Markdown file: review range and necessary tree context; "
            "reasoning belongs in commit bodies",
        )
        p.add_argument(
            "--range",
            dest="range_spec",
            required=needs_delta,
            default=None,
            help="git range A..B, or HEAD for the working tree",
        )
        p.add_argument(
            "--harness",
            default=None,
            choices=drivers.HARNESSES,
            help="default: claude for a Claude name (opus, fable, claude-...), "
            "otherwise codex; agy is never inferred",
        )
        p.add_argument(
            "--model",
            default=None,
            help="a family (e.g. opus, terra, neon), resolved to the "
            "newest the harness catalog lists, or a pinned version; required, "
            "and never the model that made the edit",
        )
        if needs_delta:
            p.add_argument("--persona", default="default")
            p.add_argument(
                "--kind", choices=("consistency", "procedure"), default="consistency"
            )
            p.add_argument(
                "--paths-file",
                help="newline-separated paths: files to read in full with "
                "--range HEAD (even ignored ones, even on a clean tree), or "
                "prefixes that filter a range's commits",
            )
            p.add_argument(
                "--no-web",
                action="store_true",
                help="close web search and page fetch (open by default); agy "
                "is told and its stream audited instead",
            )
            p.add_argument(
                "--provenance",
                action="store_true",
                help="also bind this project's provenance store, read-only, so "
                "the reviewer can read the sessions the spec trail points at",
            )
        p.add_argument(
            "--effort",
            default="xhigh",
            help="default xhigh; agy takes what its catalog lists for the model",
        )
        p.add_argument("--store", default=None)
        p.add_argument(
            "--no-jail",
            dest="jailed",
            action="store_false",
            help="run outside the bwrap jail; recorded as jailed=false",
        )
        p.add_argument(
            "--timeout",
            type=float,
            default=None,
            help="seconds before the reviewer is killed; its written "
            "report is still banked",
        )
        pacing.add_arguments(p)

    p = sub.add_parser("run", help="open a review run and take its first turn")
    p.add_argument("scope")
    common(p, needs_delta=True)
    p = sub.add_parser("prompt", help="print the composed prompt; launch nothing")
    p.add_argument("scope")
    common(p, needs_delta=True)
    for action, text in (
        ("resume", "hand the same reviewer the new commits"),
        ("fork", "branch the session to press a disagreement"),
    ):
        p = sub.add_parser(action, help=text)
        p.add_argument("run")
        p.add_argument(
            "--from",
            dest="from_turn",
            default=None,
            metavar="TURN",
            help="continue this turn's session instead of the trunk "
            "(the default skips fork turns, so a branch never "
            "silently becomes the trunk)",
        )
        common(p, needs_delta=False)
    # `continue` takes no brief and no range: a quota continuation re-sends
    # nothing, because everything it would re-send is already in the session.
    p = sub.add_parser("continue", help="continue a turn a provider quota cut")
    p.add_argument("run")
    p.add_argument("--from", dest="from_turn", default=None, metavar="TURN")
    p.add_argument("--store", default=None)
    p.add_argument("--no-jail", dest="jailed", action="store_false")
    p.add_argument("--timeout", type=float, default=None)
    pacing.add_arguments(p)
    p = sub.add_parser("status", help="collected turns and saved progress")
    p.add_argument("run", nargs="?")
    p.add_argument("--store", default=None)
    p.add_argument(
        "--short",
        action="store_true",
        help="only turn states, progress and what can be continued",
    )
    p = sub.add_parser(
        "watch", help="follow a review as it runs: turns, files and the report"
    )
    p.add_argument("run")
    p.add_argument("--store", default=None)
    p.add_argument(
        "--thinking", action="store_true", help="show the reviewer's reasoning"
    )
    p.add_argument("--poll", type=float, default=1.0)
    p.add_argument("--width", type=int, default=None)
    p = sub.add_parser(
        "quotes", help="check a run's quotations against the sources they cite"
    )
    p.add_argument("run")
    p.add_argument("--turn", default=None, metavar="TURN")
    p.add_argument(
        "--at",
        default=None,
        metavar="REV",
        help="read the cited files at this revision, such as the one reviewed",
    )
    p.add_argument("--store", default=None)
    p = sub.add_parser("audit", help="reviewable commits that no review covers")
    p.add_argument(
        "--since",
        default=None,
        help="ref or range; by records the default is upstream..HEAD, by "
        "trailers since the last commit carrying a review trailer",
    )
    p.add_argument(
        "--by",
        choices=("records", "trailers"),
        default="records",
        help="read coverage from the review records (default) or the trailers",
    )

    if argv is None:
        argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(HELP)
        return 0
    args = parser.parse_args(argv)
    if getattr(args, "help", False):
        print(HELP)
        return 0

    token = None
    if args.action in ("run", "resume", "fork", "continue"):
        try:
            token = pacing.activate(
                pacing.Pacer(
                    pacing.configured(args),
                    again=shlex.join(["quirework", "sop", "review", *argv]),
                )
            )
        except ValueError as exc:
            print(f"review: {exc}", file=sys.stderr)
            return 1
    try:
        if args.action in ("run", "prompt"):
            if not args.model:
                _fail(
                    "--model is required: the reviewer must not be the model "
                    "that made the edit, so there is no safe default"
                )
            # A turn tells its progress on stderr as it happens, so the
            # command's own log is not silent until the reviewer finishes.
            narrating = (
                feed.narrating(
                    Feed(
                        run_name(args.scope),
                        args.store,
                        history="none",
                        show=feed.BRIEF,
                    )
                )
                if args.action == "run"
                else nullcontext()
            )
            with narrating:
                result = start(
                    args.scope,
                    range_spec=args.range_spec,
                    brief=args.brief,
                    harness=args.harness or drivers.harness_for(args.model),
                    model=args.model,
                    effort=args.effort,
                    store=args.store,
                    jailed=args.jailed,
                    timeout=args.timeout,
                    dry_run=args.action == "prompt",
                    persona=args.persona,
                    kind=args.kind,
                    paths=Path(args.paths_file).read_text().splitlines()
                    if args.paths_file
                    else None,
                    web=not args.no_web,
                    provenance=args.provenance,
                )
            if args.action == "prompt":
                print(result["prompt"])
                print("\n--- argv ---")
                print(json.dumps(result["argv"], indent=2))
                if result["history"]:
                    print("\n--- history inside the jail ---")
                    print(json.dumps(result["history"], indent=2))
                return 0
        elif args.action in ("resume", "fork"):
            name = resolve_run(args.run, args.store)
            delta = (
                resolve_range(
                    args.range_spec, _kept_paths(name, args.store, args.range_spec)
                )
                if args.range_spec
                else None
            )
            with feed.narrating(
                Feed(name, args.store, history="none", show=feed.BRIEF)
            ):
                result = _turn(
                    name,
                    args.action,
                    Path(args.brief).read_text(),
                    store=args.store,
                    jailed=args.jailed,
                    timeout=args.timeout,
                    delta=delta,
                    from_turn=args.from_turn,
                )
        elif args.action == "continue":
            name = resolve_run(args.run, args.store)
            with feed.narrating(
                Feed(name, args.store, history="none", show=feed.BRIEF)
            ):
                result = _turn(
                    name,
                    "continue",
                    "",
                    store=args.store,
                    jailed=args.jailed,
                    timeout=args.timeout,
                    from_turn=args.from_turn,
                )
        elif args.action == "watch":
            following = Feed(
                resolve_run(args.run, args.store),
                args.store,
                show=feed.Show(thinking=args.thinking),
                width=args.width,
            )
            print("\n".join(following.header()), file=sys.stderr)
            try:
                feed.watch(following, poll=args.poll)
            except KeyboardInterrupt:
                pass
            return 0
        elif args.action == "status":
            result = status(args.run, args.store)
            if args.short:
                result = short_status(result)
        elif args.action == "quotes":
            result = requote(
                resolve_run(args.run, args.store),
                turn=args.turn,
                at=args.at,
                store=args.store,
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        elif args.action == "audit":
            result = audit(args.since, args.by)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        else:
            print(HELP)
            return 0
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if result.get("quota"):
            pacing.say(pacing.notice(result["quota"]))
        if result.get("status") in ("quota-stopped", "quota-refused"):
            return pacing.EXIT_QUOTA
        return 0 if result.get("status", "completed") == "completed" else 1
    except pacing.Stop as stop:
        # Nothing was launched: the account stood past a pacing line.
        pacing.say(pacing.notice(stop.record()))
        return pacing.EXIT_QUOTA
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"review: {exc}", file=sys.stderr)
        return 1
    finally:
        pacing.deactivate(token)


if __name__ == "__main__":
    raise SystemExit(main())

"""Explicit project configuration and operation-local service context.

A Project is immutable and independent of the installed package location.
CLI and Python callers select it once per operation. Context variables carry
that selection through internal helpers without mutable module-level paths;
thread submissions capture the selection explicitly.
"""

from __future__ import annotations

import contextvars
import copy
import hashlib
import importlib
import json
import os
import posixpath
import sys
import tempfile
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from threading import RLock
from typing import Any, Callable, Iterator, Mapping, NamedTuple

from quirework import settings as _settings


class ConfigurationError(ValueError):
    """A project configuration cannot be used as declared."""


# The configuration schema this release reads. Schema 1 kept everything about
# the written work in one [book] section; schema 2 splits it by job, so a
# project that never renders through Quirework still declares its spec.
SCHEMA = 2

# The top-level keys a project file may hold. Anything else is refused, so a
# misspelled or retired section fails loudly instead of being read as absent.
SECTIONS = frozenset(
    {
        "schema",
        "project",
        "manuscript",
        "publish",
        "text",
        "provenance",
        "sops",
        "runs",
        "providers",
        "checks",
        "extensions",
        "usage",
        "pacing",
    }
)


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value


def _plain(value):
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_plain(v) for v in value]
    return value


def _merge(base, overlay, origins, source, prefix=""):
    for key, value in overlay.items():
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            if key in base and not isinstance(base[key], dict):
                raise ConfigurationError(
                    f"{source}: {name} changes a value into a table"
                )
            _merge(base.setdefault(key, {}), value, origins, source, name)
        else:
            base[key] = value
            origins[name] = str(source)


# Every key [provenance] reads. The section names paths into a private corpus,
# so a key nothing reads is refused rather than ignored: ignored, a misspelled
# or retired path would leave a command reading nothing and reporting an empty
# corpus as if it were the real one.
PROVENANCE_KEYS = frozenset(
    {
        "enabled",
        "root",
        "store",
        "store_dir",
        "coldread",
        "coldread_policy",
        "metrics_policy",
        "human_input",
        "redpen",
        "rulings",
        "redaction_policy",
        "redaction_markers",
        "rendered",
        "reports",
    }
)


def _check_provenance(values, origins):
    section = values.get("provenance") or {}
    unknown = sorted(set(section) - PROVENANCE_KEYS)
    if unknown:
        where = origins.get(f"provenance.{unknown[0]}", "configuration")
        raise ConfigurationError(
            f"{where}: unknown provenance keys: "
            + ", ".join(f"provenance.{key}" for key in unknown)
            + ". The configuration guide's 'Provenance' section lists the keys; "
            "captured sessions live in the store that provenance.store names"
        )


# Settings a release withdrew, each with what replaced it. Refused rather than
# ignored: a project still setting one believes something the tool no longer
# does, and an ignored key would let it go on believing it.
RETIRED = {
    "providers.validation_record": (
        "a launch now proves its runner blind at the exact installed version "
        "and keeps that record per machine, under the project's cache. Delete "
        "the setting, and the file it named"
    ),
}


# Settings a release renamed, each with its new name, any setting the old name
# implied, and, where the setting changed shape as well as name, how an old
# value reads in the new shape. Refused under the old name, with the new one: a
# project still using it would otherwise have its register read as absent. A
# tool reading a revision committed before the rename translates it instead
# (`translate_renamed`), so older history stays readable.
class Renamed(NamedTuple):
    new: str
    implied: Mapping = MappingProxyType({})
    # An old value in the new shape, for a revision committed before the
    # rename. What the old shape could not say stays unsaid: the translated
    # value is read, never validated as today's configuration is.
    convert: Callable | None = None
    # How the new shape is written, for the refusal: a pointer to the new
    # name alone would leave the old value to be pasted under it.
    shape: str = ""


# The roles a supplement declares. Tests apply the spec to a case and record
# the result, so `spec notes --coverage` counts them; expressions tell the
# spec to a reader, as an explainer does, and are held to the same citation
# and quotation checks without being counted.
SUPPLEMENT_ROLES = ("tests", "expressions")


RENAMED = {
    "manuscript.sources": Renamed(
        "manuscript.related_work", {"manuscript.related_work_shape": "entries"}
    ),
    "manuscript.source_copies": Renamed("manuscript.related_work_copies"),
    "manuscript.references": Renamed(
        "manuscript.related_work", {"manuscript.related_work_shape": "prose"}
    ),
    "manuscript.references_public": Renamed("manuscript.related_work_public"),
    "manuscript.companion_dirs": Renamed(
        "manuscript.supplements",
        convert=lambda dirs: [{"path": d} for d in dirs],
        shape=(
            ", one [[manuscript.supplements]] table per directory, each with "
            "its path and its role, tests or expressions"
        ),
    ),
    "manuscript.companion_anchors": Renamed("manuscript.supplement_anchors"),
}


def _setting(values, key):
    node = values
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def translate_renamed(values):
    """``values``, a parsed configuration, with each renamed setting under its
    new name and the settings its old name implied. For a tool reading a
    revision committed before a rename, where today's names would refuse it.
    An old and a new name that cannot both hold, such as two old registers
    renamed into one, raise ``ValueError``. The settings of a removed feature
    are left out, since nothing reads them any more."""
    out = copy.deepcopy(values)
    for key, _ in _removed(out, REMOVED):
        _drop(out, key)
    claimed: dict[str, str] = {}
    for key, (new, implied, convert, _) in RENAMED.items():
        old = _setting(out, key)
        if old is None:
            continue
        if convert is not None:
            old = convert(old)
        for target, value in ((new, old), *implied.items()):
            held = _setting(out, target)
            if target in claimed or (held is not None and held != value):
                raise ValueError(
                    f"{key} is renamed {target}, which the configuration already sets"
                )
            claimed[target] = key
            *parents, leaf = target.split(".")
            node = out
            for part in parents:
                node = node.setdefault(part, {})
            node[leaf] = value
        *parents, leaf = key.split(".")
        node = out
        for part in parents:
            node = node[part]
        del node[leaf]
    return out


# Features removed whole since release REMOVED_AFTER, the last that had them,
# each with the settings that served it. A leftover key is set aside with a
# warning that names the feature, and never stops a command: a capture hook
# runs with nobody watching, and the session it would fail to save may have no
# other copy. A `*` stands for one name the project chose.
REMOVED_AFTER = "0.4.1"
REMOVED: dict[str, tuple[str, ...]] = {}


def _named(values, pattern):
    """The dotted keys of ``values`` that ``pattern`` names."""
    head, _, rest = pattern.partition(".")
    if not isinstance(values, Mapping):
        return
    for name in list(values) if head == "*" else [head]:
        if name not in values:
            continue
        if not rest:
            yield name
        else:
            for below in _named(values[name], rest):
                yield f"{name}.{below}"


def _removed(values, table):
    """``(key, feature)`` for each setting in ``values`` a removed feature read."""
    return [
        (key, feature)
        for feature, patterns in table.items()
        for pattern in patterns
        for key in _named(values, pattern)
    ]


def _drop(values, key):
    """Delete the dotted ``key`` from the nested tables of ``values``."""
    *parents, leaf = key.split(".")
    for part in parents:
        values = values[part]
    del values[leaf]


# Warnings already printed: a command loads its configuration more than once,
# and hears of a leftover once.
_WARNED: set[str] = set()


def _set_aside_removed(values, origins):
    """Take every removed setting out of ``values`` and ``origins`` and warn of
    it on stderr, in one line per file."""
    found = []
    for key, feature in _removed(values, REMOVED):
        of = [k for k in origins if k == key or k.startswith(key + ".")]
        found.append((str(origins[of[0]]) if of else "configuration", key, feature))
        _drop(values, key)
        for origin in of:
            del origins[origin]
    for file in dict.fromkeys(file for file, _, _ in found):
        line = (
            f"quirework: warning: {file}: these settings serve features removed "
            f"since release {REMOVED_AFTER} and are ignored, so delete them: "
            + ", ".join(f"{key} ({feat})" for f, key, feat in found if f == file)
        )
        if line not in _WARNED:
            _WARNED.add(line)
            print(line, file=sys.stderr)


def _check_retired(values, origins):
    for key, (new, implied, _, shape) in RENAMED.items():
        if _setting(values, key) is not None:
            where = origins.get(key, "configuration")
            also = "".join(
                f', with {k.rpartition(".")[2]} = "{v}" beside it, which the '
                "old name meant"
                for k, v in implied.items()
            )
            raise ConfigurationError(f"{where}: {key} is renamed {new}{shape}{also}")
    for key, why in RETIRED.items():
        if _setting(values, key) is not None:
            where = origins.get(key, "configuration")
            raise ConfigurationError(f"{where}: {key} is retired: {why}")


@dataclass(frozen=True)
class Project:
    root: Path
    settings: Mapping[str, Any]
    origins: Mapping[str, str]
    config_file: Path | None = None
    _policy_cache: dict = field(default_factory=dict, compare=False, repr=False)
    _scratch: dict = field(default_factory=dict, compare=False, repr=False)
    _policy_lock: Any = field(default_factory=RLock, compare=False, repr=False)

    @classmethod
    def load(cls, source: str | Path | None = None, *, overrides=None):
        if source is None:
            explicit = os.environ.get("QUIREWORK_PROJECT")
            if explicit:
                return cls.load(explicit, overrides=overrides)
            cwd = Path.cwd().resolve()
            config = next(
                (
                    p / "quirework.toml"
                    for p in (cwd, *cwd.parents)
                    if (p / "quirework.toml").is_file()
                ),
                None,
            )
            root = config.parent if config else cwd
        else:
            candidate = Path(source).expanduser().resolve()
            config = candidate / "quirework.toml" if candidate.is_dir() else candidate
            if not config.is_file():
                raise ConfigurationError(f"project configuration not found: {config}")
            root = config.parent
        values, origins = {}, {}
        if config:
            for path in (config, root / "quirework.local.toml"):
                if path == config or path.exists():
                    try:
                        data = tomllib.loads(path.read_text(encoding="utf-8"))
                    except (OSError, tomllib.TOMLDecodeError) as exc:
                        raise ConfigurationError(f"cannot read {path}: {exc}") from exc
                    unknown = set(data) - SECTIONS
                    if "book" in unknown:
                        raise ConfigurationError(
                            f"{path}: the [book] section is retired. Schema 2 "
                            "splits it into [manuscript] (what is written) and "
                            "[publish] (how it is rendered); the configuration "
                            "guide's 'From schema 1' table maps every key"
                        )
                    if unknown:
                        raise ConfigurationError(
                            f"{path}: unknown sections: {', '.join(sorted(unknown))}"
                        )
                    _merge(values, data, origins, path)
            if type(values.get("schema")) is not int or values["schema"] != SCHEMA:
                raise ConfigurationError(f"{config}: schema must be {SCHEMA}")
        if overrides:
            _merge(values, overrides, origins, root / "<invocation>")
        _set_aside_removed(values, origins)
        _check_provenance(values, origins)
        _check_retired(values, origins)
        return cls(root, _freeze(values), _freeze(origins), config)

    @classmethod
    def from_settings(cls, root, settings):
        """Construct an isolated project for a library caller or test."""
        root = Path(root).expanduser().resolve()
        origins = {}
        values = {}
        _merge(values, copy.deepcopy(settings), origins, root / "quirework.toml")
        _set_aside_removed(values, origins)
        _check_provenance(values, origins)
        _check_retired(values, origins)
        return cls(root, _freeze(values), _freeze(origins))

    def get(self, key, default=None):
        _settings.note("", key)
        value = self.settings
        for part in key.split("."):
            if not isinstance(value, Mapping) or part not in value:
                return _settings.watched(default, "", key)
            value = value[part]
        return _settings.watched(_plain(value), "", key)

    def path(self, key, default=None):
        value = self.get(key, default)
        if (
            key == "provenance.coldread"
            and self.get(key) is None
            and self.get("provenance.root") is not None
        ):
            return self.path("provenance.root") / "coldread"
        if value is None:
            raise ConfigurationError(f"configure {key} in quirework.toml")
        if not isinstance(value, (str, Path)) or not str(value).strip():
            raise ConfigurationError(f"{key} must be a nonempty path")
        path = Path(value).expanduser()
        base = Path(self.origins[key]).parent if key in self.origins else self.root
        return (path if path.is_absolute() else base / path).resolve()

    def paths(self, key):
        """A key naming one path or an ordered list of them, each resolved as
        `path` resolves one. A list keeps its order. An empty list, an entry
        that is not a nonempty path, and a file named twice are refused, since
        each leaves whoever reads the setting guessing what was meant."""
        value = self.get(key)
        if not isinstance(value, (list, tuple)):
            return [self.path(key)]
        if not value:
            raise ConfigurationError(f"{key} names no file; list at least one")
        base = Path(self.origins[key]).parent if key in self.origins else self.root
        out = []
        for entry in value:
            if not isinstance(entry, (str, Path)) or not str(entry).strip():
                raise ConfigurationError(f"{key} must list nonempty paths")
            path = Path(entry).expanduser()
            resolved = (path if path.is_absolute() else base / path).resolve()
            if resolved in out:
                raise ConfigurationError(f"{key} names {entry} twice")
            out.append(resolved)
        return out

    def _check_related_work(self):
        """The related-work settings, each of which needs the register and
        some of which need its shape: a file is prose or entries, and says
        which, since the same file reads either way; a glob is entries."""
        key = "manuscript.related_work"
        found = self.get(key)
        shape = self.get(f"{key}_shape")
        for dependent in (
            f"{key}_shape",
            f"{key}_copies",
            f"{key}_public",
            f"{key}_stances",
            f"{key}_flags",
            f"{key}_notes",
            f"{key}_index",
        ):
            if found is None and self.get(dependent) is not None:
                raise ConfigurationError(
                    f"{dependent} describes a related-work register, and {key} "
                    "names none"
                )
        if found is None:
            return
        glob = any(c in str(found) for c in "*?[")
        if shape is not None and shape not in ("prose", "entries"):
            raise ConfigurationError(f"{key}_shape must be 'prose' or 'entries'")
        if glob and shape == "prose":
            raise ConfigurationError(
                f"{key} is a glob, one file per work, so its shape is entries"
            )
        if not glob:
            if shape is None:
                raise ConfigurationError(
                    f"{key} names one file: set {key}_shape to 'prose' (an "
                    "essay about the related work, with no works to cite) or "
                    "'entries' (one work per ## section)"
                )
            if not self.path(key).is_file():
                raise ConfigurationError(
                    f"configured related-work register is missing: {self.path(key)}"
                )
        copies = self.get(f"{key}_copies")
        if copies is not None:
            if "{slug}" not in str(copies):
                raise ConfigurationError(
                    f"{key}_copies must contain {{slug}}, e.g. "
                    "'research/copies/{slug}.txt'"
                )
            if shape == "prose":
                raise ConfigurationError(
                    f"{key}_copies captures works, and a prose register holds none"
                )
        shown = self.get(f"{key}_public")
        if shown is not None and not isinstance(shown, bool):
            raise ConfigurationError(f"{key}_public must be true or false")
        for words in ("stances", "flags"):
            declared = self.get(f"{key}_{words}")
            if declared is None:
                continue
            if shape == "prose":
                raise ConfigurationError(
                    f"{key}_{words} describes the links of works, and a prose "
                    "register holds none"
                )
            if not isinstance(declared, (list, tuple)) or not all(
                isinstance(w, str) and w.strip() and "," not in w and "." not in w
                for w in declared
            ):
                raise ConfigurationError(
                    f"{key}_{words} is a list of words, each without a comma or "
                    "a full stop, since a stance line separates them with those"
                )
            if len(set(declared)) != len(declared):
                raise ConfigurationError(f"{key}_{words} names a word twice")
        kept = self.get(f"{key}_notes")
        if kept is not None:
            if shape == "prose":
                raise ConfigurationError(
                    f"{key}_notes relates works, and a prose register holds none"
                )
            if not isinstance(kept, str) or not any(c in kept for c in "*?["):
                raise ConfigurationError(
                    f"{key}_notes is a glob with one file per note, such as "
                    "'research/notes/*.md'"
                )
        listed = self.get(f"{key}_index")
        if listed is not None:
            if shape == "prose":
                raise ConfigurationError(
                    f"{key}_index lists works, and a prose register holds none"
                )
            if not isinstance(listed, str) or not listed.strip():
                raise ConfigurationError(f"{key}_index must name a file")
            where = (self.root / listed).resolve()
            if not where.is_relative_to(self.root.resolve()):
                raise ConfigurationError(
                    f"{key}_index names {listed}, outside the project"
                )
            if where.match(str((self.root / str(found)).resolve())) or (
                kept is not None and where.match(str((self.root / kept).resolve()))
            ):
                raise ConfigurationError(
                    f"{key}_index names {listed}, which the register reads as a "
                    "record; keep the listings outside the records' glob"
                )
        if self.get(f"{key}_stances") == []:
            raise ConfigurationError(
                f"{key}_stances declares no stance, so every link would be "
                "refused; name the stances, or leave the setting out"
            )

    def _check_supplements(self):
        """The supplements, each a table with a path and a role. A role is
        what decides which checks count an entry, so a supplement without one
        is refused rather than read as either. Checked here, where a command
        needs the manuscript, and not when a project is built: a revision
        committed before the setting existed translates its directories with
        no role, and is read, never validated."""
        key = "manuscript.supplements"
        found = self.get(key)
        if found is None:
            return
        if not isinstance(found, (list, tuple)):
            raise ConfigurationError(
                f"{key} is a list of tables: write each as [[{key}]] with a path "
                "and a role"
            )
        seen: dict[str, str] = {}
        for i, entry in enumerate(found, 1):
            if not isinstance(entry, Mapping):
                raise ConfigurationError(
                    f"{key} entry {i} is not a table: write it as [[{key}]] with a "
                    "path and a role"
                )
            unknown = set(entry) - {"path", "role", "unit_pointers"}
            if unknown:
                raise ConfigurationError(
                    f"{key} entry {i} sets {', '.join(sorted(unknown))}; a "
                    "supplement has a path, a role and, optionally, "
                    "unit_pointers"
                )
            path = entry.get("path")
            if not isinstance(path, str) or not path.strip():
                raise ConfigurationError(f"{key} entry {i} needs a nonempty path")
            role = entry.get("role")
            if role not in SUPPLEMENT_ROLES:
                raise ConfigurationError(
                    f"{key} entry {i} ({path}) needs a role: "
                    + " or ".join(f"'{r}'" for r in SUPPLEMENT_ROLES)
                    + ". Tests apply the spec and are counted by `spec notes "
                    "--coverage`; expressions tell it to a reader."
                )
            pointers = entry.get("unit_pointers", True)
            if not isinstance(pointers, bool):
                raise ConfigurationError(
                    f"{key} entry {i} ({path}) sets unit_pointers to "
                    f"{pointers!r}; it is true, the default, when an entry may "
                    "name the units that tell what it rests on, or false when "
                    "its entries rest on the spec alone"
                )
            # One directory, however it is spelled: `drills`, `drills/` and
            # `./drills` are the same supplement and take one role.
            folded = posixpath.normpath(path.strip())
            if folded in seen:
                raise ConfigurationError(
                    f"{key} names the directory {folded} twice, as "
                    f"{seen[folded]} and {path}; a supplement names its "
                    "directory once, with one role"
                )
            seen[folded] = path

    def _check_spec_index(self):
        """The generated index's files: a table naming a Markdown file, a
        JSON file or both, each inside the project and neither a spec file,
        since the index is written over whatever it names."""
        key = "manuscript.spec_index"
        found = self.get(key)
        if found is None:
            return
        if not isinstance(found, Mapping) or not found:
            raise ConfigurationError(
                f"{key} is a table naming the index's files: markdown, json or both"
            )
        unknown = set(found) - {"markdown", "json"}
        if unknown:
            raise ConfigurationError(
                f"{key} sets {', '.join(sorted(unknown))}; the index is written "
                "as markdown, json or both"
            )
        from quirework.manuscript import manifest

        spec = set()
        if self.get("manuscript.spec") is not None:
            for path in self.paths("manuscript.spec"):
                spec.add(path)
                if manifest.is_manifest(path) and path.is_file():
                    spec.update(manifest.read(path).files())
        for fmt, value in found.items():
            if not isinstance(value, str) or not value.strip():
                raise ConfigurationError(f"{key}.{fmt} must name a file")
            path = (self.root / value).resolve()
            if not path.is_relative_to(self.root.resolve()):
                raise ConfigurationError(
                    f"{key}.{fmt} names {value}, outside the project"
                )
            if path in {p.resolve() for p in spec}:
                raise ConfigurationError(
                    f"{key}.{fmt} names {value}, a spec file the index would overwrite"
                )
        if found.get("markdown") and found.get("markdown") == found.get("json"):
            raise ConfigurationError(f"{key} names one file for both formats")

    def _check_spec_summaries(self):
        """The summaries' label, their word limits and the digest. The limits
        and the digest mean nothing without summaries, so each requires the
        label, and the digest, written over whatever it names, lies inside the
        project and is neither a spec file nor one of the index's files."""
        label = self.get("manuscript.spec_summary_label")
        if label is not None and (
            not isinstance(label, str)
            or not label.strip()
            or label != label.strip()
            or "\n" in label
        ):
            raise ConfigurationError(
                "manuscript.spec_summary_label is the text a summary opens with "
                "in bold, such as 'Summary.', with no space at either end"
            )
        for key in (
            "manuscript.spec_summary_words",
            "manuscript.spec_summary_min_words",
            "manuscript.spec_summary_opening_words",
            "manuscript.spec_digest",
        ):
            if self.get(key) is not None and label is None:
                raise ConfigurationError(
                    f"{key} serves the summaries manuscript.spec_summary_label "
                    "turns on; set the label too, or remove it"
                )
        for key in (
            "manuscript.spec_summary_words",
            "manuscript.spec_summary_min_words",
            "manuscript.spec_summary_opening_words",
        ):
            words = self.get(key)
            if words is not None and (
                not isinstance(words, int) or isinstance(words, bool) or words < 1
            ):
                raise ConfigurationError(f"{key} is a whole number of words, 1 or more")
        # A lower bound above the limit would name every summary, one way or
        # the other; equal bounds ask for one exact length, which is allowed.
        least = self.get("manuscript.spec_summary_min_words")
        if least is not None:
            from quirework.manuscript import specsummary

            most = specsummary.word_limit(self)
            if least > most:
                raise ConfigurationError(
                    f"manuscript.spec_summary_min_words is {least}, above the "
                    f"{most}-word limit on a summary (manuscript.spec_summary_words, "
                    f"{specsummary.DEFAULT_WORDS} unless set); lower it, or raise "
                    "the limit"
                )
        key = "manuscript.spec_digest"
        if self.get(key) is None:
            return
        digest = self.path(key)
        if not digest.is_relative_to(self.root.resolve()):
            raise ConfigurationError(
                f"{key} names {self.get(key)}, outside the project"
            )
        from quirework.manuscript import manifest

        if self.get("manuscript.spec") is not None:
            for path in self.paths("manuscript.spec"):
                held = [path]
                if manifest.is_manifest(path) and path.is_file():
                    held += manifest.read(path).files()
                if digest in {p.resolve() for p in held}:
                    raise ConfigurationError(
                        f"{key} names {self.get(key)}, a spec file the digest "
                        "would overwrite"
                    )
        index = self.get("manuscript.spec_index") or {}
        for fmt, value in index.items():
            if isinstance(value, str) and (self.root / value).resolve() == digest:
                raise ConfigurationError(
                    f"{key} names {self.get(key)}, the index's {fmt} file"
                )

    def path_at(self, root, key, default=None):
        """Apply a configured layout to an explicitly supplied project root."""
        value = self.get(key, default)
        if value is None:
            raise ConfigurationError(f"configure {key} in quirework.toml")
        path = Path(value).expanduser()
        return path.resolve() if path.is_absolute() else (Path(root) / path).resolve()

    @property
    def chapter_subdir(self):
        source = self.path("manuscript.source")
        chapters = self.path("manuscript.chapters")
        try:
            return chapters.relative_to(source)
        except ValueError as exc:
            raise ConfigurationError(
                "manuscript.chapters must be inside manuscript.source"
            ) from exc

    @property
    def state_root(self):
        default = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
        identity = hashlib.sha256(os.fsencode(self.root)).hexdigest()[:20]
        return self.path("runs.store", str(default / "quirework/projects" / identity))

    @property
    def cache_root(self):
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
        identity = hashlib.sha256(os.fsencode(self.root)).hexdigest()[:20]
        return self.path("project.cache", str(base / "quirework" / identity))

    def scratch_dir(self, name):
        """A private directory for an artifact that must NOT outlive the run.

        Not the cache: nothing collects `~/.cache` on its own, so a derived
        dump left there is permanent by default, and this tool's dumps include
        verbatim human prompts. `$XDG_RUNTIME_DIR` is per-user, already 0700,
        on tmpfs and emptied at logout, which is what this artifact wants.
        Where there is none (macOS, a container, a cron context) fall back to
        `tempfile`, which honors `$TMPDIR` and creates the directory with an
        unpredictable name. One directory per project instance, so everything
        inside one `project_scope` shares it and two runs never collide.
        """
        cached = self._scratch.get(name)
        if cached is not None:
            return cached
        made = Path(
            tempfile.mkdtemp(prefix=f"quirework-{name}-", dir=private_tmp_parent())
        )
        self._scratch[name] = made
        return made

    def account_state(self, provider):
        account = self.get(f"providers.{provider}.account", "default")
        if not isinstance(account, str) or not account:
            raise ConfigurationError(
                f"providers.{provider}.account must be a nonempty string"
            )
        identity = hashlib.sha256(account.encode()).hexdigest()[:20]
        default = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
        return self.path(
            f"providers.{provider}.state",
            str(default / "quirework/accounts" / provider / identity),
        )

    def data(self, key, default=None):
        """Read project-owned TOML or JSON data; absence is optional only if undeclared."""
        if self.get(key) is None:
            return copy.deepcopy(default)
        path = self.path(key)
        with self._policy_lock:
            if path not in self._policy_cache:
                try:
                    text = path.read_text(encoding="utf-8")
                    value = (
                        tomllib.loads(text)
                        if path.suffix == ".toml"
                        else json.loads(text)
                    )
                except (OSError, json.JSONDecodeError, tomllib.TOMLDecodeError) as exc:
                    raise ConfigurationError(
                        f"cannot read {key} from {path}: {exc}"
                    ) from exc
                self._policy_cache[path] = _freeze(value)
            return _settings.watched(_plain(self._policy_cache[path]), key, "")

    def require(self, component):
        if component == "provenance":
            if not self.get("provenance.enabled", False):
                raise ConfigurationError(
                    "provenance is not configured; enable it and declare "
                    "provenance.root and provenance.store"
                )
            root = self.path("provenance.root")
            if not root.is_dir():
                raise ConfigurationError(
                    f"configured provenance directory is missing: {root}"
                )
            # An enabled corpus whose store is missing or belongs to another
            # project is refused here, before a command reads it as empty.
            from quirework.provenance import store

            store.open_store(self)
        elif component == "manuscript":
            source = self.path("manuscript.source")
            if not source.is_dir():
                raise ConfigurationError(
                    f"configured manuscript source directory is missing: {source}"
                )
            # The layout is the format's to validate, so a format added as an
            # extension is held to its own rules rather than to a list here.
            from quirework.manuscript import formats

            with project_scope(self):
                formats.current().validate(self)
            # The spec may be several shared files, read as one register.
            spec = []
            if self.get("manuscript.spec") is not None:
                spec = self.paths("manuscript.spec")
                for path in spec:
                    if not path.is_file():
                        raise ConfigurationError(
                            f"configured spec file is missing: {path}"
                        )
            # The published part of that register is named from its own files,
            # so a file the spec does not list cannot be published by mistake.
            if self.get("manuscript.spec_public") is not None:
                for path in self.paths("manuscript.spec_public"):
                    if path not in spec:
                        raise ConfigurationError(
                            f"manuscript.spec_public names {path}, which "
                            f"manuscript.spec does not list"
                        )
            # The related-work register cites the spec, so `spec notes --check`
            # reads it; whether it is published beside the spec is the
            # project's to say, and nothing is published by default.
            self._check_related_work()
            self._check_supplements()
            self._check_spec_index()
            self._check_spec_summaries()
            key = "manuscript.review_notes"
            if self.get(key) is not None and not self.path(key).is_file():
                raise ConfigurationError(
                    f"configured review-notes file is missing: {self.path(key)}"
                )
            unit_spec = self.get("manuscript.unit_spec")
            if unit_spec is not None and "{slug}" not in str(unit_spec):
                raise ConfigurationError(
                    "manuscript.unit_spec must contain {slug}, e.g. "
                    "'specs/{slug}/spec.md'"
                )
            if self.get("manuscript.spec_trail") is not None:
                # The trail mirrors the spec's sections, so it means nothing
                # without one. The file itself may not exist yet: the first
                # breadcrumb creates it.
                if self.get("manuscript.spec") is None and unit_spec is None:
                    raise ConfigurationError(
                        "manuscript.spec_trail follows the spec's sections; configure "
                        "manuscript.spec or manuscript.unit_spec too, or remove "
                        "manuscript.spec_trail"
                    )
                trail = self.path("manuscript.spec_trail")
                if trail.is_dir():
                    raise ConfigurationError(
                        f"manuscript.spec_trail names a directory, not a file: {trail}"
                    )
            if self.get("manuscript.spec_trail_leads") is not None:
                # The backfill ledger holds leads for the trail's sections, so it
                # means nothing without a trail. Its directory is made on first use.
                if self.get("manuscript.spec_trail") is None:
                    raise ConfigurationError(
                        "manuscript.spec_trail_leads keeps leads for a spec trail; "
                        "configure manuscript.spec_trail too, or remove it"
                    )
                leads = self.path("manuscript.spec_trail_leads")
                if leads.exists() and not leads.is_dir():
                    raise ConfigurationError(
                        f"manuscript.spec_trail_leads names a file, not a directory: {leads}"
                    )
        elif component == "publish":
            # A publisher renders the manuscript, so it needs everything the
            # manuscript does before anything of its own.
            self.require("manuscript")
            from quirework.publish import targets

            targets.validate(self)

    def overlay(self, prefix, table_key, drop=()):
        """This project with the table at ``table_key`` laid over ``prefix``.

        A publish target's table is read as its `[publish]`: each key it
        declares replaces the shared one, and keeps the origin of the file that
        declared it, so a relative path still resolves against that file. The
        keys in ``drop`` leave ``prefix`` first. The result is a project like
        any other; nothing is mutated.
        """
        values = copy.deepcopy(_plain(self.settings))
        origins = dict(self.origins)
        table = self.get(table_key) or {}
        section = values.setdefault(prefix, {})
        for key in drop:
            section.pop(key, None)
        for key, value in table.items():
            section[key] = copy.deepcopy(value)
            declared = f"{table_key}.{key}"
            for origin_key in self.origins:
                if origin_key == declared or origin_key.startswith(declared + "."):
                    rest = origin_key[len(table_key) + 1 :]
                    origins[f"{prefix}.{rest}"] = self.origins[origin_key]
        return Project(self.root, _freeze(values), _freeze(origins), self.config_file)

    def replaced(self, values):
        """This project with each dotted key in ``values`` set to its value.

        A view of the same project with a few settings moved, such as a
        derived edition rendered through the book's own pipeline as if it
        were the book. A replaced path resolves against the project root
        unless it is absolute. The result is a project like any other;
        nothing is mutated.
        """
        settings = copy.deepcopy(_plain(self.settings))
        origins = dict(self.origins)
        for key, value in values.items():
            *parents, leaf = key.split(".")
            table = settings
            for part in parents:
                table = table.setdefault(part, {})
            table[leaf] = copy.deepcopy(value)
            for origin_key in list(origins):
                if origin_key == key or origin_key.startswith(key + "."):
                    del origins[origin_key]
        return Project(self.root, _freeze(settings), _freeze(origins), self.config_file)

    def describe(self):
        return {
            "root": str(self.root),
            "configuration": str(self.config_file) if self.config_file else None,
            "settings": _plain(self.settings),
            "origins": dict(self.origins),
        }

    def invoke(self, command, argv=()):
        """Run a declared command against this project without changing cwd."""
        from .cli import invoke

        return invoke(command, list(argv), project=self)


_CURRENT: contextvars.ContextVar[Project | None] = contextvars.ContextVar(
    "quirework_project", default=None
)


def private_tmp_parent() -> Path | None:
    """Where a directory that must not outlive its command belongs.

    `$XDG_RUNTIME_DIR` where the session has one: per-user, 0700, on tmpfs and
    emptied at logout. Otherwise None, which sends `tempfile` to `$TMPDIR`
    under a name nobody can predict.
    """
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    return Path(runtime) if runtime and Path(runtime).is_dir() else None


# Every key the per-user configuration reads. The file holds what belongs to the
# person rather than to one project, and it is a file rather than a variable in
# a shell profile because a program the person's shell did not start (a hook a
# harness runs, an editor opened from a launcher) never sees what the profile
# exported, while every program can read a file. Strict like a project's: a
# misspelled key would otherwise leave its default in force without a word.
USER_KEYS = {
    "copies": frozenset({"log", "author"}),
    "kindle": frozenset({"inbox", "targets", "reader_targets"}),
    "provenance": frozenset({"home"}),
    # How seats are paced against an account's windows: an account belongs to
    # the person, so its pacing does too, and a project may override it.
    "pacing": frozenset(
        {
            "enabled",
            "five_hour",
            "weekly",
            "weekly_late",
            "late_hours",
            "free_hours",
            "advise_at",
            "max_parallel",
            "budget",
            "on_pause",
            "margin",
        }
    ),
}

# Parsed per-user configurations, keyed by the file's path and checked against
# its inode, size and modification time before use, so an edit is never missed.
_USER_PARSED = {}


def user_config_path() -> Path:
    """Where the per-user configuration lives, whether or not it exists."""
    configured = os.environ.get("XDG_CONFIG_HOME")
    base = Path(configured) if configured and Path(configured).is_absolute() else None
    return (base or Path.home() / ".config") / "quirework" / "config.toml"


def user_settings() -> dict:
    """The per-user configuration as ``{section: {key: value}}``; empty without one."""
    path = user_config_path()
    try:
        st = path.stat()
    except FileNotFoundError:
        return {}
    signature = (st.st_ino, st.st_size, st.st_mtime_ns)
    cached = _USER_PARSED.get(str(path))
    if cached is not None and cached[0] == signature:
        return copy.deepcopy(cached[1])
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError(f"cannot read {path}: {exc}") from exc
    known = ", ".join(f"{s}.{k}" for s, keys in USER_KEYS.items() for k in keys)
    for section, values in data.items():
        if section not in USER_KEYS or not isinstance(values, dict):
            raise ConfigurationError(
                f"{path}: unknown setting {section}; this file reads {known}"
            )
        unknown = sorted(set(values) - USER_KEYS[section])
        if unknown:
            raise ConfigurationError(
                f"{path}: unknown setting {section}.{unknown[0]}; this file "
                f"reads {known}"
            )
    _USER_PARSED[str(path)] = (signature, data)
    return copy.deepcopy(data)


def current_project() -> Project:
    project = _CURRENT.get()
    return project if project is not None else Project.load()


@contextmanager
def project_scope(project: Project) -> Iterator[Project]:
    token = _CURRENT.set(project)
    try:
        yield project
    finally:
        _CURRENT.reset(token)


def submit(pool, function, *args, **kwargs):
    """Submit a worker with its caller's immutable operation configuration."""
    context = contextvars.copy_context()
    return pool.submit(context.run, function, *args, **kwargs)


def extension(reference):
    """Load an explicitly selected, installed Python extension."""
    if not isinstance(reference, str) or reference.count(":") != 1:
        raise ConfigurationError("an extension must name an installed module:function")
    module, name = reference.split(":")
    try:
        imported = importlib.import_module(module)
    except ModuleNotFoundError as exc:
        raise ConfigurationError(
            f"cannot load extension {reference}: {exc}; install the consumer package "
            "and its dependencies in the environment running Quirework"
        ) from exc
    value = getattr(imported, name)
    if not callable(value):
        raise ConfigurationError(f"extension is not callable: {reference}")
    return value

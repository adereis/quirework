"""Pacing seats against a provider account's 5-hour and weekly windows.

A command that runs seats can spend an account's whole week without anyone
deciding to: nothing about a run says how much allowance is left, and a
provider's limit arrives only once it is gone. Pacing is the decision made in
advance. Before each turn Quirework reads where the account stands and,
past a line the operator chose, starts nothing more and hands control back.

Three rules, each configurable (``DEFAULTS``):

* **Pause lines.** A window at or past its line pauses the command: the
  5-hour window at 95%, the weekly window at 95%, 98% once less than 16
  hours remain before its reset, and no line at all in its last 2 hours,
  since allowance left then is lost at the reset anyway.
* **The parallel cap.** Past 50% of the 5-hour window, no more than 3 seats
  of that account run at once.
* **A budget.** Optionally, one command may spend at most so many points of
  the weekly window, so a run whose size nobody measured cannot eat the
  week.

What a paused command does is the operator's choice too (``on_pause``):
``stop``, the default, ends the command with ``EXIT_QUOTA`` and a message
naming the seat, the window, the reset and the command that continues it;
``wait`` sleeps until the window releases, plus a margin, says so on
stderr while it waits, and goes on. The same choice governs a provider that
refuses outright, which pacing cannot always prevent: another program may
share the account, and the first turn of a command may have nothing to read.

The readings cost no model call. A Claude seat's own event stream reports
both windows on every turn (``rate_limit_event``), a Codex seat's rollout
reports them in its ``token_count`` rows, and Antigravity answers
``agy usage --json`` for each of its model groups. The latest reading for
each account is kept under the account's state directory, so a command
started after another one stopped at a line does not launch a turn blind.

Deliberately stdlib-only at import time, as ``quota`` is: the run engine's
frozen executor, the workshop and the review driver all reach it.
"""

from __future__ import annotations

import contextvars
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from quirework.providers import quota

# sysexits' EX_TEMPFAIL: a temporary failure, and the caller is invited to try
# again later. Every command that runs seats exits with it when it ended
# because of a provider's limit or a pacing line, and with nothing else wrong.
EXIT_QUOTA = 75

WINDOWS = (("five_hour", "5-hour"), ("seven_day", "weekly"))
LABELS = dict(WINDOWS)

DEFAULTS = {
    "enabled": True,
    "five_hour": 95,
    "weekly": 95,
    "weekly_late": 98,
    "late_hours": 16,
    "free_hours": 2,
    "advise_at": 50,
    "max_parallel": 3,
    "budget": 0,
    "on_pause": "stop",
    "margin": 120,
}
KEYS = frozenset(DEFAULTS)
ON_PAUSE = ("stop", "wait")

# A reading of agy's groups is asked for again at most this often per process.
PROBE_EVERY = 60
PROBE_TIMEOUT = 20
# Set to 0 to never run `agy usage`, as a test suite must.
PROBE_SWITCH = "QUIREWORK_PACING_PROBE"


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #
def _number(key, value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"pacing.{key} must be a number, not {value!r}")
    if not low <= value <= high:
        raise ValueError(f"pacing.{key} must be between {low} and {high}")
    return value


def checked(values, source="pacing"):
    """``values`` validated key by key; unknown keys are refused by name."""
    out = {}
    for key, value in dict(values).items():
        if key not in KEYS:
            raise ValueError(
                f"{source}: unknown pacing setting {key!r}; pacing reads "
                + ", ".join(sorted(KEYS))
            )
        if key == "enabled":
            if not isinstance(value, bool):
                raise ValueError("pacing.enabled must be true or false")
        elif key == "on_pause":
            if value not in ON_PAUSE:
                raise ValueError(f"pacing.on_pause must be one of {ON_PAUSE}")
        elif key in ("five_hour", "weekly", "weekly_late", "advise_at"):
            _number(key, value, 1, 100)
        elif key == "budget":
            _number(key, value, 0, 100)
        elif key in ("late_hours", "free_hours"):
            _number(key, value, 0, 24 * 7)
        elif key == "max_parallel":
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(
                    "pacing.max_parallel must be a whole number, 1 or more"
                )
        elif key == "margin":
            _number(key, value, 0, 24 * 3600)
        out[key] = value
    return out


def merged(*layers):
    """The defaults overlaid by each layer in turn, then checked as a whole."""
    settings = dict(DEFAULTS)
    for layer in layers:
        settings.update(checked(layer or {}))
    if settings["free_hours"] > settings["late_hours"]:
        raise ValueError(
            "pacing.free_hours must not exceed pacing.late_hours: the weekly "
            "line is lifted only after it has risen"
        )
    return settings


def parse_override(text):
    """One ``KEY=VALUE`` from the command line, typed as the file would be."""
    key, sep, raw = str(text).partition("=")
    key = key.strip()
    if not sep or not key:
        raise ValueError(f"--pacing takes KEY=VALUE, not {text!r}")
    raw = raw.strip()
    lowered = raw.lower()
    if lowered in ("true", "on", "yes"):
        value = True
    elif lowered in ("false", "off", "no"):
        value = False
    else:
        try:
            value = int(raw)
        except ValueError:
            try:
                value = float(raw)
            except ValueError:
                value = raw
    return checked({key: value}, "--pacing")


def add_arguments(parser):
    """The flags every command that runs seats takes for one invocation."""
    parser.add_argument(
        "--pacing",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="override one pacing setting for this command, e.g. "
        "weekly=99, budget=20 or on_pause=wait (repeatable)",
    )
    parser.add_argument(
        "--no-pacing",
        action="store_true",
        help="no pause lines, cap or budget for this command; a provider's "
        "own refusal still stops it",
    )


def configured(args=None, *, user=None, project=None):
    """The settings in force: defaults, the per-user file, the project, flags.

    The per-user file comes first because an account's limits belong to the
    person, not to a book; a project overrides it, and a flag overrides both
    for one command. ``user`` and ``project`` replace the files for a caller
    that already holds them, such as the run engine's bootstrap handing the
    resolved settings to its frozen executor.
    """
    if user is None:
        from quirework.project import user_settings

        user = user_settings().get("pacing") or {}
    if project is None:
        project = project_settings()
    flags = {}
    for text in getattr(args, "pacing", None) or []:
        flags.update(parse_override(text))
    if getattr(args, "no_pacing", False):
        flags["enabled"] = False
    return merged(user, project, flags)


def project_settings():
    from quirework.project import current_project

    try:
        project = current_project()
    except Exception:  # no project is a valid place to run a seat from
        return {}
    return {
        key: value
        for key in sorted(KEYS)
        if (value := project.get(f"pacing.{key}")) is not None
    }


# --------------------------------------------------------------------------- #
# readings
# --------------------------------------------------------------------------- #
class Reading:
    """Where one account stood at one moment.

    ``windows`` maps ``five_hour`` and ``seven_day`` to ``(percent, reset)``,
    either of which may be None. ``blocked_until`` is a refusal's stated reset
    when the provider did not say which window refused.
    """

    def __init__(self, windows=None, fetched=None, source="", blocked_until=None):
        self.windows = {
            k: tuple((windows or {}).get(k) or (None, None)) for k, _ in WINDOWS
        }
        self.fetched = time.time() if fetched is None else fetched
        self.source = source
        self.blocked_until = blocked_until

    def as_json(self):
        return dict(
            windows={k: list(v) for k, v in self.windows.items()},
            fetched=self.fetched,
            source=self.source,
            blocked_until=self.blocked_until,
        )

    @classmethod
    def from_json(cls, data):
        return cls(
            data.get("windows"),
            data.get("fetched"),
            data.get("source", ""),
            data.get("blocked_until"),
        )

    def empty(self):
        return self.blocked_until is None and all(
            p is None for p, _ in self.windows.values()
        )


def _epoch(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def from_claude(stream, fetched=None):
    """The last account reading in a Claude event stream, or None.

    Every turn's ``rate_limit_event`` carries ``unifiedWindows`` with both
    windows' utilization as a fraction. A refusal reports the window that
    refused as ``rejected``; that window is full whatever its fraction says.
    """
    events = [
        r.get("rate_limit_info") or {}
        for r in stream
        if r.get("type") == "rate_limit_event"
    ]
    if not events:
        return None
    windows, blocked = {}, None
    for info in events:
        for key, _ in WINDOWS:
            entry = (info.get("unifiedWindows") or {}).get(key) or {}
            used = entry.get("utilization")
            if isinstance(used, (int, float)) and not isinstance(used, bool):
                windows[key] = (round(used * 100, 2), _epoch(entry.get("resetsAt")))
        kind = info.get("rateLimitType")
        if kind in LABELS and isinstance(info.get("utilization"), (int, float)):
            windows[kind] = (
                round(info["utilization"] * 100, 2),
                _epoch(info.get("resetsAt")),
            )
        if info.get("status") == "rejected":
            if kind in LABELS:
                windows[kind] = (100.0, _epoch(info.get("resetsAt")))
            else:
                blocked = _epoch(info.get("resetsAt"))
    reading = Reading(windows, fetched, "claude stream", blocked)
    return None if reading.empty() else reading


CODEX_MINUTES = {300: "five_hour", 10080: "seven_day"}


def from_codex(rollout, fetched=None):
    """The last account reading in a Codex rollout, or None.

    Only the ``codex`` limit is read: a rollout may also carry another
    bucket's limits, which say nothing about the plan's windows.
    """
    found = None
    for row in rollout:
        payload = row.get("payload") or {}
        if row.get("type") != "event_msg" or payload.get("type") != "token_count":
            continue
        limits = payload.get("rate_limits")
        if isinstance(limits, dict) and limits.get("limit_id", "codex") in (
            None,
            "codex",
        ):
            found = limits
    if not found:
        return None
    windows = {}
    for name in ("primary", "secondary"):
        window = found.get(name) or {}
        key = CODEX_MINUTES.get(window.get("window_minutes"))
        used = window.get("used_percent")
        if key and isinstance(used, (int, float)) and not isinstance(used, bool):
            windows[key] = (float(used), _epoch(window.get("resets_at")))
    reading = Reading(windows, fetched, "codex rollout")
    return None if reading.empty() else reading


AGY_WINDOWS = {"5h": "five_hour", "five_hour": "five_hour", "weekly": "seven_day"}


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def agy_group(groups, model):
    """The usage group a model slug draws on, by the display names it lists.

    ``gemini-4-neon-high`` draws on the group whose description lists
    "Gemini 4 Neon". None when no group names the model, rather than a guess
    that would pace one group by another's allowance.
    """
    model = _slug(model)
    best = None
    for group in groups or []:
        text = str(group.get("description") or "")
        names = text.split(":", 1)[-1].split(",")
        for name in names:
            name = _slug(name)
            if name and (model == name or model.startswith(name + "-")):
                if best is None or len(name) > best[0]:
                    best = (len(name), group)
    return best[1] if best else None


def from_agy(payload, model, fetched=None):
    """``(group name, reading)`` from ``agy usage --json``, or ``(None, None)``."""
    data = ((payload or {}).get("command") or {}).get("data") or {}
    group = agy_group(data.get("groups"), model)
    if group is None:
        return None, None
    windows = {}
    for bucket in group.get("buckets") or []:
        key = AGY_WINDOWS.get(bucket.get("window"))
        left = bucket.get("remaining_fraction")
        if not key or bucket.get("disabled"):
            continue
        if isinstance(left, (int, float)) and not isinstance(left, bool):
            used = round((1 - float(left)) * 100, 2)
            windows[key] = (used, _epoch(bucket.get("reset_time")))
    reading = Reading(windows, fetched, "agy usage")
    return group.get("name"), (None if reading.empty() else reading)


def from_stop(detail, fetched=None):
    """What a provider's refusal says about the account, or None.

    A refusal naming its window fills that window; one that names only a
    reset blocks the account until then. A stop that names no reset says
    nothing a pacer could wait for, and is not a reading.
    """
    if not detail or detail.get("scope") in ("capacity", "auth"):
        return None
    until = _epoch(detail.get("resets_at"))
    if until is None:
        return None
    scope = detail.get("scope")
    if scope in LABELS:
        return Reading({scope: (100.0, until)}, fetched, "provider refusal")
    return Reading(None, fetched, "provider refusal", blocked_until=until)


# --------------------------------------------------------------------------- #
# decisions
# --------------------------------------------------------------------------- #
def pause_line(settings, key, reset, now):
    """The percent at which this window pauses work now; None for no line."""
    if key == "seven_day":
        line = settings["weekly"]
        if reset:
            left = reset - now
            if left <= settings["free_hours"] * 3600:
                return None
            if left <= settings["late_hours"] * 3600:
                line = max(line, settings["weekly_late"])
    else:
        line = settings["five_hour"]
    return None if line >= 100 else line


def release(settings, key, percent, reset, now):
    """``(held, until)`` for one window at this usage.

    Usage only grows within a window, so one reading fixes when it lets go:
    at its reset, or earlier for the weekly window when its rising line
    passes above the usage. A window at its limit holds until the reset.
    ``until`` is None when a held window states no reset.
    """
    if percent is None:
        return False, None
    if reset is not None and reset <= now:
        return False, None  # the window this reading described is over
    line = pause_line(settings, key, reset, now)
    if percent >= 100:
        return True, reset
    if line is None or percent < line:
        return False, None
    if key == "seven_day" and reset is not None:
        late = reset - settings["late_hours"] * 3600
        free = reset - settings["free_hours"] * 3600
        if percent < settings["weekly_late"] and settings["weekly_late"] < 100:
            return True, max(now, late)
        return True, max(now, free)
    return True, reset


class Verdict:
    def __init__(
        self, state, key=None, percent=None, line=None, until=None, spent=None
    ):
        self.state = state  # ok, pace, pause, budget
        self.key = key
        self.percent = percent
        self.line = line
        self.until = until
        self.spent = spent


def verdict(settings, reading, now, spent=None):
    """What the account allows now: ``ok``, ``pace``, ``pause`` or ``budget``."""
    if reading is None:
        return Verdict("ok")
    if reading.blocked_until and reading.blocked_until > now:
        return Verdict("pause", "blocked", until=reading.blocked_until)
    held = []
    for key, _ in WINDOWS:
        percent, reset = reading.windows[key]
        stop, until = release(settings, key, percent, reset, now)
        if stop:
            held.append((key, percent, until))
    if held:
        # The window that holds longest decides, and an unknown end is longest.
        key, percent, until = max(
            held, key=lambda h: float("inf") if h[2] is None else h[2]
        )
        reset = reading.windows[key][1]
        return Verdict(
            "pause", key, percent, pause_line(settings, key, reset, now), until
        )
    budget = settings["budget"]
    if budget and spent is not None and spent >= budget:
        return Verdict("budget", "seven_day", spent=spent, line=budget)
    percent, reset = reading.windows["five_hour"]
    if (
        percent is not None
        and percent >= settings["advise_at"]
        and (reset is None or reset > now)
    ):
        return Verdict("pace", "five_hour", percent, settings["advise_at"], reset)
    return Verdict("ok")


# --------------------------------------------------------------------------- #
# wording
# --------------------------------------------------------------------------- #
def clock(epoch):
    """A reset as an operator sets a timer by it: local time, with its zone."""
    return time.strftime("%Y-%m-%d %H:%M %Z", time.localtime(epoch))


def span(seconds):
    minutes = max(0, int(seconds + 59) // 60)
    days, minutes = divmod(minutes, 24 * 60)
    hours, minutes = divmod(minutes, 60)
    if days:
        return f"{days}d {hours:02d}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def when(epoch, now=None):
    if epoch is None:
        return "the provider stated no reset"
    now = time.time() if now is None else now
    if epoch <= now:
        return f"{clock(epoch)} (passed)"
    return f"{clock(epoch)} (in {span(epoch - now)})"


class Stop(RuntimeError):
    """A command handing control back because of an account's limit.

    ``kind`` is ``paced`` (a pause line, nothing launched), ``budget`` (this
    command's share of the week is spent, nothing launched), ``refused`` (the
    provider declined before the model ran) or ``interrupted`` (the provider
    stopped the model partway; its session and partial work are kept).
    """

    def __init__(
        self,
        kind,
        harness,
        *,
        who="",
        window=None,
        percent=None,
        line=None,
        until=None,
        detail="",
        spent=None,
        resume=None,
    ):
        self.kind = kind
        self.harness = harness
        self.who = who
        self.window = window
        self.percent = percent
        self.line = line
        self.until = until
        self.detail = detail
        self.spent = spent
        self.resume = resume
        super().__init__(self.reason())

    def reason(self):
        if self.kind == "budget":
            return (
                f"this command has spent {self.spent:g} points of the {self.harness} "
                f"weekly window, its pacing budget of {self.line:g}"
            )
        if self.kind == "paced":
            if self.window == "blocked":
                return f"the {self.harness} account refused a turn until its reset"
            line = (
                "its limit" if self.line is None else f"its {self.line:g}% pause line"
            )
            return (
                f"the {self.harness} {LABELS.get(self.window, self.window)} window "
                f"is at {self.percent:g}%, at or past {line}"
            )
        what = (
            "refused the turn before the model ran"
            if self.kind == "refused"
            else "stopped the turn partway; its session and partial work are kept"
        )
        said = f": {self.detail}" if self.detail else ""
        return f"the {self.harness} provider {what}{said}"

    def record(self):
        """The stop as a record keeps it, for a later ``status``."""
        return dict(
            kind=self.kind,
            harness=self.harness,
            who=self.who,
            resume=self.resume,
            window=self.window,
            percent=self.percent,
            line=self.line,
            until=self.until,
            spent=self.spent,
            detail=self.detail,
            reason=self.reason(),
            at=time.time(),
        )


def notice(record, resume=None, who=None, now=None):
    """The lines an operator reads when a command stops on a limit.

    ``record`` is ``Stop.record()`` or the dict a driver kept from it.
    """
    who = who or record.get("who") or "a seat"
    resume = resume or record.get("resume")
    kind = record.get("kind")
    head = {
        "paced": f"quota: {who} was not started",
        "budget": f"quota: {who} was not started",
        "refused": f"quota: {who} was refused",
        "interrupted": f"quota: {who} was stopped",
    }.get(kind, f"quota: {who} stopped")
    lines = [f"{head}: {record.get('reason') or ''}".rstrip(": ")]
    if kind == "budget":
        lines.append(
            "  resets: not by time; a new command starts a new budget, or raise "
            "it with --pacing budget=N"
        )
    else:
        lines.append(f"  resets: {when(record.get('until'), now)}")
    if resume:
        lines.append(f"  continue: {resume}")
    return "\n".join(lines)


def say(text):
    print(text, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------- #
# the store
# --------------------------------------------------------------------------- #
def default_state_dir(harness):
    from quirework.project import current_project

    return current_project().account_state(harness) / "pacing"


def _store_name(harness, group=None):
    return harness if not group else f"{harness}--{_slug(group)}"


@contextmanager
def _locked(directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / ".lock").open("a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def load(directory, name):
    try:
        return Reading.from_json(json.loads((directory / f"{name}.json").read_text()))
    except (OSError, ValueError, AttributeError):
        return None


def save(directory, name, reading):
    """Keep ``reading`` unless a newer one is already kept.

    A refusal's block survives a reading taken before it, and is dropped by
    one taken after it, since a turn that ran afterwards proves the block
    over.
    """
    with _locked(directory):
        kept = load(directory, name)
        if kept is not None and kept.fetched > reading.fetched:
            return kept
        merged_ = Reading(reading.windows, reading.fetched, reading.source)
        merged_.blocked_until = reading.blocked_until
        if kept is not None:
            for key, _ in WINDOWS:
                if merged_.windows[key] == (None, None):
                    merged_.windows[key] = kept.windows[key]
            if (
                merged_.blocked_until is None
                and kept.blocked_until
                and reading.source == "provider refusal"
            ):
                merged_.blocked_until = kept.blocked_until
        path = directory / f"{name}.json"
        temporary = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        temporary.write_text(json.dumps(merged_.as_json()))
        os.replace(temporary, path)
        return merged_


# --------------------------------------------------------------------------- #
# the pacer
# --------------------------------------------------------------------------- #
class Pacer:
    """One command's pacing: its settings, its budget, its parallel cap.

    A driver asks ``gate`` before launching a turn, tells ``observe`` the
    record a turn left, and hands a provider's refusal to ``stopped``, which
    either waits it out (``on_pause = "wait"``) or raises the ``Stop`` that
    ends the command. ``slot`` holds a seat to the parallel cap.
    """

    def __init__(
        self,
        settings=None,
        *,
        state_dir=None,
        clock=time.time,
        sleep=time.sleep,
        probe=None,
        again=None,
    ):
        self.settings = merged() if settings is None else merged(settings)
        # The command line that repeats this command, for a stop to quote
        # when nothing more specific continues it.
        self.again = again
        self.state_dir = state_dir or default_state_dir
        self.clock = clock
        self.sleep = sleep
        self.probe_agy = probe or probe_agy
        self._probed = {}
        self._baseline = {}
        self._lock = threading.Lock()
        self._running = {}
        self._room = threading.Condition()

    @property
    def enabled(self):
        return self.settings["enabled"]

    @property
    def waits(self):
        return self.settings["on_pause"] == "wait"

    # -- readings ------------------------------------------------------------
    def _where(self, harness, model):
        directory = Path(self.state_dir(harness))
        if harness != "agy":
            return directory, _store_name(harness)
        group = self._agy_group(directory, model)
        return directory, _store_name(harness, group)

    def _agy_group(self, directory, model):
        """The agy group of ``model`` from a fresh probe, or the last one kept."""
        cached = self._probed.get(model)
        if cached and self.clock() - cached[0] < PROBE_EVERY:
            return cached[1]
        payload = self.probe_agy() if os.environ.get(PROBE_SWITCH) != "0" else None
        now = self.clock()
        if payload is not None:
            group, reading = from_agy(payload, model, fetched=now)
            if group and reading:
                save(directory, _store_name("agy", group), reading)
            self._probed[model] = (now, group)
            return group
        self._probed[model] = (now, None)
        return None

    def reading(self, harness, model=None):
        directory, name = self._where(harness, model)
        return load(directory, name)

    def _spent(self, name, reading):
        """Points of the weekly window this command has spent so far."""
        percent, reset = reading.windows["seven_day"] if reading else (None, None)
        if percent is None:
            return None
        with self._lock:
            base = self._baseline.get(name)
            if base is None:
                self._baseline[name] = (percent, reset, 0.0)
                return 0.0
            start, start_reset, before = base
            if reset and start_reset and reset > start_reset + 600:
                # The week turned over mid-command: what was spent before the
                # reset stays spent, and the new week starts from zero.
                before += max(0.0, 100.0 - start)
                self._baseline[name] = (0.0, reset, before)
                start = 0.0
            return before + max(0.0, percent - start)

    def observe(self, harness, model, record=None, rollout=None, stop=None):
        """Keep what a finished turn says about its account."""
        now = self.clock()
        if harness == "agy":
            self._probed.pop(model, None)
            directory, name = self._where(harness, model)
        else:
            directory, name = Path(self.state_dir(harness)), _store_name(harness)
        reading = None
        if harness == "claude" and record is not None:
            path = Path(record)
            path = path if path.is_file() else path / "events.jsonl"
            reading = from_claude(quota.rows(path), fetched=_mtime(path, now))
        elif harness == "codex" and rollout is not None:
            reading = from_codex(quota.rows(rollout), fetched=_mtime(rollout, now))
        if stop is not None:
            refusal = from_stop(stop, fetched=now)
            if refusal is not None:
                if reading is not None:
                    for key, value in refusal.windows.items():
                        if value != (None, None):
                            reading.windows[key] = value
                    reading.blocked_until = refusal.blocked_until
                else:
                    reading = refusal
        if reading is not None:
            reading = save(directory, name, reading)
            self._spent(name, reading)
        return reading

    # -- the gate ------------------------------------------------------------
    def gate(self, harness, model=None, *, who="", resume=None):
        """Return when ``who`` may launch a turn; raise ``Stop`` when not.

        With ``on_pause = "wait"`` a pause that states when it ends is slept
        through, said once on stderr; one that does not, and a spent budget,
        stop the command whatever the setting.
        """
        if not self.enabled:
            return
        while True:
            directory, name = self._where(harness, model)
            reading = load(directory, name)
            now = self.clock()
            found = verdict(self.settings, reading, now, self._spent(name, reading))
            if found.state == "budget":
                raise Stop(
                    "budget",
                    harness,
                    who=who,
                    window="seven_day",
                    line=found.line,
                    spent=round(found.spent, 2),
                    resume=resume,
                )
            if found.state != "pause":
                return
            stop = Stop(
                "paced",
                harness,
                who=who,
                window=found.key,
                percent=found.percent,
                line=found.line,
                until=found.until,
                resume=resume,
            )
            if not (self.waits and found.until):
                raise stop
            self._wait(found.until, f"{who or 'the next seat'}: {stop.reason()}")

    def stopped(
        self, harness, model, detail, *, who="", resume=None, record=None, rollout=None
    ):
        """A provider refused or interrupted a turn: wait it out, or stop.

        Returns True once the wait is over and the caller should take the
        turn again. Raises the ``Stop`` that hands control back otherwise.
        """
        self.observe(harness, model, record=record, rollout=rollout, stop=detail)
        until = _epoch((detail or {}).get("resets_at"))
        kind = (
            "interrupted" if (detail or {}).get("phase") == "interrupted" else "refused"
        )
        stop = Stop(
            kind,
            harness,
            who=who,
            window=(detail or {}).get("scope"),
            until=until,
            detail=str((detail or {}).get("detail") or "")[:200],
            resume=resume,
        )
        if self.waits and until:
            self._wait(until, f"{who or 'a seat'}: {stop.reason()}")
            return True
        raise stop

    def _wait(self, until, why):
        target = until + self.settings["margin"]
        say(
            f"pacing: waiting until {clock(target)} (in "
            f"{span(target - self.clock())}) because {why}; on_pause is wait"
        )
        while (left := target - self.clock()) > 0:
            self.sleep(min(left, 300))

    # -- the parallel cap ----------------------------------------------------
    def cap(self, harness, model=None):
        """How many seats of this account may run at once now; None for any."""
        if not self.enabled:
            return None
        directory, name = self._where(harness, model)
        found = verdict(self.settings, load(directory, name), self.clock())
        return self.settings["max_parallel"] if found.state == "pace" else None

    @contextmanager
    def slot(self, harness, model=None):
        """Hold one of the account's parallel places while a seat runs.

        The cap is read again each time a seat asks, so seats already running
        keep running when it falls, and the next one waits for room.
        """
        key = harness
        announced = False
        with self._room:
            while True:
                limit = self.cap(harness, model)
                if limit is None or self._running.get(key, 0) < limit:
                    break
                if not announced:
                    say(
                        f"pacing: the {harness} 5-hour window is past "
                        f"{self.settings['advise_at']:g}%, so at most {limit} of "
                        "its seats run at once; the next waits for one to finish"
                    )
                    announced = True
                self._room.wait(timeout=30)
            self._running[key] = self._running.get(key, 0) + 1
        try:
            yield
        finally:
            with self._room:
                self._running[key] -= 1
                self._room.notify_all()


def _mtime(path, default):
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return default


def probe_agy():
    """``agy usage --json`` as parsed JSON, or None when it cannot be had.

    Asking costs no model call. An absent, failing or slow ``agy`` leaves the
    pacer without a reading, which is the state it starts in anyway.
    """
    binary = shutil.which("agy")
    if not binary:
        return None
    try:
        done = subprocess.run(
            [binary, "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode:
        return None
    try:
        return json.loads(done.stdout)
    except ValueError:
        return None


def codex_rollout(private, session):
    """The rollout of a Codex session in a seat's private home, or None."""
    if not private or not session:
        return None
    found = list((Path(private) / "sessions").rglob(f"*{session}.jsonl"))
    return found[0] if len(found) == 1 else None


def exit_status(stops, failures):
    """The command's exit: 1 for any failure, else 75 for a limit, else 0."""
    if failures:
        return 1
    return EXIT_QUOTA if stops else 0


# The pacer of the command running in this context. A driver reaches it with
# ``current``; the command's ``main`` puts it there with ``activate`` and takes
# it away again with ``deactivate``, so one command's budget and parallel cap
# never carry into the next in the same process.
_CURRENT = contextvars.ContextVar("quirework_pacer", default=None)


def current():
    """The running command's pacer, or one with the configured settings."""
    pacer = _CURRENT.get()
    return pacer if pacer is not None else Pacer(configured())


def activate(pacer):
    return _CURRENT.set(pacer)


def deactivate(token):
    if token is not None:
        _CURRENT.reset(token)

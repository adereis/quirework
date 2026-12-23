"""A copy on a Kindle, and the notes made on it brought back as review marks.

`publish copy` makes a numbered proof for one reader. When that reader reads
on a Kindle, the copy has to reach the reader's library, then the devices,
and the highlights and notes made on it are marks on the book as surely as a
red pen's. This module is the record-keeping and the reading for that loop.
It never talks to the store itself.

The store's pages do that, from a browser tab the reader is already signed
into. `kindle.js` beside this module is a script for such a tab: it uploads
the copy through Send to Kindle, lists the library and the reading devices,
and delivers a document to a device or takes it off one, using the calls
those pages make themselves. A session that can run script in the reader's
browser injects it (`driver` prints its path). The signed-in session is the
only credential, and nothing here reads one.

The loop has an order, because the store keeps a document's notes with the
document. Sending a new copy creates a new document with none, so the notes
on the copy it replaces live only on the old one:

1. `plan` says what to do: the copy to send, its fingerprint and the title
   the library should show, the devices to deliver it to, and each earlier
   copy still in the library, with whether its notes have been read back.
2. The copy is sent and delivered from the browser, and `record` logs each
   step in the log of copies, beside the copy's number and fingerprint.
3. The notes on an earlier copy are exported from the Kindle app as a
   notebook, and `notes` reads the export, finds each highlight in the
   manuscript, and archives the marks where the project keeps red-pen
   rounds.
4. Only then may the earlier copy leave the devices. The plan says which
   may; one whose notes were neither read nor declared absent may not.

No step deletes a document from the library, for deletion is permanent and
takes the notes with it. Leaving the devices keeps the document, and its
notes, in the library until the reader deletes it there.

The devices are chosen by rules in the per-user configuration,
`kindle.targets`, so that a reader who replaces a phone does not edit a
project: a rule names a kind of device as the store does ("Kindle for
Android") or one device by name, and takes the most recently registered
match unless it says `pick = "all"`.

A copy is made for one reader, and the log says whom. Two readers may
share a library and a device, each reading a copy of their own, so a
copy replaces only an earlier copy made for the same reader, and another
reader's copy is left where it is. A reader named in
`kindle.reader_targets` gets devices of their own; every other reader's
copy goes where `kindle.targets` says.

The author's marks and a reader's are kept apart. The marks on a copy
made for the name `copies.author` gives are the author's, archived with
the red-pen rounds, where they read as the author's own turns. The marks
on any other reader's copy are that reader's feedback, archived where
`publish.reader_notes` says and never among the red-pen rounds, so
nothing reads them as the author's. A copy still being read may have
its notebook exported more than once, and each export repeats the marks
of the one before, so a later round archives only the marks that no
earlier round of the copy holds.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

from quirework.project import current_project, user_config_path, user_settings
from quirework.publish import proof as _proof
from quirework.publish import redpen as _redpen

DRIVER = Path(__file__).with_name("kindle.js")

# The log's events for this loop. `sent` and `delivered` say where a copy
# went; `removed` that it left some devices; `notes` that its notes were read
# back and archived; `notes-waived` that the reader declared there were none
# worth keeping. Only the last two let a copy leave the devices.
EVENTS = ("sent", "delivered", "removed", "notes-waived")
PREFIX = "kindle-"

HELP = """\
usage: quirework publish kindle COMMAND [options]

Put a copy made by `publish copy` into a Kindle library, deliver it to the
reading devices the per-user configuration names, and read the highlights
and notes made on it back as review marks. The store's pages are driven
from a signed-in browser tab by the script `driver` names; this command
plans each step and keeps the record in the log of copies.

commands:
  driver                 print the path of the script for the browser tab
  plan [--copy N] [--snapshot FILE]
                         what to send, where to deliver it, and which
                         earlier copies may leave the devices, as JSON;
                         FILE is what the script's snapshot() returned
  record EVENT --copy N [--device NAME ...]
                         log a step done in the browser: sent, delivered,
                         removed, or notes-waived (no notes worth keeping)
  inbox --into DIR       fetch every notebook shared into kindle.inbox,
                         each by its own id, and say which copy each is
                         and whether its marks are already archived
  notes EXPORT --copy N [--out PATH] [--dated YYYY-MM-DD]
                         read a notebook the Kindle app exported, find
                         each highlight in the manuscript, and archive the
                         marks beside the red-pen rounds; Amazon controls
                         the export's format, and one this cannot read
                         whole is refused, with nothing archived

options:
  -h, --help             show this help message and exit

The devices come from `kindle.targets` in ~/.config/quirework/config.toml,
a list of rules such as { kind = "Kindle for Android" } or { name = "..." }.
Each takes the most recently registered match unless it says pick = "all".
`kindle.reader_targets` there gives one reader's copies devices of their own.
`kindle.inbox` there is the rclone path the app's exports are shared into.
`copies.author` there names whom the author's own copies are made for; the
notes on anyone else's copy are a reader's, archived apart from the red-pen
rounds, where the project's `publish.reader_notes` says.
No command deletes a document from the library: that is permanent, it takes
the document's notes with it, and it is left to the reader.
"""


# --------------------------------------------------------------------------- #
# the log of copies
# --------------------------------------------------------------------------- #
@dataclass
class Copy:
    number: int
    commit: str | None = None
    recipient: str | None = None
    files: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)

    @property
    def epub(self) -> dict | None:
        return next((f for f in self.files if f["name"].endswith(".epub")), None)

    def last(self, event: str) -> dict | None:
        found = [e for e in self.events if e["event"] == PREFIX + event]
        return found[-1] if found else None

    @property
    def notes(self) -> str:
        """`kept`, `waived` or `missing`: whether the notes were dealt with."""
        if self.last("notes"):
            return "kept"
        if self.last("notes-waived"):
            return "waived"
        return "missing"


def copies() -> dict[int, Copy]:
    """Every issued copy in the log, by number, with its Kindle events."""
    log = _proof._log_path()
    if not log.exists():
        return {}
    with _proof._locked(log) as handle:
        records = _proof._records(handle)
    found: dict[int, Copy] = {}
    for record in records:
        number = record["copy"]
        entry = found.setdefault(number, Copy(number))
        event = record.get("event")
        if event == "started":
            entry.commit = record.get("commit")
            entry.recipient = record.get("recipient")
        elif event == "issued":
            entry.files = list(record.get("files") or [])
        elif isinstance(event, str) and event.startswith(PREFIX):
            entry.events.append(record)
    return {n: c for n, c in found.items() if c.files}


def same_reader(a: str | None, b: str | None) -> bool:
    """Whether two names a copy was made for are one reader's.

    `publish copy` keeps the name as it was typed, so the same reader may
    be logged as "Ada" and "ada"; spacing and case do not make two readers.
    """

    def key(name):
        return " ".join(name.split()).casefold() if name else None

    return key(a) == key(b)


def _copy_file(entry: Copy) -> Path:
    """The copy's EPUB on disk, refused when its bytes are not the logged ones."""
    record = entry.epub
    if record is None:
        raise ValueError(f"copy {entry.number} was made without an EPUB")
    path = current_project().path("publish.build", "build") / "copies" / record["name"]
    if not path.is_file():
        raise ValueError(
            f"copy {entry.number}'s EPUB is not in {path.parent}; a copy made in "
            "another checkout is sent from there"
        )
    if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
        raise ValueError(
            f"{path.name} is not the file the log issued as copy {entry.number}; "
            "a numbered copy is never changed after it is made"
        )
    return path


# --------------------------------------------------------------------------- #
# what the EPUB says it is
# --------------------------------------------------------------------------- #
_OPF = "{http://www.idpf.org/2007/opf}"
_DC = "{http://purl.org/dc/elements/1.1/}"
_CONTAINER = "{urn:oasis:names:tc:opendocument:xmlns:container}"


def identity(epub: Path) -> tuple[str, str]:
    """The EPUB's library title and author, as its package document gives them.

    A proof's library title says what it is and carries its number, so the
    same title is what the Kindle library shows.
    """
    with zipfile.ZipFile(epub) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        rootfile = container.find(f".//{_CONTAINER}rootfile")
        if rootfile is None:
            raise ValueError(f"{epub.name} names no package document")
        package = ET.fromstring(z.read(rootfile.get("full-path")))
    metadata = package.find(f"{_OPF}metadata")
    title = metadata.findtext(f"{_DC}title") if metadata is not None else None
    author = metadata.findtext(f"{_DC}creator") if metadata is not None else None
    if not title or not title.strip():
        raise ValueError(f"{epub.name} has no title")
    return " ".join(title.split()), " ".join((author or "").split())


def comparable(title: str) -> str:
    """A title as the store and this module can both compare it.

    The store hands titles back with markup escaped, and in some lists with
    a file name's look-alike characters (a title's parentheses come back as
    U+FE59 and U+FE5A); compatibility normalization folds those back.
    """
    text = unicodedata.normalize("NFKC", html.unescape(title or ""))
    return " ".join(text.split()).casefold()


def known_titles(entry: Copy) -> set[str]:
    """Every title under which the library may hold this copy."""
    names = set()
    sent = entry.last("sent")
    if sent and sent.get("title"):
        names.add(sent["title"])
    record = entry.epub
    if record is not None:
        names.add(Path(record["name"]).stem)
        path = (
            current_project().path("publish.build", "build") / "copies" / record["name"]
        )
        if path.is_file():
            names.add(identity(path)[0])
    return {comparable(n) for n in names}


# --------------------------------------------------------------------------- #
# choosing the devices
# --------------------------------------------------------------------------- #
def _checked(rules, label: str) -> list[dict]:
    """One list of device rules, refused unless every rule can be used."""
    if not isinstance(rules, list) or not rules:
        raise ValueError(f"{label} in {user_config_path()} must be a list of rules")
    for rule in rules:
        if not isinstance(rule, dict) or not {"name", "kind"} & set(rule):
            raise ValueError(f"each rule in {label} names a kind or a name: {rule!r}")
        unknown = set(rule) - {"name", "kind", "pick"}
        if unknown:
            raise ValueError(f"{label} has no field {sorted(unknown)[0]!r}")
        if rule.get("pick", "latest") not in ("latest", "all"):
            raise ValueError(
                f'pick is "latest" or "all" in {label}, not {rule["pick"]!r}'
            )
    return rules


def targets(recipient: str | None = None) -> list[dict]:
    """The device rules for a copy made for `recipient`, checked.

    A reader `kindle.reader_targets` names gets those devices, and every
    other reader the ones `kindle.targets` chooses. Every reader's rules
    are checked whoever the copy is for, so a mistyped rule stops the plan
    before it misdirects anyone's copy.
    """
    kindle = user_settings().get("kindle", {})
    where = user_config_path()
    own = kindle.get("reader_targets", {})
    if not isinstance(own, dict):
        raise ValueError(
            f"kindle.reader_targets in {where} is a table of readers, each "
            'with a list of rules, for example Ada = [{ kind = "Kindle Paperwhite" }]'
        )
    checked = {
        name: _checked(rules, f"kindle.reader_targets.{name}")
        for name, rules in own.items()
    }
    chosen = [rules for name, rules in checked.items() if same_reader(name, recipient)]
    if len(chosen) > 1:
        raise ValueError(
            f"kindle.reader_targets in {where} names one reader twice, in "
            "different spelling or case"
        )
    if chosen:
        return chosen[0]
    rules = kindle.get("targets")
    if rules is None:
        raise ValueError(
            f"set kindle.targets in {where} to the reading devices a copy goes "
            'to, for example [{ kind = "Kindle for Android" }]'
        )
    return _checked(rules, "kindle.targets")


def resolve(rules: list[dict], devices: list[dict]) -> list[dict]:
    """The devices the rules choose, each once, in the rules' order.

    A rule that matches no device stops the plan: a copy that silently
    skips a device the reader expects it on reads, on that device, as a
    copy that never came.
    """
    chosen: list[dict] = []
    for rule in rules:
        matches = [
            d
            for d in devices
            if all(d.get(k) == rule[k] for k in ("name", "kind") if k in rule)
        ]
        if not matches:
            described = ", ".join(
                f"{k} {rule[k]!r}" for k in ("kind", "name") if k in rule
            )
            raise ValueError(f"no reading device in the library matches {described}")
        if rule.get("pick", "latest") == "latest":
            matches = [max(matches, key=lambda d: d.get("registered") or "")]
        for d in matches:
            device = {"name": d["name"], "kind": d["kind"]}
            if device not in chosen:
                chosen.append(device)
    return chosen


# --------------------------------------------------------------------------- #
# plan
# --------------------------------------------------------------------------- #
def _head() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=current_project().root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _snapshot(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read the snapshot {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("devices"), list):
        raise ValueError(f"{path} is not what the script's snapshot() returns")
    if not isinstance(data.get("library"), list):
        raise ValueError(f"{path} lists no library")
    return data


def plan(number: int | None = None, snapshot: Path | None = None) -> dict:
    found = copies()
    if not found:
        raise ValueError(
            "the log of copies holds no copy yet; make one with publish copy"
        )
    if number is None:
        with_epub = [n for n, c in found.items() if c.epub]
        if not with_epub:
            raise ValueError("no copy in the log was made with an EPUB")
        number = max(with_epub)
    if number not in found:
        raise ValueError(f"the log of copies holds no copy {number}")
    entry = found[number]
    path = _copy_file(entry)
    title, author = identity(path)
    result: dict = {
        "copy": number,
        "commit": entry.commit,
        "at_head": entry.commit is not None and entry.commit == _head(),
        "file": str(path),
        "bytes": path.stat().st_size,
        "sha256": entry.epub["sha256"],
        "title": title,
        "author": author,
        "notes_on_this_copy": entry.notes,
    }
    rules = targets(entry.recipient)
    if snapshot is None:
        result["targets"] = rules
        return result

    data = _snapshot(snapshot)
    deliver_to = resolve(rules, data["devices"])
    mine = comparable(title)
    titled = {n: known_titles(c) for n, c in found.items()}
    in_library, earlier, others, unrecognized = None, [], [], []
    for doc in data["library"]:
        name = doc.get("title") or ""
        key = comparable(name)
        holders = [
            {"name": d["name"], "kind": d["kind"]} for d in doc.get("devices") or []
        ]
        if key == mine:
            in_library = {"title": name, "on": holders}
            continue
        owner = next((n for n, names in titled.items() if key in names), None)
        if owner is None:
            unrecognized.append(name)
            continue
        if not same_reader(found[owner].recipient, entry.recipient):
            # Another reader's copy, on a device the two may share, is
            # replaced only by a newer copy of their own.
            others.append({"copy": owner, "title": name, "on": holders})
            continue
        notes = found[owner].notes
        earlier.append(
            {
                "copy": owner,
                "title": name,
                "on": holders,
                "notes": notes,
                "may_leave_devices": notes != "missing",
            }
        )
    # The store counts a device as holding a document once the device has
    # downloaded it, which waits for the device's next sync; a delivery the
    # log already records is not asked for again.
    holding = in_library["on"] if in_library else []
    asked = {
        n
        for e in entry.events
        if e["event"] == PREFIX + "delivered"
        for n in e.get("devices") or []
    }
    result["send"] = in_library is None
    result["deliver_to"] = deliver_to
    result["on"] = holding
    result["deliver"] = [
        d for d in deliver_to if d not in holding and d["name"] not in asked
    ]
    result["earlier"] = sorted(earlier, key=lambda e: e["copy"])
    result["others"] = sorted(others, key=lambda e: e["copy"])
    result["unrecognized"] = unrecognized
    return result


# --------------------------------------------------------------------------- #
# record
# --------------------------------------------------------------------------- #
def record(
    event: str, number: int, devices: list[str] | None = None, reason: str | None = None
) -> dict:
    if event not in EVENTS:
        raise ValueError(f"record one of {', '.join(EVENTS)}, not {event!r}")
    found = copies()
    if number not in found:
        raise ValueError(f"the log of copies holds no copy {number}")
    entry = found[number]
    row: dict = {"copy": number, "event": PREFIX + event}
    if event == "sent":
        title, _ = identity(_copy_file(entry))
        row["title"] = title
        row["sha256"] = entry.epub["sha256"]
    elif event in ("delivered", "removed"):
        if not devices:
            raise ValueError(f"name the devices the copy was {event} on: --device NAME")
        row["devices"] = devices
    elif reason:
        row["reason"] = reason
    row["at"] = _proof._now()
    _proof._append(_proof._log_path(), row)
    return row


# --------------------------------------------------------------------------- #
# reading a notebook export
# --------------------------------------------------------------------------- #
@dataclass
class Mark:
    kind: str  # "highlight", "note" or "bookmark"
    heading: str  # the export's own line, kept verbatim
    section: str  # the export's section, as the book's contents name it
    color: str | None = None
    page: str | None = None
    location: str | None = None
    text: str = ""
    source: str = "unlocated"
    # For a note, the highlights listed next to it at the same place, which
    # is all the export says about what the note was written on.
    beside: list[Mark] = field(default_factory=list)


@dataclass
class Notebook:
    title: str
    authors: str
    marks: list[Mark]


# The last two hold nothing a reader wrote; they are known so that text in no
# known place can be told from them.
_CLASSES = (
    "bookTitle",
    "authors",
    "sectionHeading",
    "noteHeading",
    "noteText",
    "notebookFor",
    "citation",
)
_UNSEEN = {"title", "style", "script"}  # tags whose text no reader sees
_BLOCK = {"div", "p", "h1", "h2", "h3", "h4", "h5", "h6", "td", "li"}
_HEADING = re.compile(
    r"^(?P<kind>Highlight|Note|Bookmark)\s*(?:\((?P<color>[^)]*)\))?\s*-\s*(?P<where>.*)$",
    re.I,
)
_LOCATION = re.compile(r"\bLocation\s+([\d,]+(?:-[\d,]+)?)", re.I)
_PAGE = re.compile(r"\bPage\s+([\w.-]+)", re.I)


class _Export(HTMLParser):
    """The notebook's entries, in order, as (class, text).

    An exported notebook marks each entry with a class, and its markup is
    not well formed: an entry may close with a tag that never opened. So an
    entry runs from its classed tag to the next block's end or the next
    classed tag, whichever comes first.

    The app decides the format, and has changed it. Text that falls in no
    entry is kept in ``stray``, since it may be a mark, or half of one.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items: list[tuple[str, str]] = []
        self.stray: list[str] = []
        self.ended = False
        self._unseen: str | None = None
        self._class: str | None = None
        self._text: list[str] = []

    def _flush(self):
        if self._class is not None:
            self.items.append((self._class, "".join(self._text)))
        self._class, self._text = None, []

    def handle_starttag(self, tag, attrs):
        classes = (dict(attrs).get("class") or "").split()
        hit = next((c for c in classes if c in _CLASSES), None)
        if hit:
            self._flush()
            self._class = hit
        elif tag == "br" and self._class:
            self._text.append("\n")
        elif tag in _UNSEEN:
            self._unseen = tag

    def handle_endtag(self, tag):
        if tag in _BLOCK:
            self._flush()
        elif tag == self._unseen:
            self._unseen = None
        elif tag == "html":
            self.ended = True

    def handle_data(self, data):
        if self._class:
            self._text.append(data)
        elif data.strip() and not self._unseen:
            self.stray.append(_clean(data))

    def close(self):
        super().close()
        self._flush()


# How every refusal of an export ends, since the marks may exist nowhere else.
_REFUSED = (
    "No mark was taken from it; keep the file, since the app may have changed "
    "its format"
)


def _clean(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def parse(export: Path) -> Notebook:
    """The marks in an exported Kindle notebook, in the export's order.

    Amazon controls the format and has changed it, so an export is read whole
    or refused: anything in it this does not understand raises ``ValueError``
    saying what, and no mark is dropped, cut short or made up.
    """
    try:
        source = export.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"{export.name} is not UTF-8 text, from byte {exc.start} on, so its "
            f"words cannot be read as they were written. {_REFUSED}"
        ) from None
    parser = _Export()
    parser.feed(source)
    parser.close()
    items = [(cls, _clean(text)) for cls, text in parser.items]
    title = next((t for c, t in items if c == "bookTitle"), "")
    if not title or not any(c == "noteHeading" for c, _ in items):
        raise ValueError(
            f"{export.name} is not a notebook exported by a Kindle app, or not in "
            "the format this reads: it has no book title or no highlight or note "
            f"this recognizes. {_REFUSED}"
        )
    if parser.stray:
        raise ValueError(
            f"{export.name}: {len(parser.stray)} piece(s) of text this cannot "
            f"place, the first {parser.stray[0][:60]!r}. {_REFUSED}"
        )
    if not parser.ended:
        raise ValueError(
            f"{export.name} stops before its closing </html>, so it may be cut "
            f"short and lack marks. {_REFUSED}"
        )
    authors = next((t for c, t in items if c == "authors"), "")
    marks: list[Mark] = []
    section = ""
    pending: Mark | None = None
    for cls, text in items:
        if cls == "sectionHeading":
            section = text
        elif cls == "noteHeading":
            match = _HEADING.match(text)
            if not match:
                raise ValueError(
                    f"{export.name}: an entry this cannot read: {text!r}. {_REFUSED}"
                )
            where = match.group("where")
            loc, page = _LOCATION.search(where), _PAGE.search(where)
            pending = Mark(
                kind=match.group("kind").lower(),
                heading=text,
                section=section,
                color=(match.group("color") or "").strip().lower() or None,
                page=page.group(1) if page else None,
                location=loc.group(1).replace(",", "") if loc else None,
            )
            marks.append(pending)
        elif cls == "noteText":
            if pending is None:
                raise ValueError(
                    f"{export.name}: text that belongs to no highlight or note: "
                    f"{text[:60]!r}. {_REFUSED}"
                )
            pending.text = text
            pending = None
    wordless = [m.heading for m in marks if m.kind != "bookmark" and not m.text]
    if wordless:
        raise ValueError(
            f"{export.name}: {len(wordless)} highlight(s) or note(s) without the "
            f"words they should carry, the first {wordless[0]!r}. {_REFUSED}"
        )
    _set_beside(marks)
    return Notebook(title, authors, marks)


def _set_beside(marks: list[Mark]) -> None:
    """Point each note at the highlights beside it, where there are any.

    The export lists a note as an entry of its own and never says which
    highlight it was written on. The app's own notebook shows each note
    under its highlight, and the export lists the two next to each other
    at the same page or location, but in either order: a note on a short
    highlight can come before it. So a note is shown beside the
    neighbouring highlight at its place, or between the two when both
    neighbours are there, since then the export cannot say which it was.
    It stays a mark of its own either way.
    """
    for i, mark in enumerate(marks):
        if mark.kind == "note":
            mark.beside = [
                marks[j]
                for j in (i - 1, i + 1)
                if 0 <= j < len(marks) and _same_place(mark, marks[j])
            ]


def _same_place(note: Mark, other: Mark) -> bool:
    if other.kind != "highlight" or other.section != note.section:
        return False
    if note.location and other.location:
        lo, _, hi = other.location.partition("-")
        return int(lo) <= int(note.location.split("-")[0]) <= int(hi or lo)
    return bool(note.page) and note.page == other.page


# --------------------------------------------------------------------------- #
# finding a highlight in the manuscript
# --------------------------------------------------------------------------- #
_ATTRS = re.compile(r"\{[#.][^}]*\}")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_SPAN = re.compile(r"\[([^\]]*)\]\{[^}]*\}")
_FOOTREF = re.compile(r"\[\^[^\]]+\]:?")
_TAG = re.compile(r"<[^>]+>")
_MARKUP = re.compile(r"(?<!\w)[*_]+|[*_]+(?!\w)|`")
_LEAD = re.compile(r"^\s*(?:#+\s+|>\s*|[-*+]\s+|\d+\.\s+|:::.*$)")
_FOOTNUM = re.compile(r"(?<=[.,;:!?)\]\"'])\d{1,3}(?=\s|$)")
_HYPHEN_GAP = re.compile(r"(?<=\w)- (?=\w)")


def _plain(line: str) -> str:
    """A source line as a reader sees it: the markup gone, the words kept."""
    s = _LEAD.sub("", line)
    s = _ATTRS.sub("", s)
    s = _LINK.sub(r"\1", s)
    s = _SPAN.sub(r"\1", s)
    s = _FOOTREF.sub("", s)
    s = _TAG.sub("", s)
    s = _MARKUP.sub("", s)
    return s


def _norm(text: str) -> str:
    return _redpen._norm(unicodedata.normalize("NFKC", text).replace("­", ""))


@dataclass
class _Text:
    """One source file's words as a single string, with each line's span."""

    rel: str
    text: str
    spans: list[tuple[int, int, int]]  # (start, end, line number)
    title: str = ""  # the file's first heading, as a contents entry names it

    def line_at(self, offset: int) -> int:
        for start, end, number in self.spans:
            if offset < end:
                return number
        return self.spans[-1][2]


def _index(files: list[tuple[str, str]]) -> list[_Text]:
    out = []
    for rel, body in files:
        parts, spans, offset, comment, title = [], [], 0, False, ""
        for number, line in enumerate(body.splitlines(), 1):
            # An HTML comment carries the book's marks, not its words, and
            # may run over several lines.
            if comment:
                if "-->" in line:
                    comment, line = False, line.split("-->", 1)[1]
                else:
                    continue
            line = re.sub(r"<!--.*?-->", "", line)
            if "<!--" in line:
                line, comment = line.split("<!--", 1)[0], True
            if line.lstrip().startswith("```"):
                continue
            words = _norm(_plain(line))
            if not words:
                continue
            if not title and line.lstrip().startswith("#"):
                title = words
            spans.append((offset, offset + len(words) + 1, number))
            parts.append(words)
            offset += len(words) + 1
        if parts:
            out.append(_Text(rel, " ".join(parts), spans, title))
    return out


def _span(t: _Text, start: int, end: int) -> str:
    lo, hi = t.line_at(start), t.line_at(max(start, end - 1))
    return f"{t.rel}:{lo}" if lo == hi else f"{t.rel}:{lo}-{hi}"


def _chapter_named(index: list[_Text], section: str | None) -> _Text | None:
    """The file whose heading is the export's section, if one is.

    The export names each entry's section as the contents list it, with
    the chapter's number ("3 Cooling"); front matter has no chapter.
    """
    if not section:
        return None
    wanted = comparable(_redpen._strip_heading_number(section))
    return next((d for d in index if d.title and comparable(d.title) == wanted), None)


def locate(text: str, index: list[_Text], section: str | None = None) -> str | None:
    """Where a highlight sits, as `path:line` or `path:first-last`, or None.

    A highlight is the words as the reader saw them, which may cross
    several of the source's one-sentence lines, so each file is searched as
    one string. Where the whole run is not found, perhaps because a
    footnote's number was swept into it, its two ends are, close together.
    A highlight of a word or two names a place rather than quoting a
    passage, so it is looked for as whole words in its section's chapter
    alone, and where it occurs more than once each place is named.
    """
    t = _norm(text)
    if not t:
        return None
    chapter = _chapter_named(index, section)
    if len(t.split()) < 3:
        return _short(t, chapter) if chapter else None
    # The section's own chapter first, so that a sentence two chapters
    # share is not blamed on the earlier one.
    ordered = [chapter] * bool(chapter) + [d for d in index if d is not chapter]
    # A footnote's number renders as digits glued to the punctuation they
    # follow, and comes along when the reader highlights across it. And the
    # app writes a hyphenated word it showed across a line break with a
    # space after the hyphen ("self- model").
    joined = _HYPHEN_GAP.sub("-", t)
    for candidate in dict.fromkeys(
        (t, _FOOTNUM.sub("", t), joined, _FOOTNUM.sub("", joined))
    ):
        for doc in ordered:
            at = doc.text.find(candidate)
            if at >= 0:
                return _span(doc, at, at + len(candidate))
    if len(t) < 60:
        return None
    head, tail = joined[:40], joined[-40:]
    for doc in ordered:
        at = doc.text.find(head)
        if at < 0:
            continue
        end = doc.text.find(tail, at + len(head))
        if 0 <= end - at <= len(t) * 2:
            return "near " + _span(doc, at, end + len(tail))
    return None


def _short(t: str, doc: _Text) -> str | None:
    word = re.compile(rf"(?<!\w){re.escape(t)}(?!\w)")
    lines = list(dict.fromkeys(doc.line_at(m.start()) for m in word.finditer(doc.text)))
    if not lines:
        return None
    if len(lines) == 1:
        return f"{doc.rel}:{lines[0]}"
    shown = ", ".join(str(n) for n in lines[:5]) + (", ..." if len(lines) > 5 else "")
    return f"one of {len(lines)} places in {doc.rel}: lines {shown}"


def _files_now(chapters: Path) -> list[tuple[str, str]]:
    root = current_project().root
    out = []
    for path in _redpen._in_reading_order(chapters):
        try:
            rel = str(path.relative_to(root))
        except ValueError:
            rel = path.name
        out.append((rel, path.read_text(encoding="utf-8")))
    return out


def _files_at(commit: str, chapters: Path) -> list[tuple[str, str]]:
    """The chapters as the copy's commit held them, where that commit kept
    them: read through its own configuration (`manuscript.history`), so a
    chapter directory that has moved since is still found, and refused with
    `history.Unplaced` rather than read as empty where it cannot be placed."""
    from quirework.manuscript import history

    top = history.top()
    rel_dir = history.path_at("manuscript.chapters", commit, top)
    names = subprocess.run(
        ["git", "-C", str(top), "ls-tree", "-r", "--name-only", "--full-tree"]
        + [commit, "--", rel_dir],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    out = []
    for name in sorted(n for n in names if n.endswith(".qmd")):
        shown = subprocess.run(
            ["git", "-C", str(top), "show", f"{commit}:{name}"],
            capture_output=True,
            text=True,
        )
        if shown.returncode == 0:
            out.append((name, shown.stdout))
    return out


def place(marks: list[Mark], chapters: Path, commit: str | None) -> None:
    """Find each mark in the manuscript as it stands, else as the copy had it.

    A highlight is read against the current text, where any change will be
    made. Text revised since the copy was made is found in the copy's own
    commit instead, and the mark says so, since the line it names is then
    history rather than a place to edit.
    """
    now = _index(_files_now(chapters))
    then = None
    for mark in marks:
        if not mark.text or mark.kind == "note":
            continue
        where = locate(mark.text, now, mark.section)
        if where is None and commit:
            if then is None:
                then = _index(_files_at(commit, chapters))
            earlier = locate(mark.text, then, mark.section)
            if earlier is not None:
                where = f"{earlier} in copy's commit {commit[:8]}, changed since"
        mark.source = where or "unlocated" + _why_lost(mark, now)


def _why_lost(mark: Mark, index: list[_Text]) -> str:
    """What an unlocated short highlight leaves the reader to go on."""
    if len(_norm(mark.text).split()) >= 3:
        return ""
    if _chapter_named(index, mark.section) is None:
        return " (a word or two, in a section that names no chapter)"
    return " (a word or two its chapter does not contain, such as a figure's label)"


# --------------------------------------------------------------------------- #
# the archive
# --------------------------------------------------------------------------- #
_ANCHORS = ("exact", "near", "several places", "changed since", "unlocated")


def _anchor(mark: Mark) -> str:
    if mark.source.startswith("unlocated"):
        return "unlocated"
    if "changed since" in mark.source:
        return "changed since"
    if mark.source.startswith("near "):
        return "near"
    if mark.source.startswith("one of "):
        return "several places"
    return "exact"


def _anchor_tally(marks: list[Mark]) -> dict[str, int]:
    tally = dict.fromkeys(_ANCHORS, 0)
    for m in marks:
        if m.kind == "highlight":
            tally[_anchor(m)] += 1
    return tally


def _where(mark: Mark) -> str:
    what = [mark.kind]
    if mark.color:
        what.append(mark.color)
    if mark.location:
        what.append(f"location {mark.location}")
    if mark.page:
        what.append(f"page {mark.page}")
    return ", ".join(what)


def _quote(text: str, limit: int = 60) -> str:
    flat = " ".join(text.split())
    return f"“{flat if len(flat) <= limit else flat[: limit - 1] + '…'}”"


def _entry(mark: Mark, dated: str) -> str:
    """One mark as one block, with no blank line inside it: a reader of the
    archive takes each blank-line-separated block for one of the reader's
    marks."""
    lines = [f"[Kindle] {dated}  ({_where(mark)})"]
    if mark.kind == "note":
        lines.append(f"  note: {_indent(mark.text)}")
        if not mark.beside:
            place = f"page {mark.page}" if mark.page else f"location {mark.location}"
            lines.append(f"  -> beside no highlight; find it at {place}")
        else:
            near = ", and ".join(f"{_quote(h.text)}: {h.source}" for h in mark.beside)
            how = "beside the highlight" if len(mark.beside) == 1 else "between"
            lines.append(f"  -> {how} {near}")
        return "\n".join(lines)
    if mark.text:
        lines.append(f"  highlight: “{_indent(mark.text)}”")
        lines.append(f"  -> {mark.source}")
    return "\n".join(lines)


def _indent(text: str) -> str:
    return "\n    ".join(text.splitlines())


def _archive_dir() -> Path:
    project = current_project()
    if project.get("provenance.redpen") is None:
        raise ValueError(
            "the project declares no provenance.redpen to archive the marks in; "
            "name a file with --out"
        )
    return project.path("provenance.redpen")


def _reader_dir() -> Path:
    project = current_project()
    if project.get("publish.reader_notes") is None:
        raise ValueError(
            "the project declares no publish.reader_notes to keep a reader's "
            "notes in, apart from the author's red-pen rounds"
        )
    return project.path("publish.reader_notes")


def _author() -> str:
    """Whom the author's own copies are made for, as `copies.author` says."""
    author = user_settings().get("copies", {}).get("author")
    if not isinstance(author, str) or not author.strip():
        raise ValueError(
            f"set copies.author in {user_config_path()} to the name the author's "
            "own copies are made for (publish copy --for NAME), so that no "
            "reader's notes are archived as the author's"
        )
    return author


def _among_red_pen(path: Path) -> bool:
    project = current_project()
    if project.get("provenance.redpen") is None:
        return False
    return path.resolve().is_relative_to(project.path("provenance.redpen").resolve())


def _rows(marks: list[Mark]) -> list[tuple]:
    """What makes two marks one: the fields `marks_digest` fingerprints."""
    return [(m.kind, m.color, m.page, m.location, m.section, m.text) for m in marks]


def _earlier_rounds(entry: Copy) -> list[tuple[Path, Counter]]:
    """Each round already archived from this copy, with the marks it held.

    A round is compared through the export its archive keeps verbatim, not
    through the archive's own rendering, which leaves out marks that an
    earlier round of its own had.
    """
    rounds = []
    for event in entry.events:
        if event["event"] != PREFIX + "notes":
            continue
        archive = Path(event.get("archive") or "")
        raw = archive.with_suffix(".raw")
        kept = sorted(raw.glob("*.htm*")) if raw.is_dir() else []
        if len(kept) != 1:
            raise ValueError(
                f"copy {entry.number}'s round {archive.name} keeps no single "
                f"export in {raw}, and that export is what tells a mark it "
                "already archived from a new one"
            )
        rounds.append((archive, Counter(_rows(parse(kept[0]).marks))))
    return rounds


def notes(
    export: Path, number: int, out: Path | None = None, dated: str | None = None
) -> int:
    found = copies()
    if number not in found:
        raise ValueError(f"the log of copies holds no copy {number}")
    entry = found[number]
    own = same_reader(entry.recipient, _author())
    digest = hashlib.sha256(export.read_bytes()).hexdigest()
    book = parse(export)
    same = marks_digest(book)
    kept = _archived()
    if digest in kept or same in kept:
        how = "is already archived" if digest in kept else "has the same marks as"
        raise ValueError(f"{export.name} {how} {kept.get(digest) or kept[same]}")
    if comparable(book.title) not in known_titles(entry):
        raise ValueError(
            f"{export.name} is the notebook of {book.title!r}, which is not copy "
            f"{number}; read it against the copy it was made on"
        )
    # A later export of a copy still being read holds every mark the earlier
    # ones did. Those are archived already, and archived again they would
    # read as marks made twice; the most any one round held is what is kept.
    rounds = _earlier_rounds(entry)
    left = Counter()
    for _, held in rounds:
        left |= held
    new = []
    for mark, row in zip(book.marks, _rows(book.marks)):
        if left[row]:
            left[row] -= 1
        else:
            new.append(mark)
    repeated = len(book.marks) - len(new)
    earlier = ", ".join(archive.name for archive, _ in rounds)
    if not new:
        raise ValueError(
            f"{export.name} holds no mark that copy {number}'s earlier rounds "
            f"({earlier}) do not"
        )
    day = dated or dt.date.fromtimestamp(export.stat().st_mtime).isoformat()
    dt.date.fromisoformat(day)
    chapters = current_project().path("manuscript.chapters")
    # Every mark is placed, a repeated one too: a new note may sit beside a
    # highlight an earlier round archived, and it names that highlight's line.
    place(book.marks, chapters, entry.commit)

    out = out or (_archive_dir() if own else _reader_dir()) / (
        f"kindle-copy-{number:02d}-{day}.md"
    )
    if not own and _among_red_pen(out):
        raise ValueError(
            f"{out} is among the author's red-pen rounds, where copy {number}'s "
            "notes would read as the author's own; they are a reader's, kept "
            "where publish.reader_notes says"
        )
    if out.exists():
        raise ValueError(f"{out} already exists; an archive is never overwritten")
    tally = _anchor_tally(new)
    anchors = " / ".join(f"{k} {v}" for k, v in tally.items())
    counts = {
        k: sum(1 for m in new if m.kind == k) for k in ("highlight", "note", "bookmark")
    }
    placed = sum(1 for m in new if m.kind == "note" and m.beside)
    whose = (
        [
            "Durable archive of the highlights and notes the reader made on one",
            "Kindle copy, read from the notebook the Kindle app exported and mapped",
            "against the manuscript.",
        ]
        if own
        else [
            "Durable archive of the highlights and notes a reader other than the",
            "author made on one Kindle copy: that reader's feedback, kept apart",
            "from the author's red-pen rounds so that nothing reads it as the",
            "author's own. It is read from the notebook the Kindle app exported",
            "and mapped against the manuscript.",
        ]
    )
    head = [
        f"# Kindle notes, copy {number}",
        "",
        *whose,
        "The export itself is kept verbatim in the sibling `.raw/` directory.",
        "The export never says which highlight a note was written on, so a",
        "note names the highlight listed beside it at the same place, or the",
        "two it sits between.",
        *(
            [
                "Marks an earlier round of this copy archived are not repeated",
                "here, though the export in `.raw/` still holds them.",
            ]
            if repeated
            else []
        ),
        "",
        "```",
        f"source-export:  {export.name}",
        f"export-sha256:  {digest}",
        f"copy:           {number}",
        f"copy-commit:    {entry.commit or '?'}",
        f"marks-by:       {'the author' if own else 'a reader, not the author'}",
        f"marks-dated:    {day} (the day exported; the app records no earlier date)",
        f"extracted:      {dt.date.today():%Y-%m-%d}",
        f"book revision:  {_redpen._git_short()}",
        f"highlights:     {counts['highlight']}",
        f"notes:          {counts['note']} ({placed} beside a highlight)",
        f"bookmarks:      {counts['bookmark']}",
        f"anchors:        {anchors}",
        *([f"repeated:       {repeated}, archived in {earlier}"] if repeated else []),
        "```",
        "",
        "## MARKS  (`quirework publish kindle notes`)",
    ]
    # Grouped under the export's own sections, which are the book's contents
    # as the reader saw them; each mark names its file and line.
    body: list[str] = []
    section = None
    for mark in new:
        if mark.section != section:
            body.append(f"### {mark.section or '(before any section)'}")
            section = mark.section
        body.append(_entry(mark, day))
    text = "\n".join(head) + "\n\n" + "\n\n".join(body) + "\n"

    out.parent.mkdir(parents=True, exist_ok=True)
    raw = out.with_suffix(".raw")
    raw.mkdir(parents=True, exist_ok=True)
    shutil.copy2(export, raw / export.name)
    out.write_text(text, encoding="utf-8")
    _proof._append(
        _proof._log_path(),
        {
            "copy": number,
            "event": PREFIX + "notes",
            "archive": str(out),
            "export_sha256": digest,
            "marks_sha256": same,
            "marks": len(new),
            "repeated": repeated,
            "by": "author" if own else "reader",
            "at": _proof._now(),
        },
    )
    try:
        shown = out.relative_to(current_project().root)
    except ValueError:
        shown = out
    # The line names the archive it wrote, which is how a reading of this
    # session finds the round: an export's name is the book's title cut
    # short, the same for every round of every copy.
    print(
        f"kindle: archived copy {number}'s notes -> {shown}  ("
        + ("" if own else "a reader's, kept apart from the author's; ")
        + f"{counts['highlight']} highlights, {counts['note']} notes, "
        f"{placed} beside a highlight; anchors {anchors}"
        + (
            f"; {repeated} repeated from earlier rounds, not archived again"
            if repeated
            else ""
        )
        + ")"
    )
    return 0


def marks_digest(book: Notebook) -> str:
    """A fingerprint of the marks alone.

    Two exports of one notebook differ in bytes when only the citation the
    app was asked to add differs, and they hold the same marks; this is
    what they share.
    """
    rows = [
        [m.kind, m.color, m.page, m.location, m.section, m.text] for m in book.marks
    ]
    blob = json.dumps([book.title, rows], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _archived() -> dict[str, str]:
    """Archived exports by both fingerprints, as the log records them."""
    kept = {}
    for c in copies().values():
        for e in c.events:
            if e["event"] == PREFIX + "notes":
                for key in ("export_sha256", "marks_sha256"):
                    if e.get(key):
                        kept[e[key]] = e.get("archive", "?")
    return kept


# --------------------------------------------------------------------------- #
# the inbox the exports are shared into
# --------------------------------------------------------------------------- #
def _rclone(args: list[str]) -> str:
    if not shutil.which("rclone"):
        raise ValueError("kindle.inbox is read with rclone, which is not installed")
    run = subprocess.run(["rclone", *args], capture_output=True, text=True)
    if run.returncode:
        detail = (run.stderr or run.stdout).strip().splitlines()
        raise ValueError(
            f"rclone {args[0]} failed: {detail[-1] if detail else run.returncode}"
        )
    return run.stdout


def _inbox_setting() -> str:
    where = user_settings().get("kindle", {}).get("inbox")
    if not isinstance(where, str) or ":" not in where:
        raise ValueError(
            f"set kindle.inbox in {user_config_path()} to the rclone path the "
            'notebooks are shared into, for example "gdrive:Kindle notebooks"'
        )
    return where


def inbox(into: Path) -> dict:
    """Fetch every exported notebook in the inbox, and say what each one is.

    The app names an export after the book, so every export of one copy
    has the same name, and a folder in Google Drive holds any number of
    files with one name. Each is therefore fetched by its own id where the
    store gives one, into a directory of its own, keeping the name the app
    gave it.
    """
    remote = _inbox_setting()
    if into.exists() and any(into.iterdir()):
        raise ValueError(f"{into} is not empty; fetch into a new directory")
    listing = json.loads(_rclone(["lsjson", "--files-only", remote]) or "[]")
    exports = [r for r in listing if r["Name"].lower().endswith((".html", ".htm"))]
    names = [r["Name"] for r in exports]
    root = remote.split(":", 1)[0] + ":"
    found = copies()
    kept = _archived()
    rows, seen = [], {}
    for n, r in enumerate(sorted(exports, key=lambda r: r.get("ModTime", "")), 1):
        folder = into / f"{n:02d}"
        if r.get("ID"):
            _rclone(["backend", "copyid", root, r["ID"], f"{folder}/"])
        elif names.count(r["Name"]) > 1:
            raise ValueError(
                f"the inbox holds {names.count(r['Name'])} files named "
                f"{r['Name']!r} and gives no id to tell them apart"
            )
        else:
            _rclone(
                ["copyto", f"{remote.rstrip('/')}/{r['Name']}", str(folder / r["Name"])]
            )
        path = folder / r["Name"]
        if not path.is_file():
            raise ValueError(
                f"rclone reported {r['Name']!r} fetched, and it is not there"
            )
        row = {
            "file": str(path),
            "modified": r.get("ModTime"),
            "bytes": path.stat().st_size,
        }
        try:
            book = parse(path)
        except ValueError as exc:
            rows.append({**row, "notebook": False, "why": str(exc)})
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        same = marks_digest(book)
        key = comparable(book.title)
        row.update(
            notebook=True,
            title=book.title,
            copy=next((c for c, e in found.items() if key in known_titles(e)), None),
            marks=len(book.marks),
            archived=kept.get(digest) or kept.get(same),
            same_marks_as=seen.get(same),
        )
        seen.setdefault(same, str(path))
        rows.append(row)
    ignored = [r["Name"] for r in listing if r not in exports]
    return {"inbox": remote, "exports": rows, "ignored": ignored}


# --------------------------------------------------------------------------- #
# command line
# --------------------------------------------------------------------------- #
def _options(argv: list[str], flags: set[str], repeat: set[str] = frozenset()):
    """Positional words and `--flag value` options, refusing any other."""
    words, values = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            name, eq, value = a.partition("=")
            if name not in flags | repeat:
                raise ValueError(f"unknown option {name} (see --help)")
            if not eq:
                if i + 1 >= len(argv):
                    raise ValueError(f"{name} needs a value")
                value, i = argv[i + 1], i + 1
            if name in repeat:
                values.setdefault(name, []).append(value)
            else:
                values[name] = value
        else:
            words.append(a)
        i += 1
    return words, values


def _number(value: str | None) -> int | None:
    if value is None:
        return None
    if not value.isdigit():
        raise ValueError(f"--copy takes a copy's number, not {value!r}")
    return int(value)


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    if (
        not argv
        or argv[0] in ("-h", "--help")
        or any(a in ("-h", "--help") for a in argv)
    ):
        print(HELP, end="")
        return 0
    command, rest = argv[0], argv[1:]
    try:
        if command == "driver":
            if rest:
                raise ValueError("driver takes no arguments")
            print(DRIVER)
            return 0
        if command == "plan":
            words, opts = _options(rest, {"--copy", "--snapshot"})
            if words:
                raise ValueError(f"plan takes no argument {words[0]!r}")
            snapshot = Path(opts["--snapshot"]) if "--snapshot" in opts else None
            print(
                json.dumps(
                    plan(_number(opts.get("--copy")), snapshot),
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0
        if command == "record":
            words, opts = _options(rest, {"--copy", "--reason"}, {"--device"})
            if len(words) != 1:
                raise ValueError(f"record takes one event: {', '.join(EVENTS)}")
            number = _number(opts.get("--copy"))
            if number is None:
                raise ValueError("record names the copy: --copy N")
            row = record(words[0], number, opts.get("--device"), opts.get("--reason"))
            print(f"kindle: copy {number} {row['event'][len(PREFIX) :]}")
            return 0
        if command == "inbox":
            words, opts = _options(rest, {"--into"})
            if words or "--into" not in opts:
                raise ValueError("inbox fetches into a new directory: --into DIR")
            print(json.dumps(inbox(Path(opts["--into"])), indent=2, ensure_ascii=False))
            return 0
        if command == "notes":
            words, opts = _options(rest, {"--copy", "--out", "--dated"})
            if len(words) != 1:
                raise ValueError("notes reads one exported notebook")
            number = _number(opts.get("--copy"))
            if number is None:
                raise ValueError(
                    "notes names the copy the marks were made on: --copy N"
                )
            export = Path(words[0])
            if not export.is_file():
                raise ValueError(f"no such file: {export}")
            out = Path(opts["--out"]) if "--out" in opts else None
            return notes(export, number, out, opts.get("--dated"))
        raise ValueError(f"unknown command {command!r} (see --help)")
    except ValueError as exc:
        print(f"kindle: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

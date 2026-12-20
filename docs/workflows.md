# Writing and research with an AI companion

Quirework is designed to sit underneath an AI companion such as Claude
Code or Codex. You describe the writing or research job in conversation.
The companion reads the project's instructions, follows its SOP, drives
the relevant Quirework tools, and brings the result back for your
judgment.

The companion is the operator. It can inspect the whole project and make
an authorized change. A model seat is different. It receives a declared
packet through a selected harness and returns evidence to the companion.

For example, you might ask Codex to revise a chapter whose central claim
has changed. Codex can load the spec and find every bound chapter. It
can then ask blind readers what the revision communicates. You decide
whether their reaction should change the work.

## The authoring loop

Most work follows the same loop even when the SOP changes:

1. The human names the aim and the scope.
2. The companion reads the project guide and the selected SOP.
3. The companion runs `quirework spec notes --primer` to load the spec,
   bindings, guidance, and open work.
4. The companion retrieves only the prose, sources, and prior human
   decisions the task needs. Where the project keeps a spec trail,
   `quirework spec trail SLUG` leads from a commitment to the author's
   own turns that shaped it.
5. The companion writes, researches, or prepares a controlled model run.
6. The companion analyzes the returned evidence against the spec and the
   human's request.
7. The companion runs the SOP's checks and reports any decision it could
   not make safely.

The spec gives this loop a stable center. A sentence can move during a
rewrite. A commitment should move only when the author means to change
what the work holds. Bindings let the companion propagate that change
through the whole work instead of polishing one chapter or post into
disagreement with the rest.

The spec also gives outside model work a reference point. A workshop
draft or blind review can reveal a problem. It cannot silently redefine
the work's position. The companion must reconcile the finding with the
spec before it proposes an edit.

A spec trail records where that center came from. It is kept in two
ways, and they are separate tasks. While the spec is being edited, the
companion that heard the author adds a breadcrumb for each turn that
changed a section, because it is the one reader that knows which words
did it. A ruling made on a review sheet is one of those turns too, once
`quirework provenance rulings archive` has kept it: the breadcrumb then
points at the item, as `--session rulings-NAME --turn N` or by words
from the author's comment. Backfill is the other task: walking a spec
that grew before it had a trail and deciding which turns shaped each
section. For a small corpus that is `spec trail suggest SLUG` and
provenance search, section by section. For a large one,
`spec trail backfill` has cheap readers flag every session once and
leaves the decision, section by section, to a strong model. That
decision needs the judgment of a strong model, so a project gives
backfill a procedure of its own. A project may also leave flags unruled:
`spec trail SLUG --leads` shows them beside the trail as leads, for
whoever reads that section to judge in context. Capturing and curating
sessions is different work, mechanical enough for a small model, and a
project's ingest procedure may name backfill as a follow-up without ever
running it.

## Procedures and skills

An SOP remains a procedure the companion follows. Its catalog describes
required reading, mechanical tools, and conditional follow-ups. A link
to another procedure never launches it automatically.

## Discovery and assignments

`quirework sop list` and `quirework sop explain NAME` read the project's
catalog. `quirework sop skills --target both` generates thin entry
points for Claude Code and portable agents such as Codex. The generated
skill routes the companion to the SOP through `quirework sop show`,
which prints it verbatim and records that it was read. A SOP that
declares modes gets them named in its route, and
`sop show NAME --mode MODE` prints only the part that request needs. The
SOP remains the content owner. Project configuration selects the
skill-name prefix. A route stops after presenting its plan, before any
run starts, unless the request opens with `go`; the authoring guide
describes the start words.

Personas specify perspectives. Instruments specify questions. Panels
specify an allocation of perspectives and models. None grants filesystem
access. Preparation resolves the selected data and freezes the composed
assignment alongside its source identities.

Research is a supervised workflow. A research assignment can request
external source access through its tool policy. The companion still
checks the sources. The human still evaluates the conclusion. Provenance
retrieval and model output are evidence to inspect.

## Companions and harnesses

The companion you are talking to does not determine which models a
procedure may use. Quirework supports Codex, Claude Code, and
Antigravity as harnesses for controlled seats. One procedure can use a
single harness or mix several.

That separation is useful for independence. A Claude Code companion can
ask a Codex model to review its edit. A Codex companion can compare
drafts made through Claude and Antigravity. Quirework records the
requested model and the served model, so changing providers does not
erase what happened.

Harnesses do not all make the same guarantees. A plan declares tools,
filesystem exposure, model, and effort per seat. Preparation rejects a
capability the selected harness cannot provide. The resulting receipt
records the boundary that was actually enforced or audited.

A seat's turn ends when its harness exits, and every procedure watches
the harness's stream while it waits. A harness closes a turn with one
row, a `result` for Antigravity and Claude Code and `turn.completed` or
`turn.failed` for Codex, and normally exits a moment later. Antigravity
sometimes stays: its answer is complete and its process sits idle, past
its own print timeout and deaf to SIGTERM. So once the closing row is
in, a harness has two minutes to exit on its own, and is then stopped,
with SIGKILL if SIGTERM goes unheard. The stop is written to the turn's
record as `stopped.json`, the receipt carries it as
`stopped_after_answer` with a notice, and `watch` says so beside the
answer. The answer is judged from the stream as after any exit, and a
stream with no closing row is never taken for a finished one.

A receipt says where each claim comes from. `effort_evidence` reads
"native turn context" for Codex and "native session" for Claude, whose
session records each answer's effort; a drift from the requested effort
is refused rather than banked. `billing` names the kind of credential a
seat ran on, never the credential: a Claude seat's `cost_usd` is a
list-price equivalent under a subscription, and a Codex seat on an API
key is metered spend that its receipt does not price.

## Rooms, workshops, and reviews

Each project owns the exact procedure and its editorial rules. Quirework
supplies the mechanics for several recurring patterns.

The useful workflows differ mainly in who may see what:

| Need | Workflow | What each seat sees | Durable result |
|---|---|---|---|
| Develop one answer through disagreement | Writers room | Its own packet, then the shared board between rounds | Attributed posts and named deliverables |
| Have several models work together as themselves | Roundtable | The shared packet, then every turn as it happens, its own mail and a shared folder | An attributed board, mail and a shared folder with its history |
| Produce genuinely independent alternatives | Prose workshop | One frozen packet, never another writer's draft | Anonymous drafts with a sealed identity key |
| Learn what the page tells a reader | Blind reader panel | Only the selected reader-facing material | Reports tied to personas, questions, and receipts |
| Test an edit against the whole work | Consistency review | The project guide, spec, marks, brief, and Git delta | An independent findings report |

A seat sees what that column says and the system's own trees, and
nothing else on the machine: not your home, a scratch directory or
another project. A text you write for it therefore cannot point it at a
file elsewhere. A run plan's literal prompt, a review's brief, a room's
brief and chair notes, and a workshop's assignment and brief are read
before any turn, and one that names an existing host path the seat could
not open, such as `~/tmp/change.diff`, is refused by name with the way
to give the seat that file. Otherwise the seat would spend its turn
searching and then answer without the material. A path that does not
exist on the host passes, so prose that merely looks like one is left
alone, and so is a URL. A review run with `--no-jail` opens host paths
as you do, and its brief is not checked.

### Following a run as it happens

Every procedure that seats a model can be followed from a second
terminal while it runs. `watch` takes the name the procedure's other
commands take: `sop room watch ROOM`, `sop roundtable watch TABLE`,
`sop review watch RUN`, `sop workshop watch EXPERIMENT` and
`sop runs watch RECORD`. It prints a line for each thing that happens,
beside the time and the seat. A seat starting its turn gets one, and so
does each file it reads or writes, each command it runs, what it says
between actions, and how its turn ended and how long it took. What a
seat contributes is printed whole as it lands: a room's post when its
turn is collected, a roundtable's board turns and direct messages as
they are delivered, a review's report as the reviewer writes it, and a
reader's answer once it is banked. A path inside a seat's workspace is
shown relative to it, so a post is `outbox/post.md`.

```text
08:15:26  round 3 opened · speaking: Ana Pell, Bo Larke · one at a time
08:15:26  Ana Pell [claude/opus] starts round 3, resuming its session
08:15:41  Ana Pell  read     board/round-002/digest.md
08:17:58  Ana Pell  wrote    outbox/post.md (13.7 kB)
08:18:09  Ana Pell answered in 2m43s
          ┌─ Ana Pell, round 3
          │ The keeper's cat should be called Tern.
          └─
```

Watching reads the records and writes nothing. It takes no lock and
opens no session, so it cannot change the run, and it follows a run that
began before it did, or one prepared by an older Quirework. A room or a
roundtable is told from the opening of its latest round, and `--all`
tells it from the start; a review, a workshop and a run record are told
from their start. An action with no time beside it was read back from
the record rather than seen as it happened. Reasoning is left out unless
`--thinking` asks for it. When a seat's label is longer than twenty
characters, every seat goes by its id, and the opening lines list the
labels.

A workshop's `watch` names the files each writer read and wrote and
withholds the rest. What a writer says while it works is in the draft's
own voice, and a draft's size is near-unique per writer, so either one
tells the editor which sealed draft is whose. `--words` shows both,
deliberately.

The commands that take turns report their own progress on stderr as they
run: a room's `round`, `rounds` and `continue`, a roundtable's `turn`,
`run` and `continue`, a review's `run`, `resume`, `fork` and `continue`,
a workshop's `run` and `resume`, and `sop runs start`. That report is
brief. It says who started and finished and which files they wrote, and
it leaves the words to `watch`, because the assistant that launched the
command reads its output too, and a round's posts would fill that
assistant's context. A command whose output goes to a log file therefore
shows its progress there from the first turn on.

## Run plans

A minimal plan contains explicit seats and ordered turns:

```json
{
  "title": "Read a small note",
  "seats": [{
    "id": "reader",
    "harness": "codex",
    "model": "luna",
    "effort": "low",
    "policy": {"tools": "none", "filesystem": "enforced"},
    "turns": [{
      "id": "opening",
      "prompt": "What is clear in this note? Answer briefly.",
      "materials": [{"source": "note.md", "delivery": "text"}]
    }]
  }]
}
```

The model is an explicit choice, and it is best named by family: `opus`,
`fable`, `sonnet`, `terra`, `sol`, `luna`, `neon`, `carbon`, `hydrogen`.
Preparation resolves a family to the newest version that harness's own
catalog lists and freezes it, so a plan written today picks up next
month's release without an edit. For example, `luna` prepares as
`gpt-6-luna` today, and every turn of that run uses it. A version such
as `opus-5.5` or `gpt-6-luna` pins the seat instead. A name no catalog
can place is refused, and the refusal lists the families that exist.
Claude Code keeps no local catalog, so a Claude family passes to the CLI
as its own alias and the receipt records the version that answered.
Every later turn of that session is pinned to the version that answered
first, and its receipt shows the pin as `model_pinned`. An Opus released
between a room's second and third rounds therefore does not change who
is speaking.

A seat's `policy` names its `tools`: `none`, `read` or `write`. The web
is a switch of its own, `web`, and it is on unless the plan writes
`"web": false`. Seats are trusted, and most work goes better when a
source can be looked up. A plan closes the web where an independent
opinion needs it closed: every reader plan `publish` builds (a book
read, a self-driven read, a whole-book bundle) closes it, because a
reader that can search may find the book, its author or its reviews, and
its first impression would no longer be its own. A seat with no tools
and the web open holds only the web tools. A closed web is said in the
seat's prompt as well, which is all Antigravity can be given, since it
holds its web tools under any flags; its transcript is read afterwards,
and a search there is a warning on an answer that is kept. The policy
`tools = "research"` is retired and refused with that spelling.

`quirework sop models list PROVIDER` and
`resolve PROVIDER MODEL --effort LEVEL` inspect available information
without starting a model session. Unsupported capabilities fail during
preparation.

Codex's catalog is what `codex debug models` prints, because the file
Codex keeps at `~/.codex/models_cache.json` is written only by a real
Codex session and can trail the provider by days. Resolved against that
file, a model the provider already served was refused by name, and its
family resolved to the previous generation. The file is used only when
Codex cannot be asked, and the resolution then states how old it is.
Every resolution records its `catalog_source`.

`quirework publish plan` compiles rendered book packets, comparisons,
and bundles. `quirework sop panel` compiles a declared panel. These
helpers live above the generic execution engine.

Both hand long material over as a file and take the answer back as one,
unless a plan says otherwise. A panel material with no `delivery` is a
`file`, and each panel turn declares an answer file under `drafts/`,
named after the turn, so its seat runs with the `write` tools; a spec
that keeps answers in the reply declares `"answers": "reply"`, and one
that asks for answer files without those tools is refused. A whole-book
bundle hands each chapter over as a file, and so does a spec trail
backfill with each reader's menu and packets, taking its answer back as
a file too ([authoring guide](authoring.md#backfilling-a-trail)). The
sequential book plan keeps its page images: they are pictures rather
than text in the prompt, and each chapter's reaction is short. A file a
seat reads is evidence only if it was read, so for every supplied text
file the receipt reports `supplied_files_read` from the seat's own tool
calls, whether it read the file at the path it was told or at the file's
own, and warns of a file not read in full. A turn that names its answer
file also tells the seat to write a long answer in parts, one section
per write, so that no one response has to hold it: a file is no shorter
a reply by itself, and a seat left to choose wrote a 9,720-word answer
in a single write of about 55,000 tokens, under which agy's stream
dropped three times.

A panel model allocation accepts `tier: cheap | premium | standard`.
Every seat built from that allocation inherits its tier. For example, a
panel can declare one inexpensive model as `cheap` and another as
`premium`, even when both read from several perspectives. The run engine
puts one cheap seat first, then the premium seats, then the remaining
seats in declared order. Additional cheap seats stay with that
remainder. An omitted tier is `standard`; a panel with no tiers keeps
its declared order. Invalid tiers fail when the panel is compiled,
before any model runs.

Supported delivery includes text, clean prose, prose with figures,
images, rendered PDF pages, and native files. Delivery and exposure are
separate choices. A native file receipt does not establish that its
pages were inspected visually.

Antigravity cuts a user message it finds too long, at about 192 KB in
the one case measured, and the model then reads the part before the cut
and a note that the rest was truncated. The prompt the launcher sent is
whole, so the record's own copy cannot show the cut; agy's transcript of
the message does. Every receipt that reads an agy turn, a run seat's or
a room's, looks for the cut there and warns of it with the bytes that
never arrived, since the answer is about part of the material. A
whole-document read handed to agy as text past that size is the case
this catches; handing long material over as a file avoids it.

agy also recovers from a stream that drops in the middle of a response:
it records the drop as an error step and the model carries on, which in
a long turn can happen several times. Its result then says ERROR, with
"The stream was interrupted", even when a later response completed the
turn, and continuing the session reports the same. A receipt banks such
a turn when every error in the session is that drop, a response
completed after the last one and the result carries a reply, and warns
of it with the number of drops, since a response a drop cut was
generated again rather than continued. Any other ERROR result is still a
failed turn.

Clean prose (`prose`, and `prose-images` with its figures) is the copy a
reader of the rendered page would get, whether the source is a Quarto
chapter or a site's post. Frontmatter goes, in either convention, since
a draft flag or a summary the author wrote about the piece is not the
piece. Comments go, and the marks with them. A figure is recognized as
Pandoc writes it, as a plain Markdown image, or as Hugo's `figure`
shortcode, and it needs alt text. Any other shortcode keeps the text it
wraps and loses its tags, and so does a Pandoc fenced div: a table float
or a callout reaches the reader as its table, caption and prose, without
the `:::` fences around them. A figure given as a site-root path or a
URL cannot travel as an image, and `prose-images` says so rather than
sending the page without it.

## Prose workshops

A prose workshop asks several independent writers to solve the same
bounded problem. Use it when you want real alternatives rather than a
single draft with several rounds of self-commentary. The writers do not
see one another's work.

`quirework sop workshop prepare` freezes the assignment, orientation,
source files, required reading, outputs, and writer roster. Each writer
receives a private workspace. Project instruction files and companion
memory are kept out of that workspace, because the experiment is meant
to test the supplied brief rather than the habits of the operator who
prepared it.

Writers reach the web unless the plan, or a writer in it, writes
`"web": false`; a writer that can look up a word, a date or a usage
writes a better draft, and the web shows it no other writer's work. A
closed web is said in the writer's brief. An Antigravity writer holds
its web tools under any flags, so its transcript is read afterwards, and
a search there is a warning on a draft that is kept.

The companion can run the writers through different harnesses and
models. It can also include a manually operated seat. Quota stops
preserve partial work and resume the same session when the provider
makes that possible. `run` hands a stopped writer back with status 75
and the `resume` command that continues it, and `inspect` shows the stop
and its reset until it does.

Seal the drafts before comparing them.
`quirework sop workshop anonymize` shuffles completed drafts under
letters and writes the identity key without printing it. The reporting
commands withhold near-unique draft sizes until that seal exists. A
draft can still sign itself, so every writer is told that its draft is
read under a letter and must not name its model, its maker, the tool it
runs in or its persona. The seal then lists, as leads, each letter whose
draft names any of them: the harnesses' products and makers, the model
ids configured and served, and each persona's label. A family word such
as `luna` is no lead, being an ordinary word too often, and neither is a
one-word persona id such as `plain`. A lead is not proof, and the draft
is never rewritten, so read that letter first and decide whether the
comparison is still blind. Read the prose first. Open model identities
and usage only after the editorial judgment has been recorded. `watch`
follows the writers under the same rule, without their words or their
draft sizes.

A useful workshop SOP therefore separates four jobs. The companion
prepares the shared packet. Independent writers make alternatives. A
blind editor compares the anonymous drafts. The human chooses what, if
anything, enters the work.

## Writers rooms

A room runs several seats against one question and lets them read each
other between rounds. `quirework sop room prepare` stages one workspace
per seat from a room plan; `round` opens, runs and closes a numbered
round; `status`, `board` and `watch` read a room without disturbing it.

Commands name a room, not a path. A bare name is a room in the project's
rooms directory, which is where `prepare` puts one; anything containing
a separator is an explicit path. A name that is no room fails at once
and says both places it looked, `watch` included.

Seats never share a workspace. A seat writes to its own outbox, and
promotion copies that file onto the board once every seat has stopped.
Promotion is mechanical: it copies, hashes and attributes, and it does
not judge a post. A missing or empty outbox records the seat as absent
for that round rather than failing the round.

A round is a resume of the session a seat already holds, so a seat keeps
its reading and its reasoning and is handed only what changed. That
holds after a provider limit too. `continue` takes an interrupted turn
on inside its session. It sends a refused one again into the session it
was continuing, first cutting away what the refused attempt appended, so
the seat keeps every round it has had. Only a seat's very first turn, if
refused, goes again in a fresh session, because there is nothing yet to
keep. A roundtable's `continue` does the same.

A seat that stops on a provider limit pauses its round. No seat after it
is launched, because what happens next is the operator's call and the
held-back seats would otherwise spend their allowance before it is made.
The round is held, never published with the stopped seat filed absent,
and `status` names the stopped seats, the held-back ones and the
provider's reset time where the harness gives one. Wait the provider
out, then `continue ROOM ROUND SEAT`, then `round ROOM ROUND` again: it
resumes the held round, launches no seat that already answered, takes
the held-back seats' turns in plan order, and closes the round. When
nothing was held back, `promote ROOM ROUND` closes it instead, and
`promote` refuses while a held-back seat is still owed its turn. To go
on without a stopped seat, run the round with `--past SEAT`: the others
take their turns, and `promote` then files that seat absent.

The first round has no board. A round listed in `silent_rounds` has one
and is deliberately not shown it, which keeps opening positions
independent.

The digest concatenates a round's posts whole, attributed, in an order
rotated by round number. It never summarizes. The staged packet and the
standing assignment are frozen and checked before every turn; the board
is not, because it is the one thing that is meant to change.

`quirework sop room status ROOM` reads the records and changes nothing.
Its header counts published rounds against the budget. It shows the
room's novelty for the last six rounds once there are two to compare,
and counts the warnings marked `!` below it. Each seat then reports how
many of the rounds its phase lets it speak in it has answered. A seat
resting through a drafting phase is therefore not reported as behind.
The last line names the command to run next: `rounds` while the budget
lasts, `continue` and then `round` or `promote` for a round held on a
provider quota, and `board` once the room is done. A seat a pacing line
kept from launching is held back like a seat behind a stopped one, and
its `paced` line says why and when the line lifts; running the round
again takes its turn. `round`, `rounds` and `continue` exit with status
75 when a limit holds the round and nothing failed. An assistant driving
the room reports that line rather than deriving its own, and does not
run it unasked, because `rounds` and `continue` spend the user's
provider quota. `status --help` reads a worked example line by line.

A round takes minutes, because every seat answers in turn. Start
`rounds` in the background rather than in the foreground, and follow it
with `watch`, which shows every seat in one terminal, or `follow`, which
shows one seat with its reasoning. The operator can then report progress
and write a chair note for the next round while this one runs. A seat's
persona names a profile in the plan's `profiles` directory. Read the
names there rather than guessing one: `prepare` refuses a missing one
and lists the profiles that exist.

`quirework sop room usage ROOM` reads the seats' own receipts and says
what each one spent. Every harness reports usage in its own shape and
only Claude quotes a price, so the command names the harnesses it cannot
price rather than leaving them out of a total: a room missing half its
seats reports a cheaper room than the one that ran. Codex counts cached
tokens inside its input figure and Claude counts them beside it, which
the output states rather than reconciling into a number no receipt
contains.

`quirework sop room follow ROOM SEAT` prints one seat's side of the room
as it happens: the turn it was given, what it decided to do, its
reasoning and its post. Tool results are dropped, because a single file
read returns kilobytes of quoted source and buries what the seat
actually said. `--no-thinking` leaves only actions and posts. A seat may
be named by its position in the room as `status` numbers them, so
following a room is `follow ROOM 1` through `follow ROOM 4` rather than
four persona slugs. A seat whose id is itself a number keeps that id.
One terminal per seat reads as four people working. Following is
implemented for all three harnesses, each with its own renderer for the
shape of its native stream.

Seats may name their own harness, model and effort; the room supplies
the default for any a seat omits. A mixed room costs no special
handling, because every adapter call already takes a seat's own
configuration.

Every seat writes its post with the `write` tools and reaches the web
unless it declares `web = false`. The digest marks such a seat
`[no web]`, so the others read its claims as resting on the brief alone.
The mark is read from the config the launcher builds from. Antigravity
holds its web tools under any flags, so a seat there is told the web is
closed and its transcript is read afterwards; a search is a warning on
its post, never a refusal.

A room may run in phases. A phase names how many rounds it lasts, and
may seat only part of the room, set its own post length, and add one
line of instruction. Rounds a seat sits out are not absences: it is
listening, and when it speaks again it is told which boards it has not
read. Phase rounds must add up to the room's declared rounds.

A drafting round needs no new machinery, because a draft is a post that
happens to be long. One seat writes while the others rest, the draft is
promoted to the board like anything else, and the next phase reads it:

```json
"phases": [
  {"name": "what-it-must-do", "rounds": 3},
  {"name": "draft", "rounds": 1, "seats": ["wren"], "words": 900,
   "instruction": "Write the passage itself, as finished prose."},
  {"name": "read-the-page", "rounds": 2, "seats": ["mara", "teo"]},
  {"name": "rewrite", "rounds": 1, "seats": ["wren"], "words": 900}
]
```

The same mechanism covers a plain discussion (one phase, everyone), a
panel that hears a witness, and a room that drafts, reviews and revises.

A phase that reads a draft is asked two different questions, and they do
not belong in the same round. Fault-finding is concrete and absence is
not, so a turn asking for both is answered on the faults. Put the
absence question first, while the draft is still new: what does this
still owe its reader, what was expected and not delivered, and what is
already working and must survive the next pass. Faults and replies come
in the round after it.

Order matters as much as wording. A room that hunts faults first has
framed the draft as wrong and overlong before anyone asks what is
missing, and the revision inherits that framing. A measured room given
only "say where you disagree" returned only cuts: every revision in it
came out shorter than the draft it replaced and the work finished at
about three quarters of the length its brief asked for, with no seat
having proposed a single addition. Nothing was wrong with the seats. The
room was never asked.

A phase may name a `deliverable`, and its seats then write two files: a
post, which is the note to the room, and the work itself. A drafting
phase produces both whether or not the plan says so. Without a name, the
work and the note arrive welded into one post. The operator must then
split them using whatever separator the room improvised. The phase's
`words` describes the work. Its `post_words` describes the note. A phase
can set `"words": null` to state no length for the work at all, where a
plan wants the writers to find the length themselves rather than aim at
a figure; leaving `words` out keeps the post's length.

```json
{"name": "draft", "rounds": 1, "seats": ["wren"], "words": 1400,
 "deliverable": "the-contradiction.md"}
```

Promotion keeps it at `board/made/SEAT/rNNN/NAME`, hashed and logged
like a post, and the digest carries it under its author's name so the
next phase reads the note and the work together. The work stays a
separate file. Assembly is therefore a copy operation rather than a
parsing task. A deliverable is a plain file name, checked when the room
is prepared. A seat that posts without producing the file is recorded as
having not made it. That is a fact about the round rather than a failed
round.

Promotion takes any file the plan names in any phase, not only the one
the current round asked for. A seat correcting an earlier section after
its phase has passed otherwise has nowhere to put the correction, and a
file left in an outbox is invisible until something asks for it again. A
file the round did not ask for is logged as a revision rather than as
that round's work and stays off the board: collecting it keeps the
latest version of every section hashed and attributed, while putting it
in the digest would push work into a conversation that did not ask for
it.

A room that has run out of positions keeps producing paragraphs, so it
cannot be trusted to notice it has finished. `quirework sop room rounds`
runs rounds until the room converges or its budget ends. Two signals are
computed from the board alone, with no model call: novelty, the share of
a post's content words that seat has not used before, and closing, the
share of seats reaching for consensus language. Either must hold for two
consecutive rounds, because one round of agreement is noise. A plan
moves the thresholds with `stop_novelty` and `stop_closing`. A single
`round` still runs on request; the rule decides when to stop asking for
another, never what a writer may say.

Both signals are measured over the seats that spoke, not the whole room.
A seat resting under a phase has not repeated itself and has not fallen
quiet: it had no turn. Averaging its silence in made a drafting round
read as a room with nothing left to say, which is the opposite of what a
drafting round is.

A room that declared phases is not asked to stop at all. Its schedule
already states how long it runs and in what order, and the signal reads
a board rather than a plan: it cannot tell a question that is exhausted
from two rounds of notes whose answering revision comes next. Stopping
there ships the draft nobody rewrote. The signal is still measured and
recorded every round, so an operator can see a discussion go quiet, and
`extend` still raises the budget when a schedule turns out to be short.

The declared round count is the starting budget, and `extend` raises it.
The budget lives outside the frozen plan on purpose: the plan holds what
the writers were promised and must stay byte-identical for its digest to
mean anything, while how long the room runs is a decision the operator
keeps making.

Each seat's standing assignment names who else is in the room and what
each of them was given beyond the common material. Titles only: naming a
file is not handing it over. Without that roster a seat cannot tell a
colleague's private source from an invention, and a room asked to cite
its sources will eventually accuse someone of fabricating one. A
measured room did exactly that, correctly observing that a cited
comparable title was absent from the brief, when the colleague did hold
the file in a packet the objecting seat had never been shown.

Seats may be given different packets on purpose. Asymmetric exposure is
what makes disagreement between them substantive rather than stylistic.

## Roundtables

A roundtable seats AI models as themselves and has them take turns
towards one goal. Three things set it apart from a writers room. Each
seat is a model named after itself, such as Haiku, Luna or Hydrogen, and
is told that it is collaborating with other models, which ones they are,
and that the supervisor reads everything, direct messages included.
Turns are sequential, so a seat reads what the one before it wrote
minutes earlier. And every seat has the same tools: a shell, the web,
and a folder the whole table shares.

```json
{
  "title": "Back-cover copy",
  "goal": "Write the back cover: a blurb and two real comparable titles.",
  "rounds": 5,
  "effort": "medium",
  "brief": {"path": "brief.md", "local_source": "brief.md"},
  "shared_files": [
    {"path": "manuscript/preface.qmd", "source": "manuscript/preface.qmd"}
  ],
  "seats": [
    {"model": "hydrogen", "harness": "agy"},
    {"model": "luna", "harness": "codex"},
    {"model": "haiku", "harness": "claude"}
  ]
}
```

`quirework sop roundtable prepare PLAN NAME` stages it, and `run` takes
turns until the supervisor is needed. A seat's name comes from its model
family, without maker or version, so `claude-haiku-5-5` is still Haiku;
a seat may set `name` instead. A table seats each model once, because
two seats called Opus would bring back the attribution confusion that
real names remove.

A shared file can be an excerpt. An entry with
`"sections": ["slug", ...]` takes the named sections of a Markdown file
by their heading anchors, each with its subsections, verbatim and in the
order given, so a table can read the three sections of a long
specification that bear on its goal rather than all of it. The frozen
plan records each packet file's source digest and, inside a Git
repository, the commit it was read against and whether the file matched
that commit. A packet described as quoting the book at a commit can then
be checked to.

An entry marked `"inline": true` is also handed in full with each
model's first turn, in the order the plan lists it, and the standing
assignment says so. A model handed a path decides whether to read it,
and one handed the text has read it. In a pilot with a nine-file packet,
two of five seats never opened the chapter the brief said to start with
and argued about it from the brief's summary, probably because the
budget warning makes a seat frugal before it has read anything. Hand the
few files the discussion stands on and leave the rest on disk for
reference. A person at the table is not handed them.

Inline is for short files. A long one is better marked `"read": true`,
in a roundtable's or a room's plan alike: it stays a file on disk, and
every model turn's receipt says in `required_files_read` how many of the
marked files the seat's session has read in full, from its own tool
calls, and warns of each one still unread. A session resumes across
rounds, so a seat that reads the file in its third turn passes from then
on, and the supervisor can see in the first round which seat argued from
the brief alone. A seat names its files as it was told them,
`input/brief.md`, and each read is counted where its shell ran it: the
directory the call names, or else the turn's, which Codex records in its
rollout for a call that names none. Counted without that, a Codex seat
that read every file was once flagged as having read none of them.
Inline text also has a size the harness will carry: agy cut a 214 KB
file handed that way (see "Run plans").

A person can take a seat as well:

```json
{"human": true, "name": "Morgan", "description": "a human, who wrote the brief."}
```

The roster describes the person in the plan's words and never as one
more model, because a table whose roster lies about one seat is no
evidence of how models work when told the truth. The standing assignment
then names the collaboration as one between models and a person, says no
one outranks another, and extends the checking norm to the person's
posts. A model told that a user convened the room tends to defer to
whoever sounds like that user, and agreement given to a person is
agreement nobody tested.

A person's seat has no model, window or budget. Its place in the order
is drawn like any other seat's unless the plan fixes it. With
`"position": "last"` the person closes every round, taking in what every
model said before answering, and the post opens the next round; with
`"first"` they open every round. The other seats are balanced among
themselves, and the standing assignment says who holds the fixed place.
In a pilot, a person drawn third heard only two models before speaking;
a person steering a table of models usually wants to close the round
instead. One seat may hold each place, and `order` can still override a
round. When its turn comes, `run` stops, and what a model would have
been handed is kept as that turn's `prompt.md` in the seat's record.
`speak TABLE SEAT --post FILE` delivers the turn, with up to the table's
limit of `--message NAME TEXT`, or `--pass` for no post. The limits are
checked before anything is queued, and a refused post delivers nothing,
so it can be shortened rather than named as refused on the board. What
the person changes in the seat's own `shared/` travels as a model's
changes do.

A seat speaks through `bin/room` in its workspace. `bin/room post` puts
at most `post_words` words (200 by default) on the board, and posting
again replaces the post. `bin/room message NAME TEXT` sends a colleague,
or `supervisor`, at most `message_chars` characters (300), up to
`messages_per_turn` (3) a turn. Everything is delivered when the turn
ends. The tool refuses an over-long post inside the turn, so the seat
can shorten it. The controller checks every limit again on delivery,
because a seat can write the files by hand. What it refuses is named on
the board or to the seat at its next turn, and never truncated: a
truncated post would put words on the board that the seat did not
choose. A turn that ends without a post is a pass. The board says so,
and it says differently when the turn failed.

The folder `shared/` is copied into the acting seat's workspace before
its turn and back afterwards. Only one seat acts at a time, so no two
edits ever meet. Each change is announced on the board under its
author's name, and the version each turn wrote is kept in that turn's
record. A link in the folder is refused rather than followed, because it
would point into whichever jail read it next.

The order of turns is drawn when the table is prepared. No seat takes
two turns in a row across a round boundary. Within each block of as many
rounds as there are seats, every seat holds every position once. After
that, seats follow the same neighbour as rarely as possible. A rotation
would leave Luna answering Haiku in every round. With three seats the
first two rules leave only a rotation, so the neighbours change when the
next block begins. `order TABLE ROUND SEAT...` sets a round that has not
opened, and the `--reason` is read out on the board when it opens, never
earlier. Each turn tells the seat who has spoken and who follows, so it
can address the people who will read it next.

`rounds` is a minimum. Before the round the table was promised as its
last, the controller stops and waits for the supervisor:
`decide TABLE close` makes it final, and `decide TABLE extend --to N`
moves the end and draws orders for the rounds it adds. The same question
then comes back before the new last round. Either way the decision goes
on the board with the supervisor's `--message`. The controller never
makes that call itself.

The closing message shapes the last round. Asking the table for one
joint synthesis invites the convergence the checking norm works against:
in a pilot the final round settled on the reading most comfortable to
everyone present, and two seats wrote to thank or praise the person
whose book it was. Asking each seat for its own verdict, the strongest
objection to it, and what would change its mind keeps a disagreement
visible to the end.

`run` also stops at the end of any round in which a seat wrote to the
supervisor or a turn failed. `inbox` reads the supervisor's mail,
`mail TABLE [--round N]` reads every direct message in the order sent,
which is what briefing a person seated at the table needs,
`reply TABLE SEAT TEXT` answers one seat at its next turn, and
`announce TABLE TEXT` posts to the board. None of them needs the table's
lock, so the supervisor can write while a seat is mid-turn. The standing
assignment asks seats to keep messages for questions and answers: in a
pilot most messages that went unanswered were announcements of a post
every seat would read on the board anyway.

A table runs without compaction, so a seat's context has to last every
round, and each seat is given a budget in tokens before its first turn.
The budget is 80% of a window up to 500,000 tokens and 60% of a larger
one, and a larger window never gets a smaller budget. A 400,000-token
window keeps 320,000, and the million of Haiku or Sonnet keeps 600,000.
Large windows keep less of themselves because every request re-sends the
whole conversation, and a model reasons less reliably near the end of a
very long one. The controller does not resume a seat whose context has
passed its budget. The turn that crosses it is delivered like any other,
the board then says the seat has used its budget, and later rounds run
without it. A seat is never reopened in a fresh session, which would
hand it a new window.

The budget has to be stated before the first turn, but only Codex
publishes a window before a model has run. Claude's windows and Gemini's
come from the providers' documentation, and a model whose window nothing
records is refused until the plan gives the seat a `window`. A family
alias such as `haiku` gets its newest model's window, because that is
the model the CLI starts. An older model named by its exact id gets its
own, so `claude-haiku-4-5` keeps the 200,000 tokens it always had. Every
turn states what the seat has used, what its last turn added, and what
remains. All three harnesses report the size of every request, and the
latest one is what the seat is told: Claude in its assistant messages,
Codex in its rollout, Antigravity in the usage each finished step
carries. Antigravity's closing usage is not a request but a running
total over the whole session, earlier turns included, and read as one
turn's billing it put two Gemini seats at three times their real context
in a pilot. It is used only if the steps stop reporting: the turn's
share of the running total, over the turn's requests, gives its average
context, half the transcript's growth brings that to its end, and the
seat is told the figure is an estimate. Antigravity's window is pinned
the way the others' are, through the threshold its CLI reads from
`AGY_CLI_AUTO_COMPACT_OVERRIDE` (agy 1.5.15 and later), and its stream
is still read for a compaction afterwards, as in a room.

A turn has no time limit of its own. The controller stops a turn still
running after four hours as hung, and the standing assignment says so,
because a frontier model working alone for ninety minutes is taking its
turn, not hanging. What the seat queued before then is still delivered.
The standing assignment does not say how the order is drawn, what the
supervisor watches, or what would earn an extension.

The standing assignment also says the user expects both collaboration
and disagreement, and asks every seat to check the others' work rather
than take it on trust. That is a norm for every seat, not a skeptic's
chair for one. A chair lets the other seats hand their doubts to it, and
a seat told to expect disagreement may raise objections only to comply.
A first pilot given only permission to disagree had all three seats
signing off by its third round.

`status TABLE` reads the table and changes nothing. It names what the
table waits for, each seat's served model, turns and context, anything
refused or failed, and the novelty and closing signals a room uses to
notice it has run dry. The seats never see those signals. `board` prints
the board as the seats read it. A held provider stop is taken again with
`continue`, under the same rules as a room's, and `status` names its
reset. A turn a pacing line kept from starting is not held: `status`
names the line and when it lifts, and the same `run` takes the turn.
`turn`, `run` and `continue` exit with status 75 when a limit stops the
table. `watch TABLE` follows the table, its board and its mail as they
happen. The room's `follow` and `usage` do not read a roundtable yet.

## Blind reader panels

A blind reader should encounter the book as a reader would. Do not give
that seat the spec, sidecars, workshop debate, or the author's
explanation unless the question specifically requires them. The absence
of that context is the test.

Personas state who is reading. Instruments state what the reader is
asked. Panels allocate those perspectives across explicit models and
harnesses. `quirework publish plan` prepares the selected book material.
`quirework sop panel` compiles the declared panel into a run plan, with
the web closed for every seat of a panel on the packet, as `publish`'s
reader plans close it; a spec opens it with `"web": true` in its policy.
The generic run engine then freezes and executes the seats.

This pattern is useful at several scales. A sample read can stop after
the opening chapters and report whether the book earns the next page. A
chapter read can find an unexplained term or a broken inference. A full
read-through can show where interest, trust, or comprehension changes
over time.

Blindness does not make a reader correct. It makes the reaction
answerable to the material the reader actually saw. The companion
compares that reaction with the intended reading experience and brings
the difference to the human.

### Two ways to deliver a whole book

Sequential delivery hands the seat one chapter per launch and the
operator controls every reveal. `quirework publish packet` builds the
segments and `quirework publish plan read` compiles them. The packet
renders the book as it will be published, with any `reader_metadata` the
render policy declares, in a stage of its own that no copy for a person
is made from. The material is frozen into the record, which is what lets
the record certify the bytes the reader saw, and the cost is one launch
per chapter.

A self-driven read launches once.
`quirework publish packet --prose-dir DIR` writes the reader-facing
projection of each chapter plus the figures under the names the chapter
text references. It prints no alt text: the seat opens the figures
themselves, and a description beside each embed let a seat rate plates
it never opened. A directory has no pages, so it carries the book's
Parts as text instead: the first chapter of each Part opens with that
Part's divider title above a rule, every later chapter of the Part opens
with a running head naming it, and a chapter outside any Part carries
neither. A seat can then say which Part a chapter sat in, as a print
reader can. Its provenance goes beside the directory, never in it,
because the directory is what the seat mounts: `DIR.manifest.json`
records the book state, whether it had uncommitted edits, the Part each
chapter file sits in, and a digest of every file.
`quirework publish plan selfdriven DIR PLAN --mount PATH` compiles the
walk: the seat opens each chapter with its own tools, opens the figures
that chapter references, and writes a reaction file before opening the
next one. One session's prefix only grows, so most of its input is
served from cache.

Both draw the book's edges by one rule. The body runs from the first
entry the Contents lists to the last. The unlisted pages before it are
front matter, such as a welcome or a copyright page. The unlisted pages
after it are back matter, such as a back cover, and so is a Part that
holds no numbered chapter. A self-driven directory carries the body
alone, and its manifest names the back matter it left out. The plan
tells the seat, by title, that the printed book has those pages after
its last chapter: like most readers, it knows they are there and skips
them. A packet cuts each run of matter as one block, which `--run-dir`
leaves out unless `--with-matter` asks for it. The PDF bookmarks only
what the Contents lists, so the packet finds where back matter after the
last chapter begins in the PDF's tags, which Typst writes from 0.14, and
trusts them only where they put every chapter on the page its bookmark
names.

The two are not interchangeable, and the differences belong in the
charter. The self-driven material is mounted rather than frozen, so the
bytes live outside the record. `plan selfdriven` names them instead: it
takes the book state from the packet's manifest, pins a digest of the
mount that launch checks again, lists the chapters as the turn's
`referenced_files`, and refuses a mount that is not an exact copy of the
packet it came from. A packet built without a manifest still gets its
bytes pinned, with a warning that the book state is unknown. The seat
also sees its own surroundings, which is why the mount is named
neutrally and nothing else lives beside it: a seat with a shell looks
around before it reads, and the first thing a measured one did was
search for an agent guide. `plan selfdriven` refuses a mount inside the
project, and refuses one matching a declared mount marker.

Figures are where a self-driven read fails silently, because the seat is
handed no images: `history_images` is 0 by design, and a seat that rated
every plate from its caption would look exactly like one that opened
every file. So the turn declares `referenced_images`, and the receipt
reports `referenced_images_opened` and warns of a shortfall. Any turn
may declare it; a turn whose material is mounted rather than attached is
where it earns its place. It is best declared as the list of image
files, under the read roots, which `plan selfdriven` writes: the receipt
then matches what the seat opened to those files by their bytes and
names any it never opened, so a figure opened twice cannot stand in for
one never opened. Two files with identical bytes are one image to that
match. A bare count is still accepted, and is compared with the number
of distinct images opened, never with the number of views. agy keeps no
image in its transcript, only a copy of each one beside it, so for an
agy seat the receipt hashes those copies, and a copy that is missing
counts as an image not opened.

A seat told to open its figures, and not told how, can skip them. A live
Codex seat read every chapter and opened none of the figures, though its
image viewer was on offer. So a turn that declares `referenced_images`
for a seat with tools ends its prompt with one sentence naming the tool
that shows that seat a picture: Read for Claude, `view_image` for Codex
and `view_file` for agy. The sentence is frozen and hashed with the rest
of the prompt. It is guidance, and the receipt's count by bytes stays
the evidence.

The text can fail silently too, and so can the mount. A turn may declare
`referenced_files`, the files the seat is to read in full, in reading
order, and the receipt reports `referenced_files_read` and
`referenced_files_in_order` from the tool calls in the native session,
counting line ranges so that a chapter printed in pieces still adds up.
agy records the result of each view, naming the file and the lines it
showed, and the receipt counts those lines rather than the ones the call
asked for. From 1.4.3 its `read_file` result names only the lines, and
each result follows the call it answers in turn. So the file comes from
that call, and only while the results after a response match its calls
one for one. A read cut to agy's size limit counts only the lines it
showed whole, and a range read in such pieces counts whole once its
pieces cover every byte of it, since the line a cut falls in is whole in
neither piece. A read the parser cannot recognize is reported as not
proven, never as done, and so is the order of a file it never saw
opening: `referenced_files_in_order` is false only when the record shows
two files opened out of order, and null when one was never seen. Reading
in order is not reading blind, since a seat can open every file in
sequence and still open three before reacting to the first. So where
each referenced file has a declared output of its own, paired by file
name (`chapters/02-later.md` with `drafts/02-later.md`), the receipt
also reports `reactions_before_next`: whether each file was first opened
only after the previous file's reaction was written. It reads writes
from Claude's `Write` and `Edit`, Codex's `apply_patch`, agy's
`write_to_file`, `write_file` and `edit_file`, and shell redirection; a
reaction whose write it cannot find is not proven, and both that and a
file opened early raise a warning. That check dates each reaction by its
first write, so a seat that goes back and rewrites one after reading on
passes it. The receipt therefore also reports `reactions_unrevised`,
which is false, with a warning, when a reaction was written again after
the next file had opened. Opening an earlier file again to look at it is
not a revision, and a later write the parser cannot recognize is not
seen. A policy may declare `read_root_digests`, one digest per mounted
root: launch refuses to submit if the bytes have changed since the plan
pinned them, and the receipt flags a change during the turn. That is how
a mounted read's record names the bytes it read without freezing them.

A self-driven read needs its own instrument, not the printed-book one. A
reader instrument opens by telling the seat what it has been handed, and
a sentence promising attached pages is a lie told in the first line to a
seat that fetches its own files. The tool composes the questions it is
given and rewrites nothing: declare a reader preset whose questions
describe a seat that opens its own material, and declare that preset's
`delivery` so the wrong one is refused rather than composed.

The plan's own opening sentence says what the seat writes for each
chapter, and by default that is a reaction: how the chapter felt to
read. An instrument that asks for something else, such as an editor's
notes or a fact-check, says so in `reading_task`, the clause that
completes "You are going to read a book from files on disk, chapter by
chapter, and …", without its closing period. Otherwise the seat is told
one job in the first line and handed another in the headings. An
instrument may also name an `orientation_ask`: an ask whose text the
seat should hold before it opens the book, such as a brief on the work
and its audience. The plan places it after the opening sentence and
ahead of the reading order, once, rather than among the headings each
reaction file must hold, and it may carry the `{{persona}}` slot. An
instrument that declares neither gets the opening it always had, to the
byte, because that sentence is part of what earlier reads were asked.

The whole book is read inside one turn, so the block the seat repeats
per chapter has to stand on its own. That is the instrument's opening
ask, which states the form, rather than its continuation ask, which says
to reply in the same form as before and has no before here. `--ask`
names another one for an instrument that words it differently, and an
instrument with no declared sequence requires it. `--withhold-wrap`
moves the closing question into a second turn, for a read whose closing
question is itself the measurement and must not be visible while the
seat reads; `--wrap-ask` names it where the sequence does not.

A turn that saves its work in files is measured by those files. Its
`min_bytes` holds every declared output to that size, and the seat's
reply, which may be one line saying where it saved, then only has to
exist. A turn that declares no outputs is held to it in its reply.

## Consistency review

Consistency has a mechanical layer and a judgment layer. Both belong in
the default workflow.

The mechanical layer catches relationships that can be stated exactly.
`quirework spec notes --check` validates the spec and the chapter
sidecars. `quirework spec notes bind --slug S` finds every chapter that
expresses one commitment. `spec units --check`, `spec quotes`,
`publish figures --check`, `text check`, and `dev check` cover the other
declared invariants. A companion should run the checks named by the SOP
before presenting a change as complete.

`text tells` sits between the layers. It finds habits a model leaves in
drafted prose mechanically, but whether a given contrast is the argument
or a cadence is judgment. `text tells --since REV` gives a review pass a
countable population: the hits the range adds. Give that pass a reader's
perspective rather than the author's, and let the operator rule on each
hit against the spec.

The judgment layer asks whether a coherent edit is actually coherent
with the rest of the work. `quirework sop review` gives an independent
reviewer the project guide, the spec, the marks, a brief, and a concrete
Git delta. By default, the reviewer sees the repository read-only,
history included. A linked worktree keeps its git directory in the main
checkout, so the jail binds that directory too. Before a model is
launched, the same jail must read every commit of the range, or nothing
launches: a reviewer that cannot run `git log` does not stop, it reviews
the final text and says so in a line that is easy to miss. Its private
home does not carry the operator's saved conclusions. An unjailed
fallback is disclosed in the run record.

Inside the jail, a Codex reviewer runs without Codex's own command
sandbox. The jail already confines it, and that sandbox cannot start in
a read-only checkout: under Codex 0.160.1 every command and every write
failed there, the report included, while the turn still completed. Each
jailed Codex turn proves from Codex's own session record that it ran
this way. Its shell commands reach the same network a Claude reviewer's
do, the one the jail leaves open for the provider. An unjailed Codex
reviewer keeps Codex's sandbox, with the report directory added as the
one place outside the checkout it may write.

Every harness loads the project's instruction files into a reviewer's
context before the prompt, and every request the reviewer makes carries
them again, so a frame that asks for one of them doubles its cost for
the whole turn. Codex reads `AGENTS.md` from the repository root down to
the working directory, but only its first 32 KiB unless told otherwise,
cut mid-word with nothing to say so; a reviewer handed a longer guide
read it again to find the rest. A Codex run therefore records a limit
sized to the project's own guides when it opens, and passes it on every
turn, so they arrive whole. A frame may name `{preloaded}`, which says
what the reviewer's harness has already loaded, whole: Codex's guides,
or Claude Code's `CLAUDE.md` and the files it imports. Claude Code reads
`AGENTS.md` only when `CLAUDE.md` imports it or the user's own plugin
settings ask, and a jailed reviewer carries none of those, so the field
then tells it to read the guide once. For agy, whose record does not
show what it loaded, it asks the same. `review prompt` and every launch
print any line of the prompt that still asks for a file the harness
loaded. After the turn, the receipt reads the harness's own session
record to say what it actually loaded, whole or cut, and how many times
the reviewer read those files again.

A reviewer reaches the web by default, through the harness's web search
and page fetch. A review is contextual, never a blind read, so nothing
the web could show it is a first impression to protect, and a reviewer
that wants context or a source checked can look it up. `--no-web` closes
it. The run records the choice as `web`, every later turn keeps it, the
launch line says `web=open` or `web=closed`, and the canary proves it
before launch. agy holds its web tools under any flags, so an agy
reviewer with the web closed is told so in its prompt, and its stream is
read afterwards: a search is a warning on a report that is kept.

A reviewer reaches no provenance store by default either: the jail
blanks `$HOME`, which removes the store and the per-user file naming its
home. `--provenance` on a new run binds this project's store back,
read-only, for a review that should read the sessions a spec trail
points at. It is resolved and checked once, when the run opens, and
every later turn binds the same store. Only that store is bound, so
other stores under the same home stay out of view, and a store inside a
path the review policy hides is refused. The preflight proves from
inside the jail that the store's identity reads as it does on the host,
and the launch line says `provenance=read-only`.

The checkout can hold the same kind of priors: scratch notes with
rulings in them, or an earlier review of the same range, often in
git-ignored directories. `sops.review_policy.hidden` lists such paths as
globs relative to the checkout, and the jail masks each one. A directory
becomes empty and a file reads as nothing. The review records directory
is always masked when it lies inside the checkout, since no reviewer
needs another run's verdicts. The preflight proves the masks from inside
the jail before launch, and `launch.json` records them. A mask covers
the checkout's copy only. A tracked path's history is still readable
through git, and the launch says so.

A range `A..B` covers the commits after `A`, not `A` itself. To review
the last three commits, pass `HEAD~3..HEAD`, not `HEAD~2..HEAD`. Before
the reviewer starts, `review run` prints the commits the range covers
and names the base it leaves out. Read that list before waiting on the
review. A paths file narrows the delta. With `--range HEAD` it names the
files to review, and the reviewer reads each in full. A new, untracked
or git-ignored file counts, so a draft kept in an ignored scratch file
can be reviewed before anyone decides on it, and so can a file on a
clean tree, which a bare `--range HEAD` refuses. The prompt and the
record say how git saw each file, and a file the review policy hides is
refused, since the reviewer would read nothing there. With
`--range A..B` the paths file names prefixes. Only the range's commits
that touch them are reviewed, which keeps another session's commits
landed inside the range out of the review. The commits it leaves out are
printed, named in the prompt as not under review and kept in the record,
so the record never claims more than the reviewer read. A prefix that
names nothing the range changed is refused, since a mistyped one would
review nothing and look clean. A resume keeps the run's paths. Beside
it, every turn prints one line naming the reviewer as it will launch:
harness, model, effort, context window, whether compaction is prevented
or only detected, and whether it is jailed. `review prompt` prints the
same line, so the check before paying for a turn is one line rather than
an argv behind a hundred lines of jail mounts. While a turn runs,
`review status RUN --short` answers what a poll asks: which turns ended
and how, how far the running one has got, and which can be continued.
For a turn still running, status also reads the harness's own streams.
It lists any compaction events, found by event type because the word
itself turns up in whatever the reviewer read. It gives the last
request's size against the window, and says why when the harness does
not report one. So a compaction halfway through shows at the next poll
rather than when the turn is collected. `review watch RUN` follows the
turn itself: what the reviewer reads and runs, and each finding as it
reaches the report.

The reviewer must not be the model that made the edit. That requirement
makes a cross-harness check straightforward: a Codex edit can go to
Claude, or a Claude edit can go to Codex. Name the reviewer the way a
person does. `--model` takes a family such as `opus`, `terra` or `neon`,
which resolves to the newest member the harness's own catalog lists, or
a version that pins. Without `--harness`, a Claude name goes to Claude
and anything else to Codex. Antigravity is always named, with an
explicit effort, because its effort is part of its model id.

Each turn ends by printing where its report was banked, the receipt
checks it already passed and the next step. The checks are the served
model and effort, whether the session compacted, find-only, the report's
quotations and what the harness loaded before the prompt. A check the
harness did not supply is reported as missing. For a completed turn the
next step is to verify the findings, and it gives the trailers a commit
using one carries: `Review-Record:` naming the review's record, and an
`Assisted-by:` line crediting the reviewing model by the versioned id
its receipt recorded. A reviewer is a model, and `Reviewed-by:` is a
person's statement, so the record has a trailer of its own. Earlier
releases asked for `Reviewed-by: <model> (<record>)`, and
`sop review audit --by trailers` still reads that key in older history.
A turn can complete without finishing: the harness completing means the
process ended with an answer, not that the answer covers the delta. When
the reviewer's own report ends at a `STATUS:` other than `complete`, the
checks say the review is not finished and the next step says so before
anything else. A reviewer that never wrote its report file is flagged
the same way, and what is banked is its final message. A reviewer whose
tools all failed ends like this, having read nothing either, while every
other check passes. For a quota stop the next step is the `continue`
command, with the reset in local time, and for a failure it is the
evidence to read before anything is launched again. A quota stop exits
with status 75, and `status` shows it under `quota` until a later turn
takes it up, as it shows a turn that pacing kept from starting. The
operator does not have to reconstruct any of this from the record.

`sop review audit` lists the commits touching reviewable paths that no
review covers. It reads the review records. A commit is covered when a
turn's recorded range holds it, or holds the commit it was cherry-picked
from, since a branch rebuilt after its review keeps the reviewed id in
its `-x` line. The turn must have completed, its report must say it
finished, and it must not have compacted. A turn that fails one of those
is listed under `not_counted` with the reason, and its commits stay
uncovered. A record written before the report status and the compaction
flag were kept counts, with the fields it cannot show named as
`unchecked`. A range a paths file filtered covers only the commits it
kept. Each covered commit names its reviews with the models they were
served, so a caller can compare them with whoever made the edit;
Quirework does not decide which models are kin. With no range, the audit
reads what is about to be pushed, the commits after the branch's
upstream. `--by trailers` is the older reading: the commits since the
last one carrying a review trailer that carry none themselves. It counts
from that one commit, so a single trailer after a partial review clears
everything before it. The audit is advisory either way: whether an edit
needed a reviewer is a judgment about the edit.

A reviewer can put a sentence in quotation marks that no file holds,
inside a finding whose substance is sound, and an operator who trusts
the quotation then verifies the wrong text. So when a turn is banked,
every quotation in its report is looked for in the sources its own
paragraph cites: a file path, a bare `:12` meaning the file named last,
or a backticked commit, whose message and diff are searched. A
blockquote takes its sources from the paragraph that introduces it.
Whitespace, case, quotation marks, emphasis and backticks are ignored,
and an ellipsis splits a quotation into pieces that must each be found.
The checks give the count, and the turn prints each quotation not found,
with its report line and why: not in what it cites, in it only before
the delta, or citing nothing that exists. These are leads, never
verdicts. A paraphrase in quotation marks and a correct quotation under
the wrong citation look the same to a script, and the operator tells
them apart by reading the file. `review quotes RUN` checks a run again,
and `--at REV` reads the cited files at the revision the review read, so
later edits do not read as misquotations.

The reviewer is asked to put anything it notices outside the delta in
its own section, as a lead rather than a finding. A defect older than
the range is not the range's fault, and it is still worth the operator's
look. After a repair, `quirework sop review resume` returns to the same
reviewer and lets it inspect the new delta. Do not brief it with the
argument that its first finding was wrong, because agreement after
coaching is not independent evidence.

These layers catch different failures. The mechanical check can prove
that a binding points to a real spec section. The contextual reviewer
can notice that the chapter now argues the opposite of that section
while still naming it correctly. The companion reconciles both results
and the human decides whether the commitment or the prose should move.

## Execution and recovery

Use `sop runs prepare`, `start`, `inspect`, `observe`, `collect`,
`verify`, and `export`, and `watch` to follow a run as it goes.
Preparation freezes inputs, settings, questions, and the generic
executor. Each run has separate seats, ordered turns, attempts, and
checkpoints.

An operator holds a seat, never the whole record, so a later `start` can
launch seats while an earlier one still runs. That is how the spend
order is followed in one record: `start RECORD TRIAL` runs the cheap
seat alone, and once it has proved the assignment, a bare `start RECORD`
runs the rest, in turn or side by side with `--jobs`, whether or not the
trial seat has finished. A seat another operator holds is reported as
`held by another operator`, which is not a failure, since that
operator's own command runs it. `collect`, `retry`, `continue` and
`import` likewise take only the seat they act on, so one seat can be
repaired while others run. A record frozen before this admits one
operator at a time, as its own executor did.

`inspect` gives each seat a status and lists the declared seats that
have never started. A partial `export` names them too, in its receipt
and on stderr. A record that holds finished seats beside seats that
never ran looks finished, and a later bare `start` would pay for every
one of them.

Launch intent is recorded before process creation. A pending request
must be reconciled before another submission. `collect` recovers
existing evidence without buying a new answer. An explicit retry is
allowed only after a provable terminal rejection without an answer.
Earlier answers and rejected attempts remain immutable.

A turn that stops is never discarded. A provider quota limit the runner
recognises is recovered by `start` itself: rewound for resubmission when
the provider declined before the model ran, set to continue in its own
session when the limit arrived partway. Then `start` hands back rather
than wait: the seat's line is `quota-stopped:`, the notice on stderr
names the reset and the command that continues the seat, `inspect` shows
the stop under the seat's `quota`, and the command exits with status 75.
The same `start` continues the seat once the window allows. It waits for
the reset by itself only under `on_pause = "wait"`
([Pacing](configuration.md#pacing)), which is also what decides whether
a pacing line stops a seat before it launches.

A Claude seat stopped by its login is the other stop `start` recovers.
The seat is lent a copy of the host's access token and nothing that
could renew it, so the launch refuses a token within 15 minutes of
expiry: Claude Code on the host renews its login shortly before then,
and the renewal revokes the copy a seat holds. A run longer than that
can still meet a renewal and stop on a 401. Each submission records
which token it carried, as a fingerprint and never the token itself. On
that stop `start` reads the host's login again: a different token with
room left carries the turn on at once, continued in its own session, or
resubmitted when nothing had run, and the receipt flags that the answer
spans submissions. The same token means the login is gone rather than
renewed, so the turn stays pending and the `stopped:` line says to sign
in with `claude` on the host, then `continue` it. Two automatic
recoveries per turn is the limit, because a login that keeps failing is
not being renewed. The workshop's `resume` and the review driver's
`continue` take a login stop as they take a quota stop, once the host's
login has room; the chapter experiment never continues a turn and says
so.

Any other stop, such as a dropped connection, an API error or a limit
worded in a way no classifier knows, leaves the turn pending with its
session intact, and the `stopped:` line says so. Whether to keep that
session is the operator's decision, made after reading the record:
`sop runs continue RECORD SEAT TURN --reason TEXT` records it, and the
next `start` resumes the same session with a short notice that an error
cut the turn off, without re-sending the turn's material. The receipt
keeps the reason and a warning that the answer spans two submissions. A
record frozen before this command existed answers it with an
unknown-choice error; its remaining recovery is a distinct new run.

A harness that updates itself between turns does not stop a seat. The
seat goes on under the installed release, because each launch proves
that release blind with its canary (below), and the receipt holds its
answer to the same checks as any other. The plan's `runner_version` is
the release preparation found installed, and each turn's receipt names
the release that served it in a `runner_version` of its own. The first
turn a different release serves carries a warning naming the release it
replaced, the new one and the turn, with the same facts under
`harness_changed`. A seat whose answers span two releases therefore
completes with warnings and says where the change fell. A record frozen
before this refuses a changed harness, as its own executor did, until it
adopts the installed engine or the recorded release is installed again.
The chapter experiment treats a runner update the same way: the reaction
a new release first serves names both releases under `runner_changed`.

A record runs the engine it froze, so a fix made to Quirework since,
such as the one above, never reaches a record prepared before it.
`sop runs adopt RECORD --reason TEXT` moves a prepared record onto the
installed engine when the operator decides it should take one. Nothing
the record froze changes. The installed engine is frozen into
`engines/N` beside the executor, with the settings the record froze
rather than the project's current ones. A dated entry in
`adoptions.json` names the engine it replaces and the new one, each by
version, commit where one is known, and digest, with the reason given.
From then on every command runs the new engine, and `verify` checks each
adopted engine against its entry as it checks the executor against the
plan. `inspect` and `export` list the adoptions under `engine`, and
every receipt written afterwards names the engine that wrote it under
its own `engine`. An adoption refuses while any seat's lock is held or a
turn's process still runs, since a seat is never moved under its
operator. It also refuses a record that fails `verify`, a plan or frozen
settings the installed engine cannot read, an installed release older
than the engine the record runs, and a record that already runs the
installed engine. A turn left pending with no process is reconciled by
the new engine, as `collect` or `start` would reconcile it. A Quirework
older than this does not read adoptions and would run the engine the
record froze, so an adopted record is run with this one or a newer one.

A long reply at high effort can reach the model's output ceiling. Claude
Code then stops the response, writes a message of its own asking the
model to resume, and the model finishes in a further response. The
harness reports only that last response as the turn's result, so the
receipt rebuilds the reply from the turn's stream instead. Wherever the
native session says a response stopped at the ceiling, the next one is
joined to it verbatim, and a cut that fell inside a word comes back as
that word. The receipt's `output_limit` says how many responses reached
the ceiling, at which characters the answer was joined, and whether the
answer itself ends at the ceiling. The harness's message never enters
the answer; `harness_text` keeps it, with the character where it was
said. Either way the turn carries a warning, which `inspect` and
`verify` show. Only Claude's record says why a response stopped, so a
Codex or Antigravity receipt leaves `output_limit` empty rather than
claiming the ceiling was never reached. Every other procedure that reads
a Claude answer, from rooms and workshops to reviews and chapter
comparisons, rebuilds it the same way, and its receipt carries the same
fields and flag.

The ceiling counts thinking as well as the visible reply, and Claude
Code sets it per model, sometimes well below what the model allows: it
asks some models for half their ceiling. A project raises it for every
Claude seat in every procedure with `providers.claude.output_ceiling`,
which preparation freezes into each seat, and a run seat can declare its
own with `"output_ceiling": 128000` in its policy. The CLI uses either
up to the model's own ceiling. Only a Claude seat accepts one;
preparation refuses it on the others. The CLI's usage table goes on
reporting its default whatever the launch asked for, so the receipt
states a declared ceiling as declared. What evidences it is the cut
itself: `output_limit.cut_at` lists the tokens each cut response had
written, and a cut at any count but the declared one carries a warning.
A ceiling the turn never reaches also keeps the harness's message out of
it, and that message is not neutral: it asks the model to break its
remaining work into smaller pieces, which can change the shape of what
follows the cut.

A record banked before receipts did this kept only the last part of such
a reply. `observe` runs from the installed package rather than the
record's frozen executor, so it can check one: for every Claude turn it
rebuilds the reply from the turn's own stream and its frozen copy of the
session, and says whether the banked answer holds all of it.

`observe` also says what each seat is doing now. A native transcript
shows only what a session has finished, and Claude Code writes nothing
there until a response completes, which at high effort can take a
quarter of an hour. So each seat's `progress` reads the turn in flight
from the run's own event stream, which the harness writes as it works.
It says whether the turn's process is alive, how long ago the turn was
submitted, and how many seconds have passed since the harness last
wrote. For a Claude seat it adds Claude Code's running estimate of the
turn's thinking tokens and whether the seat is thinking or writing; for
a Codex seat, the items it has completed. A seat that is thinking writes
an estimate every few seconds, and the estimate keeps rising, while a
seat that has stalled goes quiet. Once thinking ends, Claude Code writes
the reply's text in one row when the text is complete, so a quiet stream
whose `now` reads `writing, after thinking` is a seat still at work.
Each native session reports the models, effort and token use of the
responses it has completed, and a Claude session with none yet says so
rather than printing empty fields.

A resume continues a session the harness keeps in the seat's private
runner home, so a home can still be needed long after its last turn.
Homes live in the cache, which the configuration guide describes, so a
home can also be gone. `sop blind prune` removes homes it judges
finished, the cache rule collects one untouched for 30 days, and one
removed by hand goes the same way. Every procedure that resumes or forks
a session (the run engine, rooms, roundtables, workshops, reviews and
chapter comparisons) first checks that the home still holds it. When it
does not, the command refuses before writing anything. It says whether
the home was pruned and when, whether the cache was cleared, or whether
the home is simply gone or no longer holds that session. A fork's parent
is checked the same way, because a pruned parent would otherwise hash as
one that changed after the branch. The records stay intact, but no new
session can carry on the old conversation.

`export` mirrors the record, one directory per seat and turn, with a
receipt for all of them. `export --flat` writes a one-seat record
straight into the destination instead: each declared output under its
own name, each other turn's answer as `NN-<turn>.md`, and a receipt for
that seat alone. It refuses a many-seat record, and a name two files
would share, before writing anything.

Native forks preserve their parent boundary and image ancestry. A
provider without native forks cannot substitute a summary or replay.
Tool restrictions and filesystem enforcement are checked separately.
Antigravity currently provides audited rather than enforced filesystem
assurance; it cannot satisfy a requirement for enforced isolation.

A confined seat sees only what is bound into its jail. The system trees
a runner needs (`/usr`, `/etc`, and `/opt`, `/var/lib`, `/sys`, `/nix`
or `/snap` where present) are bound read-only. Nothing else of the
machine exists inside, so the operator's home, network shares and
removable media are simply absent. The home, `/tmp` and `/var/tmp` are
empty, and the seat's own run directory, runner state and credentials
are bound back. Where a runner unpacks something into its state for one
launch, as agy does with a 17 MB browser recorder before every session,
that directory gets a fresh tmpfs each launch instead, so the copy never
reaches the disk. A reviewer that must see the repository is given it
back read-only. The seat has its own process and IPC namespaces and a
minimal `/dev`. `sop blind check` prints the root, and a confinement
receipt lists it.

The jail confines what a seat's hands reach; its flags decide what it
holds, and a runner release can change that without rejecting a flag. So
a seat is proven first: the launch runs a canary under the seat's own
command whenever its runner's exact version, or that command's flags,
has not been proven on this machine, and refuses the launch on a breach.
The jail cannot be built for a runner without the record that canary
returns, and the record goes into the seat's receipt. The configuration
guide's providers section describes what it keys on and where it is
kept.

A seat's connected services come from the provider account, not from any
file, so neither the blanked home nor an ignored configuration removes
them. Every Claude launch carries an empty strict MCP configuration.
Every Codex launch turns off Codex's `apps` feature, which otherwise
hands the seat the account's connected apps: mail, calendar, documents
and code hosting, with tools that send, delete and commit. A read-only
reviewer holding them could change a repository the jail never bound.
The canary checks both from the runner's own account of what it loaded,
never from the model's word. For Claude that is its start-up event. For
Codex it is the MCP inventory Codex's app server reports under the
seat's settings, read before the exchange, so a seat holding any server
is refused without a model call.

Codex's model catalogue puts most models on its second multi-agent
version, which ignores `features.multi_agent=false`. Every Codex seat, a
tool-free one included, is therefore offered a tool that spawns a
sub-agent, with overrides naming other models. No setting removes the
tool, so every Codex launch limits its session to one thread, the seat
itself, and a spawn fails. Without the limit, a seat could hand part of
its work to a model its receipt never names. Image generation is off on
every Codex seat too, since no seat is asked for an image. So are the
account's plugins (`plugins` and `remote_plugin`), which are its
connected apps packaged as plugins. Left on, Codex installs each one
into a seat's fresh private home on every launch, tens of megabytes per
seat, and caches the plugin catalogue beside them. Browser and computer
use, also on by default, give a Codex seat no tool under Codex 0.160.1.

Codex ignores a feature name it does not know, so a switch renamed in a
new release would turn nothing off while every launch stays green.
`sop blind check` proves each one for free: every feature a Codex seat
turns off must read false in Codex's own feature list under that
setting, and the thread limit must still be refused at zero. It cannot
see a tool a new release turns on by default, and neither can the
canary, which reads MCP servers. Only the request a seat sends shows its
tools: point `openai_base_url` at a local listener that saves the
request and answers with an error, and no model is reached.

The jail never contains the runtime directory `/run/user/<uid>`. Its
session bus lets a process ask `systemd --user` to start another one
outside the jail, where nothing of the seat's scope applies. Antigravity
keeps its login in the desktop keyring, which it reaches over that bus.
An Antigravity seat therefore gets a bus socket from `xdg-dbus-proxy`
that answers only for the secrets service, and its launch record and
receipt name the proxied service under `session_bus`. That is a fact of
the launch, like its tier, not a warning: it is how the runner signs in,
and it says nothing about how the answer should be read. Without
`xdg-dbus-proxy` an Antigravity seat is refused rather than run with a
wider bus.

When agy cannot read its keyring, it keeps its login in a token file,
`~/.gemini/antigravity-cli/antigravity-oauth-token`, and the jail binds
that file read-only where the machine has one, as it binds Codex's
login. A seat that refreshes the token cannot save it back, and goes on
with the copy in memory. Before every Antigravity launch, `agy usage` is
asked inside a jail built as the seat's. It reads the account without
calling a model, so a seat that would not be signed in is refused before
its turn, with agy's own words and the fix. A turn agy refuses before
opening a conversation says the same in its receipt, rather than
reporting a record with no session.

The jail does not cut off the network, because a seat needs it to reach
its provider. Anything listening on the machine, such as a container
socket or a local server, is reachable from inside.

A warning is a fact about how a turn ran that changes how its answer is
read: a compaction, a file not read in full, a reaction written after
the next file opened, an answer that spans two submissions. It is never
a judgment of the seat, and it never discards an answer. Compaction is
always a warning. A seat whose receipts carry one ends
`completed-with-warnings`, `start` exits nonzero, and import holds it
for the author: completed answers remain available, but a failed run
condition does not become a clean result, and no plan can declare one
acceptable in advance.

What a seat did beyond its policy is recorded the same way. Seats are
trusted as much as the operator's own session, whoever made the model: a
Codex or Antigravity seat as much as a Claude one. The jail and the
policy keep an opinion independent of the project and of other seats,
keep a sealed draft's author unknown to whoever compares it, and keep a
seat on its task. They are no defence against the seat. So a seat that
used tools under a no-tools policy, searched the web while it was
closed, called a connected service, opened images it was not handed or
read a file outside its material keeps its answer, with a warning naming
what it used, because a verdict drawn partly from elsewhere is not a
verdict on the material alone. The one exception is delegation: a seat
that hands work to a sub-agent fails the turn, because its receipt could
no longer name the model that answered. A workshop draft or a review
whose session compacted is kept with a warning too, as a run seat's
always was. Export copies answers and curated receipts. It does not
publish them or copy runtime homes and raw event streams.

Workshop and contextual-review commands retain their specialized state
and manual-session features. They share provider adapters and account
leases with the generic engine.

Project redaction policies are separate data. Changing a marker list
changes the analysis recipe. Primary transcripts are never rewritten by
redaction.

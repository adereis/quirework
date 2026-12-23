# Side Quest: project guide

This directory is a Quirework book project: a short comic memoir by Cy
Dequest about building Quirework instead of finishing another book. Read
this file before doing anything here. It is the one place any assistant
working on the book keeps what it needs to remember.

## Where things are remembered

Anything about the book worth remembering (the cast, their pronouns, the
house rules, decisions about shape or voice) goes in this project, where
any assistant Cy uses later can read it:

- people, pronouns and house rules: this file;
- what the book commits to: the spec, `manuscript/sections/_spec.md`,
  mapped in `spec-index.md`, which `quirework spec index --write`
  regenerates and nobody edits;
- how one chapter should read, and its open work: that chapter's sidecar
  under `_marks/`;
- how a spec section got to where it is: the trail,
  `provenance/spec-trail.md`, written with `quirework spec trail add`.

Never keep any of it in an assistant's own memory or notes. If you learn
it in conversation, write it here in the same session.

## Operating facts

- Quirework is on `PATH` as `quirework`. Run it from this directory; it
  finds the project by `quirework.toml`.
- The tool's guides are in `~/projects/quirework/docs`. Start with
  `authoring.md`.
- Procedures live in `procedures/`; `quirework sop list` shows them and
  `quirework sop show NAME` reads one. Writing or revising prose follows
  `write-a-chapter`.
- Start every writing session with `quirework spec notes --primer`.
- `quirework publish build` renders HTML, PDF (Typst), EPUB and Word
  into `build/`, never into the source.
- Provenance is on. While the book was written its sessions lived in a
  store under Cy's provenance home; in the Quirework repository they are
  committed with the book, in `provenance/store`. Sessions are captured
  by hand, by Cy, when each one ends, with
  `quirework provenance ingest claude`; there is no capture hook, by
  Cy's choice, so do not add one. Claude Code deletes a transcript 30
  days after its last change, so a session not captured by then is lost.
  Accepting or rejecting a pending session is Cy's decision too, made
  with `quirework provenance store status`, `show`, `accept` and
  `reject`.
- The store's backup and the EPUB validator are Cy's to set up at their
  own terminal. Leave both alone.
- `quirework dev check` runs the book's own suite, the `sq_checks`
  package in `sq_checks/`: Quirework's default suite plus the house
  rules against em dashes and for the two inks. Run it before every
  commit. The package is installed editable, so a new module in it is
  found without reinstalling.
- The cover painting, `art/cover.jpg`, was painted by Codex at Cy's own
  terminal; it is a painting, not a figure, so house rule six does not
  hold it, and its warm wash stays. `art/cover.svg` sets the title and
  Cy's name on it, in black and a gray. `manuscript/cover.jpg` is made
  from that file and is what the EPUB's cover and the PDF's first page
  use. Both are JPEGs, at quality 88, to keep the EPUB small. To change
  the cover, copy both sources into an empty directory under
  `scratchpad/` and rasterize it with
  `quirework publish figures png --set THAT_DIR --out THAT_DIR/out`,
  which writes a PNG. Then Cy converts that PNG to
  `manuscript/cover.jpg` at their own terminal, since an assistant here
  cannot, and the build is run again.
- `manuscript/_brand.yml` makes the brand's primary color black, which
  is what keeps the PDF template's title page, headings and contents in
  black and grays rather than its default blue.
- The HTML pages set their text in Source Sans, shipped in
  `manuscript/fonts/` with its license, `OFL.txt`, and declared in
  `manuscript/_brand.yml`, which also turns off the theme's download of
  it. So no page of the book fetches a font from anyone else.
- `scratchpad/` and `private/` are ignored by git. Nothing in
  `scratchpad/` has authority.
- A blind read uses the `blind-read` reader preset, and its readers
  mount the book from a `quirework publish packet --prose-dir` copy.
  That copy goes under `~`, Cy's home (`$HOME`, never another user's),
  at a path that names neither the book nor the tool. It cannot go in
  `scratchpad/`: `publish plan selfdriven` refuses a mount inside the
  project, since a reader with a shell reads its own paths. Its run
  records go in Quirework's state directory, never in the book; what the
  readers wrote goes under `provenance/readings/`.

## The book

- A preface and nine chapters, in three parts, about seven thousand
  words in all, the preface shorter than any chapter. A blind read on
  2026-10-09, `provenance/readings/blind-read/`, found that is the
  length the book wants: its readers asked for gaps filled, not pages. A
  chapter is as long as its material, and no chapter has a target.
- Part one, The Book That Disagreed: How's the Book?, Two Shops, Index
  Cards. Part two, The Side Quest: Otto, The Name, Nine Hundred Lines.
  Part three, The Book That Got Finished: Em, The Demo, Full Stop. The
  book that got finished is this one; Full Stop stays unfinished.
- The title is Side Quest.
- The other book is Full Stop, a natural history of punctuation, which
  stalled eleven chapters in. That count is Full Stop's, not this
  book's: wherever the prose says "eleven chapters", its sidecar carries
  `<!-- @count(eleven chapters) Full Stop's, not this book's -->`.
- A chapter's file name is its permanent identifier. Retitling a chapter
  does not rename its file.
- The back cover is `manuscript/sections/back-cover.qmd`, after Full
  Stop, outside the parts, `.unnumbered .unlisted`: in the book in every
  format, never numbered and never in the contents. It is not a chapter
  and counts in none of the book's numbers. A roundtable wrote it on
  2026-10-09, `provenance/roundtables/back-cover/`, and its text is Cy's
  choice: change it only when Cy asks. A blurb of about a hundred and
  twenty words from the book, and one author line, which is the one
  place the facts come from Cy rather than the book. No comparable
  titles, no endorsements, no real books or people.

## The note about the sample

The book's first page, `manuscript/index.qmd`, is not Cy's. It is the
Quirework repository's note about this sample: that Cy and everyone in
the book are invented, that AI wrote all of it, and that no person
reviewed its prose. The note sits outside the story, in every format.

- The page is `.unnumbered .unlisted`, like the back cover. It is not a
  chapter, it binds nothing, and it counts in none of the book's
  numbers.
- Being unlisted makes it front matter, so a blind read never receives
  it, and a reader's reactions stay a reader's.
- The house rules hold it to no em dash and US spelling. Cy's voice does
  not reach it.

Change the note only when Quirework's maintainer asks.

## Cast

Use only the pronouns recorded here. Where none is recorded, use the
person's name or they/them, and ask Cy.

Every name is changed. The two printer's shops in Full Stop are never
named at all.

- **Cy Dequest**: the author and narrator. Pronouns: they/them. A
  documentation engineer: Cy writes about software for a living, and is
  not a programmer. The prose never announces Cy's pronouns, since a
  first-person memoir doesn't, and a reader may guess wrong; the prose
  stays as it is. The back cover's author line says they/them by using
  "their". Cy works for a software company; the book never says so, and
  only the author line does.
- **Hedda Count**: Cy's manager. Kind, busy, ends every one-on-one with
  "how's the book?" Pronouns: she/her.
- **Red Penn**: Cy's editor at a small press. Waited three years for
  chapter twelve of Full Stop. Pronouns: he/him.
- **Otto Complete**: the AI assistant Cy used before Quirework existed.
  Eager, agreeable, finishes Cy's sentences. A mirror, not a villain.
  Pronouns: none, ever, and never "it". The book says "Otto" every time,
  which is a little absurd and exactly right.
- **Em Dash**: a colleague whose every message holds three em dashes. Cy
  suspects Em is a language model and has never asked, and never will in
  this book. Never on Cy's team, always on the same threads. The first
  person after Cy to use the tool, from a link Cy posted in the team
  channel on a Friday afternoon; read the README after using the tool,
  and was its second full reader, after Red. Not a villain. Pronouns:
  never stated. The book says "Em" every time.

## House rules for the prose

Add each rule here as Cy states it.

1. No em dashes, anywhere, ever. Not in the chapters, the spec, the
   sidecars or the Quarto file, and not by the back door either: three
   hyphens and `&mdash;` both render as one. Use a colon, a comma, or
   two sentences. `quirework dev check` refuses one, so nobody has to
   remember.
2. Dry and concrete.
3. Never explain a joke.
4. Short. If a paragraph can go, it goes. A chapter's word count is a
   ceiling, not a target: short is a rule, not a shortfall.
5. US spelling, everywhere: color, not colour. Cy's habits predate the
   style guide; the style guide wins.
6. Two inks: black, and one orange, `#E8740C`, the spreadsheet's
   "contradicts, but I like it". Grays are fine. Nothing else, in any
   figure. Orange keeps that one meaning, so a plain contradiction is
   drawn in black. A figure is drawn, not photographed, plain like a
   diagram in a manual, and never lets color alone carry a meaning: the
   EPUB is gray. The prose may name colors the inks lack (Hedda's screen
   shows red); a drawing is a drawing. `quirework dev check` refuses any
   other color in a figure, and an em dash in a figure's text.

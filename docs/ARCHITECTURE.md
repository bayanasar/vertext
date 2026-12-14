# Architecture

How a string of markdown becomes columns that read top-to-bottom. This
document is the connective tissue: what each stage owns and why the seams fall
where they do. Per-function detail lives in the doc comments in `crates/`, and
is not repeated here.

## The claim underneath everything

Vertical text is its own layout system, not a rotated horizontal one. Glyph
orientation, column progression, word slotting, and punctuation behaviour are
decisions the model makes explicitly. Nothing in this codebase is a 90°
transform applied to a horizontal engine — that approach produces text that
resembles writing without being it, and ending that is the reason the library
exists.

## The stages

```
markdown  ──► vertext.lua ──► vertext (binary) ──► vertext-html ──► HTML + CSS
   (Quarto)      segments        vertext-core         renderer
                 the AST         lays out
```

| Stage | Crate / file | Owns |
|---|---|---|
| Segmentation | `extensions/vertext/vertext.lua` | Walking Quarto's AST, deciding what is a heading, a list item, a table cell; marking each segment |
| Layout | `crates/vertext-core` | Text and style in, positioned slots out. No I/O, no DOM, nothing that cannot cross `wasm32` |
| Rendering | `crates/vertext-html` | Slots to HTML classes and CSS; the mode protocol |
| Transport | `crates/vertext-cli` | 37 lines of stdin to stdout, so the filter can shell out |
| Page shape | `extensions/vertext-theme/` | SCSS that sizes the page around the columns |

The core is pure so that the `vertext-wasm` host — and through it a browser
extension or a web IDE — shares it byte for byte rather than growing a second,
subtly different layout engine; `tools/wasm-parity.mjs` checks the bytes. Anything in the core that cannot cross `wasm32` is a design
smell to be quarantined in an adapter.

A host that draws text itself, Flutter through `dart:ffi` first, takes the
same layout from `crates/vertext-ffi`: each slot's kind, text and source range
as JSON over a C ABI. The kinds come from the renderer's own `slot_kind` and
the strip from its `strip_layout`, so such a host classifies every slot as the
page does, and keeps for itself only what needs a font.

## The unit of layout is a grapheme cluster

Not the Unicode scalar. A variation selector must stay with the ideograph whose
glyph it selects, a combining mark with its base, a ZWJ emoji sequence with
itself. Split across slots they are silently dropped or rendered as their
unjoined parts — which looks like text and is not.

The one dependency is `unicode-segmentation` for UAX #29 boundaries. It is
table-driven and `no_std`-capable. Hand-rolling cluster boundaries would produce
exactly the near-miss rendering this library exists to end.

## The slot model

A column is a sequence of slots; a slot is one position down the column. The
kinds are in `Slot`:

- `Upright` — an ideograph, kana, or hangul cluster. One character, one slot.
- `LatinWord` — one Latin word, however many letters, in one slot, read
  horizontally within it.
- `MongolianRun` — a whole run kept intact, so a vertical-capable font can
  perform Mongolian joining and vertical substitutions across it. Breaking the
  run is what breaks the joining.
- `Space` — source whitespace, carried through verbatim so a copied paragraph
  matches what was written.
- `VerticalPunctuation` — marks that turn a quarter-circle: brackets, quotes,
  colons, dashes, ellipses, slashes.
- `CornerPunctuation` — stops and commas, which do not turn but move to the
  upper-right of their em square.
- `Neutral` — everything else, upright for now.

**A slot is the unit of every measure in the system.** That single decision is
what makes the orientation heuristic honest, and it is described next.

## Choosing an orientation

Not everything in a document wants to be vertical. `prefers_horizontal` decides
per block, and it counts **slots, not characters**.

One ideograph is one slot. One Latin word is also one slot. A Chinese sentence
quoting `bi yabuqu Ugei` has more Latin letters than Han characters while being,
plainly, a Chinese sentence: a character count flips it horizontal, a slot count
leaves it alone. A language-teaching document is the honest test case for this,
because it is dense with citation forms and every one of them is a short word
standing in for a single idea, exactly like the character it glosses.

Punctuation and whitespace do not vote. They are shared by both writing systems,
and letting them vote hands the decision to a comma-heavy sentence.

There is exactly one heuristic in the system and it only ever chooses an
orientation. Prose is never distinguished from code by guessing — markdown
already says which is which, and where it does not, the author declares it.

**The invariant to hold** (issue #4 exists because it was not held): the slot
count the measure arrives at must equal the slot count `layout_text` actually
produces. Pinning the answer for a particular string is a weaker test that turns
into a puzzle at the next change.

## Progression is data

Columns advance right-to-left for CJK (`vertical-rl`) and left-to-right for
traditional Mongolian (`vertical-lr`). Both are facts of their scripts. Getting
it backwards does not look broken — it reads the document in reverse.

It is carried on the `Layout` and declared by the author, never detected,
because it cannot be inferred: a Chinese document teaching Mongolian and a
Mongolian document teaching Chinese contain the same scripts and want opposite
answers. Default is right-to-left. A host must read it from the layout rather
than assuming.

## The document model

`Layout` is the vertical primitive: one run of text as columns of slots. A
`Document` is more, because not everything in it is vertical:

- vertical blocks — columns of slots;
- `HorizontalBlock` — Latin-majority prose (wrapped at 66) or program source
  (80, monospace), stacked so a heading sits above its paragraph rather than
  each claiming a slot beside the columns;
- `Table` — rows become columns.

These decisions live in the core as data so that every adapter reads the same
answer instead of inventing one.

## Mongolian

The destination, and the reason the core's seams must stay open.

**The suffix separator.** U+202F NARROW NO-BREAK SPACE is not a space between
words but a joint inside one. `ᠮᠣᠩᠭᠣᠯ` + NNBSP + `ᠤᠨ` is the genitive: the
separator holds the stem's last letter in its final form, opens the suffix in
its initial form, and forbids a break between them (UAX #14 class GL). Unicode
nevertheless gives it `White_Space=Yes`, so an engine that asks only
`char::is_whitespace` sets the case ending as a separate word — a half-em gap
with the suffix stranded below it and the joining that carries the grammar cut
in two. Overriding that one property, and only where bichig holds the mark on
both sides, is the whole fix.

**Word connectors.** `min-U`, `kedU(n)`, `yabun_a`, `gerel.net`, `uu/UU` are
single words, not a word and a mark and another word. Romanization uses these
marks as letters. A closing bracket joins the word only if the word already
holds the opening one: `kedU(n)` is one word, while the `)` in `词尾(n)形式`
is punctuation because its `(` went out as punctuation too. Balance is what
separates a citation form from an aside.

**Shaping is not proven.** The run reaches the DOM inside one span, which is
what *lets* a font join across it. Nothing yet checks that the font does, or
that initial/medial/final forms are selected right. There is no golden of real
bichig. Until there is, a page can look plausible and read wrong to someone who
reads the script.

## Latin inside a column

A long Latin word gets a predictable hard hyphen at a 12-cluster cap. A hyphen
the author already typed is preferred, and taking it costs nothing: the pieces
still concatenate to the source, so the word is not edited at all. Counting to
the cap is the fallback for a word that offers no such break —
`use-after-free` must not come back as `use-after-f‐ / ree`, which reads as a
different term. Only hyphens qualify; splitting `gerel.net` at the dot would cut
a citation form in half.

Dictionary hyphenation stays a host-configurable future enhancement behind a
language tag. A hyphenation without a language is a guess wearing a suit.

## Punctuation is never substituted

The host rotates the *view*. It must never swap a character for a vertical
presentation form (U+FE10–FE4F). Those look correct and silently destroy the
document: copy-paste, find-in-page, and screen readers then hand back codepoints
the author never typed. A renderer may decide how text appears; the text itself
is content, and content is not ours to edit.

## The wire protocol

The filter and the binary are two processes joined by a flat string, and
markdown structure — a heading is not a paragraph that happens to be short —
has to cross that boundary. It crosses as reserved Private Use Area markers,
each meaning "everything after me is this kind of segment, until the next
marker":

| Codepoint | Meaning |
|---|---|
| U+E000 | code |
| U+E001 | prose |
| U+E002–U+E007 | heading levels 1–6 |
| U+E008 | table (cells separated by U+E009, rows by U+E00A) |
| U+E00B | list item |
| U+E00C | ordered list item |
| U+E00D | where one formula, footnote or citation goes (not a mode: it stands inside a segment) |
| U+E00E | display formula (its segment holds one U+E00D) |
| U+E00F, U+E010 | where a link, an emphasis or a span opens and closes (not modes: they stand inside a segment, around the text they hold) |
| U+E011, U+E012 | in what comes back: the open ranges stop at the end of a column and go on at the start of the next |

A formula never crosses the wire, and neither does a footnote or a citation.
The filter keeps each as the document's own node, Math, Note or Cite, and
sends only its place, U+E00D, which the layout sets as one box (`vertext-math`)
that no line divides. When the HTML comes back the filter cuts it at each
place and puts the node there, so pandoc writes the formula with whatever math
engine the document chose and the note as its mark in the column and its text
at the end of the page, and Quarto's crossref and citeproc, which run after
the filter, still find every citation. A display formula in a paragraph is a
segment of its own and comes back as a horizontal block
(`vertext-horizontal-math`); in a list item, a quote or a table cell it is a
box in the column. Either way its `{#eq-…}` label is one place with it and
comes back beside it, where crossref looks. If the places that come
back are not the ones that went in, the block is left horizontal rather than
filled wrongly.

A link, an emphasis, a strong emphasis, a span, an underline, a strikeout,
small caps, a superscript and a subscript cross the same way (#167): the
filter keeps each node and sends a U+E00F before its text and a U+E010 after.
The layout never sees them; the binary writes them back where they stood
among the slots, around whole slots where it can, inside one slot's text
where the range covers part of a Latin word, and around the whole run where
it covers part of a bichig word, which a closing tag in its middle would
break. Elements nest, so a range never crosses another or a column: where
one closes under another, the ones above it stop and go on after, and at the
end of a column every open range stops (U+E011) and goes on in the next
(U+E012). The filter builds each piece again as its node, the pieces after
the first without the id. If the marks that come back do not pair, it drops
them and keeps the text.

Two consequences the code enforces:

1. **The filter strips this range from author text.** A decoder cannot tell a
   marker the filter emitted from one a document contained, so a paste
   containing U+E000 would switch the rest of itself into code mode. PUA is rare
   in prose, and rare is not never.
2. **Both sides carry the same constants**, Rust and Lua, and
   `mode_markers_are_the_wire_protocol` asserts every one of the fifteen
   against its literal codepoint, so renumbering any of them on the Rust side
   fails the build rather than passing silently. A round-trip test cannot do
   this job — comparing a constant to itself stays green through a
   renumbering, while the literal in `vertext.lua` quietly comes to mean
   something else.

### The version handshake

A mismatched pair produces no error of its own — only misplaced text, with
every check green — so the two halves check each other before any text
crosses. The filter asks `vertext --version` once per document; the wasm glue
calls the module's `vertext_version` export on load. Each compares the other's
**wire version** with its own and, on a mismatch, refuses: the filter leaves
the document horizontal with a warning naming both versions, and the glue
throws `VersionMismatch`.

The wire version follows one rule, written down as pairs in
`tools/wire-pairs.json`. `tools/versions.py`, `vertext.lua`, `vertext.mjs`
and the Dart binding each implement it, and CI holds each of them to every
pair:

| Version | Wire version | Accepts |
|---|---|---|
| a release, `0.3.1` | `0.3` | any release of the same minor: a patch may not change the protocol, an export or the source map's meaning |
| a pre-release, `0.4.0-dev` | `0.4.0-dev` | only itself, not even the `0.4.0` release it is heading for |

Main carries the next minor's pre-release from the day after a tag, so a half
built from a checkout refuses every released half and the reverse. The
`version` gate in CI checks what makes that true: every declaration of the
version (`tools/versions.py` lists them) is one string, and off a tag the version is a pre-release that no tag names. A
release version is built only on its tag: an untagged `0.3.0` would claim to
be a release whose tag may land on another commit, and an untagged `0.3.1`
would pair with `v0.3.0`. The gate does not check that the pre-release is the
*next* minor's: any pre-release refuses every release, which is the property
the handshake needs. Both release archives refuse on the same condition but
one: a release version that no tag names yet, which is what a release commit
under review carries, is built and checked in full, and the archive is named
`+untagged` rather than for the release.

A release, new minor or patch, therefore goes out in this order:

1. The release commit is pushed on its branch and reviewed. Its `version` gate
   is red, as it should be: the commit claims a release no tag names yet.
   Every other step runs after that red, so the commit carries the evidence
   the review approves on. **A release commit is approved only when `version`
   is its one red gate and its status reads `awaits its tag v<version>,
   nothing else`.** The gate writes that line only when the missing tag is
   its one problem; anything else, a broken case of the release rule or a
   version whose tag is already on another commit, puts the first problem in
   the status instead, and the archives refuse the latter too. The status is
   what to read: this instance serves no log through the API.
2. Once the review approves, the tag goes on that same commit and is pushed.
   CI runs on a tag push too, on the same commit with HEAD on the tag, and
   every gate passes, `version` included; the archives take their release
   names.
3. The pull request's own run is repeated, by closing and reopening it. The
   tag push writes the statuses of its push run, and the pull request's red
   `CI / tests (pull_request)` stays on the same commit until that run is
   repeated. A pull request run checks out the commit itself
   (`refs/pull/<n>/head`; this instance keeps no merge ref), so the gate finds
   the tag there too.
4. Main fast-forwards to the commit once that run is green. A fast-forward
   keeps the commit, so the tag names what main holds.

The tag is never pushed before the approval. A pushed tag is public, and a
review that asks for a change would then mean moving it: whoever fetched the
first one keeps it, and two commits answer to one release.

What the handshake cannot do:

- **Teach an old half.** A filter from before the handshake asks nothing, and
  a filter from 0.2 compares MAJOR.MINOR only. Those pairings are held by
  release discipline — both halves installed from one release — not by code.
- **Tell two checkouts apart.** Two builds of main between the same two tags
  both report the same pre-release and accept each other.

## Where the seams are

- **The core owns layout and nothing else.** No I/O, no DOM, no terminal. An
  adapter concern that leaks into the core is a defect however convenient.
- **Adapters own their losses, in writing.** A terminal is a horizontal cell
  grid, so a Neovim host is a projection: the core lays out, the adapter maps to
  cells and states exactly what is lost. A documented degradation beats a faked
  fidelity.
- **The renderer is shared.** Every HTML-producing host goes through
  `vertext-html`, so the slot-to-class mapping is defined exactly once.
- **Line breaking is not ours.** The core decides which slot a cluster enters,
  never where a column ends. Kinsoku — no column beginning with a stop or a
  closing bracket, none ending with an opening one — requires owning the break,
  and owning the break requires font metrics at layout time. A pure core has no
  fonts. This is a boundary, not a backlog item: moving it is the same decision
  as giving `vertext-core` metrics, and that decision has not been taken.

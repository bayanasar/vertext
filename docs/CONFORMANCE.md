# Conformance

Where vertext stands against the W3C layout requirements for the scripts it
sets, section by section. The rest of `docs/` explains how vertext is built
and why; this document measures it against a standard somebody else wrote.

| Document | Version read |
|---|---|
| [CLReq](https://www.w3.org/TR/clreq/), Requirements for Chinese Text Layout | Group Note Draft, 4 November 2026 |
| [MLReq](https://www.w3.org/TR/mlreq/), Mongolian Layout Requirements | Group Draft Note, 10 July 2025 |
| [Chinese Layout Gap Analysis](https://www.w3.org/TR/clreq-gap/) | Group Draft Note, 31 October 2025 |

This page ages with those documents, not with commits. Re-read it when one of
them publishes a new version, or when vertext changes a behaviour listed here.

## How to read it

vertext has two parts. The engine turns text into columns of classified slots.
The stylesheet and the browser then set those slots. Line breaking, kinsoku,
justification and font choice happen in the browser, and that split is a design
decision (see "What the engine does not decide" in the README). So a
requirement can be met by vertext, handed to the browser, or not met at all.
The table says which.

| Status | Meaning |
|---|---|
| **Conforms** | Met, and a test or measurement that has actually run shows it. The evidence column names it. |
| **Partial** | Some of it is met, or it looks right but nothing has measured it. The note says which. |
| **Not implemented** | Not met. The note says whether that is by design (the browser's job, print-only) or simply not built. |
| **Informative** | The section describes the script and states no requirement. |

Sections are the unit. A section that mixes several requirements takes the
status of the weakest one, and the note names the parts. Evidence is either a
`cargo test` name (Rust tests in `crates/`), a CI gate (a step in
`.forgejo/workflows/ci.yml`), or a measurement recorded in `PROGRESS.md`.

## Summary

Rows in the tables below (a row is a section, or a group of sections that share
a verdict):

| | Conforms | Partial | Not implemented | Informative |
|---|---|---|---|---|
| CLReq | 7 | 16 | 22 | 3 |
| MLReq | 4 | 13 | 5 | 4 |

The pattern is the same in both. Direction, orientation, keeping words whole
and preserving the text are met and tested, and so are the page measurements
CLReq gives numbers for (a line in whole characters, the line gap, marks used
together), measured in a browser with a real CJK face. Where the pause marks
sit, the marks kept off line edges, a number with its sign and a Mongolian
paragraph justified top and bottom are measured too, and each holds only in
part: the first on the page's own face and language, the second not inside a
run of one connector mark (`好的～～～`), the third not where a sign has a word
on its other side (`30°C`), the fourth not in a browser without
`text-justify` when the paragraph holds Han. Anything that needs the engine
to measure (Chinese line adjustment, punctuation compression, widows,
hanging punctuation), anything that needs markup vertext does not carry (ruby, emphasis marks,
interlinear lines), and anything print-only (pages, running heads,
page numbers) is not met. Finding Chinese words and sentences, for selection, is
left to the browser.

Three findings are worth reading before the tables:

- **Punctuation placement is the face's.** The pause and stop marks, the
  fullwidth colon among them, never turn. Where they sit is regional, and a
  CJK face's vertical forms already place them by region, so vertext moves
  nothing: a Mainland face puts them in the corner, a Taiwan face centres
  them. Until October 2026 vertext translated them again over the face, which
  pushed a comma past the top of its frame and gave Taiwan text the Mainland
  position, and it classed the colon with the marks that turn. One limit is a
  face's, not vertext's: a face that serves every region may not switch its
  vertical forms with the language (Noto Sans CJK SC under `zh-TW` switches
  `！？` and not `、，。．；：`), so a Taiwan page wants a Taiwan face.
- **Every Latin run is set horizontally in the column.** That includes acronyms,
  words and digits. CLReq describes three treatments by kind: acronyms upright
  letter by letter, words rotated 90° clockwise, and 2–3 digit numbers
  horizontal-in-vertical. vertext uses only the third, for all of them, and
  keeps it by decision. Rotating words would end what the 12-character cap
  means (a rotated word runs along the column instead of widening it) and
  would reset every page that carries Latin; the documents this was built for
  are dense with short romanized forms, which read without turning the head.
- **In the Mongolian golden font, U+202F is as wide as a space.** The engine
  keeps the suffix joint inside its word, as MLReq requires. But MLReq 6.2.2 also
  asks for the gap before a suffix to differ from the gap between words, and the
  shaping golden records `nnbsp` and `space` at the same advance. This is kept
  by decision: the joint sits inside the word's run, and narrowing it alone
  would mean cutting the run into separate elements, which risks the joining
  the whole run exists to protect. The width is the face's to set.

## CLReq

### 2 Text direction

| Section | Status | Note | Evidence |
|---|---|---|---|
| 2.1.1 Writing modes in Chinese | Informative | Both modes exist: vertical columns, with horizontal blocks for Latin-majority prose, code and tables. | |
| 2.1.2 Arrangement of characters and lines | Conforms | Characters run top to bottom and columns advance right to left. Progression is data, not a constant. | `a_newline_creates_the_column_to_the_left`, `progression_reaches_the_dom_as_data`, gate `progression-scroll` |
| 2.1.2 Punctuation position | Partial | `、，。．；：` and `！？` never turn. They are placed by the face's vertical forms: in Noto Sans SC to the right and, for the short marks, in the upper half (Mainland); in Noto Sans TC at the centre, under `zh-TW`, `zh-HK` and `zh-Hant`. Both depend on what the page supplies, and vertext supplies neither: it ships no CJK face, and a document with no `lang` in its metadata gets `lang=""` from pandoc. A face that does not switch its forms with the language keeps its own region's placement: Noto Sans SC puts them in the corner under `zh-TW` too. So a Taiwan or Hong Kong page needs a Taiwan face and its language declared. Measured in Chrome 152, Firefox 153 and Playwright WebKit 2405 (WebKit 27.2), Linux. That WebKit draws every upright character .12em too far down its column (the gate reads .13 of a cell, to the pixel), the mark with the character before it (#187), so there a mark's place is read against that character. | `the_punctuation_contract`, gate `punctuation-ink` |
| 2.1.2 Western text in vertical | Partial | Only horizontal-in-vertical is used, for every Latin or digit run. No upright acronyms, no rotation, by decision (see the findings above). Runs longer than 12 characters break with a visible hyphen. | `long_latin_words_are_bounded`, `a_long_word_breaks_at_the_hyphen_it_already_has` |
| 2.1.2 Table captions | Not implemented | The wire protocol carries no caption. | |
| 2.1.2 Table header row on the right | Partial | Header cells are real `<th>` and the table is `vertical-rl`, so the header row falls on the right. Nothing measures where it lands. | `a_table_keeps_its_cells_apart` |
| 2.1.2 Incomplete lines on multi-column pages | Not implemented | No pagination. | |
| 2.1.3 Mixed text composition in vertical | Partial | As 2.1.2. No Han–Western spacing is applied (CLReq: up to ¼ em). Quotation marks around Western text do not follow its orientation: `‘’“”` take the face's vertical form wherever they stand. The form is regional, as for the pause marks: Noto Sans SC draws the corner brackets GB/T 15834 sets vertical quotes in, Noto Sans TC a small upright mark in a corner of the frame, under any `lang`. A face with no vertical forms, such as a Latin face first in the page's font stack, leaves the quote upright in its horizontal form. Measured by the gate in Chrome 152, Firefox 153 and Playwright WebKit 2405 (WebKit 27.2), Linux. | `a_curly_quote_is_named_apart_from_the_marks_that_turn`, gate `punctuation-ink` |

### 3 Glyph shaping and positioning

| Section | Status | Note | Evidence |
|---|---|---|---|
| 3.1.1 Song, Kai, Hei, Fangsong | Not implemented | Typeface is the page's choice. The stylesheet names no CJK family. | |

### 4 Typographic units

| Section | Status | Note | Evidence |
|---|---|---|---|
| 4.1 Characters and encoding | Conforms | Layout never changes a character: no fullwidth substitution, no presentation forms, variation selectors kept with their base. | `layout_never_alters_a_single_character`, `punctuation_is_never_substituted`, `a_variation_selector_stays_with_its_ideograph` |
| 4.1.1 Erhua (U+16FF2) | Partial | Set upright in its own slot. Its reduced size is the font's business, and nothing checks it. | |
| 4.2.1 Grapheme clusters | Partial | The unit of layout is the UAX #29 extended grapheme cluster. A Han character with its variation selector, a letter with its combining tone mark and a ZWJ emoji sequence each stay in one slot, and the hyphen at the Latin cap counts clusters, so no break falls inside one. The source map gives a caret only at a cluster boundary, so a host that places carets with it never places one inside a cluster; the demo host clicks every grapheme of every slot. Arrow keys, Backspace and Delete are the host's, since vertext ships no editor, and selection on the page is the browser's. | `every_grapheme_boundary_round_trips_through_a_caret`, `a_variation_selector_stays_with_its_ideograph`, `combining_marks_stay_with_their_base`, `zwj_and_flag_sequences_are_one_slot_each`, `a_hard_hyphen_never_splits_a_cluster`, gate `wasm-caret` |
| 4.2.2–4.2.3 Words and sentences | Not implemented | By design. vertext segments no Chinese words or sentences: a Han character is a slot of its own. Selecting a word or a sentence on the page is the browser's, and in an editor the host's. | |

### 5 Punctuation and inline features

| Section | Status | Note | Evidence |
|---|---|---|---|
| 5.1 Phrase and section boundaries | Partial | Dashes (`—`, `⸺` and the rest of the family), ellipses and connectors take the vertical form. `·` and `/` stay upright. Keeping a two-em dash on one line is left to the browser's line breaker. Interpunct width by region is not handled. | `the_punctuation_contract`, `separators_and_arrows_are_classified_by_behaviour` |
| 5.1.1.1 Fullwidth full stop | Conforms | `．` joins the corner family with `。`. | `the_punctuation_contract` |
| 5.1.1.2 Taiwan/Hong Kong special cases | Partial | The placement is the face's (see 2.1.2), so a Taiwan or Hong Kong publication that wants the Mainland placement gets it from a Mainland face or `lang`, for the whole page. Nothing chooses it for one passage. | gate `punctuation-ink` |
| 5.1.1.3 `?!` and repeated marks | Conforms | Two of `？！` (or the halfwidth `?!`) used together, in either order or of one kind, become one slot set side by side in one cell (`text-combine-upright: all`); three take two cells, a pair and a single. Prose only: in code they are operators and stay as written, and so does a run of halfwidth marks after a Latin word, spaced or not or past the ASCII punctuation that closes it, which is how inline code in a paragraph (`x!!`, `getValue()!!`, `a ?? b`) and a Latin sentence (`Really?!`) reach the layout. The pairing is GB/T 15834's, for Chinese; MLReq has no such rule for Mongolian, so halfwidth marks after a Mongolian word stay as typed too. A figure is not a word here: `共100?!` pairs. | `question_and_exclamation_marks_used_together_share_a_space`, gate `page-geometry` |
| 5.1.1.4 Death-indication mark | Not implemented | No markup for it. | |
| 5.2 Quotations and citations | Partial | Corner brackets and book title brackets `《》〈〉` take the vertical form from the font. Vertical presentation forms are never written into the text, as CLReq's note asks. Wavy book-title marks and proper-noun marks are interlinear and not implemented (see 5.6.1). | `the_punctuation_contract`, `punctuation_is_never_substituted` |
| 5.3.1 Emphasis marks | Not implemented | Markdown emphasis keeps its `<em>` and `<strong>` (#167), which the browser sets in the face's italic and bold; no emphasis dots are drawn. | |
| 5.4.1 Ellipsis | Partial | `……` is two vertical-form slots. That it stays on one line is the browser's line breaker; no test checks it. | `the_punctuation_contract` |
| 5.5 Ruby: pronunciation, Bopomofo, romanization, bilingual annotations, interlinear comments (5.5.1–5.5.7) | Not implemented | No ruby in the wire protocol. The gap analysis records browser gaps here too (bopomofo positioning, in-page search, selection). | |
| 5.6.1 Interlinear punctuation | Not implemented | No proper-noun, book-title-line or emphasis marks. | |
| 5.7 Data formats and numbers | Informative | Marked TBD in CLReq. | |

### 6 Line and paragraph layout

| Section | Status | Note | Evidence |
|---|---|---|---|
| 6.1.1 Line start and line end prohibition | Partial | Line breaking is the browser's (UAX #14 and CSS `line-break`), by design: the engine does not measure, so it cannot own a break. The marks are plain inline text, so the browser's rules reach them beside Han characters: no closing or pause mark of `、，。．；：！？）」』》` begins a line and no opening mark of `（「『《` ends one. They were inline-block until October 2026, which let 14 of those 16 cases through. A Latin word, a number and a Mongolian run are each one box, and a line may break on either side of a box, so in prose the renderer puts a box in one span that does not wrap with the opening mark right before it and the marks right after it that may not begin a line, up to eight, so a group is at most a box and nine marks. One opening mark is enough: between two marks the browser's own rules hold (UAX #14 LB13 and LB14: no break before a closing mark or a stop, none after an opening mark). After the box those rules do not reach the connector marks, interpuncts and solidi below, so one after the closing mark must be held as well (`（1990）～`); nor, in Chrome 152, a pair of question and exclamation marks set in one cell (5.1.1.3), which it breaks before where a held group ends (`sayin」！？`, `好～！？`). WebKit needs every mark held: it moves text its rules hold together as one piece, and with `。` of `sayin」。` outside the group it broke inside it, between the box and `」`. There a group also ends with a generated zero-width space, for an opening quotation mark after it (`“GPT”“中文”`); a copy does not have it. Beside Han the browser keeps a pair itself (`好」！？`). Measured with `sayin，`, `sayin！？`, `50%。`, `2026」`, `ᠮᠣᠩᠭᠣᠯ》`, `（sayin）`, `「50%」` and `《ᠮᠣᠩᠭᠣᠯ》`, with two marks on a side (`sayin」。`, `sayin”。`, `「（sayin）」`, `《「ᠮᠣᠩᠭᠣᠯ」》`), with a closing mark and a connector after a box (`（1990）～`, `sayin」·`), with a pair after a held group (`sayin」！？`, `（1990）？！`, `好·！！`, `sayin！？！？`), with a pair and a connector after it (`sayin」！？～`), and with a pair beside Han or after more than one closing mark (`好！？`, `（sayin）」！？`), each at several distances from a line end: all hold, and a column copies as written. In Chrome 152, set as boxes (`inline-block`), the marks let the second of two begin or end a line, with only the closing mark held a connector after it began a line, and with the pair left out of the group the pair began one; Firefox 140 kept the pair either way. With the group stopping at the pair, a connector after the pair began a line in both browsers. The basic rule also keeps connector marks, interpuncts and solidi off a line's start. The marks are those CLReq's tables of marks list (`～ - – —`, `· ・ ‧`, `/ ／`), the `~` its text on the connector mark gives beside `～` as Taiwan's second form, the wave dash `〜`, and the `－` this repository sets as a range mark between numbers (6.1.2.2). The browser lets `～`, `~`, a lone `—`, `－`, `·` and `／` begin a line even beside Han, so the renderer holds those three kinds to the slot before them wherever they stand, Han or box. A lone `—` is a connector; two are a dash, which the basic rule lets begin a line. The rule also covers marks CLReq does not list that are the same marks in another character: the pairs of 5.1.1.3 as one character (`‼ ⁇ ⁈ ⁉`), the small forms (`﹐ ﹑ ﹒ ﹔ ﹕ ﹖ ﹗ ﹙﹚ ﹛﹜ ﹝﹞`), `⦅⦆`, and the guillemets `«»` and `‹›` in that order; written `»…«`, as some languages do, they are not held to the box between them, and each is held to a box that touches it from outside. The browser lets `﹑` begin a line beside Han, so it is held there too. Measured with each of those marks and every mark of CLReq's tables at a line edge: each of the 58 that may not begin a line placed where the second line begins, each of the 23 that may not end one in the last cell of the first, and 114 probes beside a box at 842 placements, every probe reaching a line edge, in Chrome 152, Firefox 153 and Playwright WebKit 2405 (WebKit 27.2), Linux. All hold, and every column copies as written. A table's cell keeps the same rules, as a long one wraps at a column's length: 64 probes in cells hold in the same three browsers. Code keeps none. One part is not met. Of a run of connector marks, interpuncts or solidi, one mark repeated or two in turn (`好的～～～`, `好～·～·`), the first eight are held to the slot before it, so a longer run may break inside and a later mark of it begin a line. Likewise after a box: past the eighth mark, a connector may begin a line in all three browsers, a pair in Chrome and WebKit, and a stop or closing mark in WebKit. Held whole, a run is one span as long as the author made it, and the renderer does not know the column's length, which may be a single cell (7.1.1.5): a run of each of 11 of those marks twice as long as a 20-cell column, between Han, ran 378px past the column's end, `–` 44px; a run of `—` is a dash and was never held. Runs of two in turn (`～·`, `-/`, `・／`, `—·`) ran 378px, `—·` 340px, in Chrome 152. With at most eight held, none runs past it in Chrome 152, Firefox 153 or WebKit, and each copies as written. CLReq lets the dash begin a line because it lists the dash as a mark of its own, and it lists no run of a connector mark, so a line that begins inside one is the rule unmet, and the row takes that part's status. A run of one closing or stop mark (`。，、」）》`) twice as long as the column is not broken by the browser, which breaks before none of them, so it runs past the column's end after Han as well: 378px in Chrome 152 and 446px in Firefox 140 on a 20- and 23-cell column. Only a page that lets the browser break an overlong word breaks such a run, as pandoc's page does (`overflow-wrap: break-word`), and then it runs past by 0. After a box it does the same, held to the box by its first eight marks; held whole, it ran 374px past in Chrome 152 and 446px in Firefox 140 on pandoc's page, where after Han it ran 0. | gate `page-geometry`, `a_connector_an_interpunct_or_a_solidus_holds_to_the_slot_before_it`, `a_box_and_the_marks_that_hold_to_it_share_a_span` |
| 6.1.2.1 Two-em dash and ellipsis unbroken | Partial | Each is one or two vertical-form slots; whether they stay together is the browser's. | |
| 6.1.2.2 Digits and their prefixes and suffixes | Partial | A digit run is one slot and never splits. `%`, `‰`, `‱`, the degree signs and a trailing currency symbol join the number before them, and `+`, `-`, `±`, `−` and a leading currency symbol the number after them, so no line falls between them. Measured first: as separate slots, Chrome broke between them in all four cases tried. Prose only. Not handled: a sign with a word on its other side, as in `30°C`, `US$100` or `5−3`, joins neither, since a Latin word on each side of it is two slots and joining it to one would merge them. So `30°C` may break after the number. The fullwidth `－` is not a sign: between numbers in Chinese it marks a range (`1990－2000`) and keeps its vertical form. | `a_number_keeps_its_sign_and_unit`, gate `page-geometry` |
| 6.1.2.3 Annotation marks | Not implemented | No superscript or note markup. | |
| 6.1.3 Hanging punctuation | Not implemented | Nothing hangs. | |
| 6.1.4 Western words unbroken | Partial | A Latin word is one slot, set with `white-space: nowrap`, prefers a hyphen it already has, and no character is changed by a break. But a word longer than 12 characters is cut at the cap by count, with a visible hyphen, not at a syllable: CLReq allows a break only where the word is hyphenated, and a count is not a hyphenation. | `long_latin_words_are_bounded`, `breaking_at_a_hyphen_alters_no_character`, `a_hard_hyphen_never_splits_a_cluster` |
| 6.2.1.1 First-line indents | Partial | No indent. Paragraphs are separated by a blank column, which CLReq lists as one of the accepted methods. | `a_blank_line_is_a_column_with_one_caret` |
| 6.2.1.2 Paragraph indent | Not implemented | | |
| 6.2.1.3 Single line alignment | Not implemented | Headings and short lines start at the line start. No centring or even spacing. | |
| 6.2.2 Line adjustment (6.2.2.1–6.2.2.4) | Not implemented | No justification. CLReq reduces first, a mark at a line's end to half a character among them, and only then adds space; that needs measurement, which the engine does not have. The browser's justification, which a Mongolian paragraph takes (MLReq 7.2), only adds space. | |
| 6.2.3 Proportional Western text and justification | Not implemented | As 6.2.2. | |
| 6.2.4 Grid alignment | Not implemented | A horizontal Latin run takes its natural width. Han characters after it are not realigned to the grid. | |
| 6.3.1 Solid setting | Conforms | Characters are set solid: a column of N declared characters is exactly N cells long, with no added spacing. | `tools/measure-column-budget.py`, recorded in PROGRESS |
| 6.3.1.1–6.3.1.3 Loose, even and reduced spacing | Not implemented | Styling left to the page. | |
| 6.3.2 Punctuation width adjustment (6.3.2.1–6.3.2.3) | Not implemented | vertext narrows no mark: a bracket, quote or pause or stop mark between characters takes one cell, alone or beside another mark. Two browser behaviours are turned off for it. On a page that sets `font-kerning: normal`, Firefox would apply the face's proportional metrics (`vpal`) and set most marks in half a cell. By default (`text-spacing-trim: normal`) Chrome sets one of two adjacent marks in half a cell, the first in `」，` and `）、`, the opening bracket in `」「` and `。「`: the Mainland adjustment of 6.3.2.2. Whole cells match the many Taiwan publications that do not adjust; the Mainland adjustment is not offered. Measured in Chrome 152, Firefox 140 and 153, and Playwright WebKit 2405 (WebKit 27.2), Linux, which does neither: with the two rules taken out, every mark there still took one cell. | gate `cell-advance` |
| 6.3.3 Mixed text in horizontal | Not implemented | Horizontal blocks are left to the browser, with no Han–Western spacing (the gap analysis tracks the CSS side). | |
| 6.4 Baselines, line height | Informative | The character frame is the 18px cell (`--vertext-cell`), declared once and used for both glyph size and column length. | gate `column-budget` |

### 7 Page and book layout

| Section | Status | Note | Evidence |
|---|---|---|---|
| 7.1.1.1–7.1.1.4 Page format and type area | Not implemented | No pages. Page mode makes the browser window the surface. | |
| 7.1.1.5 Line length a multiple of the font size | Conforms | A column is the declared number of 18px cells long, 34 by default, until the space runs out; then the space is rounded down to a whole cell, so a short window shortens the column by whole characters. Any count from 1 to 400 is accepted: CLReq's 10–55 for vertical body text is a usual range, and the count is the author's. | gates `column-budget` and `page-geometry` |
| 7.1.1.5 Line gap 50–100% of the frame | Conforms | The lines of a paragraph are one pitch apart, the cell plus `--vertext-line-gap` of it: half by default, the low end of the usual range, and a page may declare another value. The slots carry the pitch and the column's own strut is zero, so the font's metrics no longer add to it. Every kind of slot but the space takes at least one pitch across the line, so a line of only Latin words or only Mongolian is a pitch from the next as well; a Latin word wider than the pitch widens its line, as it always did. A space is a fixed 1em box, so a line of nothing but spaces, which takes a line's worth of them in a row, is 1em wide. | gate `page-geometry` (Noto Sans SC: 27px apart, a 50% gap; lines of only short Latin words, and of only bichig in `vertical-lr`, 27px apart) |
| 7.1.2 Widows and orphans | Not implemented | By design, as 6.2.2. | |
| 7.1.3.1–7.1.3.2 Heading types, sizes and alignment | Partial | Six heading levels scale 1.75, 1.4, 1.2, 1.1, 1, 1 with weight 600, and start at the line start. CLReq suggests 10–20% larger than body text, and an indent that grows with the level. | `a_heading_segment_gets_its_level_on_the_column` |
| 7.1.3.3–7.1.3.5 New recto, page breaks, run-in headings | Not implemented | No pagination. | |
| 7.2 Page headers, footers and page numbers | Not implemented | No pagination. | |

### 8 Forms and user interaction

CLReq gives no content here.

## MLReq

MLReq says it covers basic web display and leaves "paper layout" out. The
second half of that sentence matters here, because print is where vertext
would eventually need its own measurement. See "Beyond both documents" below.

| Section | Status | Note | Evidence |
|---|---|---|---|
| 1, 2 Introduction and script overview | Informative | | |
| 3.1 Writing mode | Conforms | Top to bottom, columns left to right (`vertext-progression: lr`). Checked in the DOM, in the layout, and in a real browser. | `mongolian_progression_reaches_the_dom_and_the_layout`, gates `browser-golden` and `progression-scroll` |
| 4.1 Slopes, weights, italics | Informative | vertext never synthesises italics. | |
| 5.1.1 U+202F and the suffix | Conforms | A suffix and its U+202F stay inside the word's run. The run is one inline box of `max-content` length, so it never wraps and the suffix cannot start a line. | `a_suffix_separator_is_part_of_the_word_not_a_space`, `a_suffix_joint_stays_inside_one_inline_run`, gate `delivery-golden` |
| 5.1.2 Selection | Partial | Slots are inline spans in a real vertical writing mode, so selection follows the columns and copies as continuous text. The highlight's alignment to the baseline is the browser's. Nothing measures either. | |
| 5.1.3 Cursor movement keys | Partial | The engine maps any caret, including one inside a Mongolian run, to a source offset and back, and a demo host uses it. Arrow-key movement is the host's; vertext ships no editor. | `a_caret_can_stand_inside_a_mongolian_run`, gates `wasm-parity` and `wasm-caret` |
| 5.1.4 Mouse pointer and wheel | Partial | A click inside a Mongolian run lands between the letters clicked. The filter ships a wheel handler that scrolls the vertical page sideways, in the direction the progression gives. The wheel is not tested in CI, and the caret shape is the browser's. | gate `wasm-caret` |
| 6.1.1 Punctuation rules | Partial | `᠂` and `᠃` stay inside the word's run, so they never start a line; golden runs contain both. Brackets and colon pairing across lines are the browser's. Centring comes from the font and is not measured. | gate `delivery-golden` |
| 6.2.1 Right line, left line, strikethrough | Partial | A link, an underline (`[…]{.underline}`) and a strikeout (`~~…~~`) keep their element around the whole run (#167), and the browser draws the line along it. The line is drawn into the run, which is an inline-block: measured on a link in Chrome 152 and Firefox 140, as the run's own computed decoration. Which side a line takes is the browser's. | gate `page-geometry` (`ranges-bichig`) |
| 6.2.2 Width, height and spacing | Partial | The run is shaped whole, so letter heights balance as the font designed. The gap before a suffix is not distinct from a word space: in Noto Sans Mongolian, `nnbsp` and `space` have the same advance, and vertext adjusts neither, by decision (see the findings above). | `tools/shaping-golden.py` records both advances |
| 6.3 Emphasis | Partial | `*…*` and `**…**` keep their element (#167). One that covers part of a word takes the whole word, so the word stays joined. How a face without an italic shows it is the browser's. | gate `page-geometry` (`ranges-bichig`) |
| 7.1 Words not split | Conforms | A Mongolian run is never split by the engine and never wraps in the browser. Every golden run arrives on the page as one span, and the browser joins it. | gates `delivery-golden` and `browser-golden` |
| 7.2 Alignment and justification | Partial | Each slot is centred across its column (the default MLReq names). The lines of a paragraph are justified top and bottom, MLReq's default for multi-line text, by stretching the spaces between words, a line's spaces alike: every line begins at the head of its column and every line but the last ends at its end, within half a pixel in Chrome (in Firefox, within half a cell more, see below). A word space never begins a line, and at a line's end it hangs past the end; before it is stretched it is half a cell, whatever face the page's body puts first. The last line keeps to the head of the column, and a heading is not justified. The other alignments MLReq names (top, centred, bottom) are a page's to choose with `text-align`. One part is not met: in a browser that does not apply `text-justify`, a paragraph with Han, a mark or a symbol in it is not justified, since justifying it there spaces the Han apart (7.3.4). Per caniuse (#108) that is Safari, and so every browser on iOS, and Chrome and Edge before 145. A paragraph of bichig, Latin words and numbers, whose only text is its spaces, is justified in such a browser too. Measured in Chrome 152, Firefox 140 and Firefox 153 in bichig, in bichig with Han words and in bichig with doubled spaces as a host passes them, with a CJK face and with a Latin face first in the body's stack, and once more with `text-justify` taken out of the stylesheet. Firefox's own justification is off where a line's kept trailing space hangs, also in horizontal text: there a justified line ended up to 5.9px past the column's end in Firefox 140 and 7.8px in Firefox 153, and one ending in a doubled space a space short, and that line's other spaces differ by up to 1.2px in Firefox 140 and 0.3px in Firefox 153, so in Firefox the gate holds a line's end to half a cell more than in Chrome and its spaces to a tenth of a cell more. Until this ran in Firefox, a word space there was 22.5px, not half a cell. Before any of this, 23 lines ended up to 34px short of the column's end, and 7 lines of these and of Chinese with romanized words began with a space, which stood their first word half a cell down. Playwright WebKit 2405 (WebKit 27.2), Linux, does not apply `text-justify`, so there a paragraph with Han is not justified, as above; a column of bichig alone is, and every line but the last ends at the column's end. The exception is a line that ends in a doubled space, which only a host's own text can have: WebKit hangs only the second space, so the line ends 10.4px and 12.3px short in the two doubled-space cases (#183), which the gate lists as known reds. | gate `page-geometry` |
| 7.3 Line height | Informative | MLReq names line height in this section's title and states no requirement for it. vertext sets a line of Mongolian one pitch from the next, as it does a line of Chinese (see CLReq 7.1.1.5): measured on a paragraph of bichig alone, in `vertical-lr`, where there is no Han character to hold the pitch. | gate `page-geometry` (27px apart) |
| 7.3.1 Baseline position | Conforms | MLReq: Mongolian is aligned to a baseline running down the centre of the writing, and all text is aligned to it. The stem of a Mongolian run, its baseline, sits on the centre of the line's box, in both progressions and in a line of bichig alone. Centring the run's box does not do that: in Noto Sans Mongolian the stem is 0.19 em off the content area's centre, measured, so the run is moved by `--vertext-mongolian-stem-shift`. The value holds for that face, and the extension ships it beside the stylesheet; a theme that sets bichig in another face declares its own value on `.vertext`. Measured in Chrome 152, Firefox 153 and Playwright WebKit 2405 (WebKit 27.2), Linux. | gate `script-centres` (within 0.05 of a cell, at 48px and 24px cells) |
| 7.3.2–7.3.3 Mixed with other scripts, numbers and Latin | Partial | MLReq takes half the text height of Latin and digits as their centre line, with the text turned along the line, and asks for an adjustment because digits look larger at the same size. vertext sets Latin and digits as horizontal boxes across the column instead (CLReq 2.1.2), so what the gate measures is the centre of the word's width: it falls on the Mongolian stem within 0.05 of a cell in both progressions. That is a stand-in for the requirement's line, not the line itself. Digits are not adjusted. Latin and Mongolian are sized in proportion to the CJK cell (14 and 15 against 18), so changing the cell keeps the three in step. | gate `script-centres`, `examples/test-column-budget.js` |
| 7.3.4 Mixed with Chinese and Japanese | Partial | Four requirements. Han characters stand upright inside a `vertical-lr` column, and their centre line falls on the Mongolian stem within 0.05 of a cell in both progressions, in Chrome 152 and Firefox 153: both met there. Playwright WebKit 2405 (WebKit 27.2), Linux, draws an upright character by its horizontal origin, also on a page without vertext (#187): at a 24px cell the Han stand 0.10 of a cell off the stem, at 48px 0.03, and the gate lists the first as a known red. No space is added between Han characters, in any browser, and a mixed line is balanced top and bottom at its spaces where the browser applies `text-justify` (see 7.2). Mongolian looking smaller than Chinese at one size is not compensated: bichig is set at 15/18 of the cell. | gate `script-centres` |
| 7.4 Lists and counters | Partial | An ordered item carries its number as text, and that number reads left to right as a horizontal slot. Not measured. | |
| 8.1.1–8.1.2 Binding, page turning, paper | Not implemented | No pagination. | |
| 8.1.3–8.1.4 Scrolling direction and scroll bar | Partial | In document mode a Mongolian document opens at its first column and scrolls left to right, and the region scrolls horizontally, so its scroll bar runs along the bottom. Page mode sets its writing mode by the same rule, but no gate opens a page-mode document. The wheel direction is not tested (see 5.1.4). | gate `progression-scroll` |
| 8.1.5 Columns | Not implemented | No multi-column page layout. | |
| 8.1.6 Illustrations | Not implemented | Images are outside the wire protocol. | |
| 8.2 Tables | Partial | A table in a `vertical-lr` document is itself `vertical-lr`, with header cells as `<th>`. Cell alignment against the baseline is not measured. | `a_table_keeps_its_cells_apart` |
| 8.3.1 Page numbering | Not implemented | No pagination. | |
| 8.4 Forms (8.4.1–8.4.4) | Not implemented | vertext renders documents. The demo host's textarea is horizontal. | |
| A Suggested CSS extensions | Informative | | |

## The gap analysis

The CLReq gap analysis lists what browsers cannot yet do. For vertext it answers
a narrower question: which requirements must vertext handle itself, and which
can it hand to the browser?

| Gap | Effect on vertext |
|---|---|
| Horizontal-in-vertical lacks the `digits` value (`text-combine-upright`) | Not used. A Latin or digit run is its own horizontal box, which works in every engine and wraps at the Latin cap. It also means acronyms and words get the horizontal treatment too (CLReq 2.1.2). |
| Upright text orientation — fixed | The column is `text-orientation: upright`. vertext relies on it for Han characters. |
| Table cells ignore a vertical writing mode set on the cell | Not hit: the writing mode is set on the whole table. |
| List counters cannot stand upright | Not hit: ordered items carry their number as text. |
| Punctuation glyphs in system fonts miss CLReq positions | Relevant: vertext moves no mark within its cell. Brackets, quotes, dashes and the pause and stop marks take the face's vertical forms, so a face with poor vertical forms sets them poorly, and where the pause marks sit follows the face's region (CLReq 2.1.2). |
| Emphasis marks, ruby, bopomofo, warichu | Not used; vertext carries none of these (see CLReq 5.3, 5.5). |
| No Han–Western spacing (`text-autospace`) | Not worked around. CLReq 2.1.3 and 6.3.3 stay unmet. |
| Line breaking before `“`, ideographic space | Inherited as is, because line breaking is the browser's. |
| Vertical form controls | Not relevant to documents. |

## Beyond both documents

What vertext does that neither document asks for:

- **Orientation is decided per block by ink.** A paragraph whose ideographs and
  Mongolian outweigh its Latin goes vertical; otherwise it stays horizontal in
  the vertical flow. Code and tables follow the markup, not a guess.
- **Joining is proven, not assumed.** The Mongolian shaping golden records the
  positional form the shaper picks for every letter of every corpus run, so the check
  does not depend on anyone reading the script. A browser golden then shows that
  the page really joins them.
- **The text is never edited.** No presentation forms, no fullwidth
  substitution, and the only character layout adds (the hyphen at the Latin cap)
  is marked as having no source bytes. What a reader copies is what the author
  wrote.
- **Carets map to the source.** Every slot knows the source bytes it shows, and
  a caret converts both ways, including inside a Mongolian run.
- **Column length is declared in characters.** It is not taken from the window.

MLReq leaves paper layout out on purpose, and CLReq's page chapter is where
vertext is weakest. Both point the same way: the work that would move many of
the rows above from "Not implemented" is print, and print needs the engine to
measure glyphs. The README gives the reason it does not today.

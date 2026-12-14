-- Quarto adapter: emit one binary call per `::: {.vertext} … :::` and let the
-- binary segment the input around reserved Unicode Private Use Area markers
-- so that verbatim `CodeBlock` regions get the wider Latin slots and the
-- preserve-spaces policy while prose regions get the default prose policy.
-- A pure code `{.vertext .vertext-code}` div still routes the whole input
-- through the binary's single-mode code path. The binary is deliberately
-- external so an SSG gets deterministic, static HTML and no browser
-- JavaScript is required.
--
-- Wire protocol: all fifteen of these codepoints are also declared in
-- crates/vertext-html/src/lib.rs, each pinned to its literal value by the
-- `mode_markers_are_the_wire_protocol` test, and the upper bound pinned by
-- `the_reserved_range_ends_where_the_filter_stops_stripping`. Do not change
-- one side alone.

-- The reserved block runs from MODE_CODE_POINT to MODE_CODE_POINT + 18:
-- code, prose, heading levels 1-6, table with its cell and row separators,
-- the two kinds of list item, the place of a formula, a footnote or a
-- citation, a display formula, and the four marks of a range.
local MODE_CODE_POINT = 0xE000
local RESERVED_COUNT = 19 -- U+E000 .. U+E012 inclusive
local MODE_CODE = "\u{E000}"
local MODE_PROSE = "\u{E001}"
local MODE_TABLE = "\u{E008}"
local CELL_SEP = "\u{E009}"
local ROW_SEP = "\u{E00A}"
local MODE_LIST = "\u{E00B}"
local MODE_LIST_ORDERED = "\u{E00C}"
-- Where one formula, footnote or citation goes. The node stays here, as the
-- document's own Math, Note or Cite; only its place crosses the wire, and
-- `strip_block` puts the node back where the place comes out. See MATH_SLOT
-- in crates/vertext-html.
local MATH_SLOT = "\u{E00D}"
-- A display formula: a segment of its own, set as a horizontal block.
local MODE_MATH_DISPLAY = "\u{E00E}"
-- A range of the text kept around its slots: a link, an emphasis, a span
-- (#167). The filter keeps the element, the wire carries an open and a close
-- around its text, and `strip_block` builds the element again around what
-- comes out between them. The binary may close a range for now and open it
-- again (at the end of a column, or to keep the page well formed); the
-- element then comes back in pieces, the pieces after the first without its
-- id. See RANGE_OPEN in crates/vertext-html.
local RANGE_OPEN = "\u{E00F}"
local RANGE_CLOSE = "\u{E010}"
local RANGE_SUSPEND = "\u{E011}"
local RANGE_RESUME = "\u{E012}"
-- Heading levels 1-6 occupy U+E002-U+E007, matching MODE_HEADING_BASE in
-- crates/vertext-html/src/lib.rs.
local MODE_HEADING_BASE = 0xE002
local MAX_HEADING_LEVEL = 6

local function heading_marker(level)
  if level < 1 then level = 1 end
  if level > MAX_HEADING_LEVEL then level = MAX_HEADING_LEVEL end
  return utf8.char(MODE_HEADING_BASE + level - 1)
end

-- Document state. Declared before `render` so it is captured as an upvalue;
-- a `local` written after the function would leave `render` reading a nil
-- global instead.
local page_mode = false
-- Whole-document layout without taking over the page (see Meta).
local document_mode = false
-- 'rl' = CJK (vertical-rl), 'lr' = traditional Mongolian (vertical-lr).
local progression = 'rl'
-- Set when an explicit `.vertext-page` div rendered, so its page style can be
-- injected from the Pandoc pass rather than up front.
local page_div_rendered = false
-- Characters per column, from `vertext-column-chars:`; nil means the
-- stylesheet's default of 34.
local column_chars = nil

-- The stylesheet must travel with the filter, not with the format.
--
-- `_extension.yml` contributes vertext.css to the `vertext-html` format, which
-- is fine for a standalone document — but a site has its own `format: html`
-- and will never select ours. The filter would then emit correct markup that
-- nothing styles, and the page renders as flat horizontal text: the failure
-- looks like the extension did nothing rather than like a missing stylesheet.
-- Declaring the dependency here means the CSS ships wherever the filter runs,
-- and the Mongolian face with it, and the face's licence: the stylesheet names
-- the face by a relative URL, so it has to land in the same directory, and the
-- OFL goes wherever the font file goes.
local stylesheet_added = false
local function ensure_stylesheet()
  if stylesheet_added then return end
  stylesheet_added = true
  quarto.doc.add_html_dependency({
    name = 'vertext',
    stylesheets = { 'vertext.css' },
    resources = { 'NotoSansMongolian-Regular.ttf', 'NotoSansMongolian-OFL.txt' },
  })
end

-- Runs the binary over one marker-tagged string. Kept in one place so the
-- title path and the div path cannot drift in how they invoke it.
--
-- Returns nil when the binary is unavailable. Callers leave their content
-- alone in that case, so the document renders as ordinary horizontal markdown
-- instead of taking down the whole site build. That is honest degradation:
-- horizontal text is visibly not vertical text, so nothing pretends to have
-- worked. Raising here instead would surface as `string expected, got
-- PandocError` from deep inside pandoc's walk, which names neither the real
-- problem nor its fix.
-- The version this filter was released as, and the wire version it speaks.
--
-- A release speaks MAJOR.MINOR, not the patch. That comparison is a POLICY:
-- **a patch release must not change the wire protocol.** 0.2.1's binary is
-- accepted by 0.2.0's filter, so anything that moves a reserved codepoint, a
-- separator or a mode marker is a MINOR bump at least.
--
-- A pre-release (`0.4.0-dev`, what main carries between tags) speaks its whole
-- version, so a filter from a checkout refuses a binary from any release --
-- including the release of the minor it is heading for -- and the reverse.
-- Two checkouts of main between the same tags still accept each other.
--
-- Several places declare the version, this one among them; `tools/versions.py`
-- lists and reads them all, and CI requires them to be one string, because a
-- handshake built on a constant that drifted from the version it claims would
-- refuse correct pairs.
local VERSION = "0.6.0-dev"

local function wire_of(version)
  if version:find("-", 1, true) then return version end
  return version:match("^(%d+%.%d+)")
end

local WIRE_VERSION = wire_of(VERSION)

-- nil until the binary has been asked; then true or false for the rest of the
-- render. Asked once per document, not once per block.
local wire_agrees = nil

local function binary_speaks_our_wire()
  if wire_agrees ~= nil then return wire_agrees end
  -- The binary this is really guarding against -- 0.1, the one in the wild --
  -- has no `--version` branch at all: it reads stdin and renders whatever it
  -- gets. Asking it for a version could therefore have meant asking it to WAIT,
  -- and a site build that hangs is worse to diagnose than one that lays text out
  -- wrong, because wrong text at least appears.
  --
  -- It does not hang, and that was measured rather than assumed: a real 0.1
  -- binary built from `4f6ea5b`, on PATH ahead of everything, through this
  -- filter under pandoc -- exit 0 in under a second, no spans, and the refusal
  -- below. `pandoc.pipe` writes the given input (here, nothing) to the child and
  -- CLOSES its stdin, so that read returns at once. The empty render it prints
  -- then fails the anchored match, which is the refusal.
  --
  -- `tools/filter-golden.py` keeps that shape under a stub, with a timeout, so
  -- if a host's pipe ever stops closing stdin it surfaces as a red test instead
  -- of a hung build.
  local ok, reported = pcall(pandoc.pipe, "vertext", { "--version" }, "")
  local reported_version = ok and reported
    and reported:match("^vertext%s+(%d+%.%d+%.%d+[%w%.%-]*)")
  local theirs = reported_version and wire_of(reported_version)
  -- A binary too old to know `--version` does not fail here: it reads the empty
  -- stdin and prints an empty render, which is why the pattern is anchored to
  -- the word `vertext` instead of hunting for digits anywhere in the output.
  -- That binary is exactly the mismatched pair this check is for.
  wire_agrees = theirs == WIRE_VERSION
  if not wire_agrees then
    quarto.log.warning(
      "vertext: the filter is " .. VERSION .. " (wire version " .. WIRE_VERSION ..
      ") and the binary on PATH " ..
      (reported_version and ("is " .. reported_version .. " (wire version " .. theirs .. ")")
        or "does not report a version") ..
      ". A mismatched pair renders the page wrong with every check green, so " ..
      "this document is left horizontal. Install the filter and the binary " ..
      "from the same release.")
  end
  return wire_agrees
end

local binary_missing = false
local function render(text, extra_args)
  if binary_missing then return nil end
  -- Degrade, never raise: the same path as a missing binary, for the same
  -- reason. Horizontal text is visibly not vertical text, so nothing pretends
  -- to have worked, and a site build does not fall over.
  if not binary_speaks_our_wire() then return nil end
  local args = { "html", "--progression", progression }
  for _, argument in ipairs(extra_args or {}) do
    table.insert(args, argument)
  end
  local ok, html = pcall(pandoc.pipe, "vertext", args, text)
  if not ok then
    binary_missing = true
    quarto.log.warning(
      "vertext: the `vertext` binary is not on PATH, so this document is " ..
      "rendered horizontally. Build it with `cargo build --release -p " ..
      "vertext-cli` and put target/release on PATH.")
    return nil
  end
  ensure_stylesheet()
  return html
end

-- Page mode turns the whole document into a vertical surface: the document
-- body gets `writing-mode: vertical-rl`, so every element Quarto emits — the
-- title, the headings, the prose between strips — flows top-to-bottom with
-- columns advancing right-to-left, and the page scrolls horizontally from the
-- right edge. This is the browser's native vertical flow, not a transform.
--
-- The rules live here rather than in vertext.css because they are
-- document-level policy that must only apply when the author asks for it; the
-- stylesheet stays scoped to the strip itself.
-- The real `Header` nodes kept beside the strip so Quarto can build a TOC at
-- all (`emit_toc_headings`) are kept in both modes, so both styles carry the
-- rules that hide them, from this one copy. Page mode once had none, and drew
-- every heading twice: in its column, and as a column of bold text beside it.
local TOC_ANCHOR_RULES = [[
  /* The strip already draws these headings in columns, so these copies must
     not be seen -- but NOT via `display: none` or `visibility: hidden`, which
     drop them from the accessibility tree and would hand a screen reader a
     document with no headings while sighted readers get a full outline. This
     is the standard visually-hidden clip: out of the layout, still in the
     tree, still a valid anchor target.

     Deliberately NOT `position: absolute`, which is what the usual
     visually-hidden recipe uses: taking the anchor out of flow puts it
     wherever the containing block starts, measured at x=-1950 in a document
     that scrolls right-to-left -- outside the scrollable range entirely, so
     following a TOC link updated the hash and scrolled nowhere. In flow and
     zero-width, the anchor sits exactly beside the text it names, which is
     the whole point of it being an anchor.

     Zero-width, the anchor still opens a line, and that empty line is the
     only space between the strip it ends and the heading that starts the
     next: strips have no gap between them. Taking the line away puts every
     heading against the last column before it. */
  body .vertext-toc-anchor {
    display: inline-block;
    width: 0;
    height: 0;
    margin: 0;
    padding: 0;
    overflow: hidden;
    white-space: nowrap;
    border: 0;
    vertical-align: top;
  }
  /* The heading inside keeps its text for a screen reader while contributing
     no box of its own. */
  body .vertext-toc-anchor > * {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }]]

-- Quarto builds a callout and a tabset for a horizontal page and styles them
-- in physical terms, and the columns inside them are as long as a page's.
-- Both modes turn the page vertical, so both carry this.
local QUARTO_BOX_RULES = [[
  /* Quarto's callout header: `margin-bottom: -0.2em` draws the body up under
     it, `padding-top: .2em` spaces its text from the top edge, and
     `border-top-right-radius` rounds it into the callout's corner. On a
     vertical page the header is a strip down the callout's block-start side,
     so the negative bottom margin lengthens it 0.2em past the callout's
     bottom edge (3px at .9rem, in Chrome 152 and Firefox 140), and its
     square end pokes out of the callout's rounded corner. The same intent in
     logical terms; the corner beside the accent bar stays square, as it is
     on a horizontal page, and the other is rounded: */
  body .callout.callout-titled > .callout-header {
    margin-bottom: 0;
    margin-block-end: -0.2em;
    padding-top: 0;
    padding-block-start: .2em;
  }
  body .callout.callout-style-default > div.callout-header {
    border-top-right-radius: 0;
    border-start-start-radius: 0;
    border-start-end-radius: calc(.375rem - 1px);
  }
  /* A collapsible callout's header has neither, as Quarto has it. */
  body .callout.callout-style-default .callout-header[aria-expanded] {
    margin-block-end: 0;
    padding-block-start: 0;
  }
  /* Quarto spaces callouts apart with top and bottom margins, and a simple
     or minimal callout's text from its title with `margin-top: .5em;
     margin-bottom: -0.4em`: block spacing on a horizontal page. On a
     vertical one they fall on the line: callouts stood against each other
     across the columns, each 2.5rem short along them, and a simple one's
     text began half an em down its column and ran 13px past the box. */
  body .callout {
    margin-top: 0;
    margin-bottom: 0;
    margin-block: 1.25rem;
  }
  body .callout.callout-style-simple .callout-body {
    margin-top: 0;
    margin-bottom: 0;
    margin-block: .5em -0.4em;
  }
  /* The accent bar. Quarto draws it as `border-left: 5px solid`, coloured
     by kind, along the start of every line of a horizontal page. On a
     vertical page the left edge is the end of the reading across the
     columns, and a line starts at the top under either progression, so the
     bar moves to `border-inline-start`. The colours are those Quarto takes
     by default ($callout-color-note: $blue, tip $green, important $red,
     caution $orange, warning $yellow), which Bootstrap publishes as
     `--bs-blue` and the rest, and the left edge gets the other edges' grey,
     which Quarto mixes from the text and background colours. A document
     that sets $callout-color-* in its own SCSS keeps Bootstrap's colour
     here. */
  body div.callout.callout-style-default, body div.callout.callout-style-simple {
    border-left: 1px solid color-mix(in srgb, var(--bs-body-color) 15%, var(--bs-body-bg));
    border-inline-start: 5px solid color-mix(in srgb, var(--bs-body-color) 75%, transparent);
  }
  body div.callout-note.callout { border-inline-start-color: var(--bs-blue); }
  body div.callout-tip.callout { border-inline-start-color: var(--bs-green); }
  body div.callout-important.callout { border-inline-start-color: var(--bs-red); }
  body div.callout-caution.callout { border-inline-start-color: var(--bs-orange); }
  body div.callout-warning.callout { border-inline-start-color: var(--bs-yellow); }
  /* A column is as long as the window allows (`--vertext-column-height`),
     which is right on the page and too long in a box shorter than the page:
     in page mode a callout's text ran 50px past its bottom edge and a tab's
     past its frame. A column of the strip in a callout or a tab takes the
     strip's own height when that is shorter, rounded down to the cell as the
     page's is (CLReq 7.1.1.5), or unrounded where `round()` is not known, as
     the page's is. The strip is as tall as the box's text area. Only the
     strip's own columns: a table cell's and a small box's are as long as
     their text, and their containers have no height to take a share of. */
  body .callout-body > .vertext > .vertext-column,
  body .tab-pane > .vertext > .vertext-column {
    height: min(var(--vertext-column-height,
                    calc(var(--vertext-column-chars, 34) * var(--vertext-cell, 18px))),
                100%);
  }
  @supports (height: round(down, 10px, 3px)) {
    body .callout-body > .vertext > .vertext-column,
    body .tab-pane > .vertext > .vertext-column {
      height: round(down,
        min(var(--vertext-column-height,
                calc(var(--vertext-column-chars, 34) * var(--vertext-cell, 18px))),
            100%),
        var(--vertext-cell, 18px));
    }
  }]]

-- A mode's stylesheet with its writing mode and the shared rules filled in.
-- The rules go in by function, as `inset(50%)` would be a capture in a
-- replacement string.
local function mode_style(css, writing_mode)
  return (css:gsub('WRITING_MODE', writing_mode)
             :gsub('TOC_ANCHOR_RULES', function() return TOC_ANCHOR_RULES end)
             :gsub('QUARTO_BOX_RULES', function() return QUARTO_BOX_RULES end))
end

-- Document mode: the body stays a normal horizontal page (navbar, sidebar,
-- and table of contents keep working) but the *content region* becomes a
-- vertical surface that scrolls horizontally. Quarto's own title block is
-- hidden and re-rendered through the layout, because a horizontal Chinese
-- title above a vertical Chinese document is the one thing this library
-- exists to stop.
local function document_style(mode)
  local writing_mode = (mode == 'lr') and 'vertical-lr' or 'vertical-rl'
  return mode_style(([[
<style id="vertext-document-mode">
  /* The column length budget: how far a paragraph runs before wrapping into
     the next visual column. This is the vertical analogue of a measure, and
     it is what makes a long paragraph reachable instead of running off the
     bottom of the page into nothing.

     The 12rem is a guess about chrome, and it is only ever right for a bare
     document. A THEME knows the real answer -- it is the thing that decides
     how deep the strips are -- so it gets to say, through
     `--vertext-column-theme-height`. Routed through a variable rather than
     left for the theme to override directly because THIS stylesheet wins a
     specificity tie: the filter writes it into the body, after the head, so a
     plain `body { --vertext-column-height: ... }` in a linked theme sheet
     loses and the columns keep the guess. Measured before this existed: a
     466px column in a 347px region, so the last ~120px of every column ran
     under the bottom strip and the text was cut mid-glyph.

     The budget is a number of characters, capped by that space (issue #26).
     `--vertext-column-chars` is the measure an author declares with
     `vertext-column-chars:`; it is multiplied by the upright cell,
     `--vertext-cell`, declared once in vertext.css (#48). The cell is a px
     length, so it resolves the same on every element that spends the budget
     (a column, a stack, a raw block), where an `em` would follow each one's
     own font size. The 18px fallback is for a page without vertext.css, and
     test-column-budget.js holds it equal to the declaration. The cap keeps a
     declared measure from running under the chrome on a short window. So the
     page keeps its measure on every screen that has room for it, and only a
     window too short for it wraps sooner. */
  body {
    --vertext-column-height: min(calc(var(--vertext-column-chars, 34) * var(--vertext-cell, 18px)),
                                 var(--vertext-column-theme-height, calc(100vh - 12rem)));
  }
  /* A line is a whole number of characters (CLReq 7.1.1.5), so the cap is
     rounded down to the cell: a short window ends a column on a whole cell,
     not halfway through one. Behind @supports because a browser without
     round() would find the height invalid and stop wrapping columns at all,
     which is worse than half a cell. */
  @supports (height: round(down, 10px, 3px)) {
    body {
      --vertext-column-height: round(down,
        min(calc(var(--vertext-column-chars, 34) * var(--vertext-cell, 18px)),
            var(--vertext-column-theme-height, calc(100vh - 12rem))),
        var(--vertext-cell, 18px));
    }
  }
  /* The content region becomes the vertical surface.
     `writing-mode: vertical-rl` is doing real work here, not decoration: a
     `flex-direction: row-reverse` strip overflows *leftward*, into negative
     coordinates that no browser will scroll to. Left to itself the document
     is either clipped into a box with its own scrollbar — the "trapped in a
     frame" feeling, where the wheel drives the wrong scroller — or simply
     lost off the left edge. A vertical writing mode makes the browser treat
     rightward-origin horizontal overflow as ordinary scrolling, so the wheel,
     the scrollbar, and the keyboard all work the way they already do.
     Physical `height`/`overflow-x` are used deliberately: under a vertical
     writing mode the logical properties swap axes, and this rule is easier to
     keep correct in physical terms. */
  /* The region follows the declared progression, as the page does in page
     mode. Under `vertical-rl` the scroll origin is the right edge and the
     overflow runs left; under `vertical-lr` it is the left edge and the
     overflow runs right. A Mongolian strip in a `vertical-rl` region opens
     with its first columns off the left edge and its last ones in view. */
  body #quarto-document-content, body main.content {
    writing-mode: WRITING_MODE;
    height: calc(100vh - 9rem);
    /* The width must be the *container*, not the content. Left to size itself
       under a vertical writing mode the region grows to fit every column, and
       a box exactly as wide as its contents never scrolls — the document then
       runs off the window with no way to reach it. Pinning the width is what
       turns the overflow into scrolling.
       `100%` rather than `100vw`: `vw` counts the vertical scrollbar's gutter
       as usable width, so the region ends up a scrollbar wider than the space
       it actually has. Under `vertical-rl` that surplus is taken off the
       *right* — the start edge — which slices the first column in half. */
    width: 100%;
    max-width: 100%;
    box-sizing: border-box;
    overflow-x: auto;
    overflow-y: hidden;
    /* Breathing room before the first column and after the last. In
       `vertical-rl` the inline axis is vertical, so these are the physical
       right and left edges — written physically to stay legible. */
    padding: .5rem 1.25rem;
  }
  /* The strip runs its own flex geometry and must not be rotated a second
     time by the region's writing mode. */
  body .vertext {
    writing-mode: horizontal-tb;
    height: 100%;
    width: max-content;
    overflow: visible;
    border: 0;
    padding-inline: 0;
    min-block-size: 0;
  }
  /* Quarto's title block is horizontal; ours is rendered through the layout
     (see the Pandoc filter). Hidden rather than removed because Quarto builds
     it from metadata at template time, after this filter has run. */
  body #title-block-header { display: none; }
  /* The table of contents assumes a vertically scrolling article and has
     nothing to anchor to here. The filter alone offers no edge to put one on;
     the THEME does, and overrides this at matching specificity. */
  body #quarto-margin-sidebar, body .toc-active #TOC { display: none; }
TOC_ANCHOR_RULES
QUARTO_BOX_RULES
  /* Give the document the full width of the window.
     Quarto's article grid reserves margin columns for a sidebar and a table
     of contents; in a horizontally scrolling document those reservations are
     dead space, and worse, they are dead space *in the scroll axis* — every
     pixel they take is a column of text the reader has to scroll past
     instead of read. The grid is collapsed to a single full-bleed column. */
  body .page-columns {
    display: block !important;
    grid-template-columns: none !important;
  }
  body #quarto-content > *, body .page-columns > * { grid-column: 1 / -1; }
  body main.content, body #quarto-document-content {
    grid-column: 1 / -1;
    margin-inline: 0;
    padding-inline: 0;
  }
  body #quarto-content { max-width: none; padding-inline: 0; }
</style>
]]), writing_mode)
end

-- Wheel-to-column-advance.
--
-- This is the one place the extension needs script, and it is worth stating
-- why. The claim that browsers map a vertical wheel onto the block axis in a
-- vertical writing mode is **false** — measured with real wheel events
-- through the debugging protocol, wheel-down scrolls a vertical-rl page
-- *downward*, or does nothing, and never advances the columns. A vertical
-- document is therefore unreadable by mouse without this.
--
-- It is progressive enhancement, not a rendering dependency: the page is
-- laid out identically with script disabled, and remains scrollable by
-- scrollbar, keyboard, and trackpad-horizontal. Only the wheel is repaired.
--
-- Direction comes from the document's declared progression rather than a
-- guess: `scrollLeft` runs from 0 at the start edge toward negative under
-- `vertical-rl`, and toward positive under `vertical-lr`.
local SCROLL_SCRIPT = [[
<script>
(function () {
  function ready(fn) {
    if (document.readyState !== 'loading') { fn(); }
    else { document.addEventListener('DOMContentLoaded', fn); }
  }
  ready(function () {
    var strip = document.querySelector('.vertext[data-column-advance]');
    if (!strip) { return; }
    var forward = strip.getAttribute('data-column-advance') === 'right' ? 1 : -1;
    var candidates = [
      document.querySelector('#quarto-document-content'),
      document.querySelector('main.content'),
      document.scrollingElement
    ];
    var target = null;
    for (var i = 0; i < candidates.length; i++) {
      var el = candidates[i];
      if (el && el.scrollWidth > el.clientWidth + 1) { target = el; break; }
    }
    if (!target) { return; }
    var listener = (target === document.scrollingElement) ? window : target;
    // A block too tall for the region -- a long code listing, a big table --
    // is capped and scrolls inside itself, because the region cannot scroll on
    // the y axis without fighting the column wrap. That only counts as a fix
    // if the wheel can actually reach it: this handler sits on the region and
    // sees those events bubble, and turning them into column advance would
    // leave the overflow unreachable by the one gesture people use. So a
    // gesture that starts inside a y-scroller with room left in that direction
    // belongs to the scroller, and this handler keeps its hands off.
    function insideLiveScroller(node, delta) {
      for (var el = node; el && el !== target; el = el.parentElement) {
        if (el.scrollHeight <= el.clientHeight + 1) { continue; }
        var style = getComputedStyle(el).overflowY;
        if (style !== 'auto' && style !== 'scroll') { continue; }
        var room = delta > 0
          ? el.scrollHeight - el.clientHeight - el.scrollTop > 1
          : el.scrollTop > 1;
        if (room) { return true; }
      }
      return false;
    }
    listener.addEventListener('wheel', function (event) {
      // Leave zoom and genuine horizontal gestures alone.
      if (event.ctrlKey || !event.deltaY) { return; }
      if (Math.abs(event.deltaX) > Math.abs(event.deltaY)) { return; }
      if (target.scrollWidth <= target.clientWidth + 1) { return; }
      if (insideLiveScroller(event.target, event.deltaY)) { return; }
      var before = target.scrollLeft;
      target.scrollLeft = before + forward * event.deltaY;
      // Only claim the gesture if it actually moved; at either end the page
      // should still be able to do whatever it would normally do.
      if (target.scrollLeft !== before) { event.preventDefault(); }
    }, { passive: false });
  });
})();
</script>
]]

-- A vertical page spends its DEPTH on chrome, and depth is the scarce axis:
-- a top strip that costs 11rem out of a 100vh column is a tenth of every line
-- of text on the page, on every page. Horizontally that same strip costs
-- nothing anyone notices. So a vertical theme needs a way to give the depth
-- back, and this is it.
--
-- The control is the engine's; the geometry stays the theme's. The theme
-- publishes its strip depth as `--vertext-nav-depth` and uses that property
-- everywhere it currently writes the number -- the strip's own size AND the
-- content region's inset. This script then swaps the property and the whole
-- geometry follows from one value.
--
-- The opt-in is the PROPERTY BEING DECLARED, not a class or an attribute in
-- the markup, and that is deliberate. A theme that still bakes its depth into
-- a Sass constant would get a button that renders, clicks, flips a class, and
-- moves nothing -- which is the worst outcome available here, worse than no
-- button, because it looks like it worked. Reading the computed property is
-- the one check that proves the theme actually routed its geometry through a
-- runtime value. No property, no button.
--
-- Naming the strip is its own problem, and getting it wrong is invisible in
-- exactly the way this control exists to avoid. Three ways, in falling order
-- of who actually knows which element the depth sizes:
--
--   1. `[data-vertext-edge="nav"]` -- a host that emits its own chrome and can
--      mark it. The lesson site does.
--   2. `--vertext-nav-target`, a selector published beside the depth by a theme
--      that sizes Quarto's TEMPLATE output, which a filter cannot reach to give
--      an attribute to. Same block, same contract, so a theme that moves its
--      strip moves both or neither.
--   3. `#quarto-header` -- the last resort, and right for a stock Quarto navbar.
--
-- Guessing by id alone was wrong and it shipped. In `vertext-theme`
-- `#quarto-header` is the BANNER pinned to the right edge; the top strip is
-- `#quarto-sidebar`. Measured in a real browser: the button attached to the
-- banner, the collapse blanked the banner's brand and links, and the actual
-- strip kept its full section list inside 59px, over the text the collapse had
-- just handed back. The click landed, the class flipped, the property moved the
-- region -- every part worked except which element it worked on, and no markup
-- assertion can see that.
--
-- Whichever way it is found, the script stamps `data-vertext-edge="nav"` on it.
-- The stylesheet then needs one selector, and any tool pointed at the page
-- finds the same element the engine chose.
local NAV_TOGGLE = [[
<style id="vertext-nav-toggle">
  body.vertext-nav-collapsed {
    --vertext-nav-depth: var(--vertext-nav-depth-collapsed, 2.1rem);
  }
  /* The list goes; the strip and its button stay. Hiding the strip outright
     would take the control with it, and a control you cannot get back to is
     not a collapse, it is a one-way door. `visibility` rather than `display`
     so the strip does not reflow its own button on the way down. */
  body.vertext-nav-collapsed [data-vertext-edge="nav"] > *:not(.vertext-nav-toggle) {
    visibility: hidden;
  }
  /* Physical properties deliberately: this button is pinned to a viewport
     edge, and under a vertical writing mode the logical ones swap under it. */
  .vertext-nav-toggle {
    position: absolute;
    top: .35rem;
    right: .45rem;
    z-index: 2;
    /* Hit-testing goes by BOXES, not by paint. A control that renders in the
       right place and is not clickable has happened in this extension before
       and passed every markup assertion in the suite, so the button gets a
       real box with real padding rather than relying on a glyph's own ink. */
    min-width: 1.9rem;
    min-height: 1.9rem;
    padding: 0;
    line-height: 1;
    writing-mode: horizontal-tb;
    cursor: pointer;
    background: transparent;
    border: 1px solid rgba(128, 128, 128, .4);
    border-radius: .25rem;
    color: inherit;
    opacity: .75;
  }
  .vertext-nav-toggle:hover { opacity: 1; }
  .vertext-nav-toggle:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
</style>
<script>
(function () {
  var KEY = 'vertext-nav-collapsed';
  function ready(fn) {
    if (document.readyState !== 'loading') { fn(); }
    else { document.addEventListener('DOMContentLoaded', fn); }
  }
  ready(function () {
    var strip = document.querySelector('[data-vertext-edge="nav"]');
    if (!strip) {
      // A theme sizing Quarto's own chrome names the element beside the depth.
      // Quoted, because it is a CSS string; the quotes come back with it.
      var target = getComputedStyle(document.documentElement)
        .getPropertyValue('--vertext-nav-target').trim().replace(/^['"]|['"]$/g, '');
      // A selector from a stylesheet is author input and may not parse.
      if (target) { try { strip = document.querySelector(target); } catch (e) {} }
    }
    if (!strip) { strip = document.getElementById('quarto-header'); }
    if (!strip) { return; }
    // The theme must have routed its depth through the property, or the
    // button would flip a class that changes nothing. See the note above.
    var depth = getComputedStyle(document.body).getPropertyValue('--vertext-nav-depth');
    if (!depth || !depth.trim()) { return; }

    var root = document.documentElement;
    var open = root.getAttribute('data-vertext-nav-label') || 'Collapse navigation';
    var shut = root.getAttribute('data-vertext-nav-label-collapsed') || 'Expand navigation';

    var button = document.createElement('button');
    button.className = 'vertext-nav-toggle';
    button.type = 'button';
    if (getComputedStyle(strip).position === 'static') { strip.style.position = 'relative'; }
    // However it was found, the strip now says so itself: one selector for the
    // stylesheet above, and the same element for anything else reading the page.
    strip.setAttribute('data-vertext-edge', 'nav');
    strip.appendChild(button);

    function apply(collapsed) {
      document.body.classList.toggle('vertext-nav-collapsed', collapsed);
      button.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      button.setAttribute('aria-label', collapsed ? shut : open);
      button.setAttribute('title', collapsed ? shut : open);
      button.textContent = collapsed ? '▸' : '▾';
    }
    var stored = null;
    // Storage throws outright in some contexts -- private windows, thumbnail
    // capture, browsers set to block site data -- so it is never read bare.
    try { stored = localStorage.getItem(KEY); } catch (e) {}
    apply(stored === '1');
    button.addEventListener('click', function () {
      var collapsed = !document.body.classList.contains('vertext-nav-collapsed');
      apply(collapsed);
      try { localStorage.setItem(KEY, collapsed ? '1' : '0'); } catch (e) {}
    });
  });
})();
</script>
]]

-- The author's measure, as the one custom property both mode stylesheets and
-- vertext.css read. Empty when the document declares none, so the default in
-- the stylesheets is the only number in play.
local function column_chars_style()
  if not column_chars then return '' end
  return '<style id="vertext-column-chars">body { --vertext-column-chars: '
    .. column_chars .. '; }</style>\n'
end

local function page_style(mode)
  local writing_mode = (mode == 'lr') and 'vertical-lr' or 'vertical-rl'
  return mode_style([[
<style id="vertext-page-mode">
  html { block-size: 100%; }
  /* `vertical-rl` puts the block axis horizontal, advancing right-to-left, and
     the inline axis vertical. The viewport height therefore bounds the line
     length, and the document grows — and scrolls — leftward from the right
     edge, which is where the browser starts the scroll position on its own. */
  /* Axis note, because it is the easiest thing in CSS to get backwards: under
     `vertical-rl` the BLOCK axis is horizontal (right-to-left) and the INLINE
     axis is vertical. So `block-size` here means width and `inline-size` means
     height. Constraining `block-size` on a descendant clamps the document's
     width and pushes the columns out of view. */
  body {
    writing-mode: WRITING_MODE;
    box-sizing: border-box;
    block-size: 100%;
    max-block-size: 100%;
    margin: 0;
    padding: 1.5rem 2rem;
    overflow-x: auto;
    overflow-y: hidden;
    /* The column length budget, declared here for the same reason
       `document_style` declares it: `--vertext-column-theme-height` is
       documented as the hook a theme uses to say how deep the strips are, and
       a hook nothing reads is not a hook. Page mode never declared the
       variable at all, so the theme's answer went into a value no rule
       consulted and vertext.css fell through to its own `34em` -- silently,
       which is why this survived two people hitting it.

       Page and document mode now budget the same way (issue #26): a declared
       number of characters, capped by the space there is. Before, page mode
       held a fixed 34em and document mode followed the window, so one source
       got two measures depending on a line of YAML. 34 characters of the 18px
       cell (`--vertext-cell`) is exactly the old 34em, so a page that
       declares nothing keeps its measure; what changes is that a window too
       short for it now wraps inside the body's own padding instead of running
       past the bottom edge. */
    --vertext-column-height: min(calc(var(--vertext-column-chars, 34) * var(--vertext-cell, 18px)),
                                 var(--vertext-column-theme-height, calc(100vh - 3rem)));
  }
  /* Rounded down to a whole cell, as in document mode. */
  @supports (height: round(down, 10px, 3px)) {
    body {
      --vertext-column-height: round(down,
        min(calc(var(--vertext-column-chars, 34) * var(--vertext-cell, 18px)),
            var(--vertext-column-theme-height, calc(100vh - 3rem))),
        var(--vertext-cell, 18px));
    }
  }
  /* Quarto's grid chrome assumes a horizontal axis. Collapse it to plain block
     flow so the page's writing mode, not a grid template, decides placement.
     Sizes stay auto on both axes: the vertical flow does the measuring. */
  body #quarto-content,
  body .page-columns,
  body .content,
  body main {
    display: block;
    block-size: auto;
    max-block-size: none;
    inline-size: 100%;
    max-inline-size: none;
    margin: 0;
    padding: 0;
    grid-template-columns: none;
  }
  /* Quarto's title block is replaced by a rendered vertext strip (see the
     Pandoc filter below), so the title obeys the same layout rules as the
     body it heads.
     It is hidden rather than removed because Quarto builds the title block
     from metadata at template time, after this filter's Meta pass has run —
     setting `title-block-style: none` from here is too late to take effect.
     The rule is safe to rely on: this stylesheet is inlined into the document
     by `header-includes`, so it cannot fail to load independently of the
     markup it hides. An author who wants the node gone entirely can set
     `title-block-style: none` in the document's own YAML. */
  body #title-block-header { display: none; }
TOC_ANCHOR_RULES
QUARTO_BOX_RULES
  /* A vertext strip runs its own flex geometry and must not be rotated a
     second time by the page's writing mode. Nested in an orthogonal flow it
     takes the viewport height as its block size and sizes its inline axis to
     the columns, so the page — not the strip — owns the scrolling. */
  body .vertext {
    writing-mode: horizontal-tb;
    border: 0;
    padding: 0;
    overflow: visible;
    min-block-size: 0;
    block-size: 100%;
    /* Orthogonal-flow boxes are stretched to the container's block extent by
       default, which would give every strip the full viewport width. Shrink
       each one to its own columns so several strips (title, then body) sit
       side by side instead of each claiming a screenful. */
    inline-size: max-content;
    align-items: flex-start;
  }
</style>
]], writing_mode)
end

local function strip_trailing_newlines(text)
  return (text:gsub("\n+$", ""))
end

-- Removes the reserved markers from author text.
--
-- The markers are the wire protocol, and this filter is the only thing
-- entitled to emit them. A decoder cannot distinguish a marker the filter
-- inserted from one that was sitting in the source: a document containing
-- U+E000 would silently switch the rest of itself into code mode. Private Use
-- Area codepoints are rare in prose but "rare" is not "never" — PUA is exactly
-- where fonts park custom glyphs, and a corpus of historical script sitting in
-- a legacy PUA encoding is a real document, not a hypothetical one.
--
-- So author text is sanitized at the point it enters the protocol. U+E000
-- through U+E00E are stripped — the whole reserved block, which is what
-- RESERVED_COUNT counts; everything else passes through untouched. `keep`
-- spares one marker, for text the filter has already written its own into.
-- Note the loop: Lua patterns match BYTES, so a range class written as
-- `[\u{E000}-\u{E007}]` is not a codepoint range at all. It is the byte set
-- implied by those characters' UTF-8 encodings, and it happily deletes the
-- lead or continuation byte out of the middle of an unrelated character —
-- turning 山 into invalid UTF-8. A literal multi-byte string is safe as a
-- pattern because UTF-8 is self-synchronizing: no character's encoding can
-- appear inside another's.
local function strip_markers(text, ...)
  local spared = {}
  for _, marker in ipairs({ ... }) do spared[marker] = true end
  for offset = 0, RESERVED_COUNT - 1 do
    local marker = utf8.char(MODE_CODE_POINT + offset)
    if not spared[marker] then
      text = text:gsub(marker, "")
    end
  end
  return text
end

-- What the strip being encoded kept off the wire, in the order the places were
-- written onto it: one list of inlines per place, a formula, a footnote or a
-- citation, and a display formula with its label.
-- `strip_block` fills the places in this order, so every strip starts with an
-- empty list (`begin_strip`).
local kept = {}
-- The elements whose ranges the strip carries, in the order their opens were
-- written: a link, an emphasis, a span (#167). `strip_block` builds each one
-- again around what comes out between its marks.
local ranges = {}

local function begin_strip()
  kept = {}
  ranges = {}
end

local function walk(element, filter)
  if element.walk then return element:walk(filter) end
  return pandoc.walk_block(element, filter)
end

-- Keeps a node off the wire: the wire gets its place, `kept` gets the node.
-- `false` stops the walk at the node, so what is inside it stays inside it.
local function keep(el)
  table.insert(kept, { el })
  return pandoc.Str(MATH_SLOT), false
end

-- The label Quarto's crossref reads off a display formula, `$$…$$ {#eq-x}`,
-- read the way crossref reads it: past any spaces, a Str that opens `{#eq-`,
-- then the Strs, spaces and quotes of `{#eq-x alt="…"}` up to the `}` that
-- closes it. The index of the label's last node, or nil if there is none.
local function equation_label(inlines, after)
  local i = after + 1
  while inlines[i] and inlines[i].t == "Space" do i = i + 1 end
  local first = inlines[i]
  if not (first and first.t == "Str" and first.text:match("^{#eq%-")) then
    return nil
  end
  local text, last = first.text, i
  while not text:match("}$") do
    local el = inlines[last + 1]
    if not el then break end
    if el.t == "Str" then
      text = text .. el.text
    elseif el.t == "Space" then
      text = text .. " "
    elseif el.t == "Quoted" then
      local quote = el.quotetype == "DoubleQuote" and '"' or "'"
      text = text .. quote .. pandoc.utils.stringify(el.content) .. quote
    else
      break
    end
    last = last + 1
  end
  if text:match("^{#eq%-[^}]+}$") then return last end
end

-- The class of the Span `bind_labels` puts a labelled formula in. The Span is
-- only ever in this filter's own copy of a block: what is kept is its
-- content, and the Span itself goes nowhere.
local LABELLED = "vertext-labelled-formula"

-- Puts each labelled display formula and its label in one Span, so the two
-- are kept as one place and come back side by side.
--
-- Crossref runs after this filter and looks for the label right after the
-- formula. Left in the text, the label was set in the column as `{#eq-x}`,
-- the formula had no number and `@eq-x` pointed nowhere. That held wherever
-- the formula stood: a paragraph cuts at its formula, but a list item, a
-- quote or a table cell keeps it as a box in the column, and the label has
-- to go with it there too.
local function bind_labels(inlines)
  local bound, i = pandoc.List(), 1
  while i <= #inlines do
    local inline = inlines[i]
    local last = inline.t == "Math" and inline.mathtype == "DisplayMath"
      and equation_label(inlines, i)
    if last then
      local nodes = pandoc.List({ inline })
      for j = i + 1, last do nodes:insert(inlines[j]) end
      bound:insert(pandoc.Span(nodes, pandoc.Attr("", { LABELLED }, {})))
      i = last + 1
    else
      bound:insert(inline)
      i = i + 1
    end
  end
  return bound
end

local function is_labelled(inline)
  return inline.t == "Span" and inline.classes:includes(LABELLED)
end

-- The walk that binds labels, which stops at a footnote and a citation. Both
-- are kept whole and pandoc writes them as it writes any other, so a labelled
-- formula inside a footnote already has its label beside it, where crossref
-- finds it. Bound, it went out to the page inside the Span, and crossref left
-- it unnumbered. The walk stops at its own Span too, or it would bind the
-- formula inside it again.
local BIND_LABELS = {
  traverse = "topdown",
  Inlines = bind_labels,
  Note = function(el) return el, false end,
  Cite = function(el) return el, false end,
  Span = function(el)
    if is_labelled(el) then return el, false end
  end,
}

-- A block's text, flattened, with each formula, footnote and citation replaced
-- by its place.
--
-- Flattened is still what everything else here gets -- emphasis and links
-- arrive as their bare words, which the README states. A formula cannot be
-- treated that way. `stringify` turns a Math node into its TeX, so a vertical
-- page used to show `\pi_\theta(a_t \mid s_t)` set one character to a slot,
-- and no math engine on the page could read it: the loss was not a style but
-- the content. A footnote was worse: `stringify` drops a Note, so its mark,
-- its text and the footnotes at the end of the page were all gone, and nothing
-- told the reader there had been one. A citation became the text the author
-- typed, `[@knuth]` or `@eq-x`, and the bibliography was never written:
-- Quarto's crossref and citeproc both run after this filter, and found no
-- citation left to resolve. All three nodes are kept instead, and the wire
-- carries only where they go: pandoc then writes a formula with the page's
-- math engine and a note as its mark here and its text at the end, and a
-- citation is still a citation when crossref and citeproc reach it.
--
-- The walk is top-down so the places are written in reading order and a node
-- kept is not walked into. A formula inside a footnote goes with the
-- footnote; counted among the paragraph's own, it would take a place that is
-- not its own and move every formula after it by one. A labelled formula is
-- one place, its label with it (`bind_labels`).
--
-- Author text is stripped of markers BEFORE the places go in, so a U+E00D
-- typed in the source cannot pass for one; the last pass spares only the
-- places this function wrote.
-- The inlines that are kept around their text as a range (#167): each is
-- written as an open, its text, and a close, and comes back as itself around
-- the slots its text became. Its text is walked like any other, so a formula
-- in a link is still a formula.
local RANGED = {
  Link = true, Strong = true, Emph = true, Underline = true, Strikeout = true,
  SmallCaps = true, Superscript = true, Subscript = true, Span = true,
}

local function content_of(block)
  if block.t == nil then block = pandoc.Div(block) end
  -- Author text first, so a mark typed in the source cannot pass for one this
  -- function writes.
  local walked = walk(walk(block, BIND_LABELS), {
    Str = function(el) return pandoc.Str(strip_markers(el.text)) end,
    Code = function(el)
      el.text = strip_markers(el.text)
      return el
    end,
  })
  local places
  local function range(el)
    table.insert(ranges, el)
    local inlines = pandoc.List({ pandoc.Str(RANGE_OPEN) })
    inlines:extend(pandoc.Inlines(el.content):walk(places))
    inlines:insert(pandoc.Str(RANGE_CLOSE))
    return inlines, false
  end
  places = {
    traverse = "topdown",
    Math = keep,
    Note = keep,
    Cite = keep,
    -- An image in a sentence is a box in its column, like a formula: the
    -- wire carries its place and the page gets the image back (#124).
    Image = keep,
    Span = function(el)
      if not is_labelled(el) then return range(el) end
      table.insert(kept, el.content)
      return pandoc.Str(MATH_SLOT), false
    end,
  }
  for name in pairs(RANGED) do
    if name ~= "Span" then places[name] = range end
  end
  walked = walk(walked, places)
  return strip_markers(pandoc.utils.stringify(walked), MATH_SLOT, RANGE_OPEN, RANGE_CLOSE)
end

-- A paragraph that holds a display formula is cut at the formula: the text on
-- either side stays prose, and the formula becomes a segment of its own that
-- the binary sets as a horizontal block, with its label if it has one.
local function encode_paragraph(block)
  local holds_display = false
  for _, inline in ipairs(block.content) do
    if inline.t == "Math" and inline.mathtype == "DisplayMath" then
      holds_display = true
      break
    end
  end
  if not holds_display then return content_of(block) end
  local parts, run = {}, {}
  local function flush_run()
    local text = content_of(pandoc.Plain(run))
    if text:match("%S") then table.insert(parts, text) end
    run = {}
  end
  for _, inline in ipairs(bind_labels(block.content)) do
    local display = inline.t == "Math" and inline.mathtype == "DisplayMath"
    if display or is_labelled(inline) then
      flush_run()
      table.insert(kept, display and { inline } or inline.content)
      table.insert(parts, MODE_MATH_DISPLAY .. MATH_SLOT .. MODE_PROSE)
    else
      table.insert(run, inline)
    end
  end
  flush_run()
  return table.concat(parts, "\n")
end

-- The block a rendered strip becomes: the binary's HTML with each kept node
-- put back where its place came out, as the node it was.
--
-- A strip that kept nothing is one RawBlock, as it always was. Any other is a
-- Plain of RawInlines and the kept nodes, so pandoc writes each formula the
-- way it writes every other formula in the document, and each footnote the
-- way it writes every other footnote: the mark here, the text at the end.
-- Crossref and citeproc, which run later, find each citation where its place
-- came out. A strip of RawBlocks alone would also leave pandoc seeing no math
-- at all, and the page without its math engine.
--
-- nil when the places that came back are not the ones that went in: a node
-- put in another's place is worse than the text left horizontal.
-- One piece of a kept range: a copy of its element around `inlines`. A piece
-- after the first keeps no id, which the page may hold once.
local function range_piece(el, inlines, again)
  local piece = el:clone()
  piece.content = inlines
  if again and (piece.t == "Link" or piece.t == "Span") then piece.identifier = "" end
  return piece
end

-- The binary's HTML as inlines: the raw HTML, each kept node where its place
-- came out, and with `with_ranges`, each kept range built again around what
-- came out between its marks; without, the marks are dropped. nil when the
-- places or ranges that came back are not the ones that went in.
-- A slot that holds nothing but a range mark: the layout took the mark for
-- text, as a binary from before the marks does (two builds of one
-- pre-release accept each other). The marks then stand in slots of their own
-- and an element built around them would open in one slot and close in
-- another, so the block keeps the text alone. This binary never writes such
-- a slot: a mark is between slots, or inside the text of one beside letters.
local MARK_AS_SLOT = '<span class="vertext%-[%w%-]+">\238\128[\143-\146]</span>'

local function rebuild(html, with_ranges)
  if with_ranges and html:find(MARK_AS_SLOT) then return nil end
  local root = pandoc.List()
  local stack = { { inlines = root } }
  local suspended = {}
  local filled, opened, start = 0, 0, 1
  while true do
    -- U+E00D through U+E012, as bytes: EE 80 8D .. EE 80 92.
    local first, last = html:find("\238\128[\141-\146]", start)
    if not first then break end
    local mark = html:sub(first, last)
    local top = stack[#stack]
    if first > start then
      top.inlines:insert(pandoc.RawInline("html", html:sub(start, first - 1)))
    end
    if mark == MATH_SLOT then
      filled = filled + 1
      local nodes = kept[filled]
      if not nodes then return nil end
      top.inlines:extend(nodes)
    elseif not with_ranges then
      -- dropped
    elseif mark == RANGE_OPEN then
      opened = opened + 1
      if not ranges[opened] then return nil end
      table.insert(stack, { el = ranges[opened], inlines = pandoc.List() })
    elseif mark == RANGE_RESUME then
      local el = table.remove(suspended)
      if not el then return nil end
      table.insert(stack, { el = el, inlines = pandoc.List(), again = true })
    elseif mark == RANGE_CLOSE or mark == RANGE_SUSPEND then
      if #stack == 1 then return nil end
      local done = table.remove(stack)
      stack[#stack].inlines:insert(range_piece(done.el, done.inlines, done.again))
      if mark == RANGE_SUSPEND then table.insert(suspended, done.el) end
    else
      top.inlines:insert(pandoc.RawInline("html", mark))
    end
    start = last + 1
  end
  stack[#stack].inlines:insert(pandoc.RawInline("html", html:sub(start)))
  if filled ~= #kept then return nil end
  if with_ranges and (opened ~= #ranges or #stack ~= 1 or #suspended ~= 0) then return nil end
  return root
end

local function strip_block(html)
  if #kept == 0 and #ranges == 0 then return pandoc.RawBlock("html", html) end
  local inlines = rebuild(html, true)
  if not inlines and #ranges > 0 then
    quarto.log.warning("vertext: the layout did not return the " .. #ranges
      .. " links, emphases and spans it was given, so this block shows their text alone.")
    inlines = rebuild(html, false)
  end
  if not inlines then
    quarto.log.warning("vertext: the layout returned other places than the "
      .. #kept .. " formulas, footnotes and citations it was given, so this block "
      .. "is left horizontal.")
    return nil
  end
  return pandoc.Plain(inlines)
end

-- Whether a block is a strip this filter already rendered: a RawBlock, or the
-- Plain `strip_block` makes, which opens with the binary's root element.
local function is_strip(block)
  if block.t == "RawBlock" then return true end
  if block.t ~= "Plain" then return false end
  local first = block.content[1]
  return first ~= nil and first.t == "RawInline"
    and first.text:find('^<div class="vertext[ "]') ~= nil
end

-- Encodes a Pandoc Table onto the wire as rows of cells.
--
-- A table is the one construct whose structure vertical text renders *better*
-- than horizontal: a row set as a column reads top-to-bottom as one entry, and
-- rows advance the way the surrounding text does. Losing the cell boundaries
-- (which stringify does) turns a four-field vocabulary entry into an
-- unreadable run — the exact failure this encoding exists to prevent.
local function encode_table(tbl)
  local rows = {}

  local function add_row(row)
    local cells = {}
    for _, cell in ipairs(row.cells) do
      table.insert(cells, content_of(cell.contents))
    end
    if #cells > 0 then
      table.insert(rows, table.concat(cells, CELL_SEP))
    end
  end

  -- Header first: the binary treats row 0 as the header row.
  if tbl.head and tbl.head.rows then
    for _, row in ipairs(tbl.head.rows) do add_row(row) end
  end
  for _, body in ipairs(tbl.bodies or {}) do
    for _, row in ipairs(body.body or {}) do add_row(row) end
  end
  if tbl.foot and tbl.foot.rows then
    for _, row in ipairs(tbl.foot.rows) do add_row(row) end
  end

  if #rows == 0 then return nil end
  return MODE_TABLE .. table.concat(rows, ROW_SEP) .. MODE_PROSE
end

-- Document-level switch: `vertext-page: true` in the YAML header.
--
-- Every piece of state is reset here, because Quarto loads a project's filters
-- once and reuses the same Lua state for every document in the render. Without
-- this reset, one document declaring `vertext: true` silently turns on
-- whole-document layout for every page rendered after it — including pages
-- that never asked for the filter at all.
function Meta(meta)
  page_mode = false
  document_mode = false
  page_div_rendered = false
  progression = 'rl'
  stylesheet_added = false
  column_chars = nil
  -- Progression is read whether or not the document is in page mode, because
  -- a strip embedded in an ordinary horizontal page still advances one way.
  local declared = meta['vertext-progression']
  if declared then
    declared = pandoc.utils.stringify(declared):lower()
    if declared == 'lr' or declared == 'vertical-lr' or declared == 'mongolian' then
      progression = 'lr'
    end
  end
  -- The vertical measure, declared like progression rather than taken from
  -- the window: the same document should turn its columns at the same
  -- character on every screen that has room (issue #26). Anything that is not
  -- a whole number from 1 to 400 is ignored with a warning and the default
  -- stands -- a typo in one page's YAML should not take down a site build.
  local chars = meta['vertext-column-chars']
  if chars ~= nil then
    local text = pandoc.utils.stringify(chars)
    local n = tonumber(text)
    if n and n == math.floor(n) and n >= 1 and n <= 400 then
      column_chars = math.floor(n)
    else
      quarto.log.warning("vertext: vertext-column-chars must be a whole number "
        .. "from 1 to 400, got '" .. text .. "'; using the default of 34.")
    end
  end
  -- `vertext: true` lays the whole document out vertically while leaving the
  -- surrounding page alone -- navbar, sidebar, and table of contents keep
  -- working. `vertext-page: true` additionally turns the page itself into a
  -- vertical surface, which takes over the body and is only appropriate for a
  -- standalone document with no site chrome around it.
  if meta['vertext'] == true or meta['vertext'] == 'true' then
    document_mode = true
  end
  if meta['vertext-page'] == true or meta['vertext-page'] == 'true' then
    document_mode = true
    page_mode = true
  end
  -- The page styles are NOT injected here. They turn the content region into a
  -- vertical surface, which is only correct if the layout actually ran: without
  -- the binary the text stays ordinary horizontal markdown, and a horizontal
  -- paragraph inside `writing-mode: vertical-rl` lays every Latin word on its
  -- side while CJK stands upright. That is worse than doing nothing, and it is
  -- what a missing binary shipped to production. Injection now happens in the
  -- Pandoc pass, only once a strip has genuinely been rendered.
  return meta
end

-- Encodes a list of Pandoc blocks onto the wire.
--
-- Shared by the `::: {.vertext}` div and by whole-page mode, so a document
-- that opts in with `vertext-page: true` gets exactly the same treatment as
-- one that wraps its content by hand — an author writing a vertical document
-- should not have to fence the entire thing.
--
-- Declared before the definition because a Div recurses back into it.
local encode_blocks

function encode_blocks(blocks)
  local parts = {}
  for _, block in ipairs(blocks) do
    if block.t == "CodeBlock" then
      -- Bracket verbatim source with mode-switch markers so the binary can
      -- toggle into code rule set around this block and back out.
      table.insert(parts,
        MODE_CODE .. strip_markers(strip_trailing_newlines(block.text)) .. MODE_PROSE)
    elseif block.t == "Table" then
      local encoded = encode_table(block)
      if encoded then table.insert(parts, encoded) end
    elseif block.t == "BulletList" or block.t == "OrderedList" then
      -- Each item is its own segment. Flattening the whole list into one
      -- string welds the items together and, worse, classifies them as a
      -- lump: six mostly-Chinese items that each carry a Latin term add up
      -- to a Latin-majority blob and the entire list turns horizontal.
      local ordered = block.t == "OrderedList"
      local number = ordered and (block.start or 1) or nil
      for _, item in ipairs(block.content) do
        local body = content_of(item)
        if body ~= "" then
          if ordered then
            body = tostring(number) .. ". " .. body
            number = number + 1
          end
          table.insert(parts, (ordered and MODE_LIST_ORDERED or MODE_LIST) .. body .. MODE_PROSE)
        end
      end
    elseif block.t == "Header" then
      -- A heading is structure, not a short paragraph. Carry its level across
      -- the boundary so the binary can give it its own column class; without
      -- this the stringify below would flatten `## Chinese` into the bare word
      -- `Chinese`, indistinguishable from prose.
      table.insert(parts,
        heading_marker(block.level) .. content_of(block) .. MODE_PROSE)
    elseif block.t == "Div" then
      -- Recurse rather than stringify. A Div is a wrapper, and the blocks
      -- inside it deserve exactly the treatment they would get at top level:
      -- a CodeBlock in here is still code and must reach the branch above.
      --
      -- Stringifying instead is not merely lossy, it is silently *empty*:
      -- `pandoc.utils.stringify` walks inlines, and a CodeBlock's text is not
      -- inlines, so a Div wrapping code stringifies to "" and the whole block
      -- disappears from the document. That is how Quarto's executed output
      -- vanished -- `.cell-output` is a Div around a CodeBlock, so every
      -- `Sum: 15` a notebook printed was dropped while the prose around it
      -- survived, making it look like an output-specific bug. It is not
      -- specific to `.cell-output`; any Div holding code was erased.
      local inner = encode_blocks(block.content)
      if inner ~= "" then table.insert(parts, inner) end
    elseif block.t == "Para" or block.t == "Plain" then
      table.insert(parts, encode_paragraph(block))
    else
      -- Everything else is still flattened to its characters: inline emphasis,
      -- links, and list structure do not survive. Documented in the README
      -- rather than silently implied. Formulas, footnotes and citations do
      -- survive: see `content_of`.
      table.insert(parts, content_of(block))
    end
  end
  return strip_trailing_newlines(table.concat(parts, "\n"))
end

function Div(el)
  if not el.classes:includes("vertext") then return nil end
  if not quarto.doc.is_format("html") then return el end

  local pure_code = el.classes:includes("vertext-code")
  begin_strip()
  local text = encode_blocks(el.content)
  if text == "" then return pandoc.RawBlock("html", "") end

  local args = {}
  if pure_code then
    -- Force the binary's single-mode code path (it ignores the markers when
    -- any whole-strip flag is set, so this branch keeps the rendered root
    -- class as `vertext vertext-code`).
    table.insert(args, "--code")
    table.insert(args, "--code-width")
    table.insert(args, "--preserve-spaces")
  end
  if el.classes:includes("vertext-page") then
    table.insert(args, "--page")
  end
  local html = render(text, args)
  -- No binary: hand the original content back untouched rather than emitting
  -- a broken block.
  if not html then return nil end
  local strip = strip_block(html)
  if not strip then return nil end
  -- A `.vertext-page` div asks for the whole page to go vertical, and it never
  -- reaches the Pandoc pass, so it registers its own page style here — again
  -- only after a successful render.
  if el.classes:includes("vertext-page") then
    page_div_rendered = true
  end
  return strip
end

-- Hand-written HTML reaches a filter in pieces. Pandoc parses
-- `<p class="x">text</p>` as an opening tag, the text, and a closing tag: two
-- RawBlocks around a Plain. Laid out as they stand, the strip lands between the
-- tags, and a `<div>` inside a `<p>` makes the browser close the paragraph
-- early; passed through whole, as a block holding raw HTML is, the text stays
-- horizontal. So a paragraph or a heading written as tags, with only text
-- between them, is put back together first: `<p>` as a Div carrying the tag's
-- id, classes and attributes, `<h1>`–`<h6>` as the Header it is. Any other
-- tag, or a pair with more than text between, is left as it was (#135).
local TEXT_TAGS = { p = true, h1 = true, h2 = true, h3 = true, h4 = true, h5 = true, h6 = true }

local function tag_attr(text)
  local id, classes, attributes = "", {}, {}
  for key, value in text:gmatch('([%w_:%-]+)%s*=%s*"([^"]*)"') do
    if key == "id" then
      id = value
    elseif key == "class" then
      for class in value:gmatch("%S+") do table.insert(classes, class) end
    else
      table.insert(attributes, { key, value })
    end
  end
  return pandoc.Attr(id, classes, attributes)
end

local function normalize_tags(blocks)
  local out, i = {}, 1
  while i <= #blocks do
    local block = blocks[i]
    local merged = false
    if block.t == "RawBlock" and block.format == "html" then
      local tag, rest = block.text:match("^%s*<(%a%w?)(%s?[^>]*)>%s*$")
      tag = tag and tag:lower()
      if tag and TEXT_TAGS[tag] and not rest:find("/%s*$") then
        local inlines, j = {}, i + 1
        while j <= #blocks and (blocks[j].t == "Plain" or blocks[j].t == "Para") do
          if #inlines > 0 then table.insert(inlines, pandoc.Space()) end
          for _, inline in ipairs(blocks[j].content) do table.insert(inlines, inline) end
          j = j + 1
        end
        local close = blocks[j]
        if j > i + 1 and close and close.t == "RawBlock" and close.format == "html"
            and close.text:lower():match("^%s*</" .. tag .. ">%s*$") then
          local attr = tag_attr(rest)
          if tag == "p" then
            table.insert(out, pandoc.Div({ pandoc.Para(inlines) }, attr))
          else
            table.insert(out, pandoc.Header(tonumber(tag:sub(2)), inlines, attr))
          end
          i = j + 1
          merged = true
        end
      end
    end
    if not merged then
      if block.t == "Div" then
        block.content = normalize_tags(block.content)
      end
      table.insert(out, block)
      i = i + 1
    end
  end
  return out
end

-- Page mode: the whole document is one vertical surface.
--
-- Everything that is not already a rendered strip goes through the layout,
-- title included. Quarto's own title block is hidden and the title is
-- re-rendered as a level-1 heading, so it obeys the same rules as the body it
-- heads -- a CSS `text-orientation: sideways` on the original would be a
-- transform wearing the costume of vertical text.
--
-- Because the whole body is handled here, a document that declares
-- `vertext-page: true` needs no `::: {.vertext}` fence at all. Explicit divs
-- still work and are passed through untouched: `Div` has already replaced them
-- with RawBlocks by the time this runs.
function Pandoc(doc)
  if not quarto.doc.is_format("html") then return nil end
  -- Laying out an already-laid-out document is not a smaller version of the
  -- job; it is a different and wrong one. The filter can be applied twice --
  -- the theme's format defaults name it AND a page may name it again in its own
  -- `filters:` -- and the second pass sees a document whose prose is inert
  -- RawBlocks but whose title and heading anchors are still live nodes. Only
  -- those get laid out again, so the page came back with its title and every
  -- heading drawn TWICE, side by side, and nothing else changed.
  --
  -- The guard is on `doc.meta` rather than a module-level flag on purpose:
  -- Quarto reuses one Lua state for every document in a project render, so a
  -- flag set for one page would silence the filter for every page after it.
  -- It also cannot key off "are there vertext RawBlocks already", because the
  -- `Div` handler above produces exactly those, earlier in THIS same pass.
  if doc.meta['vertext-rendered'] then return nil end
  -- A document that only carries an explicit `.vertext-page` div still needs
  -- its page style attached; it just has no body to lay out.
  if not document_mode then
    if page_div_rendered and stylesheet_added then
      local includes = doc.meta['header-includes'] or pandoc.MetaList({})
      if includes.t ~= 'MetaList' then
        includes = pandoc.MetaList({ includes })
      end
      includes[#includes + 1] = pandoc.MetaBlocks({
        pandoc.RawBlock('html', column_chars_style() .. page_style(progression)
          .. SCROLL_SCRIPT .. NAV_TOGGLE) })
      doc.meta['header-includes'] = includes
      doc.meta['vertext-rendered'] = true
      return doc
    end
    -- Explicit `::: {.vertext}` strips on an ordinary page get no mode
    -- stylesheet, but vertext.css still reads the measure, so a declared one
    -- has to reach them too.
    if stylesheet_added and column_chars then
      local includes = doc.meta['header-includes'] or pandoc.MetaList({})
      if includes.t ~= 'MetaList' then
        includes = pandoc.MetaList({ includes })
      end
      includes[#includes + 1] = pandoc.MetaBlocks({
        pandoc.RawBlock('html', column_chars_style()) })
      doc.meta['header-includes'] = includes
      doc.meta['vertext-rendered'] = true
      return doc
    end
    return nil
  end

  local strip_args = page_mode and { "--page" } or {}
  local rendered = {}
  local pending = {}

  -- The title becomes the first segment of the first strip rather than a strip
  -- of its own. Two strips are two block-level boxes, and block boxes stack
  -- *down* the page — which would leave the document scrolling vertically to
  -- get from the title to the text, in a layout whose whole point is that it
  -- scrolls sideways. One strip, one scroll direction.
  --
  -- The title is encoded inside the first flush rather than up front, because
  -- a formula, a footnote or a citation in it belongs to what the first strip
  -- keeps, and every strip starts that list afresh.
  local title = doc.meta.title
  local title_pending = title ~= nil

  local function title_text()
    local ok, block = pcall(pandoc.Plain, title)
    if ok then return content_of(block) end
    return strip_markers(pandoc.utils.stringify(title))
  end

  local function flush()
    if #pending == 0 and not title_pending then return end
    begin_strip()
    local prefix = ""
    if title_pending then
      title_pending = false
      local text = title_text()
      if text ~= "" then
        prefix = heading_marker(1) .. text .. MODE_PROSE
      end
    end
    local text = prefix .. encode_blocks(pending)
    local html = text ~= "" and render(text, strip_args) or nil
    local strip = html and strip_block(html)
    if strip then
      table.insert(rendered, strip)
    else
      -- Degrade to the untouched blocks so the document still renders.
      for _, block in ipairs(pending) do table.insert(rendered, block) end
    end
    pending = {}
  end

  -- Quarto carries its own machinery in the document AST as hidden divs --
  -- `quarto-navigation-envelope` holds the navbar and footer,
  -- `quarto-meta-markdown` the title and description -- and extracts them into
  -- the page template afterwards. They are not document content, and laying
  -- them out puts the whole navbar through the vertical engine: the reader
  -- gets `Pegboard /external/pegboard/index.html` set in columns at the end of
  -- the text, and the title pasted three times. They must pass through
  -- untouched, because Quarto still needs them to build the page.
  --
  -- `quarto-embedded-source-code` is the same kind of thing and had to be
  -- added after it shipped: `code-tools: true` puts the document's ENTIRE
  -- source, frontmatter and all, into a hidden div for the "View Source"
  -- modal. Quarto keeps it out of sight with CSS; this filter saw an ordinary
  -- CodeBlock, laid it out, and printed the whole `.qmd` -- `---`, `title:`
  -- and all -- as a code strip at the end of every page. It looks like the
  -- document dumping its own source, which is exactly what it is, and it only
  -- appears on projects that enable the feature.
  local CHROME_CLASSES = {
    hidden = true,
    ["quarto-embedded-source-code"] = true,
    -- An anchor this pass emitted on a PREVIOUS run. The filter can legitimately
    -- run twice on one document -- the theme's format defaults carry it, and a
    -- page may also name it in its own `filters:` -- and everything else it
    -- produced comes back as a RawBlock, which passes through untouched. These
    -- do not: an anchor holds a REAL `Header` node, because that is the entire
    -- reason it exists (see below), so a second pass laid it out into a strip
    -- of its own and every heading rendered TWICE, side by side. Measured on
    -- the Mongolian lesson page, the only one carrying a page-level `filters:`:
    -- 66 heading columns against 36 anchors. Skipping them here makes the pass
    -- idempotent, which is the property that was missing -- rather than relying
    -- on no document ever declaring the filter twice.
    ["vertext-toc-anchor"] = true,
  }
  local function is_quarto_chrome(block)
    if not (block.attr and block.attr.classes) then return false end
    for _, class in ipairs(block.attr.classes) do
      if CHROME_CLASSES[class] then return true end
    end
    return false
  end

  -- A Div holding a RawBlock must not reach the encoder.
  --
  -- The wire format is text, and `pandoc.utils.stringify` on a RawBlock returns
  -- "" -- so such a block does not merely lose its markup, it DISAPPEARS. This
  -- is the third time this exact trap has bitten (Div-wrapping-CodeBlock, then
  -- executed output, now this) and it hides the same way every time: silently
  -- empty, never an error.
  --
  -- What it cost: every code listing in one Rust book. The `%%rust` and
  -- `%%cpp` magics emit their syntax-highlighted source as a RawBlock html
  -- inside `.cell-output-display`, with `#| echo: false` hiding the Python
  -- wrapper -- so the page kept each program's printed result (a CodeBlock,
  -- which the encoder does handle) and dropped every line of the Rust and C++
  -- the lesson was actually about. A page of answers with no questions.
  --
  -- Passing the Div through untouched is right rather than merely expedient:
  -- the content is already rendered HTML that Quarto styles, and laying out
  -- pre-highlighted markup as vertical slots would destroy the highlighting
  -- that is the point of it.
  --
  -- The whole Div goes, text included: a hand-written panel of raw tags with
  -- markdown between them reads horizontally too. Laying out only the text
  -- between the tags was written once and never called, and calling it would
  -- not have been safe. It recursed into nested Divs without the wrapper, so a
  -- `.cell` holding source and a `.cell-output-display` would have sent that
  -- listing back down the page one character at a time; and a RawBlock beside
  -- text may be an opening tag, which no wrapper can enclose.
  --
  -- A strip that kept a formula, a footnote or a citation is a Plain rather
  -- than a RawBlock (see `strip_block`), and stringifies to little more than
  -- its formulas' TeX, so it counts.
  local function holds_raw_block(block)
    if is_strip(block) then return true end
    if block.t ~= "Div" or not block.content then return false end
    for _, inner in ipairs(block.content) do
      if holds_raw_block(inner) then return true end
    end
    return false
  end

  -- Code at the top level goes the same way, so that pandoc highlights it and
  -- Quarto gives it its copy button, as on any other page. Encoded, it came
  -- out as plain text in a code strip, and a tabset of code lost its tabs:
  -- by the time this filter runs a tabset is Quarto's own node, a Div typed
  -- `Tabset` whose slots alternate content and title, and laying it out
  -- flattened the slots one after another. A notebook cell (`.cell`, which
  -- `{{< embed >}}` wraps once more) is its source and whatever it printed or
  -- drew, and goes whole. A tabset counts only when every panel is code; one
  -- with prose in a panel, and code inside a list, a quote or an explicit
  -- `::: {.vertext}` fence, is laid out as before.
  local function is_code(block)
    if block.t == "CodeBlock" then return true end
    if block.t ~= "Div" or not block.content or #block.content == 0 then return false end
    if block.classes:includes("cell") then return true end
    local tabset = block.attributes["__quarto_custom_type"] == "Tabset"
    local any = false
    for _, inner in ipairs(block.content) do
      if is_code(inner) then
        any = true
      elseif not (tabset and inner.t == "Div" and #inner.content == 1
                  and (inner.content[1].t == "Plain" or inner.content[1].t == "Para")) then
        return false
      end
    end
    return any
  end

  -- Headings are carried across in BOTH forms, and the reason is Quarto's
  -- table of contents.
  --
  -- Pandoc fills `$toc$` by walking `Header` blocks, and by the time it looks
  -- there are none left: every heading has been encoded into the strip and
  -- comes back as a `vertext-column-heading` div inside one RawBlock. Nothing
  -- errors -- the page just renders with no TOC, on every vertext document
  -- there has ever been, and Quarto then stamps `.zindex-bottom` on the empty
  -- sidebar and parks it off-screen, which reads like a placement bug in the
  -- theme rather than a missing heading two files away.
  --
  -- Filter ORDERING cannot fix it (both `pre-quarto` and `post-quarto` were
  -- tried): `$toc$` is computed by the WRITER, after every filter has run. The
  -- headings have to be real `Header` nodes sitting in the AST this pass
  -- returns. So each one is emitted next to the strip that draws it, keeping
  -- document order so the TOC reads in the right sequence. The stylesheet
  -- takes them out of the visual flow -- they are already drawn, in columns,
  -- inside the strip.
  --
  -- A footnote in a heading is left out of its copy, and so is a citation.
  -- The strip already holds both; kept here as well, pandoc would number the
  -- note a second time, with a mark in a heading nobody sees and a second
  -- copy of its text at the end. Under a note style citeproc makes a footnote
  -- of the citation too, so it would come out the same, and every footnote
  -- after it would move by one. The table of contents lists the heading
  -- without the citation. A link or a span in it loses its id in the copy:
  -- the strip keeps it now (#167), and one id may stand once on a page.
  local function drop_id(el)
    if el.identifier ~= "" then
      el.identifier = ""
      return el
    end
  end

  local function emit_toc_headings(blocks)
    for _, block in ipairs(blocks) do
      if block.t == "Header" then
        local heading = walk(pandoc.Header(block.level, block.content, block.attr), {
          Note = function() return {} end,
          Cite = function() return {} end,
          Link = drop_id,
          Span = drop_id,
        })
        table.insert(rendered,
          pandoc.Div({ heading }, pandoc.Attr("", { "vertext-toc-anchor" }, {})))
      elseif block.t == "Div" and block.content then
        emit_toc_headings(block.content)
      end
    end
  end

  -- A box is a Div an author drew and named with a class. Quarto's own
  -- machinery, which it still has to find and render after this pass (a
  -- callout, a tabset: anything carrying `__quarto_custom_type`), is not.
  local function is_box(block)
    if block.t ~= "Div" or #block.classes == 0 then return false end
    if is_quarto_chrome(block) or is_strip(block) then return false end
    if block.attributes["__quarto_custom_type"] then return false end
    for _, class in ipairs(block.classes) do
      if class:match("^vertext") then return false end
    end
    return true
  end

  -- A paragraph made of nothing but spans, two or more or one with a class:
  -- `<span class="crew-name">…</span> <span class="crew-role">…</span>`.
  local function is_span_row(block)
    if block.t ~= "Plain" and block.t ~= "Para" then return false end
    local spans, named = 0, false
    for _, inline in ipairs(block.content) do
      if inline.t == "Span" then
        spans = spans + 1
        if #inline.classes > 0 then named = true end
      elseif inline.t ~= "Space" and inline.t ~= "SoftBreak" and inline.t ~= "LineBreak" then
        return false
      end
    end
    return spans >= 2 or (spans == 1 and named)
  end

  -- A figure is set as the horizontal page sets it, between the columns, like
  -- code and a display formula: an image is a picture, not a run of slots,
  -- and laid out it was only its alternative text, twice over with its
  -- caption (#124). A figure is pandoc's `Figure`, a paragraph of nothing but
  -- images (pandoc 2's implicit figure among them), or Quarto's numbered
  -- float (`{#fig-a}`) when it holds an image.
  local function only_images(block)
    if block.t ~= "Para" and block.t ~= "Plain" then return false end
    local images = 0
    for _, inline in ipairs(block.content) do
      if inline.t == "Image" then
        images = images + 1
      elseif inline.t ~= "Space" and inline.t ~= "SoftBreak" and inline.t ~= "LineBreak" then
        return false
      end
    end
    return images > 0
  end

  local function is_figure(block)
    if block.t == "Figure" or only_images(block) then return true end
    if block.t ~= "Div" or block.attributes["__quarto_custom_type"] ~= "FloatRefTarget" then
      return false
    end
    local found = false
    walk(block, { Image = function() found = true end })
    return found
  end

  -- Quarto's callouts and tabsets reach this pass as Divs whose children are
  -- slots, and Quarto builds the frame, the title and the tabs from those
  -- slots after it. Poured into the strip, the frame and the tabs were gone
  -- and a tab's name followed its text (#124). So the node stays as it came,
  -- and only the slots that hold text are laid out: a callout's second slot
  -- (its first is the title), and every other slot of a tabset (content, then
  -- the tab's name). Titles and names stay as they are, set by the browser in
  -- the page's writing mode.
  local TEXT_SLOTS = {
    Callout = function(i) return i == 2 end,
    Tabset = function(i) return i % 2 == 1 end,
  }
  local function text_slots(block)
    if block.t ~= "Div" then return nil end
    return TEXT_SLOTS[block.attributes["__quarto_custom_type"] or ""]
  end

  -- Lays out a list of blocks into strips, keeping the boxes an author drew.
  --
  -- A Div that carries a class is a box on the page: a card, a panel, a note
  -- set apart. Before, its blocks were poured into the one strip with
  -- everything else, so the box and its class were gone and a hand-written
  -- card came out as a stretch of the running text. Now the Div stays, with
  -- its id, classes and attributes, and its own blocks are laid out inside it
  -- by this same walk. A page and its vertical copy then share one structure
  -- and one stylesheet, and differ only by the format that set them (#135).
  --
  -- `rendered` and `pending` are swapped for the box's own lists while its
  -- content is walked, so `flush` and `emit_toc_headings` write into the box.
  local lay_out
  function lay_out(blocks)
    local outer_rendered, outer_pending = rendered, pending
    rendered, pending = {}, {}
    for _, block in ipairs(blocks) do
      -- A RawBlock at this point is a strip `Div` already rendered; emitting it
      -- as-is keeps an author's explicit fences intact.
      if not is_strip(block) and not is_quarto_chrome(block)
          and (holds_raw_block(block) or is_code(block) or is_figure(block)) then
        -- Passed through, but NOT unstyled. The region it lands in is
        -- `writing-mode: vertical-rl`, so already-rendered HTML inherits it and a
        -- code listing comes out running down the page one character at a time.
        -- Code is horizontal in this layout by rule -- it is set as a wrapped
        -- horizontal block, not poured into vertical slots -- and passing the
        -- markup through untouched silently opted it out of that rule.
        flush()
        table.insert(rendered,
          pandoc.Div({ block }, pandoc.Attr("", { "vertext-raw" }, {})))
      elseif is_strip(block) or is_quarto_chrome(block) then
        flush()
        table.insert(rendered, block)
      elseif text_slots(block) then
        flush()
        local is_text, slots = text_slots(block), {}
        for i, slot in ipairs(block.content) do
          if is_text(i) and slot.t == "Div" then
            table.insert(slots, pandoc.Div(lay_out(slot.content), slot.attr))
          else
            table.insert(slots, slot)
          end
        end
        table.insert(rendered, pandoc.Div(slots, block.attr))
      elseif is_box(block) then
        flush()
        table.insert(rendered, pandoc.Div(lay_out(block.content), block.attr))
      elseif is_span_row(block) then
        -- A line of labelled spans (a name and a role, a row of tags) is a row
        -- of small boxes, not a sentence: run together into one strip, `協調`
        -- `治理` `調度` read as one word and the classes that set them apart are
        -- gone. Each span becomes its own box around its own strip, carrying
        -- its classes, and `vertext-inline` sets the boxes one after another
        -- down the column.
        flush()
        for _, inline in ipairs(block.content) do
          if inline.t == "Span" then
            local classes = { "vertext-inline" }
            for _, class in ipairs(inline.classes) do table.insert(classes, class) end
            table.insert(rendered, pandoc.Div(lay_out({ pandoc.Plain(inline.content) }),
              pandoc.Attr(inline.identifier, classes, inline.attributes)))
          end
        end
      else
        if block.t == "Header" or block.t == "Div" then
          -- Flush first so the anchor lands AFTER the strip carrying the text
          -- before it, keeping the reading order Pandoc will walk.
          --
          -- Except the title alone: an anchor is not seen, so nothing has to
          -- come between the title and the section after it, and the binary
          -- sets a heading by the body it heads. Flushed alone, a title has no
          -- body, and `2.3 構建系統——Cargo vs CMake / Bazel / Meson / Make`,
          -- more Latin than Han, stood horizontal over a vertical page. So the
          -- title waits and opens the first section's strip; that section's
          -- anchor lands before the title, a column or two early. A block that
          -- is seen still flushes the title alone before it.
          if #pending > 0 then flush() end
          emit_toc_headings({ block })
        end
        table.insert(pending, block)
      end
    end
    flush()
    local inner = rendered
    rendered, pending = outer_rendered, outer_pending
    return inner
  end

  rendered = lay_out(normalize_tags(doc.blocks))

  -- Only now, with a strip actually rendered, is it safe to make the page
  -- vertical. If the binary was missing every block passed through untouched,
  -- and the document must stay the plain horizontal page it already is.
  if stylesheet_added then
    local includes = doc.meta['header-includes'] or pandoc.MetaList({})
    if includes.t ~= 'MetaList' then
      includes = pandoc.MetaList({ includes })
    end
    local style = (page_mode or page_div_rendered)
      and page_style(progression) or document_style(progression)
    includes[#includes + 1] = pandoc.MetaBlocks({
      pandoc.RawBlock('html', column_chars_style() .. style .. SCROLL_SCRIPT .. NAV_TOGGLE) })
    doc.meta['header-includes'] = includes
  end

  doc.blocks = rendered
  doc.meta['vertext-rendered'] = true
  return doc
end

-- Meta must run before Div so page mode is known when strips render, and
-- Pandoc last so it prepends the title strip to the finished blocks.
return {
  { Meta = Meta },
  { Div = Div },
  { Pandoc = Pandoc },
}

//! The shared `Layout` → HTML renderer.
//!
//! Every HTML-producing host — the CLI today, `vertext-wasm` tomorrow — goes
//! through this crate, so the slot-to-class mapping and the mode protocol are
//! defined exactly once. The crate is `wasm32`-clean: no I/O, strings in,
//! strings out.

use vertext_core::{
    is_mongolian, layout_with_source_map, prefers_horizontal, HorizontalKind,
    Layout, LayoutConfig, Progression, Slot, SourceMap,
};

/// Reserved private-use markers that the Quarto filter inserts around a
/// segment so a single invocation can switch mid-stream between rule sets.
/// Source authors never type these, which is why they live in the Unicode
/// Private Use Area.
///
/// A marker means "everything after me is this kind of segment, until the
/// next marker". Structure that markdown expresses and a flat string cannot —
/// a heading is not a paragraph that happens to be short — has to cross the
/// boundary somehow, and this is the seam it crosses.
///
/// Wire protocol note: `extensions/vertext/vertext.lua` carries the same
/// codepoints as string literals. The `mode_markers_are_the_wire_protocol`
/// test pins the values so a drift on the Rust side cannot pass silently.
pub const MODE_CODE: char = '\u{E000}';
pub const MODE_PROSE: char = '\u{E001}';
/// Heading levels 1–6 occupy U+E002–U+E007.
pub const MODE_HEADING_BASE: u32 = 0xE002;
pub const MAX_HEADING_LEVEL: u8 = 6;
/// A table segment. Within it, cells are separated by [`CELL_SEP`] and rows by
/// [`ROW_SEP`]; a table is 2-D and the wire is a flat string, so the structure
/// needs separators rather than a mode alone.
pub const MODE_TABLE: char = '\u{E008}';
pub const CELL_SEP: char = '\u{E009}';
pub const ROW_SEP: char = '\u{E00A}';
/// One list item. Each item is its own segment: flattening a whole list into
/// a single blob welds the items together *and* mixes their scripts, so a
/// list of mostly-CJK items with Latin terms in them gets classified by the
/// aggregate rather than item by item.
pub const MODE_LIST: char = '\u{E00B}';
/// One item of a *numbered* list. Ordered items already carry their number in
/// the text, so they must not also be given a bullet; a marker of their own
/// is what lets the stylesheet tell them apart.
pub const MODE_LIST_ORDERED: char = '\u{E00C}';
/// Where one formula goes. Not a mode: it stands inside a segment, the way a
/// word does, and the layout sets it as one box that no line divides.
///
/// The formula itself never crosses the wire. The filter keeps it as the
/// document's own math node and puts it back where this character comes out,
/// so the page sets it with whatever math engine the document chose — MathJax,
/// KaTeX, MathML — and a formula in a vertical page is the same formula as in
/// a horizontal one. Sent as TeX instead, it would have to be typeset here or
/// arrive as text, and text is what it used to arrive as: `\pi_\theta` set one
/// character to a slot, with nothing on the page that could read it.
///
/// A footnote's mark and a citation go in one the same way: the filter keeps
/// the node, and pandoc writes the mark, or citeproc or Quarto's crossref the
/// citation, where this comes out. The name is for the first thing it held;
/// this side does not know what fills the box.
pub const MATH_SLOT: char = '\u{E00D}';
/// A display formula: a segment of its own, set as a horizontal block. Its
/// text is the [`MATH_SLOT`] the filter fills.
pub const MODE_MATH_DISPLAY: char = '\u{E00E}';
/// Where a range of the text the filter keeps opens: a link, an emphasis, a
/// span with classes (#167). Like a formula's place it stands inside a
/// segment and opens no mode, and the element itself never crosses the wire:
/// the filter keeps it and puts it back around what comes out between this
/// and its [`RANGE_CLOSE`]. The ranges nest as the document's inlines do.
///
/// A range is laid out by the slots it covers. One that begins or ends inside
/// a slot (part of a Latin word, of a bichig run) takes the whole slot, and
/// one that begins or ends inside a group of slots kept on one line takes the
/// whole group, so a word is never cut and a line edge is never lost.
pub const RANGE_OPEN: char = '\u{E00F}';
/// Where the innermost open range closes.
pub const RANGE_CLOSE: char = '\u{E010}';
/// Closes the innermost open range for now: the filter ends the element it
/// is building there and keeps it to open again at the next
/// [`RANGE_RESUME`]. The renderer writes it where a range runs on past an
/// element it cannot contain (the end of a column) or past the end of one it
/// is inside, so the page stays well formed; the filter never sends it.
pub const RANGE_SUSPEND: char = '\u{E011}';
/// Opens again the range last suspended, as a new piece of the same element.
pub const RANGE_RESUME: char = '\u{E012}';
/// One past the last reserved codepoint — exclusive, like every other Rust
/// upper bound. The filter strips `MODE_CODE ..RESERVED_END` from author
/// text; keep the two in step. `vertext.lua` expresses the same bound as
/// `MODE_CODE_POINT + RESERVED_COUNT`, and
/// `the_reserved_range_ends_where_the_filter_stops_stripping` pins them to
/// each other.
pub const RESERVED_END: u32 = 0xE013;

/// The marker introducing a heading of `level` (clamped to 1–6).
pub fn heading_marker(level: u8) -> char {
    let level = level.clamp(1, MAX_HEADING_LEVEL);
    char::from_u32(MODE_HEADING_BASE + u32::from(level) - 1).expect("heading marker in PUA")
}

/// Single source of truth for the Latin slot caps. The renderer publishes
/// them to CSS as custom properties on the root element, so the stylesheet
/// never hardcodes a width that could drift from the layout.
pub const PROSE_LATIN_CAP: usize = 12;
pub const CODE_LATIN_CAP: usize = 24;

pub fn prose_config(progression: Progression) -> LayoutConfig {
    LayoutConfig {
        max_latin_word_width: PROSE_LATIN_CAP,
        preserve_spaces: false,
        progression,
    }
}

pub fn code_config(progression: Progression) -> LayoutConfig {
    LayoutConfig {
        max_latin_word_width: CODE_LATIN_CAP,
        preserve_spaces: true,
        progression,
    }
}

pub fn escape(text: &str) -> String {
    text.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

fn advance_keyword(progression: Progression) -> &'static str {
    match progression {
        Progression::RightToLeft => "left",
        Progression::LeftToRight => "right",
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Mode {
    Prose,
    Code,
    Heading(u8),
    Table,
    ListItem { ordered: bool },
    MathDisplay,
}

impl Mode {
    fn from_marker(ch: char) -> Option<Mode> {
        if ch == MODE_CODE {
            return Some(Mode::Code);
        }
        if ch == MODE_MATH_DISPLAY {
            return Some(Mode::MathDisplay);
        }
        if ch == MODE_PROSE {
            return Some(Mode::Prose);
        }
        if ch == MODE_TABLE {
            return Some(Mode::Table);
        }
        if ch == MODE_LIST {
            return Some(Mode::ListItem { ordered: false });
        }
        if ch == MODE_LIST_ORDERED {
            return Some(Mode::ListItem { ordered: true });
        }
        let offset = (ch as u32).checked_sub(MODE_HEADING_BASE)?;
        (offset < u32::from(MAX_HEADING_LEVEL)).then(|| Mode::Heading(offset as u8 + 1))
    }

    fn config(self, progression: Progression) -> LayoutConfig {
        match self {
            // A heading is prose that happens to be short and loud. It gets
            // the prose rule set; only its presentation differs.
            Mode::Prose | Mode::Heading(_) | Mode::Table | Mode::ListItem { .. }
            | Mode::MathDisplay => prose_config(progression),
            Mode::Code => code_config(progression),
        }
    }

    fn column_class(self) -> String {
        match self {
            // A display formula is never a column (`block` sets it as its own
            // horizontal block); prose is the class it would fall back to.
            Mode::Prose | Mode::Table | Mode::MathDisplay => "vertext-column vertext-column-prose".to_string(),
            Mode::ListItem { ordered } => {
                let kind = if ordered { "vertext-column-list-ordered" } else { "vertext-column-list-bullet" };
                format!("vertext-column vertext-column-prose vertext-column-list {kind}")
            }
            Mode::Code => "vertext-column vertext-column-code".to_string(),
            Mode::Heading(level) => format!(
                "vertext-column vertext-column-prose vertext-column-heading vertext-column-h{level}"
            ),
        }
    }

    /// Which way this segment is set.
    ///
    /// Code is always horizontal — program source has a left-to-right reading
    /// order built into its own syntax, and Japanese and Chinese technical
    /// publishing has set code horizontally inside vertical books for decades.
    /// Prose is decided by which script carries the line. Headings follow the
    /// body so a section title never sits at odds with the section.
    fn block(self, text: &str) -> BlockKind {
        match self {
            Mode::Table => BlockKind::Table,
            Mode::MathDisplay => BlockKind::MathDisplay,
            Mode::Code => BlockKind::Horizontal(HorizontalKind::Code),
            Mode::Prose | Mode::Heading(_) | Mode::ListItem { .. } => {
                if prefers_horizontal(&without_ranges(text)) {
                    BlockKind::Horizontal(HorizontalKind::Prose)
                } else {
                    BlockKind::Vertical
                }
            }
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum BlockKind {
    Vertical,
    Horizontal(HorizontalKind),
    Table,
    /// A display formula, set horizontally like code and for the same reason:
    /// a formula has a left-to-right reading order of its own, and a math
    /// engine lays it out in one.
    MathDisplay,
}

#[derive(Clone, Copy, Debug)]
pub struct RenderOptions {
    /// Lay the entire input out under the code rule set, ignore the mode
    /// markers, and put `vertext-code` on the root.
    pub whole_strip_code: bool,
    /// Put `vertext-page` on the root. The stylesheet keys full-page vertical
    /// flow (native `writing-mode` on the surrounding page) off this class.
    pub page: bool,
    /// Which way columns advance. A property of the document's script, and
    /// the one thing an engine must never hardcode: every renderer that fixes
    /// this to right-to-left has decided permanently which literatures it can
    /// carry. Declared by the author, because it cannot be inferred — a
    /// Chinese document teaching Mongolian and a Mongolian document teaching
    /// Chinese contain the same scripts and want opposite answers.
    pub progression: Progression,
}

impl Default for RenderOptions {
    fn default() -> Self {
        Self {
            whole_strip_code: false,
            page: false,
            // CJK is the bulk of vertical text on the web; Mongolian
            // documents declare. Neither is privileged in the model.
            progression: Progression::RightToLeft,
        }
    }
}

/// Renders one `.vertext` strip to HTML.
///
/// Without [`RenderOptions::whole_strip_code`] the input is split at the
/// reserved markers into prose/code segments, each laid out under its own
/// rule set.
pub fn render_document(input: &str, options: RenderOptions) -> String {
    let mut segments: Vec<(Mode, String)> = Vec::new();
    if options.whole_strip_code {
        segments.push((Mode::Code, input.to_owned()));
    } else {
        let mut current = (Mode::Prose, String::new());
        for ch in input.chars() {
            match Mode::from_marker(ch) {
                // A marker at the very start has nothing to close, so it
                // retargets the open segment instead of emitting an empty one.
                Some(mode) if current.1.is_empty() && segments.is_empty() => {
                    current = (mode, String::new());
                }
                Some(mode) => {
                    segments.push(std::mem::replace(&mut current, (mode, String::new())));
                }
                None => current.1.push(ch),
            }
        }
        if !current.1.is_empty() || segments.is_empty() {
            segments.push(current);
        }
        segments = split_paragraphs_by_way(segments);
    }

    let mut root_class = String::from("vertext");
    if options.whole_strip_code {
        root_class.push_str(" vertext-code");
    }
    if options.page {
        root_class.push_str(" vertext-page");
    }
    let advance = advance_keyword(options.progression);
    let mut html = format!(
        "<div class=\"{root_class}\" data-column-advance=\"{advance}\" \
         style=\"--vertext-latin-cap-prose:{PROSE_LATIN_CAP}ch;\
         --vertext-latin-cap-code:{CODE_LATIN_CAP}ch\">"
    );

    let kinds = block_kinds(&segments, options.whole_strip_code);
    let mut emitted_any = false;
    let mut in_stack = false;
    let last_index = segments.len().saturating_sub(1);
    for (index, ((mode, segment_text), kind)) in segments.into_iter().zip(kinds).enumerate() {
        let trimmed = segment_text.trim_end_matches(['\n', '\r']);
        // Counted, not merely detected: the LAST segment's first trailing
        // newline is the file's line terminator, and every later one is the
        // author's. Counting '\n' inside the trimmed run keeps CRLF input
        // answering the same as LF.
        let trailing_newlines = segment_text[trimmed.len()..].matches('\n').count();
        // A wholly blank segment carries nothing and must stay transparent.
        // The separator newline between a heading and the fenced block under
        // it produces one, and treating it as content made it a vertical block
        // that split the two apart — the heading ended one horizontal stack
        // and its own code block started another.
        if trimmed.is_empty() {
            continue;
        }
        emitted_any = true;
        let Some(block) = kind else { continue };

        // Consecutive horizontal blocks stack vertically instead of each
        // claiming its own slot beside the columns. Without this a one-word
        // English heading takes a full column's width and leaves the height of
        // the page empty beneath it, with its own paragraph stranded in the
        // next slot over. Stacked, the heading sits on top and its text runs
        // underneath — which is how a heading and its paragraph relate.
        //
        // Tables join the stack for the same reason: a table's caption line
        // belongs above it and its commentary below, not beside it. A table
        // that happens to sit among vertical columns simply ends up alone in
        // its stack, which lays out exactly as it did before.
        let horizontal = matches!(block,
                                  BlockKind::Horizontal(_) | BlockKind::Table | BlockKind::MathDisplay);
        if horizontal && !in_stack {
            html.push_str("<div class=\"vertext-hstack\">");
            in_stack = true;
        } else if !horizontal && in_stack {
            html.push_str("</div>");
            in_stack = false;
        }

        match block {
            BlockKind::Table => render_table(&mut html, trimmed, options.progression),
            BlockKind::MathDisplay => html.push_str(&format!(
                "<div class=\"vertext-horizontal vertext-horizontal-math\">{}</div>",
                escape(trimmed))),
            BlockKind::Horizontal(kind) => render_horizontal(&mut html, trimmed, kind, mode),
            BlockKind::Vertical => {
                // Code reads no marks: the filter sends none in it, and one an
                // author typed there is text, as `strip_layout` sets it.
                let (text, mut ranges) = if mode == Mode::Code {
                    (trimmed.to_owned(), Ranges::take("").1)
                } else {
                    Ranges::take(trimmed)
                };
                let (layout, map) = layout_with_source_map(&text, &mode.config(options.progression));
                let column_class = mode.column_class();
                for (index, column) in layout.columns.iter().enumerate() {
                    html.push_str(&format!("<div class=\"{column_class}\">"));
                    ranges.resume(&mut html);
                    render_slots(&mut html, &column.slots, mode != Mode::Code,
                                 &mut ranges, &|i| slot_bytes(&map, index, i));
                    ranges.suspend(&mut html, next_text(&layout, &map, index));
                    html.push_str("</div>");
                }
                ranges.finish(&mut html);
                // Preserve a blank column for a paragraph break that ends the
                // segment (source newline immediately before a mode toggle).
                //
                // Except at the end of the input, where the last newline is the
                // file's terminator and not a break the author typed. Every
                // document ends with one, so counting it put a blank column at
                // the foot of every strip -- six of them on one real page,
                // each holding open a column's width of nothing. A blank line
                // deliberately left at the end still reads as a break: it is
                // the SECOND trailing newline that carries the intent.
                let ends_the_input = index == last_index;
                let author_broke = if ends_the_input {
                    trailing_newlines > 1
                } else {
                    trailing_newlines > 0
                };
                if author_broke && !layout.columns.is_empty() {
                    html.push_str(&format!("<div class=\"{column_class}\"></div>"));
                }
            }
        }
    }
    if in_stack {
        html.push_str("</div>");
    }
    if !emitted_any {
        // Empty input must still produce a well-formed empty strip.
        html.push_str("<div class=\"vertext-column vertext-column-prose\"></div>");
    }
    html.push_str("</div>\n");
    html
}

/// Cut a prose segment where its paragraphs disagree about which way to go.
///
/// The filter joins the paragraphs between two markers with newlines, so they
/// arrive as one segment, and a segment is set one way. Each paragraph is
/// decided on its own here, and a run of paragraphs that agree stays one
/// segment, so a strip whose paragraphs all go the same way is rendered
/// exactly as before. A blank line stays with the paragraph before it. Each
/// piece but the last keeps the newline that ended it, as a segment closed by
/// a marker does.
fn split_paragraphs_by_way(segments: Vec<(Mode, String)>) -> Vec<(Mode, String)> {
    let mut out = Vec::with_capacity(segments.len());
    for (mode, text) in segments {
        if mode != Mode::Prose {
            out.push((mode, text));
            continue;
        }
        let mut pieces: Vec<(Option<bool>, String)> = Vec::new();
        for line in text.split_inclusive('\n') {
            let paragraph = line.trim_end_matches(['\n', '\r']);
            let way = (!paragraph.trim().is_empty())
                .then(|| prefers_horizontal(&without_ranges(paragraph)));
            match pieces.last_mut() {
                Some((last, piece)) if way.is_none() || *last == way || last.is_none() => {
                    if last.is_none() {
                        *last = way;
                    }
                    piece.push_str(line);
                }
                _ => pieces.push((way, line.to_owned())),
            }
        }
        if pieces.is_empty() {
            out.push((mode, text));
        }
        out.extend(pieces.into_iter().map(|(_, piece)| (mode, piece)));
    }
    out
}

/// Which way each segment is set; `None` for a blank one.
///
/// `.vertext-code` is the author declaring "set this vertically as code" —
/// the showcase case. A fenced block inside ordinary prose is the opposite
/// instruction and goes horizontal. Same content, and the difference is what
/// the author asked for, never what we guessed.
///
/// A heading goes horizontal only when its own text and the body it heads
/// both would, so a section title never sits at odds with its section. Its
/// own script alone was the wrong measure: `2.3 構建系統——Cargo vs CMake /
/// Bazel / Meson / Make` carries more Latin than Han and stood horizontal
/// over a vertical page. Its body alone is wrong the other way: a heading
/// `解答` over a first paragraph of `x`, `+INFINITY` and `-1.0` would turn.
/// The body is the first paragraph or list item after the heading, past
/// other headings, code, tables and formulas. Where nothing follows, which
/// happens where a block the filter passes through whole ends the strip, the
/// strip's paragraphs and list items together stand for the page; with none
/// at all, the heading's own text decides.
fn block_kinds(segments: &[(Mode, String)], whole_strip_code: bool) -> Vec<Option<BlockKind>> {
    let trimmed = |index: usize| segments[index].1.trim_end_matches(['\n', '\r']);
    let own: Vec<Option<BlockKind>> = (0..segments.len())
        .map(|index| {
            if trimmed(index).is_empty() {
                None
            } else if whole_strip_code {
                Some(BlockKind::Vertical)
            } else {
                Some(segments[index].0.block(trimmed(index)))
            }
        })
        .collect();
    let is_body = |index: &usize| {
        matches!(segments[*index].0, Mode::Prose | Mode::ListItem { .. }) && own[*index].is_some()
    };
    let strip_body = || {
        let text: Vec<&str> = (0..segments.len()).filter(is_body).map(trimmed).collect();
        (!text.is_empty()).then(|| prefers_horizontal(&without_ranges(&text.join("\n"))))
    };
    (0..segments.len())
        .map(|index| match (segments[index].0, own[index]) {
            (Mode::Heading(_), Some(BlockKind::Horizontal(_))) if !whole_strip_code => {
                let body_horizontal = match (index + 1..segments.len()).find(is_body) {
                    Some(at) => own[at] != Some(BlockKind::Vertical),
                    None => strip_body().unwrap_or(true),
                };
                if body_horizontal { own[index] } else { Some(BlockKind::Vertical) }
            }
            _ => own[index],
        })
        .collect()
}

/// A horizontal block: an orthogonal island in the vertical flow.
///
/// The wrap measure is published as a custom property rather than baked into
/// the stylesheet, for the same reason the Latin caps are — one source, no
/// drift. Line breaking is left to the browser, which has the font metrics.
/// Wrap each Mongolian run in a span the stylesheet can reach, escaping as it
/// goes.
///
/// A horizontal block does not go through slot layout — its text is passed
/// through whole — so the runs inside it carry no class, and the stylesheet's
/// Mongolian `font-family` lives on `.vertext-mongolian`, which only the
/// vertical path emits. The result was measured in a real browser: bichig in a
/// Latin-majority line renders in whatever face the browser falls back to, and
/// with `init`/`medi`/`fina` switched off it does not change at all — nothing
/// was joining it.
///
/// The class is a *different* one on purpose. `.vertext-mongolian` also
/// declares `display: inline-block` and `writing-mode: vertical-lr`; reusing it
/// here would stand the run upright inside a horizontal line, trading a font
/// defect for a layout one. This one carries the face and nothing else.
///
/// U+202F is taken into the run when Mongolian holds it on both sides, for the
/// same reason the layout keeps it inside `Slot::MongolianRun`: it is the joint
/// of a suffix, and a font that receives it split receives two words.
fn mark_mongolian_runs(text: &str) -> String {
    // The ranges' marks (#167) are not text: a run is found in the text
    // without them, as a column finds it, so a mark in a word neither ends
    // the run nor keeps a U+202F joint out of it. A range that covers part of
    // a run takes the whole run, as in a column: a tag inside the word would
    // cut the span, and a joint left outside it falls into the body's face.
    // Everywhere else the marks stay where they stand, one character at a
    // time.
    let (clean, mut ranges) = Ranges::take(text);
    let chars: Vec<(usize, char)> = clean.char_indices().collect();
    let end = |index: usize| chars.get(index).map(|&(at, _)| at).unwrap_or(clean.len());
    let in_run = |index: usize| -> bool {
        let ch = chars[index].1;
        if is_mongolian(ch) {
            return true;
        }
        if ch != '\u{202F}' {
            return false;
        }
        let before = index.checked_sub(1).map(|i| is_mongolian(chars[i].1)).unwrap_or(false);
        let after = chars.get(index + 1).map(|&(_, c)| is_mongolian(c)).unwrap_or(false);
        before && after
    };

    let mut html = String::with_capacity(text.len());
    let mut index = 0;
    while index < chars.len() {
        let start = index;
        if in_run(index) {
            while index < chars.len() && in_run(index) {
                index += 1;
            }
            let (from, to) = (end(start), end(index));
            ranges.before(&mut html, from, to, true);
            html.push_str("<span class=\"vertext-mongolian-inline\">");
            ranges.write_slot(&mut html, &clean[from..to], from, to, true);
            html.push_str("</span>");
            ranges.after(&mut html, to);
        } else {
            index += 1;
            let (from, to) = (end(start), end(index));
            ranges.before(&mut html, from, to, false);
            ranges.write_slot(&mut html, &clean[from..to], from, to, false);
            ranges.after(&mut html, to);
        }
    }
    ranges.finish(&mut html);
    html
}

fn render_horizontal(html: &mut String, text: &str, kind: HorizontalKind, mode: Mode) {
    let (kind_class, wrap) = match kind {
        HorizontalKind::Prose => ("vertext-horizontal-prose", kind.default_wrap()),
        HorizontalKind::Code => ("vertext-horizontal-code", kind.default_wrap()),
    };
    let heading_class = match mode {
        Mode::Heading(level) => format!(" vertext-horizontal-heading vertext-horizontal-h{level}"),
        Mode::ListItem { ordered } => {
            let kind = if ordered { " vertext-horizontal-list-ordered" } else { " vertext-horizontal-list-bullet" };
            format!(" vertext-horizontal-list{kind}")
        }
        _ => String::new(),
    };
    let tag = if matches!(kind, HorizontalKind::Code) { "pre" } else { "div" };
    // Prose only. Code keeps its monospace face deliberately, and a span that
    // changed the family mid-line would break the column alignment that is the
    // whole point of setting code in monospace. Bichig inside a code block is
    // therefore still unstyled; it is rare, and trading one visible defect for
    // another silently is how this one got here.
    let body = match kind {
        HorizontalKind::Prose => mark_mongolian_runs(text),
        HorizontalKind::Code => escape(text),
    };
    html.push_str(&format!(
        "<div class=\"vertext-horizontal {kind_class}{heading_class}\" \
         style=\"--vertext-wrap:{wrap}ch\"><{tag}>{body}</{tag}></div>"
    ));
}

/// A table. Rows are separated by [`ROW_SEP`] and cells by [`CELL_SEP`].
///
/// Vertical text is the one place a table's structure falls out for free: a
/// row set as a column reads top-to-bottom as one entry, and successive rows
/// advance the way the surrounding text does. A markup `<table>` under
/// `writing-mode: vertical-rl` does exactly that transposition natively, so
/// the row stays a `<tr>` and the browser places it — no transposing here,
/// which keeps the markup honest for screen readers and for `display: block`
/// fallbacks.
///
/// Cell contents go through the ordinary slot layout, so a Mongolian cell
/// keeps its joined run and a Latin cell keeps its word slots. Cells do not
/// hyphenate: the column width is the constraint, and a romanization broken
/// across a hard hyphen is unreadable as a citation form.
fn render_table(html: &mut String, text: &str, progression: Progression) {
    let config = LayoutConfig { max_latin_word_width: usize::MAX, ..prose_config(progression) };
    html.push_str("<table class=\"vertext-table\">");
    for (index, row) in text.split(ROW_SEP).enumerate() {
        if row.is_empty() {
            continue;
        }
        let header = index == 0;
        let cell_tag = if header { "th" } else { "td" };
        html.push_str(if header {
            "<thead><tr class=\"vertext-row vertext-row-header\">"
        } else {
            "<tr class=\"vertext-row\">"
        });
        for cell in row.split(CELL_SEP) {
            html.push_str(&format!("<{cell_tag} class=\"vertext-cell\">"));
            let (text, mut ranges) = Ranges::take(cell);
            let (layout, map) = layout_with_source_map(&text, &config);
            for (index, column) in layout.columns.iter().enumerate() {
                html.push_str("<div class=\"vertext-column vertext-column-cell\">");
                ranges.resume(html);
                // A cell never wraps, so there is no line edge to keep.
                render_slots(html, &column.slots, false, &mut ranges,
                             &|i| slot_bytes(&map, index, i));
                ranges.suspend(html, next_text(&layout, &map, index));
                html.push_str("</div>");
            }
            ranges.finish(html);
            html.push_str(&format!("</{cell_tag}>"));
        }
        html.push_str(if header { "</tr></thead><tbody>" } else { "</tr>" });
    }
    html.push_str("</tbody></table>");
}

/// The name of a slot's kind: the suffix of its class on the page
/// (`vertext-upright`), and the kind a host that draws its own slots reads.
/// One table, so such a host classifies every slot exactly as the page does.
pub fn slot_kind(slot: &Slot) -> &'static str {
    match slot {
        // The layout reads the placeholder as one neutral character, which is
        // what it should do: one character is one slot, and a slot is never
        // divided. Only its name differs, and on the page that name is the box
        // the formula goes into.
        Slot::Neutral(s) if is_math_slot(s) => "math",
        Slot::Upright(_) => "upright",
        Slot::LatinWord(_) => "latin",
        Slot::MongolianRun(_) => "mongolian",
        Slot::Space(_) => "space",
        // A curly quote is a mark with a vertical form like the others, and the
        // layout treats it as one. Only the page needs it named apart: its
        // vertical form has to be asked of the face, which `vform` leaves to
        // the browser, and browsers answer differently (see `is_curly_quote`).
        Slot::VerticalPunctuation(s) if is_curly_quote(s) => "quote",
        // The character is emitted exactly as the author wrote it. The
        // vertical appearance is the stylesheet's job — see the note on
        // `Slot::VerticalPunctuation`.
        Slot::VerticalPunctuation(_) => "vform",
        Slot::CornerPunctuation(_) => "corner",
        Slot::Neutral(_) => "neutral",
        Slot::Combined(_) => "combine",
    }
}

fn is_math_slot(text: &str) -> bool {
    let mut chars = text.chars();
    chars.next() == Some(MATH_SLOT) && chars.next().is_none()
}

/// `‘ ’ “ ”`, which the stylesheet stands upright so the face's vertical form
/// is drawn in every browser.
///
/// Every other mark with a vertical form is left to `text-orientation: mixed`,
/// which takes the face's form where Unicode says the mark has one and turns
/// the mark where it says it does not. Unicode said the curly quotes turned
/// until 17.0, which made them Tr, the face's form, like `「` and `（`.
/// Chrome 152 draws the face's form; Firefox 140 and Chromium 141 still turn
/// them on their side, so a Mainland face's corner brackets came out as
/// commas lying down.
fn is_curly_quote(text: &str) -> bool {
    matches!(text, "‘" | "’" | "“" | "”")
}

/// Emits a column's slots, one span each, in order.
///
/// A Latin word, a number and a Mongolian run are each one box on the page,
/// and a line may break on either side of a box wherever it falls: the
/// browser's line-start and line-end rules (CLReq 6.1.1) look at the
/// characters beside a mark, and a box is not one. So in prose (`keep_edges`)
/// a box goes into one `vertext-nobreak` span with the opening mark right
/// before it and the marks right after it that may not begin a line, and that
/// span does not wrap (`keep_together` says how many it takes). Connector
/// marks, interpuncts and solidi may not begin a line either, and the browser
/// lets most of them even beside Han, so the slot one follows is held to it
/// the same way (`joins`). Only the breaks
/// change: the slots, their order and their text are what they were, and a
/// slot span's parent is its column or such a span. In code no line edge is
/// kept, as the marks there are code.
///
/// The marks of `ranges` go between the slots, `bytes` giving each slot's
/// place in the text they were taken from. A group's marks go outside it.
fn render_slots(html: &mut String, slots: &[Slot], keep_edges: bool, ranges: &mut Ranges,
                bytes: &dyn Fn(usize) -> (usize, usize)) {
    let mut i = 0;
    while i < slots.len() {
        let (start, end) = if keep_edges { keep_together(slots, i) } else { (i, i + 1) };
        let grouped = end - start > 1;
        let (first, last) = (bytes(start).0, bytes(end - 1).1);
        let base = if grouped {
            ranges.before_group(html, first, last);
            ranges.enter_group(html, first, last, "<span class=\"vertext-nobreak\">")
        } else {
            0
        };
        for (k, slot) in slots[start..end].iter().enumerate() {
            let (from, to) = bytes(start + k);
            // A bichig run joins its letters across any element inside it in
            // one browser and not in another (Firefox 140 breaks the word at
            // a `<strong>`), so a range is never cut into one: it takes the run.
            let whole = matches!(slot, Slot::MongolianRun(_));
            ranges.before(html, from, to, whole);
            // Whitespace is emitted as the character the author typed, never a
            // stand-in glyph. Code indentation is made visible by the
            // stylesheet instead — a background, not a substitution, so the
            // text a reader copies is the text a writer wrote.
            html.push_str(&format!("<span class=\"vertext-{}\">", slot_kind(slot)));
            ranges.write_slot(html, slot.text(), from, to, whole);
            html.push_str("</span>");
            ranges.after(html, to);
        }
        if grouped {
            ranges.leave_group(html, base, last, "</span>");
        }
        i = end;
    }
}

/// The bytes of slot `index` of `column` in the text `map` maps.
fn slot_bytes(map: &SourceMap, column: usize, index: usize) -> (usize, usize) {
    map.slot(column, index).map(|s| (s.range.start, s.range.end)).unwrap_or((0, 0))
}

/// Where the text of the first column after `column` that has any starts,
/// or the end of everything.
fn next_text(layout: &Layout, map: &SourceMap, column: usize) -> usize {
    (column + 1..layout.columns.len())
        .find(|&c| !layout.columns[c].slots.is_empty())
        .map(|c| slot_bytes(map, c, 0).0)
        .unwrap_or(usize::MAX)
}

/// `text` without the marks of its ranges, for the decisions that read the
/// text alone: which way it goes.
fn without_ranges(text: &str) -> std::borrow::Cow<'_, str> {
    if text.contains([RANGE_OPEN, RANGE_CLOSE, RANGE_SUSPEND, RANGE_RESUME]) {
        text.chars().filter(|c| !matches!(*c, RANGE_OPEN | RANGE_CLOSE | RANGE_SUSPEND
                                              | RANGE_RESUME)).collect::<String>().into()
    } else {
        text.into()
    }
}

/// The ranges of one segment or cell (#167): where each opens and closes in
/// the text with the marks taken out, and which are open as the slots are
/// written. It writes the marks back between the slots so that each element
/// the filter rebuilds from them is well formed: a range that must end while
/// one opened inside it is still open suspends that one first and resumes
/// it after, and a range open at the end of a column is suspended there and
/// resumed in the next. With no ranges it writes nothing at all.
struct Ranges {
    /// Byte offset in the text without marks, whether it opens, which range.
    events: Vec<(usize, bool, usize)>,
    /// Where each range opens and closes, by range.
    spans: Vec<(usize, usize)>,
    done: Vec<bool>,
    /// The ranges open now, innermost last.
    open: Vec<usize>,
    /// The ranges suspended at the end of the last column, innermost last.
    suspended: Vec<usize>,
}

impl Ranges {
    fn take(text: &str) -> (String, Ranges) {
        let mut clean = String::with_capacity(text.len());
        let (mut events, mut stack, mut next) = (Vec::new(), Vec::new(), 0);
        for ch in text.chars() {
            match ch {
                RANGE_OPEN => {
                    events.push((clean.len(), true, next));
                    stack.push(next);
                    next += 1;
                }
                RANGE_CLOSE => {
                    if let Some(id) = stack.pop() {
                        events.push((clean.len(), false, id));
                    }
                }
                RANGE_SUSPEND | RANGE_RESUME => {}
                _ => clean.push(ch),
            }
        }
        while let Some(id) = stack.pop() {
            events.push((clean.len(), false, id));
        }
        let done = vec![false; events.len()];
        let mut spans = vec![(0, 0); next];
        for &(at, opens, id) in &events {
            if opens { spans[id].0 = at } else { spans[id].1 = at }
        }
        (clean, Ranges { events, spans, done, open: Vec::new(), suspended: Vec::new() })
    }

    fn apply(&mut self, html: &mut String, k: usize) {
        self.done[k] = true;
        let (_, opens, id) = self.events[k];
        if opens {
            #[cfg(test)]
            tests::OPENED.with(|o| o.borrow_mut().push(id));
            html.push(RANGE_OPEN);
            self.open.push(id);
            return;
        }
        let Some(at) = self.open.iter().rposition(|&o| o == id) else { return };
        let inside = self.open.split_off(at + 1);
        inside.iter().for_each(|_| html.push(RANGE_SUSPEND));
        self.open.pop();
        html.push(RANGE_CLOSE);
        inside.iter().for_each(|_| html.push(RANGE_RESUME));
        self.open.extend(inside);
    }

    /// Where range `id` opens and closes.
    fn span(&self, id: usize) -> (usize, usize) {
        self.spans[id]
    }

    /// Before a group of slots kept on one line, `first..last` of the text:
    /// every mark before it, every range that opens and closes at its start,
    /// every other close there, and every range that opens at its start and
    /// runs past it, which then contains the group. A range that opens at its
    /// start and closes inside it waits for its slot, with every mark after
    /// it at the start.
    fn before_group(&mut self, html: &mut String, first: usize, last: usize) {
        for k in 0..self.events.len() {
            let (at, opens, id) = self.events[k];
            if self.done[k] {
                continue;
            }
            if at > first {
                break;
            }
            let close = self.span(id).1;
            if at == first && opens && first < close && close < last {
                // It waits for its slot, and so does everything after it
                // here: that opened inside it, and comes back after it.
                break;
            }
            self.apply(html, k);
        }
    }

    /// Whether range `id` opens and closes within the slot at `from..to`
    /// without covering it whole: its marks then go into the slot's text.
    /// Not when a range opened after it in the source opens in the slot too
    /// and runs on past it: that one's mark goes before the slot, and the
    /// filter takes the ranges in the order their opening marks come back,
    /// so this one goes before the slot as well, first.
    fn within(&self, id: usize, from: usize, to: usize, whole: bool) -> bool {
        let fits = |(open, close): (usize, usize)| {
            !whole && from <= open && close <= to && open < to && (from < open || close < to)
        };
        fits(self.span(id))
            && !self.spans[id + 1..].iter()
                .take_while(|&&(later, _)| later < to)
                .any(|&span| !fits(span))
    }

    /// Before the slot at `from..to`: every mark at or before its start, and
    /// every range that opens inside it and runs on past it, which then
    /// covers it whole. Ranges within the slot wait for `write_slot`.
    fn before(&mut self, html: &mut String, from: usize, to: usize, whole: bool) {
        for k in 0..self.events.len() {
            let (at, opens, id) = self.events[k];
            if self.done[k] || self.within(id, from, to, whole) {
                continue;
            }
            if at >= to || (at > from && !opens) {
                if at >= to {
                    break;
                }
                continue;
            }
            self.apply(html, k);
        }
    }

    /// The slot's text, with the marks of the ranges within it where they
    /// stand. The text is the source's bytes `from..to`, and a hyphen the
    /// layout inserted after them.
    fn write_slot(&mut self, html: &mut String, text: &str, from: usize, to: usize, whole: bool) {
        let mut written = 0;
        for k in 0..self.events.len() {
            let (at, _, id) = self.events[k];
            if self.done[k] || !self.within(id, from, to, whole) {
                continue;
            }
            let cut = (at - from).min(text.len());
            if !text.is_char_boundary(cut) || cut < written {
                continue;
            }
            html.push_str(&escape(&text[written..cut]));
            written = cut;
            self.apply(html, k);
        }
        html.push_str(&escape(&text[written..]));
    }

    /// After the slot that ends at `to`: every range that closes inside it.
    fn after(&mut self, html: &mut String, to: usize) {
        for k in 0..self.events.len() {
            if self.done[k] {
                continue;
            }
            if self.events[k].0 >= to {
                break;
            }
            self.apply(html, k);
        }
    }

    /// Opens a group of slots kept on one line, `first..last` of the text,
    /// with `tag`. A range open now that closes inside the group is
    /// suspended before the tag and resumed after it, so it closes inside
    /// the group, in a piece of its own; a range that runs past the group
    /// contains it. Returns how many ranges are open in the group from
    /// outside it.
    fn enter_group(&mut self, html: &mut String, first: usize, last: usize, tag: &str) -> usize {
        let closes_inside = |r: &Ranges, id: usize| {
            let close = r.span(id).1;
            first < close && close < last
        };
        let from = self.open.iter().position(|&id| closes_inside(self, id))
            .unwrap_or(self.open.len());
        let inside = self.open.split_off(from);
        inside.iter().for_each(|_| html.push(RANGE_SUSPEND));
        html.push_str(tag);
        inside.iter().for_each(|_| html.push(RANGE_RESUME));
        self.open.extend(inside);
        from
    }

    /// Closes the group `enter_group` opened with `tag`, which ends at `last`
    /// of the text. A range opened in the group that closes at its end closes
    /// in it, after the empty ranges it holds there; one still open is
    /// suspended before the tag and resumed after it.
    fn leave_group(&mut self, html: &mut String, base: usize, last: usize, tag: &str) {
        while let Some(&id) = self.open[base.min(self.open.len())..].last() {
            let ends = |&(at, opens, of): &(usize, bool, usize)| !opens && of == id && at == last;
            let Some(k) = self.events.iter().position(ends) else { break };
            for j in 0..k {
                let (at, _, of) = self.events[j];
                if at == last && !self.done[j] && self.span(of) == (last, last) {
                    self.apply(html, j);
                }
            }
            self.apply(html, k);
        }
        let inside = self.open.split_off(base.min(self.open.len()));
        inside.iter().for_each(|_| html.push(RANGE_SUSPEND));
        html.push_str(tag);
        inside.iter().for_each(|_| html.push(RANGE_RESUME));
        self.open.extend(inside);
    }

    /// At the end of a column: every range that closes before `upto`, where
    /// the next column's text starts, then every range still open,
    /// suspended, innermost first.
    fn suspend(&mut self, html: &mut String, upto: usize) {
        for k in 0..self.events.len() {
            let (at, opens, _) = self.events[k];
            if self.done[k] || opens {
                if !self.done[k] && opens && at < upto {
                    break;
                }
                continue;
            }
            if at >= upto {
                break;
            }
            self.apply(html, k);
        }
        self.open.iter().for_each(|_| html.push(RANGE_SUSPEND));
        self.suspended = std::mem::take(&mut self.open);
    }

    /// At the start of a column: the ranges the last one suspended, opened
    /// again, outermost first.
    fn resume(&mut self, html: &mut String) {
        self.suspended.iter().for_each(|_| html.push(RANGE_RESUME));
        // On top of any still open: a horizontal paragraph suspends nothing.
        let suspended = std::mem::take(&mut self.suspended);
        self.open.extend(suspended);
    }

    /// After the last column: any range still open, opened and closed, so
    /// that every range the filter sent comes back once.
    fn finish(&mut self, html: &mut String) {
        self.resume(html);
        for k in 0..self.events.len() {
            if !self.done[k] {
                self.apply(html, k);
            }
        }
        while self.open.pop().is_some() {
            html.push(RANGE_CLOSE);
        }
    }
}

/// The slots from `i` on that must share a line: `i..i + 1` unless the slot
/// at `i` is a box, or an opening mark right before one; then that mark, the
/// box, and the marks after it that may not begin a line. Or unless the slot
/// after `i` is a connector mark, an interpunct or a solidus: the browser lets
/// those begin a line beside Han too, so the slot at `i` holds it, and the
/// marks after it with it. Either group takes `HELD_MARKS` of them at most.
///
/// The browser parts a mark from the box beside it only because a box is not a
/// character; between two marks its own rules hold (UAX #14 LB13, LB14: no
/// break before a closing mark or a stop, none after an opening mark). So of
/// the marks before a box the nearest is enough, and in Chrome and Firefox so
/// is the nearest after it, but for connectors, which those rules do not
/// reach, and for a pair such as `！？`, set in one cell with
/// `text-combine-upright`, which Chrome 152 breaks before where a group ends.
/// WebKit needs them all. Text its rules hold together moves to the next line
/// as one piece, and it asks whether that is allowed of the element around the
/// whole piece: with `」` in the group and `。` outside it, that is the column,
/// which wraps, so the line broke between `sayin` and `」。`, inside the group
/// (measured in Playwright WebKit 2405, Linux). With both inside, the element
/// is the group, and the box goes with its marks.
///
/// It costs one break in Chrome 152, which ends no line between a curly
/// closing quotation mark in the group and a box right after it: before
/// `sayin。”Rust` the line ends early, as before `sayin”Rust`.
fn keep_together(slots: &[Slot], i: usize) -> (usize, usize) {
    // A formula is a box like a word: `$x$，` must not put the comma at the
    // top of the next line.
    let is_box = |slot: &Slot| match slot {
        Slot::LatinWord(_) | Slot::MongolianRun(_) => true,
        Slot::Neutral(s) => is_math_slot(s),
        _ => false,
    };
    let mut b = i;
    while b < slots.len() && may_not_end_a_line(&slots[b]) {
        b += 1;
    }
    let held = if b < slots.len() && is_box(&slots[b]) && b - i <= 1 {
        b
    } else if i + 1 < slots.len() && !matches!(slots[i], Slot::Space(_)) && joins(slots, i + 1) {
        i
    } else {
        return (i, i + 1);
    };
    let mut end = held + 1;
    while end < slots.len() && end <= held + HELD_MARKS && may_not_start_a_line(slots, end) {
        end += 1;
    }
    (i, end)
}

/// The most marks one group holds after its box, or after the slot a connector
/// follows. Real text needs a few closing marks, a stop and a pair or two
/// (`（《sayin！？》」）。`), or six stops for a long pause. A run has no such
/// limit, and one held whole is out of the browser's reach where the page lets
/// it break an overlong word (`overflow-wrap`), as pandoc's page does: after
/// Han a run longer than the column breaks at its end, held after a box it ran
/// past it.
const HELD_MARKS: usize = 8;

/// CLReq 6.1.1's marks that do not begin a line: a closing bracket or
/// quotation mark, or a pause or stop mark, fullwidth or halfwidth, and a
/// pair of question and exclamation marks; and a connector mark, an
/// interpunct or a solidus (`connects`). The halfwidth `･` is here and not
/// among those, as every browser keeps it from beginning a line beside Han.
/// Beyond CLReq's list are the marks that are the same thing in another
/// character: `‼` and its like for the pairs, the small forms, and the
/// guillemets, by the side they stand on in `«…»`. Where a language turns them
/// round, `»…«`, neither holds to the box between them, and each holds to a box
/// that touches it from outside.
fn may_not_start_a_line(slots: &[Slot], i: usize) -> bool {
    connects(slots, i) || match &slots[i] {
        Slot::Combined(_) => true,
        Slot::VerticalPunctuation(s) | Slot::CornerPunctuation(s) | Slot::Neutral(s) =>
            matches!(s.as_str(),
                "）" | "］" | "｝" | "〕" | "〉" | "》" | "」" | "』" | "】" | "〗" | "〙" | "〛"
                | "｠" | "｣" | "〞" | "〟" | ")" | "]" | "}" | "’" | "”"
                | "、" | "，" | "。" | "．" | "；" | "：" | "！" | "？" | "､" | "｡" | "･"
                | "," | "." | ";" | ":" | "!" | "?"
                | "‼" | "⁇" | "⁈" | "⁉" | "⦆" | "»" | "›" | "﹚" | "﹜" | "﹞"
                | "﹐" | "﹒" | "﹔" | "﹕" | "﹖" | "﹗"),
        _ => false,
    }
}

/// Whether the mark at `i` holds to the slot before it, whatever that slot is:
/// it connects (`connects`) and is the first of its run, whether the run
/// repeats one mark (`好～～～`) or takes two in turn (`好～·～·`). The slot
/// before the run holds the rest with it (`keep_together`), up to its bound,
/// and a mark past the bound begins no group of its own.
fn joins(slots: &[Slot], i: usize) -> bool {
    connects(slots, i)
        && !i.checked_sub(1).and_then(|j| slots.get(j)).is_some_and(is_joiner)
}

/// A connector mark, an interpunct or a solidus, as CLReq's tables of marks
/// list them, with the `~` its text on the connector mark names beside `～`
/// and the `－` this repository sets as a range mark between numbers: none
/// may begin a line, and the browser keeps few of them off one even beside
/// Han. A lone `—` is a connector; two are a dash, which may begin a line, and
/// which the browser keeps whole.
fn connects(slots: &[Slot], i: usize) -> bool {
    is_joiner(&slots[i])
        && !(slots[i].text() == "—" && slots.get(i + 1).is_some_and(|next| next.text() == "—"))
}

/// One of the marks `connects` lists, a `—` in a dash among them, and the small
/// comma `﹑`: Unicode breaks lines around it as around an ideograph (UAX #14
/// class ID), so it needs holding to Han as they do.
fn is_joiner(slot: &Slot) -> bool {
    !matches!(slot, Slot::LatinWord(_) | Slot::MongolianRun(_) | Slot::Space(_))
        && matches!(slot.text(),
                    "﹑" | "～" | "〜" | "~" | "-" | "–" | "—" | "－" | "·" | "・" | "‧" | "/" | "／")
}

/// An opening bracket or quotation mark: CLReq 6.1.1's marks that do not end
/// a line.
fn may_not_end_a_line(slot: &Slot) -> bool {
    match slot {
        Slot::VerticalPunctuation(s) | Slot::CornerPunctuation(s) | Slot::Neutral(s) =>
            matches!(s.as_str(),
                "（" | "［" | "｛" | "〔" | "〈" | "《" | "「" | "『" | "【" | "〖" | "〘" | "〚"
                | "｟" | "｢" | "〝" | "(" | "[" | "{" | "‘" | "“"
                | "⦅" | "«" | "‹" | "﹙" | "﹛" | "﹝"),
        _ => false,
    }
}

/// One run of text laid out as a single vertical strip, for a host that
/// places slots itself: the layout and its source map, column for column what
/// [`render_document`] draws for the same input. `None` where it would not set
/// the text as one strip: outside code, the text carries a mode marker, a
/// [`MATH_SLOT`] (a formula is not text a host can draw) or a range mark (a
/// link or an emphasis is the filter's to rebuild, and the source map would
/// count its marks as text), or its Latin
/// outweighs its vertical script and it goes horizontal. In code the page
/// reads no markers, and neither does this; any other private-use character
/// is text on the page and is text here.
///
/// The line breaks at the end follow the page too: the last is the file's
/// terminator and draws nothing, and any before it, however many, draw one
/// blank column.
pub fn strip_layout(input: &str, code: bool, progression: Progression)
                    -> Option<(Layout, SourceMap)> {
    let trimmed = input.trim_end_matches(['\n', '\r']);
    if !code && trimmed.chars().any(|c| {
        matches!(c, MATH_SLOT | RANGE_OPEN | RANGE_CLOSE | RANGE_SUSPEND | RANGE_RESUME)
            || Mode::from_marker(c).is_some()
    }) {
        return None;
    }
    // Paragraph by paragraph, as `render_document` decides: one that goes
    // horizontal is a block of its own on the page, not part of a strip.
    if !code && trimmed.split('\n').any(|line| {
        let paragraph = line.trim_end_matches('\r');
        !paragraph.trim().is_empty() && prefers_horizontal(paragraph)
    }) {
        return None;
    }
    // Keep the first trailing break when there is more than one: laid out, it
    // opens the blank column the page adds, and it is a slice of the input, so
    // the source map still points into it.
    let rest = &input[trimmed.len()..];
    let text = if !trimmed.is_empty() && rest.matches('\n').count() > 1 {
        &input[..trimmed.len() + if rest.starts_with("\r\n") { 2 } else { 1 }]
    } else {
        trimmed
    };
    let config = if code { code_config(progression) } else { prose_config(progression) };
    Some(layout_with_source_map(text, &config))
}

/// Exposes the advance keyword for hosts that render their own shell.
pub fn column_advance(layout: &Layout) -> &'static str {
    advance_keyword(layout.progression)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The Rust upper bound and the Lua strip loop must name the same edge.
    ///
    /// `RESERVED_END` exists for one reason — "keep the two in step" — and
    /// until now nothing checked that it did. It said "one past the last"
    /// while holding the last, so anyone implementing a stripper from its own
    /// documentation would have left `MODE_LIST_ORDERED` in the author's text:
    /// an ordered-list marker surviving into a document, no error, no warning.
    ///
    /// `vertext.lua` writes the same edge as `MODE_CODE_POINT +
    /// RESERVED_COUNT`, with `RESERVED_COUNT = 19`. Changing either side alone
    /// now fails here.
    #[test]
    fn the_reserved_range_ends_where_the_filter_stops_stripping() {
        assert_eq!(RESERVED_END, RANGE_RESUME as u32 + 1);
        assert_eq!(RESERVED_END, MODE_CODE as u32 + 19);
        assert!(Mode::from_marker(MODE_MATH_DISPLAY).is_some());
        for mark in [RANGE_OPEN, RANGE_CLOSE, RANGE_SUSPEND, RANGE_RESUME] {
            assert_eq!(Mode::from_marker(mark), None, "{mark:?} opens no mode");
        }
        assert!(char::from_u32(RESERVED_END).and_then(Mode::from_marker).is_none());
    }

    /// The columns a host is handed are the columns the page draws, counted
    /// per column: blank ones included, and with the page's reading of
    /// private-use characters.
    #[test]
    fn a_strip_has_the_columns_the_page_draws() {
        let page_columns = |input: &str, code: bool| -> Vec<usize> {
            let html = render_document(input, RenderOptions {
                whole_strip_code: code, page: false, progression: Progression::RightToLeft,
            });
            html.split("<div class=\"vertext-column").skip(1)
                .map(|column| column.split("</div>").next().unwrap().matches("<span").count())
                .collect()
        };
        let strip_columns = |input: &str, code: bool| -> Option<Vec<usize>> {
            strip_layout(input, code, Progression::RightToLeft)
                .map(|(layout, _)| layout.columns.iter().map(|c| c.slots.len()).collect())
        };
        for (input, code) in [
            ("第一行\r\n\r\n第三行\n\n", false),
            ("第一行\n", false),
            ("第一行\n\n\n\n", false),
            ("第一行\r\n\r\n", false),
            ("ᠮᠣᠩᠭᠣᠯ\n\n", false),
            ("let x = 1;\n\n", true),
            ("山川\u{E0A0}字", false),
            ("山川\u{E009}字", false),
            ("山川\u{E000}x", true),
        ] {
            assert_eq!(strip_columns(input, code), Some(page_columns(input, code)),
                       "{input:?} code {code}");
        }
        // A marker the page reads splits the text into blocks: no one strip.
        assert_eq!(strip_columns("山川\u{E000}x", false), None);
        // A range's marks are the filter's: the page drops them, and a strip
        // would count them as slots.
        // In code they are text, on the page and in the strip.
        for mark in [RANGE_OPEN, RANGE_CLOSE, RANGE_SUSPEND, RANGE_RESUME] {
            assert_eq!(strip_columns(&format!("見{mark}鑑真"), false), None);
            let code = format!("x{mark}y");
            assert_eq!(strip_columns(&code, true), Some(page_columns(&code, true)), "{code:?}");
        }
        assert_eq!(strip_columns("\u{E002}標題\u{E001}正文", false), None);
        // Nor is a formula's place one: the page draws a box the filter fills,
        // and a host drawing its own slots has nothing to fill it with.
        assert_eq!(strip_columns("設\u{E00D}為", false), None);
        assert_eq!(strip_columns("\u{E00E}\u{E00D}\u{E001}正文", false), None);
        // Nor is a paragraph the page sets horizontally, though the text as a
        // whole has more Han than Latin: the page draws it as a block of its
        // own, beside the columns.
        assert_eq!(strip_columns("山川异域，风月同天。\nHello world.", false), None);
        assert_eq!(strip_columns("Hello world.\n\n山川异域，风月同天。", false), None);
        assert_eq!(strip_columns("山川异域，风月同天。\n岂曰无衣 the of", false),
                   Some(page_columns("山川异域，风月同天。\n岂曰无衣 the of", false)));
    }

    #[test]
    fn mode_markers_are_the_wire_protocol() {
        // These codepoints are duplicated as literals in
        // extensions/vertext/vertext.lua. Do not change one side alone.
        assert_eq!(MODE_CODE, '\u{E000}');
        assert_eq!(MODE_PROSE, '\u{E001}');
        assert_eq!(heading_marker(1), '\u{E002}');
        assert_eq!(heading_marker(2), '\u{E003}');
        assert_eq!(heading_marker(3), '\u{E004}');
        assert_eq!(heading_marker(4), '\u{E005}');
        assert_eq!(heading_marker(5), '\u{E006}');
        assert_eq!(heading_marker(6), '\u{E007}');
        assert_eq!(MODE_TABLE, '\u{E008}');
        assert_eq!(CELL_SEP, '\u{E009}');
        assert_eq!(ROW_SEP, '\u{E00A}');
        assert_eq!(MODE_LIST, '\u{E00B}');
        assert_eq!(MODE_LIST_ORDERED, '\u{E00C}');
        assert_eq!(MATH_SLOT, '\u{E00D}');
        assert_eq!(MODE_MATH_DISPLAY, '\u{E00E}');
        // Every reserved codepoint is pinned above. A round-trip test cannot
        // stand in for this one: it compares a constant against itself, so
        // renumbering MODE_TABLE would leave it green while the literal in
        // extensions/vertext/vertext.lua silently means something else.
        // Out-of-range levels clamp rather than producing a stray codepoint.
        assert_eq!(heading_marker(0), heading_marker(1));
        assert_eq!(heading_marker(9), heading_marker(6));
    }

    #[test]
    fn every_marker_round_trips_to_its_mode() {
        assert_eq!(Mode::from_marker(MODE_CODE), Some(Mode::Code));
        assert_eq!(Mode::from_marker(MODE_PROSE), Some(Mode::Prose));
        assert_eq!(Mode::from_marker(MODE_TABLE), Some(Mode::Table));
        assert_eq!(Mode::from_marker(MODE_LIST), Some(Mode::ListItem { ordered: false }));
        assert_eq!(Mode::from_marker(MODE_LIST_ORDERED), Some(Mode::ListItem { ordered: true }));
        assert_eq!(Mode::from_marker(MODE_MATH_DISPLAY), Some(Mode::MathDisplay));
        for level in 1..=MAX_HEADING_LEVEL {
            assert_eq!(Mode::from_marker(heading_marker(level)), Some(Mode::Heading(level)));
        }
        // Ordinary text must never be mistaken for a marker.
        // '\u{E013}' is one past the last reserved codepoint and '\u{D7FF}'
        // sits below the whole block. Both must read as ordinary text, and so
        // must a formula's place and a range's marks, which stand inside a
        // segment and open none.
        for ch in ['字', 'a', MATH_SLOT, RANGE_OPEN, RANGE_CLOSE, '\u{E013}', '\u{D7FF}',
                   '\u{E7FF}'] {
            assert_eq!(Mode::from_marker(ch), None, "{ch:?} should not be a marker");
        }
    }

    /// A formula's place comes out once, in order, inside a box of its own,
    /// wherever the text around it is set: a vertical column, a horizontal
    /// paragraph, a list item, a table cell. The filter fills the places in
    /// the order it wrote them, so a place lost, doubled or moved past the
    /// text beside it would put a formula in the wrong spot on the page.
    #[test]
    fn a_formula_place_comes_out_once_and_in_order() {
        let render = |input: &str| render_document(input, RenderOptions::default());
        // The places and the text around them, in the order they stand, with
        // the markup, the other markers and the white space left out.
        let order = |text: &str| {
            let mut tag = false;
            text.chars()
                .filter(|&c| {
                    match c {
                        '<' => tag = true,
                        '>' => { tag = false; return false; }
                        _ => {}
                    }
                    let marker = (MODE_CODE as u32..RESERVED_END).contains(&(c as u32));
                    !tag && !c.is_whitespace() && (c == MATH_SLOT || !marker)
                })
                .collect::<String>()
        };
        for input in [
            "策略\u{E00D}的梯度，見\u{E00D}。",
            "\u{E00D}",
            "甲\u{E00D}乙\u{E00D}丙",
            "設\u{E00D}%與\u{E00D}?!",
            "The policy \u{E00D} and its gradient \u{E00D} are both English here.",
            "\u{E00B}一項\u{E00D}\u{E001}\u{E008}甲\u{E009}\u{E00D}\u{E00A}乙\u{E009}丙\u{E001}",
            "\u{E003}標題\u{E00D}\u{E001}正文\u{E00D}",
        ] {
            let html = render(input);
            assert_eq!(order(&html), order(input), "{input:?}\n{html}");
        }
        let html = render("策略\u{E00D}的梯度，見\u{E00D}。");
        assert_eq!(html.matches("<span class=\"vertext-math\">\u{E00D}</span>").count(), 2, "{html}");
    }

    /// `$x$，`: the comma may not begin a line, and a formula is a box the
    /// browser would break beside, so the two share a span that does not wrap.
    #[test]
    fn a_formula_holds_the_mark_after_it() {
        let html = render_document("設\u{E00D}，則", RenderOptions::default());
        assert!(html.contains("<span class=\"vertext-nobreak\"><span class=\"vertext-math\">\u{E00D}</span>\
                               <span class=\"vertext-corner\">，</span></span>"), "{html}");
    }

    /// A display formula is a horizontal block, so it joins the stack the way
    /// a code block does, and the prose on either side stays vertical.
    #[test]
    fn a_display_formula_is_a_horizontal_block_between_columns() {
        let html = render_document("前文\n\u{E00E}\u{E00D}\u{E001}\n後文", RenderOptions::default());
        assert!(html.contains("<div class=\"vertext-hstack\">\
                               <div class=\"vertext-horizontal vertext-horizontal-math\">\u{E00D}</div></div>"),
                "{html}");
        assert!(html.contains("<span class=\"vertext-upright\">前</span>"), "{html}");
        assert!(html.contains("<span class=\"vertext-upright\">後</span>"), "{html}");
        assert_eq!(html.matches(MATH_SLOT).count(), 1);
    }

    #[test]
    fn a_heading_segment_gets_its_level_on_the_column() {
        // A CJK heading stays vertical and carries its level on the column.
        let input = format!("{}中文{MODE_PROSE}山川", heading_marker(2));
        let html = render_document(&input, RenderOptions::default());
        assert!(html.contains("vertext-column-heading vertext-column-h2"));
        assert!(html.contains("vertext-column-prose vertext-column-heading"));
        assert!(!html.contains(heading_marker(2)));
        // A heading over a Latin body goes horizontal and carries its level
        // there instead.
        let latin = format!("{}Chinese{MODE_PROSE}It is a truth universally acknowledged.",
                            heading_marker(2));
        let html = render_document(&latin, RenderOptions::default());
        assert!(html.contains("vertext-horizontal-heading vertext-horizontal-h2"), "{html}");
    }

    /// A heading is set the way the body it heads is set, not by its own
    /// script: a Chinese page's title that names five tools in Latin carries
    /// more Latin than Han, and set by itself it stood horizontal over a
    /// vertical page.
    #[test]
    fn a_heading_follows_the_body_it_heads() {
        let title = "2.3 構建系統——Cargo vs CMake / Bazel / Meson / Make";
        assert!(prefers_horizontal(title), "the case only means something if the title alone goes horizontal");
        let body = "讀完本課後，你將能夠陳述構建系統的職責。";
        let vertical = |html: &str, level: u8| {
            html.contains(&format!("vertext-column-heading vertext-column-h{level}"))
                && !html.contains("vertext-horizontal-heading")
        };
        // Over its body, and over another heading that is over the body.
        let html = render_document(&format!("{}{title}{MODE_PROSE}{body}", heading_marker(1)),
                                   RenderOptions::default());
        assert!(vertical(&html, 1), "{html}");
        let html = render_document(
            &format!("{}{title}{}學習目標{MODE_PROSE}{body}", heading_marker(1), heading_marker(2)),
            RenderOptions::default());
        assert!(vertical(&html, 1) && vertical(&html, 2), "{html}");
        // Past a code segment to the prose after it.
        let html = render_document(
            &format!("{}Cargo vs CMake{MODE_CODE}cargo build\n{MODE_PROSE}{body}", heading_marker(3)),
            RenderOptions::default());
        assert!(vertical(&html, 3), "{html}");
        // With nothing after it, the body before it is the page's.
        let html = render_document(&format!("{body}{}Cargo vs CMake", heading_marker(3)),
                                   RenderOptions::default());
        assert!(vertical(&html, 3), "{html}");
        // A heading that would be vertical by itself stays vertical over a
        // first paragraph that is mostly Latin.
        let html = render_document(
            &format!("{}解答{MODE_PROSE}`x` is +INFINITY; `y` is -1.0; z = -INFINITY.", heading_marker(2)),
            RenderOptions::default());
        assert!(vertical(&html, 2), "{html}");
        // With no body at all, its own text decides.
        let html = render_document(&format!("{}{title}", heading_marker(1)), RenderOptions::default());
        assert!(html.contains("vertext-horizontal-heading vertext-horizontal-h1"), "{html}");
        let html = render_document(&format!("{}構建系統", heading_marker(1)), RenderOptions::default());
        assert!(vertical(&html, 1), "{html}");
    }

    #[test]
    fn headings_do_not_leak_into_the_following_prose() {
        let input = format!("{}中文{MODE_PROSE}山川", heading_marker(2));
        let html = render_document(&input, RenderOptions::default());
        let heading_at = html.find("vertext-column-heading").unwrap();
        let prose_at = html.rfind("vertext-column-prose\"").unwrap();
        assert!(prose_at > heading_at, "the prose column must follow the heading column");
    }

    /// A curly quote is named `quote`, so the stylesheet can stand it upright
    /// and every browser draws the face's vertical form. The brackets, the
    /// ASCII marks and the dashes stay `vform`, left to `mixed`, which turns
    /// the ones that must turn. The layout's slot is the same for all of them.
    #[test]
    fn a_curly_quote_is_named_apart_from_the_marks_that_turn() {
        let slot = |kind: &str, text: &str| format!("<span class=\"vertext-{kind}\">{text}</span>");
        let html = render_document("他说“好的”，又说‘行’：（甲）「乙」(丙)——丁", RenderOptions::default());
        for quote in ["“", "”", "‘", "’"] {
            assert!(html.contains(&slot("quote", quote)), "{quote}: {html}");
        }
        for mark in ["（", "）", "「", "」", "(", ")", "—"] {
            assert!(html.contains(&slot("vform", mark)), "{mark}: {html}");
        }
        assert!(!html.contains(&slot("vform", "“")), "{html}");
        let layout = vertext_core::layout_text("“好”", &LayoutConfig::default());
        assert_eq!(layout.columns[0].slots[0], Slot::VerticalPunctuation("“".into()));
    }

    /// CLReq 6.1.1's connector marks, interpuncts and solidi. The browser lets
    /// some of them begin a line even beside Han, so each shares a span that
    /// does not wrap with the slot before it.
    #[test]
    fn a_connector_an_interpunct_or_a_solidus_holds_to_the_slot_before_it() {
        let slot = |kind: &str, text: &str| format!("<span class=\"vertext-{kind}\">{text}</span>");
        let kept = |slots: &[String]| format!("<span class=\"vertext-nobreak\">{}</span>", slots.concat());
        let html = render_document("永～永·永／永・见2000～2010与〝sayin〞", RenderOptions::default());
        // Beside Han, where the browser lets them begin a line.
        assert!(html.contains(&kept(&[slot("upright", "永"), slot("vform", "～")])), "{html}");
        assert!(html.contains(&kept(&[slot("upright", "永"), slot("neutral", "·")])), "{html}");
        assert!(html.contains(&kept(&[slot("upright", "永"), slot("neutral", "／")])), "{html}");
        assert!(html.contains(&kept(&[slot("upright", "永"), slot("upright", "・")])), "{html}");
        // Beside a box, and the vertical quotation marks around one.
        assert!(html.contains(&kept(&[slot("latin", "2000"), slot("vform", "～")])), "{html}");
        assert!(html.contains(&kept(&[slot("neutral", "〝"), slot("latin", "sayin"),
                                      slot("neutral", "〞")])), "{html}");
        // A lone `—` is a connector; two are a dash, which may begin a line.
        let html = render_document("北京—上海，永——永", RenderOptions::default());
        assert!(html.contains(&kept(&[slot("upright", "京"), slot("vform", "—")])), "{html}");
        assert_eq!(html.matches("vertext-nobreak").count(), 1, "{html}");
        // Every mark, one at a time, beside Han: the Han before it and the
        // mark are the one group, whatever kind of slot the mark is. A run of
        // these marks joins it too, whether the run repeats one mark or takes
        // two in turn, but for a dash.
        let marks = ["～", "〜", "~", "-", "–", "—", "－", "·", "・", "‧", "/", "／"];
        for mark in marks {
            assert_eq!(groups(&format!("永{mark}永")), [format!("永{mark}")], "{mark}");
            let run: &[String] =
                if mark == "—" { &[] } else { &[format!("好{mark}{mark}{mark}")] };
            assert_eq!(groups(&format!("好{mark}{mark}{mark}")), run, "{mark}");
            for other in marks.iter().filter(|&&other| other != mark) {
                let run = format!("好{mark}{other}{mark}{other}");
                assert_eq!(groups(&format!("{run}好")), [run], "{mark}{other}");
            }
            // One group holds eight of them, and the rest is the browser's.
            if mark != "—" {
                assert_eq!(groups(&format!("好{}好", mark.repeat(20))),
                           [format!("好{}", mark.repeat(8))], "{mark}");
            }
        }
        // The vertical quotation marks around a box: `〝` opens, and either
        // of `〞` and `〟` closes.
        assert_eq!(groups("永〝sayin〞永〝sayin〟永"), ["〝sayin〞", "〝sayin〟"]);
    }

    /// The text of each `vertext-nobreak` span in a rendered paragraph.
    fn groups(input: &str) -> Vec<String> {
        let html = render_document(input, RenderOptions::default());
        html.split("<span class=\"vertext-nobreak\">").skip(1)
            .map(|rest| rest.split("</span></span>").next().unwrap_or_default()
                .split("</span>").map(|s| s.rsplit('>').next().unwrap_or_default())
                .collect::<String>())
            .collect()
    }

    /// CLReq 6.1.1 beside a box. A line may break on either side of a Latin
    /// word, a number or a Mongolian run, so each shares a span that does not
    /// wrap with the marks that may not leave it at a line edge.
    #[test]
    fn a_box_and_the_marks_that_hold_to_it_share_a_span() {
        let slot = |kind: &str, text: &str| format!("<span class=\"vertext-{kind}\">{text}</span>");
        let kept = |slots: &[String]| format!("<span class=\"vertext-nobreak\">{}</span>", slots.concat());
        let input = "永sayin，见（2026）。读《ᠮᠣᠩᠭᠣᠯ》a，b永，「永」";
        let html = render_document(input, RenderOptions::default());
        assert!(html.contains(&kept(&[slot("latin", "sayin"), slot("corner", "，")])), "{html}");
        assert!(html.contains(&kept(&[slot("vform", "（"), slot("latin", "2026"),
                                      slot("vform", "）"), slot("corner", "。")])), "{html}");
        assert!(html.contains(&kept(&[slot("vform", "《"), slot("mongolian", "ᠮᠣᠩᠭᠣᠯ"),
                                      slot("vform", "》")])), "{html}");
        assert!(html.contains(&kept(&[slot("latin", "a"), slot("corner", "，")])), "{html}");
        // A box with no mark beside it, and marks beside a Han character, are
        // left to the browser, which keeps those itself.
        assert_eq!(html.matches("vertext-nobreak").count(), 4, "{html}");
        // The text is the text: a span adds no character.
        let mut text = String::new();
        let mut in_tag = false;
        for ch in html.chars() {
            match ch {
                '<' => in_tag = true,
                '>' => in_tag = false,
                _ if !in_tag => text.push(ch),
                _ => {}
            }
        }
        assert_eq!(text.trim_end_matches('\n'), input);
        // In code the marks are code, and no edge is kept.
        let code = render_document("x，(y)，", RenderOptions { whole_strip_code: true, ..Default::default() });
        assert!(!code.contains("vertext-nobreak"), "{code}");
        // Every mark after the box that may not begin a line is held, not the
        // one beside it alone: with the next one outside the group, WebKit
        // took both to the next line and left the box behind. Of the marks
        // before the box one is enough.
        assert_eq!(groups("永「（sayin）」永"), ["（sayin）」"]);
        assert_eq!(groups("永sayin」。永"), ["sayin」。"]);
        assert_eq!(groups("永《「（sayin）」》。永"), ["（sayin）」》。"]);
        assert_eq!(groups("永《《《ᠮᠣᠩᠭᠣᠯ》》》永"), ["《ᠮᠣᠩᠭᠣᠯ》》》"]);
        assert_eq!(groups("永（1990～）永"), ["（1990～）"]);
        assert_eq!(groups("永～」。永"), ["永～」。"]);
        // Connectors among them, and pairs set in one cell.
        assert_eq!(groups("永（1990）～（2000）永"), ["（1990）～", "（2000）"]);
        assert_eq!(groups("永「sayin」·永"), ["「sayin」·"]);
        assert_eq!(groups("永sayin。～·～永"), ["sayin。～·～"]);
        assert_eq!(groups("永「sayin！？」永"), ["「sayin！？」"]);
        assert_eq!(groups("永sayin」～！？永"), ["sayin」～！？"]);
        assert_eq!(groups("永好～！？永"), ["好～！？"]);
        assert_eq!(groups("永sayin！？！？！？永"), ["sayin！？！？！？"]);
        assert_eq!(groups("永sayin」！？～！？～永"), ["sayin」！？～！？～"]);
        // An ellipsis, a dash, an opening mark and Han may begin a line, and
        // end the group.
        for next in ["……", "——", "“永”", "「永」", "永"] {
            assert_eq!(groups(&format!("永sayin」{next}")), ["sayin」"], "{next}");
        }
        // Eight marks and no more: a run held whole could be any length.
        assert_eq!(groups("永sayin。。。。。。。。永"), ["sayin。。。。。。。。"]);
        assert_eq!(groups("永sayin。。。。。。。。。。。。永"), ["sayin。。。。。。。。"]);
        assert_eq!(groups("永（sayin！？）」』》】”。。。永"), ["（sayin！？）」』》】”。"]);
        // Every bracket and stop, the rarer brackets and the halfwidth marks
        // among them: a closing one holds to the box before it and an opening
        // one to the box after it, in whichever kind of slot.
        for pair in ["（）", "［］", "｛｝", "〔〕", "〈〉", "《》", "「」", "『』", "【】", "〖〗",
                     "〘〙", "〚〛", "｟｠", "｢｣", "〝〞", "〝〟", "‘’", "“”",
                     "⦅⦆", "«»", "‹›", "﹙﹚", "﹛﹜", "﹝﹞"] {
            let (open, close) = pair.split_at(pair.len() / 2);
            assert_eq!(groups(&format!("永{open}sayin{close}永")), [format!("{open}sayin{close}")]);
        }
        for mark in "、，。．；：！？｡､･‼⁇⁈⁉﹐﹑﹒﹔﹕﹖﹗".chars() {
            assert_eq!(groups(&format!("永sayin{mark}永")), [format!("sayin{mark}")]);
        }
        assert_eq!(groups("永｢sayin｣｡永"), ["｢sayin｣｡"]);
        // The small comma holds to Han as well, where a browser lets it begin
        // a line; the other small forms need no help there.
        assert_eq!(groups("永﹑永"), ["永﹑"]);
        assert!(groups("永﹐永«永»永‼永").is_empty());
        // A table cell is not prose, and keeps nothing together.
        let table = render_document("\u{E008}名\u{E009}sayin，\u{E001}", RenderOptions::default());
        assert!(table.contains(&slot("latin", "sayin")), "{table}");
        assert!(!table.contains("vertext-nobreak"), "{table}");
    }

    #[test]
    fn empty_input_produces_a_well_formed_empty_strip() {
        let html = render_document("", RenderOptions::default());
        assert!(html.contains("<div class=\"vertext-column vertext-column-prose\"></div>"));
        assert!(html.starts_with("<div class=\"vertext\""));
    }

    #[test]
    fn prose_and_code_segments_get_their_own_column_classes() {
        let input = format!("散文\n{MODE_CODE}let x = 1{MODE_PROSE}又散文");
        let html = render_document(&input, RenderOptions::default());
        // CJK prose stays vertical; the fenced code becomes a horizontal block.
        assert!(html.contains("vertext-column-prose"));
        assert!(html.contains("vertext-horizontal-code"));
        // The markers themselves must never reach the output.
        assert!(!html.contains(MODE_CODE));
        assert!(!html.contains(MODE_PROSE));
    }

    #[test]
    fn leading_code_marker_does_not_create_an_empty_prose_segment() {
        let input = format!("{MODE_CODE}code{MODE_PROSE}");
        let html = render_document(&input, RenderOptions::default());
        assert!(!html.contains("vertext-column-prose\"><"));
        assert!(html.contains("vertext-horizontal-code"));
    }

    #[test]
    fn whole_strip_code_sets_root_class_and_ignores_markers() {
        // `.vertext-code` is an explicit request for vertical code, so it
        // must NOT be turned horizontal by the orientation rule.
        let html = render_document("  let", RenderOptions { whole_strip_code: true, ..Default::default() });
        assert!(html.starts_with("<div class=\"vertext vertext-code\""));
        assert!(html.contains("vertext-space"), "indentation must survive");
        assert!(html.contains("vertext-column-code"), "must stay vertical");
        assert!(!html.contains("vertext-horizontal"));
    }

    #[test]
    fn latin_caps_are_published_as_css_custom_properties() {
        let html = render_document("字", RenderOptions::default());
        assert!(html.contains("--vertext-latin-cap-prose:12ch"));
        assert!(html.contains("--vertext-latin-cap-code:24ch"));
    }

    #[test]
    fn progression_reaches_the_dom_as_data() {
        let html = render_document("字", RenderOptions::default());
        assert!(html.contains("data-column-advance=\"left\""));
    }

    #[test]
    fn a_table_keeps_its_cells_apart() {
        let input = format!(
            "{MODE_TABLE}蒙古文{CELL_SEP}转写{ROW_SEP}ᠰᠠᠶᠢᠨ{CELL_SEP}sayin"
        );
        let html = render_document(&input, RenderOptions::default());
        assert!(html.contains("<table class=\"vertext-table\">"));
        assert!(html.contains("<th class=\"vertext-cell\">"));
        assert!(html.contains("<td class=\"vertext-cell\">"));
        // The failure this exists to prevent: cells welding into one run.
        assert!(!html.contains("蒙古文转写"));
        assert!(!html.contains("ᠰᠠᠶᠢᠨsayin"));
        // The Mongolian cell keeps its joined run rather than per-glyph slots.
        assert!(html.contains("<span class=\"vertext-mongolian\">ᠰᠠᠶᠢᠨ</span>"));
        assert!(!html.contains(CELL_SEP));
        assert!(!html.contains(ROW_SEP));
    }

    #[test]
    fn a_table_stacks_with_the_text_around_it() {
        // Caption above, table, commentary below — one stack, not three slots
        // side by side.
        let input = format!(
            "A vocabulary table follows.{MODE_TABLE}x{CELL_SEP}y{MODE_PROSE}\
             Read each column top to bottom."
        );
        let html = render_document(&input, RenderOptions::default());
        assert_eq!(html.matches("vertext-hstack").count(), 1);
        let stack = html.find("vertext-hstack").unwrap();
        let table = html.find("vertext-table").unwrap();
        let close = html.rfind("</div></div>").unwrap();
        assert!(stack < table && table < close, "the table must sit inside the stack");
    }

    #[test]
    fn table_cells_never_hyphenate() {
        // A romanization broken across a hard hyphen is unusable as a
        // citation form; the column width is the constraint instead.
        let input = format!("{MODE_TABLE}x{CELL_SEP}bayarlal_a_bayartai_teyimu");
        let html = render_document(&input, RenderOptions::default());
        assert!(html.contains("bayarlal_a_bayartai_teyimu"));
        assert!(!html.contains('‐'));
    }

    #[test]
    fn bichig_in_a_horizontal_line_carries_a_face_it_can_join_with() {
        // The defect this pins was measured in a browser before it was fixed:
        // on the horizontal path the runs carried no class, the stylesheet's
        // Mongolian family lives on one, and with init/medi/fina switched off
        // the render did not change by a single pixel -- nothing was joining
        // it. Real glyphs, wrong font, grammar severed.
        let html = render_document(
            "ene minU eji (ᠡᠨᠡ ᠮᠢᠨᠦ ᠡᠵᠢ) is my mother.",
            RenderOptions::default(),
        );
        assert!(html.contains("vertext-horizontal-prose"), "this line is horizontal");
        assert!(
            html.contains("<span class=\"vertext-mongolian-inline\">ᠡᠨᠡ</span>"),
            "each run is marked so the stylesheet can reach it: {html}"
        );
        // Not the vertical class: that one also declares writing-mode, which
        // would stand the run upright inside a line of English.
        assert!(!html.contains("\"vertext-mongolian\""));
        // The Latin around it is untouched, and still escaped.
        assert!(html.contains("ene minU eji ("));
    }

    #[test]
    fn a_suffix_joint_stays_inside_one_inline_run() {
        // Same reason the layout keeps U+202F inside Slot::MongolianRun: split
        // across two spans, the font sees two words and the genitive breaks.
        let html = render_document(
            "the genitive ᠮᠣᠩᠭᠣᠯ\u{202F}ᠤᠨ is one word in this sentence",
            RenderOptions::default(),
        );
        assert!(html.contains("vertext-horizontal-prose"));
        assert!(
            html.contains("<span class=\"vertext-mongolian-inline\">ᠮᠣᠩᠭᠣᠯ\u{202F}ᠤᠨ</span>"),
            "the joint is inside the run: {html}"
        );
    }

    #[test]
    fn marking_runs_does_not_stop_escaping_the_rest() {
        let html = render_document(
            "a & b <tag> and ᠨᠣᠮ in a mostly Latin line of prose here",
            RenderOptions::default(),
        );
        assert!(html.contains("vertext-horizontal-prose"));
        assert!(html.contains("a &amp; b &lt;tag&gt;"), "{html}");
        assert!(html.contains("<span class=\"vertext-mongolian-inline\">ᠨᠣᠮ</span>"));
    }

    #[test]
    fn code_keeps_its_monospace_face() {
        // Deliberate: a family change mid-line breaks the column alignment that
        // is the whole point of setting code in monospace.
        let input = format!("{MODE_CODE}let x = \"ᠨᠣᠮ\";{MODE_PROSE}");
        let html = render_document(&input, RenderOptions::default());
        assert!(html.contains("vertext-horizontal-code"));
        assert!(!html.contains("vertext-mongolian-inline"), "{html}");
    }

    #[test]
    fn latin_prose_is_set_horizontally_and_cjk_is_not() {
        let english = render_document(
            "It is a truth universally acknowledged, that a single man",
            RenderOptions::default(),
        );
        assert!(english.contains("vertext-horizontal-prose"));
        assert!(english.contains("--vertext-wrap:66ch"));
        assert!(!english.contains("vertext-column-prose\">"));

        let chinese = render_document("山川异域，风月同天。", RenderOptions::default());
        assert!(chinese.contains("vertext-column-prose"));
        assert!(!chinese.contains("vertext-horizontal"));
    }

    #[test]
    fn fenced_code_is_horizontal_at_the_code_measure() {
        let input = format!("{MODE_CODE}fn main() {{}}{MODE_PROSE}");
        let html = render_document(&input, RenderOptions::default());
        assert!(html.contains("vertext-horizontal-code"));
        assert!(html.contains("--vertext-wrap:80ch"));
        assert!(html.contains("<pre>"));
        // Source must still be escaped inside the pre.
        let injected = format!("{MODE_CODE}<script>{MODE_PROSE}");
        assert!(!render_document(&injected, RenderOptions::default()).contains("<script>"));
    }

    #[test]
    fn mongolian_progression_reaches_the_dom_and_the_layout() {
        let options = RenderOptions {
            progression: Progression::LeftToRight,
            ..Default::default()
        };
        let html = render_document("ᠮᠣᠩᠭᠤᠯ\nᠤᠯᠤᠰ", options);
        // `right` means columns advance rightward: vertical-lr, the Mongolian
        // direction. Getting this backwards does not look wrong, it reads the
        // document in reverse order.
        assert!(html.contains("data-column-advance=\"right\""));
        assert!(!html.contains("data-column-advance=\"left\""));
        // And the default stays CJK for every document that does not declare.
        let cjk = render_document("山川", RenderOptions::default());
        assert!(cjk.contains("data-column-advance=\"left\""));
    }

    /// A case ending reaches the DOM inside its stem's span.
    ///
    /// This is the artifact the browser actually shapes. Split across two
    /// spans with a `vertext-space` between them, the stylesheet gives that
    /// space a fixed half-em box (`.vertext-space { height: .5em }`) and the
    /// suffix drops a row: a genitive set as a separate word. One span is also
    /// what lets the font join across the joint and keeps the browser from
    /// breaking a line there, which U+202F forbids.
    #[test]
    fn a_suffix_separator_reaches_the_dom_inside_the_run() {
        let options = RenderOptions {
            progression: Progression::LeftToRight,
            ..Default::default()
        };
        let html = render_document("ᠮᠣᠩᠭᠣᠯ\u{202F}ᠤᠨ", options);
        assert!(html.contains("<span class=\"vertext-mongolian\">ᠮᠣᠩᠭᠣᠯ\u{202F}ᠤᠨ</span>"),
            "the stem and its case ending must share one span: {html}");
        assert!(!html.contains("vertext-space"),
            "no word space belongs inside a suffixed word: {html}");
    }

    /// The renderer must never substitute a character. Presentation forms
    /// like U+FE35 look right and destroy the document: copy-paste, find,
    /// and screen readers all yield codepoints the author never typed. The
    /// view rotates; the text is untouched.
    #[test]
    fn punctuation_is_never_substituted() {
        let source = "好（天）：川、月。—…「引」";
        let html = render_document(source, RenderOptions::default());
        for original in ['（', '）', '：', '、', '。', '—', '…', '「', '」'] {
            assert!(html.contains(original), "{original} must survive verbatim");
        }
        // Nothing from the vertical presentation blocks may appear.
        for ch in html.chars() {
            let c = ch as u32;
            assert!(!(0xFE10..=0xFE19).contains(&c), "presentation form {ch:?} leaked in");
            assert!(!(0xFE30..=0xFE4F).contains(&c), "presentation form {ch:?} leaked in");
        }
    }

    #[test]
    fn page_mode_marks_the_root() {
        let html = render_document("字", RenderOptions { page: true, ..Default::default() });
        assert!(html.starts_with("<div class=\"vertext vertext-page\""));
    }

    const BLANK_COLUMN: &str = "<div class=\"vertext-column vertext-column-prose\"></div>";

    #[test]
    fn user_text_is_escaped() {
        let html = render_document("<script>", RenderOptions::default());
        assert!(!html.contains("<script>"));
        assert!(html.contains("&lt;"));
    }

    #[test]
    fn trailing_newline_before_mode_toggle_keeps_a_blank_column() {
        let input = format!("散文\n{MODE_CODE}code{MODE_PROSE}");
        let html = render_document(&input, RenderOptions::default());
        assert!(html.contains("<div class=\"vertext-column vertext-column-prose\"></div>"));
    }

    // The three below divide one condition that used to be a single "were any
    // trailing newlines trimmed?". Every file ends with a newline, so that
    // question was answered yes for every document ever rendered, and each one
    // carried a blank column at its foot holding open a column's width of
    // nothing -- six on one real page. What the blank column is FOR is a
    // break the author typed, which is why the toggle case above still keeps
    // one and why a deliberate blank line at the end still counts.

    #[test]
    fn the_terminating_newline_is_not_a_paragraph_break() {
        let html = render_document("散文\n", RenderOptions::default());
        assert!(!html.contains(BLANK_COLUMN), "{html}");
    }

    #[test]
    fn a_blank_line_left_at_the_end_still_is_one() {
        let html = render_document("散文\n\n", RenderOptions::default());
        assert!(html.contains(BLANK_COLUMN), "{html}");
    }

    #[test]
    fn crlf_answers_the_same_as_lf_at_the_end() {
        let terminator = render_document("散文\r\n", RenderOptions::default());
        let break_too = render_document("散文\r\n\r\n", RenderOptions::default());
        assert!(!terminator.contains(BLANK_COLUMN), "{terminator}");
        assert!(break_too.contains(BLANK_COLUMN), "{break_too}");
    }

    /// The bodies of the horizontal prose blocks, in order.
    fn horizontal_prose(html: &str) -> Vec<&str> {
        html.split("vertext-horizontal-prose\"")
            .skip(1)
            .map(|rest| {
                let body = &rest[rest.find("<div>").expect("a horizontal block holds a div") + 5..];
                &body[..body.find("</div>").expect("and closes it")]
            })
            .collect()
    }

    #[test]
    fn each_paragraph_takes_its_own_way() {
        // The README says each block decides. Paragraphs between two markers
        // arrive as one prose segment, joined by newlines, and were decided
        // together: a short Chinese paragraph beside a long English one stood
        // horizontal, and an English one between two Chinese ones stood in
        // columns.
        let chinese = "山川异域，风月同天。岂曰无衣，与子同裳。";
        let english = "It is a truth universally acknowledged that a single man in possession of a good fortune must be in want of a wife.";
        let short = "中文。";
        for (input, want) in [
            (format!("{chinese}\n{english}"), vec![english]),
            (format!("{english}\n{short}"), vec![english]),
            (format!("{chinese}\n{english}\n{chinese}"), vec![english]),
        ] {
            let html = render_document(&input, RenderOptions::default());
            assert_eq!(horizontal_prose(&html), want, "{input}\n{html}");
            let columns = html.matches("vertext-column vertext-column-prose").count();
            let han = input.split('\n').filter(|p| !prefers_horizontal(p)).count();
            assert!(columns >= han, "every Chinese paragraph is in a column: {html}");
        }
    }

    /// The marks of a strip, read the way the filter reads them: each range
    /// sent comes back once as an open and once as a close, a close or a
    /// suspension never finds nothing open, a resumption always finds
    /// something suspended, nothing is left open or suspended at the end, and
    /// each piece of a range closes inside the same spans it opened in, so
    /// the element built from it is well formed. Returns how many opened.
    fn read_ranges(html: &str) -> usize {
        let (mut suspended, mut opened) = (0usize, 0usize);
        // Each piece open now: how many spans were open where it opened.
        let mut open: Vec<usize> = Vec::new();
        let mut spans = 0usize;
        let mut rest = html;
        while !rest.is_empty() {
            if rest.starts_with("<span") {
                spans += 1;
            } else if rest.starts_with("</span>") {
                assert!(open.last().is_none_or(|&at| spans > at),
                        "a span closes inside a range piece that opened outside it: {html}");
                spans -= 1;
            }
            let ch = rest.chars().next().unwrap();
            match ch {
                RANGE_OPEN | RANGE_RESUME => {
                    if ch == RANGE_OPEN {
                        opened += 1;
                    } else {
                        assert!(suspended > 0, "a resumption with nothing suspended: {html}");
                        suspended -= 1;
                    }
                    open.push(spans);
                }
                RANGE_CLOSE | RANGE_SUSPEND => {
                    let at = open.pop().unwrap_or_else(|| panic!("a close with nothing open: {html}"));
                    assert_eq!(at, spans, "a range piece closes in other spans than it opened in: {html}");
                    if ch == RANGE_SUSPEND {
                        suspended += 1;
                    }
                }
                _ => {}
            }
            rest = &rest[ch.len_utf8()..];
        }
        assert_eq!((open.len(), suspended), (0, 0), "ranges left open: {html}");
        opened
    }

    /// The slots' text and the opens and closes between them, in order, the
    /// markup, the white space and the suspensions left out.
    fn text_and_marks(html: &str) -> String {
        let mut tag = false;
        html.chars().filter(|&c| {
            match c {
                '<' => tag = true,
                '>' => { tag = false; return false; }
                _ => {}
            }
            !tag && !c.is_whitespace() && !matches!(c, RANGE_SUSPEND | RANGE_RESUME)
        }).collect()
    }

    /// A link, an emphasis or a span crosses the wire as a pair of marks
    /// around its text, and comes back as that pair around the slots that
    /// hold it, in every place text is set (#167).
    #[test]
    fn a_range_comes_back_around_its_slots() {
        let render = |input: &str| render_document(input, RenderOptions::default());
        let (o, c) = (RANGE_OPEN, RANGE_CLOSE);
        for (input, want) in [
            (format!("見{o}鑑真{c}東渡。"), format!("見{o}鑑真{c}東渡。")),
            (format!("{o}山川{o}异{c}域{c}，风月同天。"), format!("{o}山川{o}异{c}域{c}，风月同天。")),
            (format!("{o}风月同天{c}"), format!("{o}风月同天{c}")),
            // A table cell.
            (format!("{MODE_TABLE}{o}名{c}{CELL_SEP}說明{ROW_SEP}甲{CELL_SEP}{o}乙{c}{MODE_PROSE}"),
             format!("{o}名{c}說明甲{o}乙{c}")),
        ] {
            let html = render(&input);
            assert_eq!(read_ranges(&html), input.matches(o).count(), "{html}");
            assert_eq!(text_and_marks(&html), want, "{html}");
        }
    }

    /// A range within one slot keeps its place in the slot's text, so a
    /// subscript in a Latin word is the letters it was (`H₂O`); one that
    /// begins in one slot and ends in another takes both whole. A group kept
    /// on one line is never cut by a mark, and a range is cut at a group only
    /// where it ends inside one.
    #[test]
    fn a_range_keeps_its_place_in_a_word_and_a_group() {
        let render = |input: &str| render_document(input, RenderOptions::default());
        let (o, c) = (RANGE_OPEN, RANGE_CLOSE);
        let check = |input: String, want: String, suspended: usize| {
            let html = render(&input);
            assert_eq!(read_ranges(&html), input.matches(o).count(), "{html}");
            assert!(text_and_marks(&html).contains(&want), "{want:?} in {html}");
            assert_eq!(html.matches(RANGE_SUSPEND).count(), suspended, "{html}");
        };
        check(format!("漢字與 vert{o}ical{c} 一詞。"), format!("vert{o}ical{c}"), 0);
        check(format!("漢字與 H{o}2{c}O 一詞。"), format!("H{o}2{c}O"), 0);
        check(format!("漢字與 ab{o}c de{c}f 兩詞。"), format!("{o}abcdef{c}"), 0);
        check(format!("ᠮᠣᠩᠭᠣᠯ {o}ᠮᠣᠩ{c}ᠭᠣᠯ ᠪᠢᠴᠢᠭ"), format!("{o}ᠮᠣᠩᠭᠣᠯ{c}"), 0);
        check(format!("見（{o}{MATH_SLOT}{c}）。"), format!("見（{o}{MATH_SLOT}{c}）"), 0);
        check(format!("{o}見（{MATH_SLOT}）。{c}"), format!("{o}見（{MATH_SLOT}）。{c}"), 0);
        check(format!("見（{MATH_SLOT}{o}）。{c}"), format!("{MATH_SLOT}{o}）。{c}"), 0);
        // An empty one at the group's end stays inside the one that holds it.
        check(format!("漢{MATH_SLOT}{o}，{o}{c}{c}字"), format!("{o}，{o}{c}{c}"), 0);
        // One that begins before the group and ends inside it, or begins
        // inside it and ends after it, is two pieces.
        check(format!("{o}見（{MATH_SLOT}）{c}。"), format!("{o}見（{MATH_SLOT}）{c}。"), 1);
        check(format!("{o}見（{c}{MATH_SLOT}）。"), format!("見（{c}{MATH_SLOT}"), 1);
        check(format!("見（{MATH_SLOT}{o}）。見{c}"), format!("{MATH_SLOT}{o}）。見{c}"), 1);
    }

    thread_local! {
        /// The ranges in the order their opening marks were written.
        pub(super) static OPENED: std::cell::RefCell<Vec<usize>> =
            const { std::cell::RefCell::new(Vec::new()) };
    }

    /// The filter takes the ranges in the order their opening marks come
    /// back, so whatever the text and wherever the ranges stand, they come
    /// back in the order they were sent, each once, and well formed. Several
    /// thousand texts of Han, Latin, bichig, spaces, marks, formulas and
    /// paragraphs, with ranges nested, empty and side by side. A range never
    /// holds a paragraph break: an element of the document is inside one
    /// paragraph. A paragraph that goes horizontal passes its marks through
    /// as they stand, so those are not in the order written here.
    #[test]
    fn ranges_come_back_in_the_order_they_went() {
        let pieces = ["漢", "字", "a", "bc", " ", "，", "。", "（", "）", "—", "ᠮᠣᠩ", "ᠭᠣᠯ",
                      "\n", "\u{E00D}"];
        let mut seed: u64 = 0x5eed;
        let mut next = |n: u64| {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            (seed >> 33) % n
        };
        for case in 0..4000 {
            let (mut input, mut depth, mut opened) = (String::from("漢字"), 0, 0);
            for _ in 0..(4 + next(24)) {
                match next(10) {
                    0 | 1 => { input.push(RANGE_OPEN); depth += 1; opened += 1; }
                    2 | 3 if depth > 0 => { input.push(RANGE_CLOSE); depth -= 1; }
                    _ => match pieces[next(pieces.len() as u64) as usize] {
                        "\n" if depth > 0 => input.push(' '),
                        piece => input.push_str(piece),
                    },
                }
            }
            input.extend(std::iter::repeat_n(RANGE_CLOSE, depth));
            OPENED.with(|o| o.borrow_mut().clear());
            let html = render_document(&input, RenderOptions::default());
            let order = OPENED.with(|o| o.borrow().clone());
            // Each paragraph counts its own ranges from 0.
            assert!(order.first().is_none_or(|&f| f == 0)
                    && order.windows(2).all(|w| w[1] == w[0] + 1 || w[1] == 0),
                    "case {case}: {input:?} opened {order:?}\n{html}");
            assert_eq!(read_ranges(&html), opened, "case {case}: {input:?}");
        }
    }

    /// A paragraph that goes horizontal finds its bichig runs in the text
    /// without the marks, and a range over part of a run takes the whole run,
    /// as in a column (#169): a mark in the word cut the inline span, and a
    /// suffix's U+202F joint fell outside it, into the body's face, where the
    /// suffix took its word-initial form. Elsewhere the marks stay in place.
    #[test]
    fn a_horizontal_paragraph_keeps_a_bichig_word_whole_around_a_range() {
        let (o, c) = (RANGE_OPEN, RANGE_CLOSE);
        const NNBSP: char = '\u{202F}';
        let english = "An English paragraph with enough Latin words to go horizontal";
        let span = |word: &str| format!("<span class=\"vertext-mongolian-inline\">{word}</span>");
        for (marked, want) in [
            (format!("ᠮᠣᠩᠭᠣᠯ{NNBSP}{o}ᠤᠨ{c}"), format!("{o}{}{c}", span("ᠮᠣᠩᠭᠣᠯ\u{202F}ᠤᠨ"))),
            (format!("{o}ᠮᠣᠩ{c}ᠭᠣᠯ"), format!("{o}{}{c}", span("ᠮᠣᠩᠭᠣᠯ"))),
            (format!("{o}ᠮᠣᠩᠭᠣᠯ{c}"), format!("{o}{}{c}", span("ᠮᠣᠩᠭᠣᠯ"))),
            (format!("a {o}link{c} b"), format!("a {o}link{c} b")),
            (format!("{o}a ᠮᠣᠩ{c}ᠭᠣᠯ b"), format!("{o}a {}{c} b", span("ᠮᠣᠩᠭᠣᠯ"))),
        ] {
            let html = render_document(&format!("{english} {marked} {english}."),
                                       RenderOptions::default());
            assert!(html.contains("vertext-horizontal-prose"), "{html}");
            assert_eq!(read_ranges(&html), marked.matches(o).count());
            assert!(html.contains(&want), "{want:?} in {html}");
        }
    }

    /// A range left open while one opened inside it is still open closes by
    /// suspending that one and resuming it, and a range that runs on into the
    /// next paragraph is suspended at the column's end and resumed in the
    /// next, so every element the filter rebuilds is well formed.
    #[test]
    fn a_range_never_crosses_another_or_a_column() {
        let render = |input: &str| render_document(input, RenderOptions::default());
        let (o, c) = (RANGE_OPEN, RANGE_CLOSE);
        let html = render(&format!("{o}第一段。\n第二段{c}。"));
        assert_eq!(read_ranges(&html), 1);
        assert_eq!(html.matches(RANGE_SUSPEND).count(), 1, "{html}");
        assert_eq!(html.matches(RANGE_RESUME).count(), 1, "{html}");
        // Two ranges that close inside one Latin word, the outer first once
        // both take the word whole.
        let html = render(&format!("漢字 a{o}b{o}c{c}d{c}e 漢字。"));
        assert_eq!(read_ranges(&html), 2);
        // The filter takes the ranges in the order their opening marks come
        // back. A range inside a Latin word with one opened after it in the
        // word that runs on past it: both take the word, the first outside.
        let marks = |html: &str| html.chars()
            .filter(|c| matches!(*c, RANGE_OPEN | RANGE_CLOSE | RANGE_SUSPEND | RANGE_RESUME))
            .collect::<String>();
        let (s, r) = (RANGE_SUSPEND, RANGE_RESUME);
        let html = render(&format!("漢字 a{o}b{c}c{o}def g{c}。"));
        assert_eq!(read_ranges(&html), 2);
        // (A suspend straight followed by a resume, around a group's tag,
        // changes nothing.)
        assert_eq!(marks(&html).replace(&format!("{s}{r}"), ""), format!("{o}{o}{s}{c}{r}{c}"),
                   "{html}");
        // One opened after it that ends in the word too leaves it in the word.
        let html = render(&format!("漢字 a{o}b{c}c{o}def{c} g。"));
        assert_eq!(text_and_marks(&html).matches(&format!("a{o}b{c}c{o}def{c}")).count(), 1,
                   "{html}");
        // An empty range, an anchor, at the start of a group of slots kept on
        // one line: before the group, and before a range that holds it.
        let html = render(&format!("漢字 {o}{c}foo，漢字。"));
        assert_eq!(read_ranges(&html), 1);
        let html = render(&format!("漢字 {o}{c}{o}foo，{c}漢字。"));
        assert_eq!(read_ranges(&html), 2);
        assert!(html.contains(&format!("{o}{c}{o}<span class=\"vertext-nobreak\">")), "{html}");
        // An empty range inside one that opens at the group's start and
        // closes inside it: after it, in the slot.
        let html = render(&format!("漢字 {o}{o}{c}foo{c}，漢字。"));
        assert_eq!(read_ranges(&html), 2);
        assert_eq!(text_and_marks(&html).matches(&format!("{o}{o}{c}foo{c}")).count(), 1, "{html}");
        // And at the start of a slot a range after it covers whole: both
        // before the slot, in order.
        for input in [format!("漢字 {o}{c}{o}foo{c} 漢字。"), format!("漢字{o}{c}{o}字{c}漢字。")] {
            let html = render(&input);
            assert_eq!(read_ranges(&html), 2);
            assert_eq!(text_and_marks(&html).matches(&format!("{o}{c}{o}")).count(), 1, "{html}");
        }
        // Any string of marks, balanced or not, comes back balanced.
        for input in [format!("{c}{c}甲{o}"), format!("{o}{o}{o}甲乙"), format!("甲{o}\n\n乙{c}丙")] {
            read_ranges(&render(&input));
        }
    }

    /// Without marks the page is what it always was; the marks decide nothing
    /// about which way a paragraph goes.
    #[test]
    fn ranges_change_nothing_else() {
        let render = |input: &str| render_document(input, RenderOptions::default());
        let (o, c) = (RANGE_OPEN, RANGE_CLOSE);
        let strip = |html: String| html.replace([o, c, RANGE_SUSPEND, RANGE_RESUME], "");
        for plain in ["山川异域，风月同天。", "An English sentence with a link in it.",
                      "漢字與 vertical 一詞。\n第二段。"] {
            // A range around a word of each, and an unmatched close.
            let marked = plain.replacen('风', &format!("{o}风"), 1)
                .replacen("link", &format!("{o}link{c}"), 1)
                .replacen("一詞", &format!("一詞{c}"), 1);
            let marked = if marked.matches(o).count() > marked.matches(c).count() {
                format!("{marked}{c}")
            } else {
                marked
            };
            assert_eq!(strip(render(&marked)), render(plain), "{marked}");
        }
    }
}

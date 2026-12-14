#!/usr/bin/env python3
"""The filter golden: does the half of the chain we never run still encode?

What was missing
----------------
A real document reaches the page like this:

    pandoc -> vertext.lua -> the PUA wire protocol -> vertext (the binary) -> HTML

`tools/shaping-golden.py` starts at the font. `tools/delivery-golden.py` and
`tools/browser-golden.py` start at the BINARY: they hand it text on stdin. So
every gate in this repository begins after the filter, and the filter half --
where author text enters the wire protocol, and where the 15 reserved codepoints
are written -- has never been executed by anything that can fail.

It is not the safe half. #25 (two copies of the filter, drifted) proved this is
the piece that moves: the theme's vendored copy sat a whole commit behind, then
drifted again by comments, and the only assertion that would have caught it
lived in `examples/test-extension.sh`, which needs `quarto render` and therefore
has never run. Closing #25 pinned that the two copies are byte-identical. It did
not pin that either copy still encodes anything.

How this runs the filter without Quarto
---------------------------------------
`extensions/vertext/vertext.lua` is a Quarto extension: it calls `quarto.*` for
three things, so plain pandoc cannot load it. `tools/quarto-shim.lua` supplies
those three -- and nothing else -- then `dofile`s the real filter, unmodified.
That is the same route a reviewer took by hand when the U+202F crossing was recorded
in PROGRESS; this makes it a gate instead of a memory.

pandoc itself: Debian's `pandoc` (2.17 on the CI image) is used, not Quarto's
own 3.x. Both were run against every fixture here and the HTML came back BYTE
IDENTICAL, which is why the cheap one is good enough. If they ever diverge, pin
a 3.x tarball the way `.forgejo/workflows/ci.yml` pins the browser.

What it pins
------------
  1. The binary really ran. Empty stderr: the filter's own fallback writes
     `quarto.log.warning` and then ships plain horizontal text, which is the
     exact accident this gate exists to catch -- and it looks like a clean
     render to everything else.
  2. Every Mongolian run arrives whole. In a vertical measure the spans are
     exactly that block's runs, in order, byte for byte; in a horizontal one
     (a code block, or a Latin-majority list item) the run must still appear
     contiguously in the output.
  3. The block kinds survive the wire. A heading comes back a heading, a table
     a table, a bullet list a bullet list, an ordered list an ordered list, a
     code block code. Those are the modes the reserved codepoints encode, so a
     drift between the filter's `RESERVED_COUNT` and the binary's `RESERVED_END`
     shows up here as structure that stopped arriving.
  4. What came back shapes as the shaping golden recorded, so this gate cannot
     drift from the other two.
  5. The filter refuses a binary that does not speak its wire version, and
     degrades horizontal instead of rendering a mismatched pair (#9, step 3).
     Nothing else checks that the two halves came from the same release, and a
     mismatched pair renders wrong with every other gate green.
  6. The hand-typed version declarations tools/versions.py lists, the
     filter's VERSION among them, are one version. A handshake resting on a
     constant that can drift would refuse correct pairs.
  7. The filter's `wire_of` agrees with every pair in tools/wire-pairs.json,
     the table tools/versions.py and the wasm glue are held to as well. Item 5
     only ever sees main's pre-release; this puts each pair's versions on both
     sides, so the release branch (0.3.0's filter accepting 0.3.1's binary) is
     exercised too.

Usage
-----
    cargo build --release -p vertext-cli
    python3 tools/filter-golden.py
    python3 tools/filter-golden.py --prove   # show the gate can go red

Needs pandoc and uharfbuzz. See .forgejo/workflows/ci.yml.
"""

import argparse
import html as htmllib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import versions  # noqa: E402  (tools/versions.py)

ROOT = pathlib.Path(__file__).resolve().parent.parent
BINARY = ROOT / "target" / "release" / "vertext"
SHIM = ROOT / "tools" / "quarto-shim.lua"

_spec = importlib.util.spec_from_file_location(
    "shaping_golden", ROOT / "tools" / "shaping-golden.py")
_sg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_sg)

SPAN = re.compile(r'<span class="vertext-mongolian">(.*?)</span>')
CLASSES = re.compile(r'class="(vertext[^"]*)"')

FRONT = "---\nvertext: true\nvertext-progression: lr\n---\n\n"

# Every block kind the filter encodes specially, each carrying bichig. The
# classes are what the wire protocol's mode markers turn into on the other side:
# if a marker stopped being written, or the binary's reserved range moved, the
# text still arrives and the STRUCTURE does not. The code block sits beside
# prose in a Div with no class, one of the places code still crosses the wire in
# this mode: at the top level, or in a box (a Div with a class), it goes to
# pandoc whole (CODE and BOXES below).
STRUCTURE = FRONT + """# ᠨᠣᠮ heading

ᠰᠠᠶᠢᠨ

- ᠭᠡᠷ item one
- ᠮᠣᠷᠢ item two

1. ᠠᠪᠤ first
2. ᠡᠵᠢ second

| a | b |
|---|---|
| ᠨᠡᠷ᠎ᠡ | x |

::: {#aside}
code below

```
ᠲᠠ code
```
:::
"""

# Declared rather than re-extracted: this fixture is hand-written, so its runs
# are known, and a helper that lifts them would be a second definition of
# something `shaping-golden.py` already owns.
STRUCTURE_RUNS = ["ᠨᠣᠮ", "ᠰᠠᠶᠢᠨ", "ᠭᠡᠷ", "ᠮᠣᠷᠢ", "ᠠᠪᠤ", "ᠡᠵᠢ", "ᠨᠡᠷ᠎ᠡ", "ᠲᠠ"]

STRUCTURE_WANTS = [
    ("vertext-column-heading", "a heading came back a heading"),
    ("vertext-column-h1", "and at its own level"),
    ("vertext-table", "a table came back a table"),
    ("vertext-cell", "with cells"),
    ("vertext-horizontal-list-bullet", "a bullet list stayed a bullet list"),
    ("vertext-horizontal-list-ordered", "an ordered list stayed ordered"),
    ("vertext-horizontal-code", "a code block stayed code"),
]


# Formulas in every place the filter encodes text: a vertical paragraph, a
# display formula inside one and on its own, a heading, a list item, a table
# cell, a Latin-majority paragraph set horizontally, and the title. The U+E00D
# typed into the prose is the place marker itself, written by an author: it
# must be stripped like every other reserved codepoint, not counted as a place,
# or every formula after it lands one place late.
MATH = """---
title: 估計 $\\hat{A}_t$
vertext: true
---

策略 $\\pi_\\theta(a_t \\mid s_t)$ 的梯度，以優勢 $A_t$ 加權\ue00d。

$$
\\hat{A}_t = \\sum_{l=0}^{\\infty} (\\gamma\\lambda)^l \\delta_{t+l}
$$

前文 $a$ 接著
$$b = c$$
後文 $d$。

## 小節 $e$

- 一項 $f$
- 二項

| 甲 | 乙 |
|---|---|
| $g$ | 丙 |

The policy $\\pi$ and its gradient $\\nabla J$ are written in English here.
"""

MATH_INLINE = ["\\hat{A}_t", "\\pi_\\theta(a_t \\mid s_t)", "A_t", "a", "d", "e", "f",
               "g", "\\pi", "\\nabla J"]
MATH_DISPLAY = ["\n\\hat{A}_t = \\sum_{l=0}^{\\infty} (\\gamma\\lambda)^l \\delta_{t+l}\n",
                "b = c"]
MATH_SPAN = re.compile(r'<span class="math (inline|display)">\\[(\[](.*?)\\[)\]]</span>', re.S)


def math_problems(pandoc):
    """Every formula comes back as a formula, in its place and in order.

    The filter flattened each paragraph with `stringify`, which turns a Math
    node into its TeX: a vertical page showed `\\pi_\\theta` one character to a
    slot, and no math engine on the page could read it. Now only a formula's
    place crosses the wire and the filter puts the node back, so the page's
    math spans must be the document's formulas, in the document's order, each
    inside the box the layout made for it.
    """
    html, stderr = render(pandoc, MATH, extra=["--mathjax"])
    fails = []
    if stderr.strip():
        return [f"math: the filter complained\n     {stderr.strip()[:200]}"]
    if "data-column-advance" not in html:
        return ["math: no strip was rendered, so nothing below was tested"]
    # A heading also stays a real Header in a hidden anchor, for the table of
    # contents, so its formula is there twice by design. The anchors are not
    # the page's text; count without them. pandoc 3 writes an anchor as a
    # <section>, 2.17 (CI's) as a <div>.
    text = re.sub(r'<(div|section)\b[^>]*class="vertext-toc-anchor"[^>]*>.*?</\1>', "",
                  html, flags=re.S)
    found = MATH_SPAN.findall(text)
    inline = [tex for kind, tex in found if kind == "inline"]
    display = [tex for kind, tex in found if kind == "display"]
    if inline != MATH_INLINE:
        fails.append(f"math: the inline formulas are not the document's, in "
                     f"order\n     got {inline}\n     want {MATH_INLINE}")
    if display != MATH_DISPLAY:
        fails.append(f"math: the display formulas are not the document's, in "
                     f"order\n     got {display}\n     want {MATH_DISPLAY}")
    if "\ue00d" in html:
        fails.append(f"math: {html.count(chr(0xE00D))} U+E00D left on the page "
                     f"-- a place no formula filled, or the author's own marker")
    boxed = len(re.findall(r'<span class="vertext-math"><span class="math inline">',
                           html))
    # The title, the paragraph's two, the two around the display formula, the
    # heading's, the list item's and the cell's are in columns; the English
    # paragraph's two are in a horizontal line and need no box.
    if boxed != 8:
        fails.append(f"math: {boxed} inline formulas sit in a `vertext-math` "
                     f"box, want 8")
    blocks = len(re.findall(r'<div class="vertext-horizontal vertext-horizontal-math">'
                            r'<span class="math display">', html))
    if blocks != 2:
        fails.append(f"math: {blocks} display formulas are horizontal blocks, "
                     f"want 2")
    return fails


# A hand-written panel: raw tags with markdown between them, and the prose
# around it. The README says such a block passes through whole and horizontal,
# text included; a pass that laid out the text between the tags was written
# once and never called, and the comment describing it read as though it ran.
PANEL = """---
vertext: true
---

前文

::: {.panel}
```{=html}
<div class="card">
```
卡片裏的中文
```{=html}
</div>
```
:::

後文
"""


def panel_problems(pandoc):
    """A Div holding raw HTML comes back whole, horizontal, and only once."""
    html, stderr = render(pandoc, PANEL)
    if stderr.strip():
        return [f"panel: the filter complained\n     {stderr.strip()[:200]}"]
    fails = []
    # Each raw block runs to the strip that follows it.
    raw = [part.split('<div class="vertext" ')[0]
           for part in html.split('<div class="vertext-raw">')[1:]]
    if len(raw) != 1:
        fails.append(f"panel: {len(raw)} `vertext-raw` blocks, want the panel as one")
    elif '<div class="card">' not in raw[0] or "卡片裏的中文" not in raw[0]:
        fails.append("panel: the `vertext-raw` block is not the panel, card and "
                     "text unbroken")
    cards = html.count('<div class="card">')
    if cards != 1:
        fails.append(f"panel: the card's tag is on the page {cards} times, want once")
    if '<span class="vertext-upright">前</span>' not in html \
            or '<span class="vertext-upright">後</span>' not in html:
        fails.append("panel: the prose around the panel is not in columns")
    return fails


# Code at the top level, where pandoc highlights it: a fenced block, a notebook
# cell, and a tabset of code as Quarto 1.11.9 hands it to a filter (dumped from
# a render: a Div typed `Tabset` whose slots alternate content and title). A
# Div with no class, prose beside its code, is still poured into the running
# strip, its code in a code strip.
# Quarto's attribute names begin with `__`, which pandoc's markdown cannot
# write, so the fixture writes `quarto-custom-…` and QUARTO_NAMES renames them
# before the filter runs.
TABSET_SLOT = '::: {quarto-custom-scaffold="true"}'
QUARTO_NAMES = """function Div(el)
  local attributes = {}
  for _, pair in ipairs(el.attr.attributes) do
    local key = pair[1]
    if key:match("^quarto%-custom") then key = "__" .. key:gsub("%-", "_") end
    table.insert(attributes, { key, pair[2] })
  end
  el.attr = pandoc.Attr(el.identifier, el.classes, attributes)
  return el
end
"""
CODE = f"""---
vertext: true
---

前文

```python
import torch
```

::: {{.cell}}
```python
x = 1
```

::: {{.cell-output .cell-output-stdout}}
```
1
```
:::
:::

::: {{quarto-custom="true" quarto-custom-type="Tabset" quarto-custom-context="Block"}}
{TABSET_SLOT}
```python
def f(): return 2
```
:::
{TABSET_SLOT}
PyTorch
:::
{TABSET_SLOT}
```rust
fn f() -> u32 {{ 2 }}
```
:::
{TABSET_SLOT}
Burn
:::
:::

::: {{#aside}}
說明

```
in prose
```
:::

後文
"""
# What each top-level block must come back as: highlighted, so a keyword or an
# import is a token span.
CODE_RAW = [
    ("the fenced block", ['<pre class="sourceCode python">', "torch"]),
    ("the notebook cell", ['<pre class="sourceCode python">', "x ", "<code>1</code>"]),
    ("the tabset", ['<pre class="sourceCode python">', '<pre class="sourceCode rust">',
                    "PyTorch", "Burn"]),
]
TOKEN = re.compile(r'<span class="(kw|im|fu|dv|dt|op)">')


def code_problems(pandoc):
    """Top-level code reaches pandoc whole and highlighted; code beside prose
    is still laid out."""
    with tempfile.NamedTemporaryFile("w", suffix=".lua", encoding="utf-8",
                                     delete=False) as f:
        f.write(QUARTO_NAMES)
    try:
        html, stderr = render(pandoc, CODE, extra=(f"--lua-filter={f.name}",))
    finally:
        os.unlink(f.name)
    if stderr.strip():
        return [f"code: the filter complained\n     {stderr.strip()[:200]}"]
    fails = []
    raw = [part.split('<div class="vertext" ')[0]
           for part in html.split('<div class="vertext-raw">')[1:]]
    if len(raw) != len(CODE_RAW):
        fails.append(f"code: {len(raw)} `vertext-raw` blocks, want {len(CODE_RAW)}: "
                     f"the fenced block, the cell and the tabset, each passed whole")
    for (what, wants), block in zip(CODE_RAW, raw):
        missing = [w for w in wants if w not in block]
        if missing:
            fails.append(f"code: the `vertext-raw` block for {what} lacks {missing}")
        if not TOKEN.search(block):
            fails.append(f"code: {what} came back without a highlighted token")
    strips = html.count("vertext-horizontal-code")
    if strips != 1:
        fails.append(f"code: {strips} code strips, want 1, the code beside prose")
    if '<span class="vertext-upright">前</span>' not in html \
            or '<span class="vertext-upright">後</span>' not in html:
        fails.append("code: the prose around the code is not in columns")
    return fails


# Images, a callout and a tabset of prose (#124). An image in a sentence comes
# back as an image in a box in its column; one on its own (pandoc 3's `Figure`,
# pandoc 2's implicit figure) is passed whole. A callout and a tabset arrive as
# Quarto's nodes, written here as CODE's tabset is: the callout's title slot
# and the tabs' names stay as they came, the text slots are laid out.
FIGURES = f"""---
vertext: true
---

句中有圖 ![小](a.svg) 在此。

![單獨的圖](b.svg)

::: {{quarto-custom="true" quarto-custom-type="Callout" quarto-custom-context="Block"}}
{TABSET_SLOT}
注意
:::
{TABSET_SLOT}
框裏的中文。
:::
:::

::: {{quarto-custom="true" quarto-custom-type="Tabset" quarto-custom-context="Block"}}
{TABSET_SLOT}
頁甲的中文。
:::
{TABSET_SLOT}
名甲
:::
:::

後文
"""


def figures_problems(pandoc):
    """An image in a sentence is a box in its column, a figure is passed whole,
    and a callout's and a tabset's text slots are laid out in place."""
    with tempfile.NamedTemporaryFile("w", suffix=".lua", encoding="utf-8",
                                     delete=False) as f:
        f.write(QUARTO_NAMES)
    try:
        html, stderr = render(pandoc, FIGURES, extra=(f"--lua-filter={f.name}",))
    finally:
        os.unlink(f.name)
    if stderr.strip():
        return [f"figures: the filter complained\n     {stderr.strip()[:200]}"]
    fails = []
    if not re.search(r'<span class="vertext-math"><img [^>]*src="a\.svg"', html):
        fails.append("figures: the image in the sentence is not a box in its column")
    raws = html.split('<div class="vertext-raw">')[1:]
    if len(raws) != 1 or 'src="b.svg"' not in raws[0]:
        fails.append(f"figures: {len(raws)} `vertext-raw` blocks, want 1, the figure whole")
    for ch, what in [("單", "the figure's text"), ("名", "the tab's name"), ("注", "the callout's title")]:
        if f'<span class="vertext-upright">{ch}</span>' in html:
            fails.append(f"figures: {what} was laid out; it stays as it came")
    for ch, what in [("框", "the callout's text"), ("頁", "the tab's text"),
                     ("句", "the sentence"), ("後", "the prose after")]:
        if f'<span class="vertext-upright">{ch}</span>' not in html:
            fails.append(f"figures: {what} is not in a column")
    for name in ("注意", "名甲"):
        if name not in html:
            fails.append(f"figures: `{name}` is gone; a title or a tab's name stays")
    return fails


# Boxes an author drew (#135): a Div with a class keeps its class and has its
# own strips, and hand-written `<p class>` and `<h2 class>` come back as a box
# and a heading, not as tags around a strip. A paragraph of nothing but spans
# is a row of small boxes, one per span, each with its classes. The same source
# set horizontally is the same structure, so one stylesheet serves both.
BOXES = """---
vertext: true
---

前文

::: {.card}
<h2 class="title">卡片標題</h2>
<p class="desc">卡片裏的中文</p>

<div class="head"><span class="name">甲某</span> <span class="role">編輯</span></div>

<div class="skills"><span>協調</span><span>治理</span></div>

```python
import torch
```
:::

後文
"""


def boxes_problems(pandoc):
    """A classed Div is a box with its own strips; its tags and spans keep their
    classes; its code goes to pandoc whole."""
    html, stderr = render(pandoc, BOXES)
    if stderr.strip():
        return [f"boxes: the filter complained\n     {stderr.strip()[:200]}"]
    fails = []
    for want, what in [
        ('<div class="card">', "the box keeps its class"),
        ('<div class="desc">', "a hand-written `<p class>` is a box with its class"),
        ('<div class="vertext-inline name">', "a named span is a small box with its class"),
        ('<div class="vertext-inline role">', "a second named span is its own box"),
        ("vertext-column-h2", "a hand-written `<h2>` is a heading column"),
        ('<pre class="sourceCode', "code in a box goes to pandoc whole"),
    ]:
        if want not in html:
            fails.append(f"boxes: no `{want}`: {what}")
    if '<p class="desc">' in html:
        fails.append("boxes: the `<p>` tag is still on the page around a strip")
    # The heading's one other copy is its table-of-contents anchor.
    if html.count('<h2 class="title') != 1 or "vertext-toc-anchor" not in html:
        fails.append("boxes: the `<h2>` is not one heading with its anchor")
    if html.count('<div class="card">') != 1:
        fails.append("boxes: the card is on the page more than once")
    skills = html.split('<div class="skills">')[1] if '<div class="skills">' in html else ""
    if skills.split('<div class="vertext-raw">')[0].count('<div class="vertext-inline">') != 2:
        fails.append("boxes: the row of two unnamed spans is not two small boxes")
    raws = html.count('<div class="vertext-raw">')
    if raws != 1:
        fails.append(f"boxes: {raws} `vertext-raw` blocks, want 1, the code; "
                     f"the card's text must be laid out")
    for ch in "前後卡某協":
        if f'<span class="vertext-upright">{ch}</span>' not in html:
            fails.append(f"boxes: {ch} is not in a column")
    return fails


# A page title with more Latin than Han over a Chinese section. Set by its
# own script it stood horizontal over a vertical page; the binary now sets a
# heading by the body it heads too, and the filter lets the title open the
# first section's strip so that it has one.
TITLE = """---
title: "2.3 構建系統——Cargo vs CMake / Bazel / Meson / Make"
vertext-page: true
---

## 學習目標

讀完本課後，你將能夠陳述構建系統的職責。
"""


def title_problems(pandoc):
    """The title is a column of the first strip, before the section's heading,
    and the section's anchor comes before that strip."""
    html, stderr = render(pandoc, TITLE, extra=("-s",))
    if stderr.strip():
        return [f"title: the filter complained\n     {stderr.strip()[:200]}"]
    fails = []
    if "vertext-horizontal-h1" in html:
        fails.append("title: set horizontally, by its own script")
    title = html.find("vertext-column-h1")
    section = html.find("vertext-column-h2")
    anchor = html.find('class="vertext-toc-anchor"')
    if title < 0:
        fails.append("title: not a column")
    elif not 0 <= anchor < title < section:
        fails.append(f"title: want the section's anchor, then the title's column, then the "
                     f"section's, found them at {anchor}, {title}, {section}")
    elif html.count('<div class="vertext ', 0, section) != html.count('<div class="vertext ', 0, title):
        fails.append("title: not in the same strip as the first section")
    return fails


# Each paragraph decides its own way. Paragraphs between two blocks of
# another kind reach the binary as one prose segment, and were set one way
# together: the Chinese paragraph beside a longer English one went
# horizontal, and an English one between two Chinese ones went into columns.
PARA_CHINESE = "山川异域，风月同天。岂曰无衣，与子同裳。"
PARA_ENGLISH = ("It is a truth universally acknowledged that a single man in "
                "possession of a good fortune must be in want of a wife.")
PARAGRAPHS = [
    ("Chinese, then English", [PARA_CHINESE, PARA_ENGLISH]),
    ("English, then a short Chinese one", [PARA_ENGLISH, "中文。"]),
    ("English between two Chinese", [PARA_CHINESE, PARA_ENGLISH, PARA_CHINESE]),
]


def paragraphs_problems(pandoc):
    """Each English paragraph is a horizontal block of its own, and no Chinese
    paragraph is in one."""
    fails = []
    for label, paragraphs in PARAGRAPHS:
        document = "---\nvertext: true\n---\n\n" + "\n\n".join(paragraphs) + "\n"
        html, stderr = render(pandoc, document)
        if stderr.strip():
            fails.append(f"paragraphs, {label}: the filter complained\n     {stderr.strip()[:200]}")
            continue
        bodies = [rest.split("<div>", 1)[1].split("</div>", 1)[0]
                  for rest in html.split('vertext-horizontal-prose"')[1:]]
        if bodies != [PARA_ENGLISH]:
            fails.append(f"paragraphs, {label}: want the English paragraph alone horizontal, "
                         f"found horizontal blocks {bodies}")
    return fails


# Footnotes in every place a column holds one: a paragraph, beside a formula,
# inline, in a heading and in a list item. The heading's matters twice over: it
# is also kept as a real Header in a hidden anchor, for the table of contents,
# and a note copied there would be a second footnote with a mark nobody sees.
NOTES = """---
vertext: true
---

正文有一個腳注[^1]，後面還有字 $x$。

[^1]: 第一個腳注，裏面有公式 $y$。

另一段有行內腳注^[行內腳注的內容。]，然後結束。

## 小節有腳注[^2]

[^2]: 標題裏的腳注。

- 列表項也有腳注^[列表裏的腳注。]
- 二項
"""

NOTES_TEXTS = ["第一個腳注", "行內腳注的內容", "標題裏的腳注", "列表裏的腳注"]
NOTE_REF = re.compile(r'<a href="#fn\d+" class="footnote-ref"')
NOTE_ITEM = re.compile(r'<li id="fn\d+"')


def split_notes(html):
    """The page before its footnotes, and the footnotes. pandoc 3.1 writes
    them in an `<aside>`, 2.17 and 3.9 in a `<section>`."""
    return (re.split(r'(?=<(?:section|aside)[^>]*class="footnotes)', html,
                     maxsplit=1) + [""])[:2]


def notes_problems(pandoc):
    """Every footnote keeps its mark in the column and its text at the end.

    The filter flattened each paragraph with `stringify`, which drops a Note:
    a vertical page had no mark, no footnotes and no trace of their text, and
    the reader could not know anything was missing. Now only a note's place
    crosses the wire and the filter puts the node back, so pandoc writes the
    mark where the place came out and the notes where it always does.
    """
    html, stderr = render(pandoc, NOTES, extra=["--mathjax"])
    if stderr.strip():
        return [f"notes: the filter complained\n     {stderr.strip()[:200]}"]
    if "data-column-advance" not in html:
        return ["notes: no strip was rendered, so nothing below was tested"]
    fails = []
    body, notes = split_notes(html)
    marks = len(NOTE_REF.findall(html))
    if marks != len(NOTES_TEXTS):
        fails.append(f"notes: {marks} footnote marks on the page, want "
                     f"{len(NOTES_TEXTS)} -- one per note, none from the hidden "
                     f"heading anchor")
    boxed = len(re.findall(r'<span class="vertext-math"><a href="#fn\d+" '
                           r'class="footnote-ref"', body))
    if boxed != len(NOTES_TEXTS):
        fails.append(f"notes: {boxed} footnote marks sit in a box in the columns, "
                     f"want {len(NOTES_TEXTS)}")
    listed = len(NOTE_ITEM.findall(notes))
    if listed != len(NOTES_TEXTS):
        fails.append(f"notes: {listed} footnotes at the end of the page, want "
                     f"{len(NOTES_TEXTS)}")
    for text in NOTES_TEXTS:
        if text not in notes:
            fails.append(f"notes: `{text}` is not among the footnotes")
    # A formula inside a note belongs to the note, not to the text around its
    # mark: counted with the paragraph's formulas, it would take a place that
    # is not its own and every formula after it would shift by one.
    if r'<span class="math inline">\(y\)</span>' not in notes:
        fails.append("notes: the formula inside the first note is not in the "
                     "footnotes")
    if r'<span class="vertext-math"><span class="math inline">\(x\)</span>' not in body:
        fails.append("notes: the formula after the first mark is not in its "
                     "place in the column")
    if "" in html:
        fails.append(f"notes: {html.count(chr(0xE00D))} U+E00D left on the page")
    return fails


# Citations in a paragraph, in brackets and narrative and with a locator, and
# a display formula with the label Quarto's crossref reads off it, standing as
# its own paragraph and inside a list item, a quote and a table cell. A
# paragraph cuts at its formula; the others do not, and their formula is a box
# in the column, so the label has to stay with the formula on both paths. pandoc runs `--citeproc` after
# the Lua filters named before it, which is where Quarto runs citeproc too;
# the crossref itself is Quarto's and is checked in
# examples/test-extension.sh.
REFERENCES = """references:
  - id: knuth
    type: book
    author:
      - family: Knuth
        given: Donald E.
    title: The TeXbook
    issued:
      date-parts: [[1984]]
"""

CITES = f"""---
vertext: true
{REFERENCES}---

見 [@knuth] 第一章。@knuth 也這樣寫。

$$
y = x
$$ {{#eq-x}}

後文再引 [@knuth, 頁 12]。

- 列表項裏的公式 $$z = x$$ {{#eq-z}} 之後還有字

> 引文裏的公式 $$w = x$$ {{#eq-w}}

$$u = x$$ {{#eq-u alt="u 等於 x"}}

| 格子 |
|---|
| 表格裏的公式 $$v = x$$ {{#eq-v}} |

腳注裏也有帶標籤的公式^[注裏 $$n = x$$ {{#eq-n}} 完。]。
"""

CITATIONS = 3
CITATION = '<span class="citation" data-cites="knuth">'


def boxed_label(formula, label):
    """A display formula set as a box in its column, its label beside it."""
    return re.compile(r'<span class="vertext-math"><span class="math display">\\\['
                      + re.escape(formula) + r'\\\]</span> ' + re.escape(label)
                      + '</span>')


LABELLED = {
    "{#eq-x}": re.compile(r'<div class="vertext-horizontal vertext-horizontal-math">'
                          r'<span class="math display">\\\[\s*y = x\s*\\\]</span> '
                          r'\{#eq-x\}'),
    "{#eq-z}": boxed_label("z = x", "{#eq-z}"),
    "{#eq-w}": boxed_label("w = x", "{#eq-w}"),
    "{#eq-v}": boxed_label("v = x", "{#eq-v}"),
    # The label crossref also reads in several nodes: Strs, a space and the
    # quotes of an `alt`, which pandoc writes as curly quotes.
    "{#eq-u alt=“u 等於 x”}": re.compile(
        r'<div class="vertext-horizontal vertext-horizontal-math">'
        r'<span class="math display">\\\[u = x\\\]</span> '
        r'\{#eq-u alt=“u 等於 x”\}'),
}

# A labelled formula inside a footnote belongs to the footnote. The note is
# kept whole, so pandoc writes it as it writes any footnote, the label beside
# its formula as the author put it, and crossref finds it there. Bound like
# the column's own, it went out to the page wrapped in the filter's Span.
NOTE_LABEL = re.compile(r'<span class="math display">\\\[n = x\\\]</span> \{#eq-n\}')

# A citation in a heading, under a note style: citeproc turns each citation
# outside a footnote into one. The heading is also copied into a hidden anchor
# for the table of contents, and a citation copied there became a footnote of
# its own, with a mark nobody sees, and every footnote after it moved by one.
NOTE_STYLE = """<?xml version="1.0" encoding="utf-8"?>
<style xmlns="http://purl.org/net/xbiblio/csl" class="note" version="1.0">
  <info><title>note</title><id>note</id><updated>2026-01-01T00:00:00+00:00</updated></info>
  <citation><layout><names variable="author"><name/></names></layout></citation>
</style>
"""

NOTE_CITES = f"""---
vertext: true
{REFERENCES}---

## 小節 [@knuth]

正文引一次 [@knuth]，還有一條腳注[^1]。

[^1]: 作者寫的腳注。
"""

# Footnotes in order, as horizontal pandoc writes them: the heading's
# citation, the paragraph's, the author's note.
NOTE_CITES_NOTES = ["Knuth", "Knuth", "作者寫的腳注"]


def cites_problems(pandoc):
    """Every citation reaches citeproc, and a formula's label stays on it.

    The filter flattened each paragraph with `stringify`, which turns a Cite
    into the text the author typed: `[@knuth]` sat in the column one character
    to a slot, citeproc found nothing to cite, and the bibliography was not
    written at all. Now only a citation's place crosses the wire and the
    filter puts the node back, so citeproc formats it where the place came
    out. A display formula's `{#eq-x}` goes back beside the formula, where
    Quarto's crossref looks for it, instead of into the column as text.
    """
    html, stderr = render(pandoc, CITES, extra=["--mathjax"], after=["--citeproc"])
    if stderr.strip():
        return [f"cites: the filter complained\n     {stderr.strip()[:200]}"]
    if "data-column-advance" not in html:
        return ["cites: no strip was rendered, so nothing below was tested"]
    fails = []
    text = htmllib.unescape(re.sub(r"<[^>]+>", "", html))
    found = html.count(CITATION)
    if found != CITATIONS:
        fails.append(f"cites: {found} citations formatted, want {CITATIONS}")
    boxed = html.count('<span class="vertext-math">' + CITATION)
    if boxed != CITATIONS:
        fails.append(f"cites: {boxed} citations sit in a box in the columns, "
                     f"want {CITATIONS}")
    if "@knuth" in text:
        fails.append("cites: `@knuth` is on the page as typed")
    if 'id="ref-knuth"' not in html:
        fails.append("cites: no bibliography entry for knuth")
    if not NOTE_LABEL.search(split_notes(html)[1]):
        fails.append("cites: the footnote's formula is not written with its label "
                     "beside it, as horizontal pandoc writes it")
    if "vertext-labelled-formula" in html:
        fails.append(f"cites: the filter's Span is on the page "
                     f"{html.count('vertext-labelled-formula')} times")
    for label, beside in LABELLED.items():
        if not beside.search(html):
            fails.append(f"cites: `{label}` is not beside its display formula")
        if text.count(label) != 1:
            fails.append(f"cites: `{label}` is on the page {text.count(label)} "
                         f"times, want once, beside the formula")
    if "" in html:
        fails.append(f"cites: {html.count(chr(0xE00D))} U+E00D left on the page")
    return fails


def note_style_problems(pandoc):
    """Under a note style, a citation in a heading is one footnote, not two."""
    with tempfile.NamedTemporaryFile("w", suffix=".csl", encoding="utf-8",
                                     delete=False) as f:
        f.write(NOTE_STYLE)
        csl = f.name
    try:
        html, stderr = render(pandoc, NOTE_CITES,
                              after=["--citeproc", f"--csl={csl}"])
    finally:
        os.unlink(csl)
    if stderr.strip():
        return [f"note style: the filter complained\n     {stderr.strip()[:200]}"]
    if "data-column-advance" not in html:
        return ["note style: no strip was rendered, so nothing below was tested"]
    fails = []
    _, notes = split_notes(html)
    items = NOTE_ITEM.split(notes)[1:]
    texts = [htmllib.unescape(re.sub(r"<[^>]+>", "", item)) for item in items]
    got = [next((w for w in NOTE_CITES_NOTES if w in t), t.strip()[:20])
           for t in texts]
    if got != NOTE_CITES_NOTES:
        fails.append(f"note style: footnotes {got}, want {NOTE_CITES_NOTES} -- "
                     f"one per citation and note, none from the hidden heading "
                     f"anchor")
    marks = len(NOTE_REF.findall(html))
    if marks != len(NOTE_CITES_NOTES):
        fails.append(f"note style: {marks} footnote marks on the page, want "
                     f"{len(NOTE_CITES_NOTES)}")
    return fails


# Links, emphases and spans in every place text is set (#167): a heading, a
# paragraph, a list item, a table cell and an English paragraph that goes
# horizontal; a link around a formula; a subscript and a superscript inside
# a Latin word; and a link with an id.
RANGED = """---
vertext: true
---

# 見[鑑真](https://example.com/h){#h-jz}的標題

山川异域，**风月同天**。寄诸佛子，*共结来缘*。見[鑑真](https://example.com/jianzhen "渡海"){#jz .person}東渡，[所司]{.role}在此。H~2~O 與 x^2^。連結裏的公式[設 $x$ 為](https://example.com/m)。又 a*b*c[def g](https://example.com/dg)。

- 列表裏的[連結](https://example.com/li)與**加粗**。

| 名 | 說明 |
|---|---|
| [甲](https://example.com/a) | *乙* |

An English paragraph with a [link](https://example.com/en) and **bold** words in it, and a bichig word with its suffix in bold, ᠮᠣᠩᠭᠣᠯ\u202f**ᠤᠨ**.
"""

# Each element the page must hold, as its opening tag and the text inside it
# with the markup taken out.
RANGED_WANT = [
    ('<a href="https://example.com/h" id="h-jz">', "鑑真"),
    ("<strong>", "风月同天"),
    ("<em>", "共结来缘"),
    ('<a href="https://example.com/jianzhen" id="jz" class="person" title="渡海">', "鑑真"),
    ('<span class="role">', "所司"),
    ("<sub>", "2"),
    ("<sup>", "2"),
    ('<a href="https://example.com/m">', "設\\(x\\)為"),
    # An emphasis inside a Latin word with a link opened after it in the word
    # that runs on past it: both take the word, in the order they were written.
    ("<em>", "abcdef"),
    ('<a href="https://example.com/dg">', "abcdef"),
    ('<a href="https://example.com/li">', "連結"),
    ("<strong>", "加粗"),
    ('<a href="https://example.com/a">', "甲"),
    ("<em>", "乙"),
    ('<a href="https://example.com/en">', "link"),
    ("<strong>", "bold"),
    ("<strong>", "ᠮᠣᠩᠭᠣᠯᠤᠨ"),
]

# The bichig word in the English paragraph, whole in one span with its
# suffix's joint, inside the strong emphasis that took it (#169).
RANGED_WORD = ('<strong><span class="vertext-mongolian-inline">'
               '\u182e\u1823\u1829\u182d\u1823\u182f\u202f\u1824\u1828</span></strong>')


def ranges_problems(pandoc):
    """Every link, emphasis and span comes back as itself, around its text.

    The filter flattened each paragraph with `stringify`, which keeps a link's
    words and drops its target: a vertical page had no link a reader could
    follow, no emphasis and no span's classes, and nothing showed they had
    been there (#167). Now each crosses the wire as a pair of marks around its
    text and the filter builds it again around what came out between them, so
    the page must hold each element, in order, around its own text, with no
    mark left over, and the text a reader copies must be the text written.
    """
    html, stderr = render(pandoc, RANGED, extra=["--mathjax"])
    if stderr.strip():
        return [f"ranges: the filter complained\n     {stderr.strip()[:200]}"]
    if "data-column-advance" not in html:
        return ["ranges: no strip was rendered, so nothing below was tested"]
    fails = []
    text = re.sub(r'<(div|section)\b[^>]*class="vertext-toc-anchor"[^>]*>.*?</\1>', "",
                  html, flags=re.S)
    left = sum(text.count(chr(c)) for c in range(0xE00F, 0xE013))
    if left:
        fails.append(f"ranges: {left} range marks left on the page")
    # Each element in order, with the text up to its matching close.
    found, at = [], 0
    for tag, want in RANGED_WANT:
        start = text.find(tag, at)
        if start < 0:
            fails.append(f"ranges: no {tag} after the ones before it")
            continue
        name = re.match(r"<(\w+)", tag).group(1)
        depth, i = 0, start
        for m in re.finditer(rf"<(/?){name}\b[^>]*>", text[start:]):
            depth += -1 if m.group(1) else 1
            if depth == 0:
                i = start + m.end()
                break
        inner = re.sub(r"<[^>]+>|\s", "", text[start + len(tag):i - len(f"</{name}>")])
        if inner != want:
            fails.append(f"ranges: {tag} holds {inner!r}, not {want!r}")
        found.append(tag)
        at = start + len(tag)
    # Once on the whole page: the heading's hidden copy for the table of
    # contents keeps the link but not its id.
    for anchor in ("jz", "h-jz"):
        if html.count(f'id="{anchor}"') != 1:
            fails.append(f'ranges: id="{anchor}" is on the page '
                         f'{html.count(f"id={chr(34)}{anchor}{chr(34)}")} times, not once')
    if RANGED_WORD not in text:
        fails.append("ranges: the bichig word in the English paragraph is not one span, "
                     "joint and suffix included, inside its <strong>")
    # Copied, the column reads as written.
    plain = re.sub(r"<[^>]+>", "", text)
    for line in ["山川异域，风月同天。寄诸佛子，共结来缘。見鑑真東渡，所司在此。",
                 "列表裏的連結與加粗。", "An English paragraph with a link and bold words in it,"]:
        if line not in re.sub(r"\s+(?=[^A-Za-z])|(?<=[^A-Za-z])\s+", "", plain) and line not in plain:
            fails.append(f"ranges: the page does not read {line!r}")
    return fails


def render(pandoc, document, path_extra=None, filter_copy=None, extra=(),
           after=()):
    """pandoc -> the real filter -> the wire -> the binary. Returns (html, stderr).

    `extra` goes before the filter on pandoc's command line and `after` after
    it, which matters for `--citeproc`: pandoc runs it where it stands."""
    env = dict(os.environ)
    env["PATH"] = (path_extra if path_extra is not None
                   else f"{BINARY.parent}:{env['PATH']}")
    if filter_copy is not None:
        env["VERTEXT_FILTER"] = str(filter_copy)
    with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8",
                                     delete=False) as f:
        f.write(document)
        source = f.name
    try:
        done = subprocess.run(
            [pandoc, "-f", "markdown", "-t", "html", "--wrap=none", *extra,
             f"--lua-filter={SHIM}", *after, source],
            capture_output=True, text=True, env=env, timeout=60)
    finally:
        os.unlink(source)
    if done.returncode != 0:
        raise SystemExit(f"pandoc failed:\n{done.stderr[-2000:]}")
    return done.stdout, done.stderr


def spans_of(html):
    return [htmllib.unescape(m) for m in SPAN.findall(html)]


# A binary from before the range marks (#167), made from this one: it is
# handed each mark as a private character it has no meaning for, sets it in a
# slot as such a binary does, and hands it back.
BEFORE_RANGES = """#!@PYTHON@
import subprocess, sys
marks = {chr(0xE00F + k): chr(0xF8F0 + k) for k in range(4)}
text = sys.stdin.read()
for mark, other in marks.items():
    text = text.replace(mark, other)
out = subprocess.run(["@BINARY@", *sys.argv[1:]], input=text, capture_output=True,
                     text=True).stdout
for mark, other in marks.items():
    out = out.replace(other, mark)
sys.stdout.write(out)
"""


def before_ranges_problems(pandoc):
    """A binary that does not know the range marks leaves the text whole.

    Two builds of one pre-release accept each other, so this filter can meet
    a dev binary from before the marks. That binary sets each mark in a slot
    of its own, and an element built around them opened in one slot and
    closed in another: `<span class="vertext-neutral"><strong></span>`.
    """
    script = (BEFORE_RANGES.replace("@PYTHON@", sys.executable)
              .replace("@BINARY@", str(BINARY)))
    html, stderr = with_stub(pandoc, script, document=RANGED)
    fails = []
    if "data-column-advance" not in html:
        return ["before ranges: no strip was rendered, so nothing below was tested"]
    if "links, emphases and spans" not in stderr:
        fails.append("before ranges: the filter said nothing about the marks it lost")
    # A formula's box holds pandoc's own markup for it, which is not torn.
    torn = re.findall(r'<span class="vertext-(?!math")[\w-]+"><(?:a|strong|em|span|sub|sup)\b',
                      html)
    if torn:
        fails.append(f"before ranges: {len(torn)} elements open inside a slot and close "
                     f"in another")
    left = sum(html.count(chr(c)) for c in range(0xE00F, 0xE013))
    if left:
        fails.append(f"before ranges: {left} range marks left on the page")
    return fails


def with_stub(pandoc, script, filter_copy=None, document=None):
    """Render with a fake `vertext` first on PATH. Returns (html, stderr).

    The handshake's whole job is to refuse a binary that does not speak this
    filter's wire version, and the only honest way to test a refusal is to
    present something to refuse.
    """
    directory = pathlib.Path(tempfile.mkdtemp(prefix="vertext-stub-"))
    try:
        stub = directory / "vertext"
        stub.write_text(script)
        stub.chmod(0o755)
        return render(pandoc, document or STRUCTURE,
                      path_extra=f"{directory}{os.pathsep}{os.environ['PATH']}",
                      filter_copy=filter_copy)
    finally:
        shutil.rmtree(directory, ignore_errors=True)


FILTER = ROOT / "extensions" / "vertext" / "vertext.lua"
DECLARED = re.compile(r'^local VERSION = "[^"]+"$', re.MULTILINE)


def wire_rule_problems(pandoc):
    """Where the filter's `wire_of` disagrees with tools/wire-pairs.json.

    For each pair, a copy of the real filter with only its VERSION changed to
    `ours` meets a stub that reports `theirs`; the filter must warn about the
    wire version exactly when the pair should not agree.
    """
    source = FILTER.read_text(encoding="utf-8")
    if len(DECLARED.findall(source)) != 1:
        return ["wire rule: no single `local VERSION = \"...\"` line in "
                "vertext.lua to rewrite"]
    fails = []
    directory = pathlib.Path(tempfile.mkdtemp(prefix="vertext-filter-"))
    try:
        for pair in versions.wire_pairs():
            copy = directory / "vertext.lua"
            copy.write_text(DECLARED.sub(f'local VERSION = "{pair["ours"]}"', source),
                            encoding="utf-8")
            _, stderr = with_stub(
                pandoc,
                f'#!/bin/sh\n[ "$1" = "--version" ] && '
                f'{{ echo "vertext {pair["theirs"]}"; exit 0; }}\n'
                f'cat >/dev/null; echo "<p>stub</p>"\n',
                filter_copy=copy)
            refused = "wire version" in stderr
            if refused == pair["agree"]:
                fails.append(f"wire rule: a {pair['ours']} filter "
                             f"{'refused' if refused else 'accepted'} a "
                             f"{pair['theirs']} binary ({pair['why']})")
    finally:
        shutil.rmtree(directory, ignore_errors=True)
    return fails


# Binaries the filter must refuse. The first speaks a wire version that is
# not ours; the second is old enough not to know `--version` at all, so it reads
# the empty stdin and prints an empty render -- which is why the filter anchors
# its pattern to the word `vertext` rather than hunting for digits.
STUBS = [
    ("a binary from another release",
     '#!/bin/sh\n[ "$1" = "--version" ] && { echo "vertext 9.9.0"; exit 0; }\n'
     'cat >/dev/null; echo "<p>not ours</p>"\n'),
    # The shape of 0.1, the binary actually in the wild: no `--version` branch,
    # so it reads stdin to EOF and prints a render of whatever it got. The
    # interesting property is that this does not HANG -- `pandoc.pipe` closes the
    # child's stdin, so the read returns immediately. Verified against a real 0.1
    # binary built from 4f6ea5b as well, through the real filter: exit 0 in under
    # a second, no spans, refusal on stderr.
    #
    # It stays here as a stub rather than a vendored binary because what must not
    # regress is the BEHAVIOUR, and `render()` carries a timeout: if some host's
    # pipe ever leaves stdin open, this test goes red in seconds instead of a
    # site build hanging for as long as someone is willing to wait.
    ("a binary too old to know --version",
     '#!/bin/sh\ncat >/dev/null; echo "<div class=\\"vertext\\"></div>"\n'),
]

# A pre-release speaks its whole version, so a filter from main refuses the
# release of the very minor main is heading for: `0.3.0-dev` against `0.3.0`.
# Built from the current version so it follows every bump, and only while the
# version IS a pre-release -- on a release it would report our own version.
HEADING_FOR = ("the release a pre-release is heading for",
               '#!/bin/sh\n[ "$1" = "--version" ] && { echo "vertext @RELEASE@"; exit 0; }\n'
               'cat >/dev/null; echo "<p>not ours</p>"\n')


def versions_agree():
    """The hand-typed version declarations must be one version.

    `Cargo.toml` is what the binary prints; `_extension.yml` is what Quarto
    installs by; `VERSION` in the filter is what this handshake compares, and
    the other bindings declare theirs (tools/versions.py lists them all). A handshake built on a constant that can drift from the
    version it claims to speak would refuse correct pairs. The reading and the
    comparison live in tools/versions.py, shared with both release archives.
    """
    return versions.check()


def check(html, stderr, runs, golden, font, hb, label):
    """The four things this gate pins, for one rendered document."""
    fails = []
    if stderr.strip():
        fails.append(f"{label}: the filter complained, so the binary did not "
                     f"run and the page fell back to plain text\n"
                     f"     {stderr.strip()[:200]}")
        return fails
    got = spans_of(html)
    vertical = [r for r in runs if r in "".join(got)] if got else []
    # Runs that reached a vertical measure must be spans, in order; the rest
    # must still appear whole. Both are the same failure when broken: the font
    # is handed two fragments instead of a word.
    for run in runs:
        if run not in html:
            fails.append(f"{label}: {run!r} does not appear whole in the output")
    for span in got:
        if _sg.letters(span) == 0:
            continue
        want = golden["shaped"].get(f"corpus:{span}")
        if want is None:
            for name, text in _sg.CASES:
                if text == span:
                    want = golden["shaped"].get(name)
        if want is None:
            fails.append(f"{label}: {span!r} came back and the shaping golden "
                         f"has no expectation for it")
            continue
        if _sg.shape(font, hb, span) != want:
            fails.append(f"{label}: {span!r} shapes differently than the golden")
    return fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pandoc", default="pandoc")
    ap.add_argument("--binary", default=str(BINARY))
    ap.add_argument("--prove", action="store_true",
                    help="show the gate can go red: run the same documents with "
                         "the binary missing from PATH, which is the accident "
                         "this gate exists for")
    args = ap.parse_args()

    if not shutil.which(args.pandoc):
        sys.exit(f"no pandoc on PATH -- apt-get install -y pandoc")
    try:
        import uharfbuzz as hb
    except ImportError:
        sys.exit("needs uharfbuzz: see .forgejo/workflows/ci.yml")
    binary = pathlib.Path(args.binary)
    if not binary.exists():
        sys.exit(f"no binary at {binary} -- cargo build --release -p vertext-cli")

    golden = json.loads(_sg.GOLDEN.read_text(encoding="utf-8"))
    blob = hb.Blob.from_file_path(str(_sg.FONT))
    font = hb.Font(hb.Face(blob))

    corpus = golden["corpus"]["runs"]
    prose = FRONT + "\n\n".join(corpus)

    if args.prove:
        # The failure this gate exists for: the binary drops out of the chain
        # and `pandoc.pipe` fails, so the filter warns and ships the author's
        # text as ordinary horizontal markdown. Every other gate in this
        # repository stays green through that, because none of them runs the
        # filter at all.
        # PATH minus the release directory, and nothing else removed: pandoc
        # must still be found, or this would prove that a missing pandoc is
        # noticed, which is not the interesting failure.
        without = os.pathsep.join(
            d for d in os.environ["PATH"].split(os.pathsep)
            if pathlib.Path(d or ".").resolve() != BINARY.parent.resolve())
        if shutil.which("vertext", path=without):
            sys.exit("vertext is installed system-wide, so this proof cannot "
                     "remove it from PATH -- run it where it is not")
        html, stderr = render(args.pandoc, STRUCTURE, path_extra=without)
        fails = check(html, stderr, STRUCTURE_RUNS, golden, font, hb,
                      "structure")
        if not fails:
            print("FAIL: the binary was not on PATH, the filter fell back to "
                  "plain text, and this gate still passed")
            print("      it cannot see the failure it exists for")
            return 1
        print(f"PROVEN: with the binary off PATH the chain falls back to plain "
              f"text and this gate reports {len(fails)} failure(s).")
        print(f"        first: {fails[0].splitlines()[0]}")
        print(f"        spans emitted: {len(spans_of(html))} (a rendered page "
              f"has one per run)")
        return 0

    fails = []
    html, stderr = render(args.pandoc, prose)
    fails += check(html, stderr, corpus, golden, font, hb, "corpus")
    got = spans_of(html)
    if got != corpus:
        fails.append(f"corpus: the spans are not the runs, in order\n"
                     f"     {len(got)} spans for {len(corpus)} runs")

    html, stderr = render(args.pandoc, STRUCTURE)
    fails += check(html, stderr, STRUCTURE_RUNS, golden, font, hb,
                   "structure")
    classes = set()
    for found in CLASSES.findall(html):
        classes.update(found.split())
    for wanted, why in STRUCTURE_WANTS:
        if wanted not in classes:
            fails.append(f"structure: no `{wanted}` in the output -- {why} is "
                         f"no longer true, so a wire marker did not arrive")

    fails += math_problems(args.pandoc)
    fails += ranges_problems(args.pandoc)
    fails += before_ranges_problems(args.pandoc)
    fails += notes_problems(args.pandoc)
    fails += cites_problems(args.pandoc)
    fails += note_style_problems(args.pandoc)
    fails += panel_problems(args.pandoc)
    fails += code_problems(args.pandoc)
    fails += boxes_problems(args.pandoc)
    fails += figures_problems(args.pandoc)
    fails += title_problems(args.pandoc)
    fails += paragraphs_problems(args.pandoc)

    fails += versions_agree()

    # The handshake (#9, step 3). Nothing else in this repository checks that
    # the filter and the binary came from the same release, and a mismatched
    # pair renders the page wrong with every other gate green.
    stubs = list(STUBS)
    version = versions.version()
    if version and "-" in version:
        why, script = HEADING_FOR
        stubs.append((why, script.replace("@RELEASE@", version.split("-")[0])))
    for why, script in stubs:
        html, stderr = with_stub(args.pandoc, script)
        if "wire version" not in stderr:
            fails.append(f"handshake: {why} was accepted -- the filter said "
                         f"nothing about the version\n     stderr: "
                         f"{stderr.strip()[:160]!r}")
        if spans_of(html):
            fails.append(f"handshake: {why} was accepted -- the document "
                         f"rendered {len(spans_of(html))} spans through a "
                         f"binary that does not speak our wire")

    fails += wire_rule_problems(args.pandoc)

    if fails:
        print(f"FAIL: {len(fails)} findings\n")
        for f in fails[:20]:
            print("  " + f)
        return 1

    version = subprocess.run([args.pandoc, "--version"], capture_output=True,
                             text=True).stdout.splitlines()[0]
    print(f"PASS: the real vertext.lua encodes and the binary decodes. "
          f"{len(corpus)} runs cross pandoc -> filter -> wire -> binary in one "
          f"span each and shape as the golden recorded.")
    print(f"      every block kind survives the wire: heading, table, bullet "
          f"list, ordered list, code.")
    print(f"      {len(MATH_INLINE)} inline and {len(MATH_DISPLAY)} display "
          f"formulas come back as formulas, in order, each in its place.")
    print(f"      {len(RANGED_WANT)} links, emphases and spans come back around their own "
          f"text, in a heading, a paragraph, a list item, a table cell and an English "
          f"paragraph, with no range mark left on the page; through a binary from "
          f"before the marks, the text alone, with a warning;")
    print(f"      {len(NOTES_TEXTS)} footnotes keep their mark in the column and "
          f"their text at the end, once each.")
    print(f"      {CITATIONS} citations reach citeproc, each boxed in its column, "
          f"with the bibliography written; a display formula keeps its label "
          f"in a paragraph, a list item, a quote and a table cell.")
    print(f"      under a note style, a citation in a heading is one footnote, "
          f"not two.")
    print(f"      a block of raw HTML with markdown inside passes through whole "
          f"and horizontal, once, between columns.")
    print(f"      a code block, a notebook cell and a tabset of code at the top "
          f"level or in a box reach pandoc whole and highlighted; code beside "
          f"prose in a Div with no class is still a code strip.")
    print(f"      a Div with a class keeps it and lays out its own strips; "
          f"hand-written <p class> and <h2> come back as a box and a heading, "
          f"and a row of spans as small boxes.")
    print(f"      an image in a sentence is a box in its column and a figure is "
          f"passed whole; a callout and a tabset keep their titles and lay out "
          f"their text.")
    print(f"      a title with more Latin than Han over a Chinese section is a "
          f"column of that section's strip.")
    print(f"      each of {len(PARAGRAPHS)} runs of Chinese and English paragraphs sets "
          f"each paragraph its own way.")
    print(f"      and the handshake refuses {len(stubs)} binaries that do not "
          f"speak this filter's wire version, degrading horizontal rather than "
          f"rendering a mismatched pair.")
    print(f"      its wire rule agrees with all {len(versions.wire_pairs())} "
          f"pairs in tools/wire-pairs.json.")
    print(f"      {version}, the real extensions/vertext/vertext.lua through "
          f"tools/quarto-shim.lua, binary {binary.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

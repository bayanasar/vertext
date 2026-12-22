#!/usr/bin/env python3
"""CLReq geometry of a rendered page, measured in a browser.

Some of what CLReq asks of a page is only true or false once a browser has
laid it out with a real font: whether a column is a whole number of
characters long, how far apart the lines of a paragraph sit. This renders
documents through pandoc, the real filter and the binary, sets each the way a
Quarto page sets it (the filter's own mode style plus the shipped
stylesheet), opens it in headless Chrome with a pinned CJK face, and checks
the measurements against the requirement each one is named after.

A CJK face is required, not optional: without one Chrome draws tofu, whose
advance is not the 18px cell, and every count comes out wrong. The faces are
Noto Sans SC and TC from notofonts/noto-cjk at a pinned tag, fetched once into
--fonts and checked against their sha256.

The page POSTs its measurements back and this waits for them in real time
(see tools/wasm-caret.py for why not a virtual-time budget).

Usage
-----
    cargo build --release -p vertext-cli
    python3 tools/page-geometry.py [--pandoc PATH] [--chrome PATH] [--firefox PATH]
                                   [--webkit PATH] [--fonts DIR] --quarto PATH

--webkit is Playwright's WebKit for Linux, its `pw_run.sh`. That is WebKit's
layout engine, not Safari: the font back end, shaping and system faces differ
from macOS and iOS, and the faces here are the pinned ones in every browser.
A case a browser is known to fail is listed in KNOWN_RED with its issue and
the problems it is excused (tools/known-red.py).

A callout and a tabset are Quarto's own nodes, so that case goes through
`quarto render` instead, with the extension installed as a project installs
it; without --quarto it fails.
"""

import argparse
import hashlib
import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / "tools"))
import browser_process  # noqa: E402

BINARY = ROOT / "target" / "release" / "vertext"
SHIM = ROOT / "tools" / "quarto-shim.lua"
STYLESHEET = ROOT / "extensions" / "vertext" / "vertext.css"
# The Mongolian face ships beside the stylesheet, which names it by a relative
# URL; it is copied next to the stylesheet here as Quarto copies it.
MONGOLIAN = STYLESHEET.parent / "NotoSansMongolian-Regular.ttf"

_spec = importlib.util.spec_from_file_location(
    "progression_scroll", ROOT / "tools" / "progression-scroll.py")
_ps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ps)
_spec = importlib.util.spec_from_file_location("known_red", ROOT / "tools" / "known-red.py")
_kr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_kr)

NOTO = "https://github.com/notofonts/noto-cjk/raw/Sans2.004/Sans/SubsetOTF"
FONTS = {
    "Noto Sans SC": (f"{NOTO}/SC/NotoSansSC-Regular.otf",
                     "faa6c9df652116dde789d351359f3d7e5d2285a2b2a1f04a2d7244df706d5ea9"),
    "Noto Sans TC": (f"{NOTO}/TC/NotoSansTC-Regular.otf",
                     "5bab0cb3c1cf89dde07c4a95a4054b195afbcfe784d69d75c340780712237537"),
    # One face for every region, choosing its forms by the text's language.
    "Noto Sans CJK SC": (
        "https://github.com/notofonts/noto-cjk/raw/Sans2.004/Sans/OTF/"
        "SimplifiedChinese/NotoSansCJKsc-Regular.otf",
        "2c76254f6fc379fddfce0a7e84fb5385bb135d3e399294f6eeb6680d0365b74b"),
    # A Latin face, with no vertical metrics, for a body whose stack puts a
    # Latin face first, as Bootstrap's and Quarto's do.
    "Noto Sans": (
        "https://github.com/notofonts/notofonts.github.io/raw/noto-monthly-release-2026.10.01/"
        "fonts/NotoSans/unhinted/ttf/NotoSans-Regular.ttf",
        "f3961a9cde016d41a4879aecda1474d3a36d6bf54fa0e4643de029cc2248b0e8"),
}

PROSE = "山川异域，风月同天。寄诸佛子，共结来缘。" * 12

MEASURE = """
<script>
// Every face the case names, loaded: the address lists them. WebKit
// asks for a face in the stack only once layout has found a character the
// faces before it lack, so with a Latin face first `document.fonts.ready`
// settled before the Han face had begun to load, and no face was loading in
// the moment between either. So wait for each by name. One that has not come
// in 20s is reported as it is, and the gate fails on it.
const wanted = new URLSearchParams(location.search).getAll('face');
const facesSettled = async () => {
  const has = name => [...document.fonts].some(
    f => f.status === 'loaded' && f.family.replace(/["']/g, '') === name);
  const deadline = performance.now() + 20000;
  while (performance.now() < deadline && !wanted.every(has)) {
    document.body.getBoundingClientRect();
    await new Promise(r => setTimeout(r, 20));
  }
  await document.fonts.ready;
  document.body.getBoundingClientRect();
  await new Promise(r => requestAnimationFrame(() => setTimeout(r, 0)));
};
// The faces, and every image decoded: an image not yet drawn is a box of
// nothing, which fits any column.
Promise.all([facesSettled(),
             ...[...document.images].map(i => i.decode().catch(() => null))]).then(async () => {
  const root = getComputedStyle(document.documentElement);
  const cell = parseFloat(root.getPropertyValue('--vertext-cell'));
  // The paragraphs' columns. Each page's title is its fixture's name, Latin,
  // and a heading over a vertical body is a column too, so it is left out,
  // and so is a column not drawn: in a collapsed callout or a hidden tab.
  const columns = [...document.querySelectorAll('.vertext-column:not(.vertext-column-heading)')]
    .filter(c => c.textContent.trim() && c.getClientRects().length);
  // A column's slots in order: its children, and the slots inside what wraps
  // them, a span that keeps a box and its marks on one line or a link, an
  // emphasis or a span the document set (#167). A slot is a span with a
  // `vertext-` class of its kind; what is inside a slot is its own.
  const isSlot = e => [...e.classList].some(k => k.startsWith('vertext-') && k !== 'vertext-nobreak');
  const slotsOf = c => [...c.children].flatMap(e => isSlot(e) ? [e] : slotsOf(e));
  // What a reader who selects a whole column and copies it gets.
  const copied = c => {
    const range = document.createRange();
    range.selectNodeContents(c);
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    const text = selection.toString();
    selection.removeAllRanges();
    return text;
  };
  // The centre of every upright character in the first column, across the
  // line axis: one distinct value per line of the paragraph.
  const centres = [...(columns[0] ? columns[0].querySelectorAll('.vertext-upright') : [])]
    .map(s => { const r = s.getBoundingClientRect(); return (r.left + r.right) / 2; });
  const result = {
    cell,
    lineGap: parseFloat(root.getPropertyValue('--vertext-line-gap')),
    // Every slot of the first column, by kind, with the centre of its line.
    items: (columns[0] ? slotsOf(columns[0]) : []).map(e => {
      const r = e.getBoundingClientRect();
      return [e.className, (r.left + r.right) / 2];
    }),
    // Each Latin word of the first column: the box of its letters, without
    // the padding that keeps a line's gap beside it.
    latin: (columns[0] ? [...columns[0].querySelectorAll('.vertext-latin')] : []).map(e => {
      const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
      return [r.left + parseFloat(cs.paddingLeft), r.right - parseFloat(cs.paddingRight),
              r.top, r.bottom, r.right - r.left];
    }),
    heights: columns.map(c => parseFloat(getComputedStyle(c).height)),
    centres,
    // Each column's slots, as text and the centre of their line.
    slots: columns.map(c => slotsOf(c).map(e => {
      const r = e.getBoundingClientRect();
      return [e.textContent, Math.round((r.left + r.right) / 2)];
    })),
    copied: columns.map(copied),
    // Each column's slots with their kind, their extent along the line and
    // the centre of their line.
    spans: columns.map(c => slotsOf(c).map(e => {
      const r = e.getBoundingClientRect();
      return [e.className.replace('vertext-', ''), e.textContent, r.top, r.bottom,
              Math.round((r.left + r.right) / 2)];
    })),
    // Where each column begins and ends along the line.
    ends: columns.map(c => { const r = c.getBoundingClientRect(); return [r.top, r.bottom]; }),
    // How far each column's slots run past its end, along the line.
    overrun: columns.map(c => {
      const end = c.getBoundingClientRect().bottom;
      return Math.max(0, ...slotsOf(c).map(e => e.getBoundingClientRect().bottom - end));
    }),
    combined: [...document.querySelectorAll('.vertext-combine')]
      .map(e => { const r = e.getBoundingClientRect(); return [r.width, r.height]; }),
    // Each small box an author named (#135): its extent along the line,
    // where its first slot begins, and whether a box comes just before it.
    inlines: [...document.querySelectorAll('.vertext-inline')].map(e => {
      const r = e.getBoundingClientRect();
      const slot = e.querySelector('.vertext-column > *');
      const prev = e.previousElementSibling;
      return [r.top, r.bottom, slot ? slot.getBoundingClientRect().top : null,
              !!(prev && prev.classList.contains('vertext-inline'))];
    }),
    // Where the page's columns begin their text: the first slot of the first
    // column that is not inside a small box.
    head: (() => {
      const c = columns.find(c => !c.closest('.vertext-inline'));
      return c ? c.firstElementChild.getBoundingClientRect().top : null;
    })(),
    // An image in a sentence and the column it stands in (#124).
    images: [...document.querySelectorAll('.vertext-math img')].map(i => {
      const r = i.getBoundingClientRect();
      const c = i.closest('.vertext-column').getBoundingClientRect();
      return [[r.left, r.top, r.right, r.bottom], [c.left, c.top, c.right, c.bottom],
              i.naturalHeight];
    }),
    // Each figure set whole, and every column on the page, in order.
    figures: [...document.querySelectorAll('.vertext-raw figure')].map(f => {
      const r = f.getBoundingClientRect(), i = f.querySelector('img').getBoundingClientRect();
      return [r.left, r.top, r.right, r.bottom, i.bottom - i.top,
              f.querySelector('img').naturalHeight];
    }),
    allColumns: [...document.querySelectorAll('.vertext-column')].map(c => {
      const r = c.getBoundingClientRect();
      return [r.left, r.top, r.right, r.bottom];
    }),
    // Firefox names a loaded family with its quotes, Chrome without.
    fonts: [...document.fonts].filter(f => f.status === 'loaded')
      .map(f => f.family.replace(/^"|"$/g, '')),
    // What the stylesheet asks before it justifies a column with Han in it.
    textJustify: CSS.supports('text-justify: inter-word'),
  };
  // The hidden copies of the headings, kept for the table of contents: the
  // size each heading is drawn at, how far the strips move when the copies
  // are taken out, and whether following the last one brings its heading
  // into the window.
  const anchors = [...document.querySelectorAll('.vertext-toc-anchor')];
  result.anchors = anchors.map(a => {
    const r = a.firstElementChild.getBoundingClientRect();
    return [a.textContent.trim(), r.width, r.height];
  });
  const strips = () => [...document.querySelectorAll('div.vertext')]
    .map(e => e.getBoundingClientRect());
  const before = strips();
  anchors.forEach(a => a.style.setProperty('display', 'none', 'important'));
  const after = strips();
  anchors.forEach(a => a.style.removeProperty('display'));
  result.anchorShift = Math.max(0, ...before.map((r, i) =>
    Math.max(Math.abs(r.left - after[i].left), Math.abs(r.top - after[i].top))));
  // The line a copy sits on, across the line: a block holding one space,
  // set where the copy is.
  if (anchors[0]) {
    const probe = document.createElement('div');
    probe.textContent = ' ';
    anchors[0].parentElement.insertBefore(probe, anchors[0]);
    const r = probe.getBoundingClientRect();
    const vertical = getComputedStyle(probe).writingMode.startsWith('vertical');
    result.anchorLine = vertical ? r.width : r.height;
    probe.remove();
  }
  const last = anchors[anchors.length - 1];
  if (last) {
    // Where a table-of-contents link goes: the element that carries the id.
    (last.id ? last : last.querySelector('[id]')).scrollIntoView({ behavior: 'instant' });
    const drawn = [...document.querySelectorAll('.vertext-column-heading')]
      .find(c => c.textContent.trim() === last.textContent.trim());
    const r = drawn && drawn.getBoundingClientRect();
    result.anchorReach = r ? [r.left, r.right, innerWidth] : null;
  }
  // Callouts and tabsets as Quarto builds them (#156, #160): each box, the
  // width and colour of each side of its border, its title, its header, and
  // the columns of its text. A column's height is its computed one, as
  // `heights` is.
  const box = e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
  const columnsIn = e => [...e.querySelectorAll('.vertext-column')].map(c =>
    [...box(c), parseFloat(getComputedStyle(c).height), c.textContent]);
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const sides = e => {
    const cs = getComputedStyle(e);
    return ['Top', 'Right', 'Bottom', 'Left'].filter(side =>
      cs[`border${side}Style`] !== 'none' && parseFloat(cs[`border${side}Width`]) > 0);
  };
  const borders = e => {
    const cs = getComputedStyle(e);
    return Object.fromEntries(['Top', 'Right', 'Bottom', 'Left'].map(side => [side.toLowerCase(),
      [cs[`border${side}Style`] === 'none' ? 0 : parseFloat(cs[`border${side}Width`]),
       cs[`border${side}Color`]]]));
  };
  // The title as drawn: the box of its visible text, without the label kept
  // for screen readers, and not its container, which the header's flex
  // stretches along the column.
  const drawn = e => {
    const range = document.createRange();
    const texts = [...e.childNodes].filter(n => n.nodeType === Node.TEXT_NODE && n.textContent.trim());
    if (!texts.length) return null;
    range.setStartBefore(texts[0]);
    range.setEndAfter(texts[texts.length - 1]);
    const r = range.getBoundingClientRect();
    return [texts.map(n => n.textContent.trim()).join(''), r.left, r.top, r.right, r.bottom];
  };
  const callouts = () => [...document.querySelectorAll('.callout')].map(c => {
    const title = c.querySelector('.callout-title-container');
    const header = c.querySelector('.callout-header');
    const body = c.querySelector('.callout-body');
    return {
      classes: c.className,
      mode: getComputedStyle(c).writingMode,
      box: box(c),
      borders: borders(c),
      title: title ? drawn(title) : null,
      header: header ? box(header) : null,
      collapsible: !!(header && header.matches('[data-bs-toggle="collapse"]')),
      bodyShown: !!(body && shown(body)),
      columns: body && shown(body) ? columnsIn(body) : [],
      // A table cell's columns and a small box's, each as long as its text.
      short: body && shown(body) ? [...body.querySelectorAll(
        '.vertext-column-cell, .vertext-inline .vertext-column')].map(col =>
        [col.textContent, parseFloat(getComputedStyle(col).height)]) : [],
    };
  });
  const tabset = t => {
    const nav = t.querySelector('.nav-tabs');
    const frame = t.querySelector('.tab-content');
    return {
      mode: getComputedStyle(t).writingMode,
      tabs: nav ? [...nav.querySelectorAll('.nav-link')].map(a => a.textContent.trim()) : [],
      nav: nav ? box(nav) : null,
      // The panes' frame: Quarto draws the border on the tab content, and a
      // pane itself has neither border nor background.
      frame: frame ? box(frame) : null,
      frameSides: frame ? sides(frame) : [],
      panes: [...t.querySelectorAll('.tab-pane')].map(p =>
        ({ shown: shown(p), box: box(p), columns: shown(p) ? columnsIn(p) : [] })),
    };
  };
  // Links, emphases and spans set in a column (#167): each one's tag, target
  // and text; whether every slot it holds, or the slot that holds it, lies
  // in its column; whether a click
  // at the middle of its first slot lands on it; and whether each slot that
  // is an inline-block, which a text decoration does not reach into, draws
  // the element's own decoration.
  result.ranges = [...document.querySelectorAll(
    '.vertext-column :is(a, strong, em, sub, sup, span.role)')].map(e => {
    const column = e.closest('.vertext-column').getBoundingClientRect();
    // An element inside one slot's text, a subscript in a Latin word, is
    // measured by its slot: the browser raises a superscript past the slot.
    const held = slotsOf(e);
    const slot = e.parentElement.closest('[class^="vertext-"]:not(.vertext-column)');
    const boxes = (held.length ? held : [slot && isSlot(slot) ? slot : e])
      .map(x => x.getBoundingClientRect());
    const first = (held.length ? held[0] : e).getBoundingClientRect();
    const hit = first && document.elementFromPoint((first.left + first.right) / 2,
                                                   (first.top + first.bottom) / 2);
    const line = getComputedStyle(e).textDecorationLine;
    return {
      tag: e.tagName.toLowerCase(), href: e.getAttribute('href'), text: e.textContent,
      // A box that takes no room draws nothing outside the column: a space
      // that hangs at a line's end was 0px long and 2px wider than the
      // column in Firefox 153 (#175).
      inside: boxes.filter(r => r.width > 0 && r.height > 0)
        .every(r => r.left >= column.left - 0.5 && r.right <= column.right + 0.5
          && r.top >= column.top - 0.5 && r.bottom <= column.bottom + 0.5),
      hit: !!hit && e.contains(hit),
      line,
      undecorated: [...e.querySelectorAll('*')]
        .filter(x => getComputedStyle(x).display === 'inline-block'
                && getComputedStyle(x).textDecorationLine !== line)
        .map(x => x.textContent),
    };
  });
  // Tables (#164): each one's writing mode and box, and each cell's box, its
  // place (row, then cell within the row), the columns of its text, and the
  // length its text needs: its longest column with the cell's padding and
  // border.
  result.tables = [...document.querySelectorAll('table.vertext-table')].map(t => ({
    mode: getComputedStyle(t).writingMode,
    box: box(t),
    cells: [...t.querySelectorAll('th, td')].map(c => {
      const cs = getComputedStyle(c);
      const columns = [...c.querySelectorAll('.vertext-column')];
      return {
        row: c.parentElement.rowIndex, index: c.cellIndex, box: box(c), text: c.textContent,
        columns: columns.map(col => [...box(col), col.textContent]),
        needs: Math.max(0, ...columns.map(col => col.getBoundingClientRect().height))
          + ['paddingTop', 'paddingBottom', 'borderTopWidth', 'borderBottomWidth']
            .reduce((sum, k) => sum + parseFloat(cs[k]), 0),
      };
    }),
  }));
  const settle = () => new Promise(done => setTimeout(done, 1000));
  result.callouts = callouts();
  result.rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
  result.tabsets = [...document.querySelectorAll('.panel-tabset')].map(tabset);
  // Every collapsible callout opened by a click on its header, which
  // Bootstrap answers by sliding the body open.
  const toggles = [...document.querySelectorAll('.callout-header[data-bs-toggle="collapse"]')];
  if (toggles.length) {
    toggles.forEach(h => h.click());
    await settle();
  }
  result.calloutsOpened = callouts();
  // Each tab after the first clicked in turn, which Bootstrap answers by
  // fading its pane in.
  result.tabClicks = [];
  for (const [i, t] of [...document.querySelectorAll('.panel-tabset')].entries()) {
    for (const [k, a] of [...t.querySelectorAll('.nav-tabs .nav-link')].entries()) {
      if (k === 0) continue;
      a.click();
      await settle();
      result.tabClicks.push([i, k, tabset(t)]);
    }
  }
  fetch('result', { method: 'POST', body: JSON.stringify(result) });
});
</script>
"""


def fetch_fonts(directory):
    """Each pinned face in `directory`, downloaded once and checked."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = {}
    for family, (url, digest) in FONTS.items():
        path = directory / url.rsplit("/", 1)[1]
        if not path.exists():
            with urllib.request.urlopen(url, timeout=120) as response:
                path.write_bytes(response.read())
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != digest:
            sys.exit(f"{path} is not the pinned {family}: sha256 {actual}")
        paths[family] = path
    return paths


class Raw(str):
    """Text as a wasm or Dart host hands it to the renderer. Through pandoc a
    doubled space would arrive as one, so the strip of this text comes from
    the binary itself, set in the page pandoc and the filter build."""


def page(pandoc, work, name, text, meta, body_faces, stylesheet="vertext.css"):
    """A document through the real filter, set the way a Quarto page sets it:
    `body_faces` are the body's font stack, and `stylesheet` the stylesheet
    the page links."""
    source = work / f"{name}.md"
    front = "".join(f"{key}: {value}\n" for key, value in meta.items())
    written = "永" if isinstance(text, Raw) else text
    source.write_text(f"---\nvertext: true\n{front}---\n\n{written}\n", encoding="utf-8")
    env = dict(os.environ, PATH=f"{BINARY.parent}:{os.environ['PATH']}")
    # Sections as Quarto writes them: a heading's id is on its section, so a
    # link to the heading targets the section and not the heading inside it.
    done = subprocess.run([pandoc, "-s", "-f", "markdown", "-t", "html", "--wrap=none",
                           "--section-divs", "--metadata", f"title={name}",
                           f"--lua-filter={SHIM}", str(source)],
                          capture_output=True, text=True, env=env, timeout=120)
    if done.returncode != 0:
        sys.exit(f"pandoc failed:\n{done.stderr[-2000:]}")
    head, _, rest = done.stdout.partition("<body>")
    body, _, tail = rest.partition("</body>")
    if isinstance(text, Raw):
        flags = (["--progression", meta["vertext-progression"]]
                 if "vertext-progression" in meta else [])
        strip = subprocess.run([str(BINARY), "html", *flags], input=text, capture_output=True,
                               text=True, check=True, timeout=120).stdout.strip()
        if body.count('<div class="vertext"') != 1:
            sys.exit(f"{name}: the page has no single strip to replace")
        body = re.sub(r'<div class="vertext".*</div>', lambda _: strip, body, count=1,
                      flags=re.S)
    faces = "".join(f'@font-face {{ font-family: "{f}"; src: url("{p.name}"); }}\n'
                    for f, p in FONTS_IN_WORK.items())
    stack = ", ".join(f'"{f}"' for f in body_faces)
    head = head.replace("</head>", f'<link rel="stylesheet" href="{stylesheet}">\n'
                        f'<style>{faces}body {{ font-family: {stack}; }}</style>\n'
                        '</head>', 1)
    html = (f'{head}<body><main class="content" id="quarto-document-content">'
            f'{body}</main>{MEASURE}</body>{tail}')
    (work / f"{name}.html").write_text(html, encoding="utf-8")
    return f"{name}.html"


FONTS_IN_WORK = {}


def quarto_page(quarto, work, name, text, meta, body_faces, stylesheet=None):
    """A document through `quarto render`, with the extension as a project
    installs it: a callout and a tabset are Quarto's own nodes, built by
    Quarto, and the shim that stands in for Quarto elsewhere here builds
    neither. The page links the stylesheet Quarto copied beside it, so a
    change to that stylesheet is a `<style>` after it, the CSS `stylesheet`
    returns given nothing."""
    project = work / "quarto"
    if not (project / "_extensions").exists():
        (project / "_extensions").mkdir(parents=True)
        shutil.copytree(STYLESHEET.parent, project / "_extensions" / "vertext")
    source = project / f"{name}.qmd"
    front = "".join(f"{key}: {value}\n" for key, value in meta.items())
    source.write_text(f"---\ntitle: {name}\nvertext: true\n{front}filters: [vertext]\n"
                      f"format: {{vertext-html: default}}\n---\n\n{text}\n", encoding="utf-8")
    env = dict(os.environ, PATH=f"{BINARY.parent}:{os.environ['PATH']}")
    done = browser_process.run([quarto, "render", str(source), "--quiet"], timeout=300,
                               cwd=project, env=env)
    out = project / f"{name}.html"
    if done.returncode != 0 or not out.exists():
        sys.exit(f"quarto render failed:\n{done.stderr[-2000:]}")
    faces = "".join(f'@font-face {{ font-family: "{f}"; src: url("../{p.name}"); }}\n'
                    for f, p in FONTS_IN_WORK.items())
    stack = ", ".join(f'"{f}"' for f in body_faces)
    extra = stylesheet("") if stylesheet else ""
    html = out.read_text(encoding="utf-8")
    html = html.replace("</head>", f"<style>{faces}body {{ font-family: {stack}; }}\n"
                        f"{extra}</style>\n</head>", 1)
    html = html.replace("</body>", f"{MEASURE}</body>", 1)
    out.write_text(html, encoding="utf-8")
    return f"quarto/{name}.html"


def built_for(cells, table=False):
    """The paragraphs below put a mark exactly where a line ends, which holds
    only if the column is as many cells long as the text was built for. A
    column of another length moves the mark off the break, and the check then
    passes without having asked anything. With `table` only the first column
    is a paragraph; a cell is as long as its text, up to a column's length."""
    def check(m, where):
        heights = set(m["heights"][:1] if table else m["heights"])
        if heights != {cells * m["cell"]}:
            return [f"{where}: built for {cells}-cell columns, but the columns are "
                    f"{sorted(heights)}px of a {m['cell']}px cell"]
        return []
    return check


def whole_cells(m, where):
    """CLReq 7.1.1.5: a line is a whole number of characters long. The window
    is chosen so that the space is NOT a whole number of cells; a column that
    is not capped proves nothing, so that is a failure too."""
    fails = []
    cell, heights = m["cell"], m["heights"]
    if not heights:
        return [f"{where}: no column on the page"]
    for h in set(heights):
        if abs(h / cell - round(h / cell)) > 0.01:
            fails.append(f"{where}: a column is {h}px, {h / cell:.2f} cells of {cell}px")
    if max(heights) >= 34 * cell:
        fails.append(f"{where}: the columns are not capped ({max(heights)}px), "
                     f"so this window proves nothing")
    return fails


def line_gap(m, where):
    """CLReq 7.1.1.5: the gap between the lines of a paragraph is commonly 50%
    to 100% of the character frame, and does not exceed the font size. The
    gap is the pitch between adjacent line centres less the frame (the cell).
    A paragraph that does not wrap has no gap to measure, so that fails."""
    cell = m["cell"]
    lines = sorted({round(c * 2) / 2 for c in m["centres"]})
    if len(lines) < 3:
        return [f"{where}: the first paragraph has {len(lines)} line(s); "
                f"the gap needs at least three"]
    pitches = sorted(b - a for a, b in zip(lines, lines[1:]))
    pitch = pitches[len(pitches) // 2]
    gap = (pitch - cell) / cell
    m["gap"] = f"lines {pitch:.1f}px apart, a gap of {gap:.0%} of the frame"
    if not 0.5 - 0.01 <= gap <= 1.0 + 0.01:
        return [f"{where}: lines {pitch:.1f}px apart, a gap of {gap:.0%} of the "
                f"{cell}px frame; CLReq's usual range is 50% to 100%"]
    return []


def line_pitch(kinds):
    """Every line of the first paragraph is one pitch from the next, the cell
    plus the declared gap, whatever kind of slot fills it. The upright marks
    carry the pitch as their line height; a line holding only Mongolian runs
    or only Latin words has no upright mark in it, so those slots must carry
    it too. `kinds` are the slot classes whose centres mark the lines."""
    def check(m, where):
        cell = m["cell"]
        pitch = cell * (1 + m["lineGap"])
        centres = sorted(x for cls, x in m["items"]
                         if any(f"vertext-{kind}" in cls.split() for kind in kinds))
        lines = []
        for x in centres:
            if lines and x - lines[-1][-1] < cell / 4:
                lines[-1].append(x)
            else:
                lines.append([x])
        lines = [sum(line) / len(line) for line in lines]
        if len(lines) < 3:
            return [f"{where}: the first paragraph has {len(lines)} line(s) of "
                    f"{'/'.join(kinds)}; the pitch needs at least three"]
        apart = [b - a for a, b in zip(lines, lines[1:])]
        off = [d for d in apart if abs(d - pitch) > 0.5]
        if off:
            return [f"{where}: lines {', '.join(f'{d:.1f}' for d in apart)}px apart; "
                    f"the pitch is {pitch:.1f}px"]
        m["gap"] = (m.get("gap", "") + f"{len(lines)} lines {pitch:.1f}px apart").strip()
        return []
    return check


def marks_together(m, where):
    """CLReq 5.1.1.3: two question or exclamation marks used together take one
    character's space. Along the line that is one cell; across it, no wider
    than the line."""
    cell, pitch = m["cell"], m["cell"] * 1.5
    fails = []
    if len(m["combined"]) != 4:
        fails.append(f"{where}: {len(m['combined'])} paired marks, expected 4")
    for width, height in m["combined"]:
        if abs(height - cell) > 0.5 or width > pitch + 0.5:
            fails.append(f"{where}: a pair takes {width:.1f}x{height:.1f}px, "
                         f"not one {cell}px cell")
    if not fails:
        m["gap"] = (m.get("gap", "") + f"{len(m['combined'])} pairs one cell each").strip()
    return fails


TOGETHER = "真的？！不会吧！！谁？？？真的?!"

# Each paragraph leaves the end of its first line just room for the number and
# not its suffix, or for the prefix and not its number, so the break has to go
# somewhere: between the two, or before both. `n` is the column's length in
# cells, measured before the text is built.
AFFIXED = [("50", "%"), ("30", "℃"), ("¥", "100"), ("-", "5")]


def affixes(n):
    return "\n\n".join("永" * (n - 1) + a + b + "永永" for a, b in AFFIXED)


def numbers_keep_affixes(m, where):
    """CLReq 6.1.2.2: a number and its prefix or suffix (`50%`, `¥100`, `30℃`)
    are not separated across lines."""
    fails = []
    for (a, b), column in zip(AFFIXED, m["slots"]):
        texts = [t for t, _ in column]
        joined = a + b
        lines = {}
        for text, x in column:
            lines.setdefault(x, "")
            lines[x] += text
        if any(joined in line for line in lines.values()):
            continue
        if not any(joined in "".join(texts[i:i + 2]) for i in range(len(texts))):
            fails.append(f"{where}: `{joined}` is not in the column at all: {texts[-6:]}")
            continue
        fails.append(f"{where}: `{a}` and `{b}` sit on different lines: "
                     + " / ".join(line[-4:] for line in lines.values()))
    if not fails:
        m["gap"] = (m.get("gap", "") + f"{len(AFFIXED)} affixed numbers whole").strip()
    return fails

# A full first line, then marks that may not start a line: each paragraph puts
# one of them exactly where the second line begins. CLReq 6.1.1's basic rule,
# with the characters from CLReq's tables of marks: the pause and stop marks;
# the closing quotation marks, brackets and title marks; and the connector
# marks, interpuncts and solidi. A lone `—` is a connector; two are a dash,
# which may begin a line. CLReq's text on the connector mark gives `~` beside
# `～` as Taiwan's second form, and `－` is the range mark this repository sets
# between numbers. The rarer brackets and the halfwidth marks, which CLReq does
# not list, are marks of the same kinds.
PROHIBITED = ("、，。．；：！？｡､‼⁇⁈⁉"
              "」』”’〞〟）］｝〕】〗〉》〙〛｠｣⦆»›"
              "﹐﹑﹒﹔﹕﹖﹗﹚﹜﹞"
              "～〜~-–—－·・‧/／･")


def line_start(n):
    return "\n\n".join("永" * n + mark + "永永" for mark in PROHIBITED)


def no_mark_starts_a_line(m, where):
    """CLReq 6.1.1: a closing or pause mark does not begin a line."""
    fails = []
    for mark, column in zip(PROHIBITED, m["slots"]):
        lines = {}
        for text, x in column:
            lines.setdefault(x, []).append(text)
        for x, line in lines.items():
            if line and line[0] in PROHIBITED:
                fails.append(f"{where}: a line begins with `{line[0]}`")
    if not fails:
        m["gap"] = (m.get("gap", "") + f"no line begins with any of {PROHIBITED}").strip()
    return fails


# And the other end: an opening mark placed in the last cell of the first line.
OPENING = "「『“‘〝（［｛〔【〖〈《〘〚｟｢⦅«‹﹙﹛﹝"


def line_end(n):
    return "\n\n".join("永" * (n - 1) + mark + "永永永" for mark in OPENING)


def no_mark_ends_a_line(m, where):
    """CLReq 6.1.1: an opening bracket or quotation mark does not end a line."""
    fails = []
    for column in m["slots"]:
        lines = {}
        for text, x in column:
            lines.setdefault(x, []).append(text)
        ordered = [lines[x] for x in sorted(lines, reverse=True)]
        for line in ordered[:-1]:
            if line and line[-1] in OPENING:
                fails.append(f"{where}: a line ends with `{line[-1]}`")
    if not fails:
        m["gap"] = (m.get("gap", "") + f"no line ends with any of {OPENING}").strip()
    return fails


# The same rules beside a slot the browser sets as one box -- a Latin word, a
# number, a Mongolian run -- where a line may otherwise break on either side
# of the box. Its length along the line depends on the face, so each probe is
# placed 1 to 8 cells from the end of the first line (an opening mark 1 to 3),
# and at one of those the box fills the line and the mark has to go somewhere.
BOX_CLOSING = ["sayin，", "sayin。", "sayin）", "sayin！？", "50%。", "2026」", "ᠮᠣᠩᠭᠣᠯ，",
               "ᠮᠣᠩᠭᠣᠯ》",
               # A pair around a box: 1 cell from the end its opening mark
               # ends the line, a few further its closing mark would begin
               # the next.
               "〝sayin〞", "〝sayin〟", "“sayin”", "‘sayin’", "［sayin］", "｛sayin｝",
               "〔sayin〕", "【sayin】", "〖sayin〗", "〈sayin〉",
               "2000～2010", "1990~2000", "1990－2000", "sayin〜", "sayin~", "sayin-",
               "sayin–", "sayin—", "sayin·", "sayin・", "sayin‧", "sayin/", "sayin／",
               # The rarer brackets and the halfwidth marks, alone and doubled.
               "sayin〙", "sayin〛", "sayin｠", "sayin｣", "sayin｡", "sayin､", "sayin･",
               "sayin｣｡", "ᠮᠣᠩᠭᠣᠯ〛，", "50%｣､", "（sayin）｡",
               # The pairs of question and exclamation marks that are one
               # character, guillemets, and the small forms.
               "sayin‼", "50%⁇", "ᠮᠣᠩᠭᠣᠯ⁈", "sayin⁉", "«sayin»", "«ᠮᠣᠩᠭᠣᠯ»。", "‹sayin›",
               "⦅sayin⦆", "﹙sayin﹚", "﹛sayin﹜", "﹝sayin﹞", "sayin﹐", "sayin﹑",
               "sayin﹒", "sayin﹔", "sayin﹕", "sayin﹖", "sayin﹗",
               # More marks than one after a box, all of which hold to it:
               # with one left outside the group, WebKit began a line with the
               # one inside (#173).
               "sayin」。", "sayin）。", "50%）」", "ᠮᠣᠩᠭᠣᠯ》，", "sayin”。", "2000～」",
               "（1990～）", "《「sayin」》）。", "sayin）。』", "sayin。。。。。。", "好～」。",
               # A closing mark and then a connector, which the browser would
               # let begin a line after the closing mark: both hold. So does a
               # run of connectors.
               "（1990）～", "sayin」·", "sayin。／", "ᠮᠣᠩᠭᠣᠯ》—",
               "sayin~~~", "sayin〜〜〜", "sayin～～～", "好～～～",
               # A pair set in one cell is a box to the browser, which would
               # begin a line with it after a held group (#153).
               "sayin」！？", "（1990）？！", "好～！？", "好·！！", "sayin～！？", "ᠮᠣᠩᠭᠣᠯ》？？",
               "sayin」～！？", "sayin！？！？", "sayin」！？～", "（1990）？！～",
               "「sayin！？」", "sayin！？！？！？",
               # A pair after two marks, and one the group does not hold, after
               # Han: the browser keeps that.
               "sayin」。！？", "（sayin）」！？", "好！？", "好」！？", "好。！！",
               # What follows the group may begin a line, and WebKit holds an
               # ellipsis or an opening quotation mark to the mark before it.
               "sayin」……", "“sayin”“ok”", "“sayin”“永”", "（sayin）“永”"]
# Two opening marks before a box: only the second holds to it, and the browser
# keeps the first beside the second itself.
BOX_OPENING = ["«ᠮᠣᠩᠭᠣᠯ»", "‹50%›", "（sayin）", "「50%」", "《ᠮᠣᠩᠭᠣᠯ》", "「（sayin）」",
               "《「ᠮᠣᠩᠭᠣᠯ」》",
               "「“sayin”」", "〘sayin", "〚sayin", "｟sayin", "｢sayin", "｢sayin｣｡", "「〚sayin〛」"]
BOX_PROBES = ([(probe, k) for probe in BOX_CLOSING for k in range(1, 9)]
              + [(probe, k) for probe in BOX_OPENING for k in range(1, 4)])


def beside_boxes(n):
    """Each probe at its place. A run of `~` is escaped: Markdown would read
    two as strikeout."""
    return "\n\n".join("永" * (n - k) + probe.replace("~~~", r"\~\~\~") + "永永永"
                       for probe, k in BOX_PROBES)


def lines_of(column, cell):
    """A column's slots as lines, in reading order: a new line wherever the
    centre moves by more than half a cell. A box's centre may sit a pixel off
    the line's, or a Mongolian run's by its stem shift, so equal centres do
    not mark a line here."""
    lines, previous = [], None
    for text, x in column:
        if previous is None or abs(x - previous) > cell / 2:
            lines.append([])
        lines[-1].append(text)
        previous = x
    return lines


# The same in a table's cells, where a long one wraps at the column's end: some
# of the probes, and two that the browser breaks beside Han.
CELL_PROBES = [(probe, k) for probe in ("sayin，", "50%。", "ᠮᠣᠩᠭᠣᠯ》", "（sayin）", "«sayin»",
                                        "（1990～）", "好～", "好·")
               for k in range(1, 9)]


def beside_boxes_in_cells(n):
    return "永" * (2 * n) + "\n\n| 名 |\n|---|\n" + "\n".join(f"| {'永' * (n - k)}{probe}永永永 |"
                                         for probe, k in CELL_PROBES)


def no_mark_in_a_cell_breaks(m, where):
    """The rules hold in a cell as in a paragraph. The first two columns are a
    paragraph, for its length, and the table's heading."""
    cells = dict(m, slots=m["slots"][2:], copied=m["copied"][2:])
    fails = no_mark_beside_a_box_breaks(cells, where, CELL_PROBES)
    m["gap"] = cells.get("gap", "")
    return fails


def no_mark_beside_a_box_breaks(m, where, probes=BOX_PROBES):
    """CLReq 6.1.1 beside a Latin word, a number and a Mongolian run: no
    mark that may not begin a line begins one and no opening mark ends one.
    And the text a reader copies from each column is the paragraph as
    written. Each probe must reach a line edge at one of its distances at
    least -- the second line beginning inside it, or with the slot just
    before it -- or the probe proves nothing: a face or a stylesheet that
    makes the box shorter would leave every placement inside the first line,
    and the rules would hold by never being asked."""
    fails = []
    cell = m["cell"]
    n = round(m["heights"][0] / cell) if m["heights"] else 0
    if len(m["slots"]) != len(probes):
        return [f"{where}: {len(m['slots'])} columns for {len(probes)} probes"]
    reached = set()
    for (probe, k), column, copied in zip(probes, m["slots"], m["copied"]):
        at = f"{where}: `{probe}` {k} cell(s) from the end"
        lines = lines_of(column, cell)
        # The probe's slots follow the n - k Han before it and precede the
        # three after it. The line may also break one slot early: a `“` holds
        # to both sides, so the Han before it goes to the next line with it.
        if len(lines) > 1 and n - k - 1 <= len(lines[0]) < len(column) - 3:
            reached.add(probe)
        for line in lines[1:]:
            if line[0] in set(PROHIBITED) | {"？！", "！？", "？？", "！！"}:
                fails.append(f"{at}: a line begins with `{line[0]}`")
        for line in lines[:-1]:
            if line[-1] in OPENING:
                fails.append(f"{at}: a line ends with `{line[-1]}`")
        written = "永" * (n - k) + probe + "永永永"
        if copied != written:
            fails.append(f"{at}: copying the column gives {copied!r}")
    fails += [f"{where}: `{probe}` never reached a line edge"
              for probe in dict.fromkeys(probe for probe, _ in probes)
              if probe not in reached]
    if not fails:
        m["gap"] = (m.get("gap", "") + f"{len(probes)} probes beside a box hold, "
                    f"each reaching a line edge, and copy as written").strip()
    return fails


# A run of connector marks, interpuncts or solidi, twice as long as the
# column, between Han: one mark over and over, or two in turn. The renderer
# holds a run's first eight marks to the slot before it and no more, so a run
# longer than the column breaks inside it rather than running past the
# column's end.
RUNS = [*"～〜~-–—－·・‧/／", "～·", "-/", "・／", "—·"]


def run_text(n, unit, escape=False):
    """Han, `unit` as many times as makes twice `n` marks, and Han. Escaped
    where Markdown would read a run: `~~` as strikeout, `--` as a dash."""
    marks = "".join("\\" * (escape and c in "~-") + c for c in unit)
    return "永" * 5 + marks * (2 * n // len(unit)) + "永" * 5


def runs(n):
    return "\n\n".join(run_text(n, unit, escape=True) for unit in RUNS)


def no_run_overruns(m, where):
    """No slot of a run runs past the end of its column, and each column
    copies as written."""
    fails = []
    n = round(m["heights"][0] / m["cell"]) if m["heights"] else 0
    if len(m["slots"]) != len(RUNS):
        return [f"{where}: {len(m['slots'])} columns for {len(RUNS)} runs"]
    for mark, copied, overrun in zip(RUNS, m["copied"], m["overrun"]):
        if overrun > 0.5:
            fails.append(f"{where}: a run of `{mark}` runs {overrun:.0f}px past the column's end")
        written = run_text(n, mark)
        if copied != written:
            fails.append(f"{where}: copying the run of `{mark}` gives {copied!r}")
    if not fails:
        m["gap"] = (m.get("gap", "") + f"no run of {' '.join(RUNS)} runs past a column's end, "
                    f"and each copies as written").strip()
    return fails


# A run of one closing or stop mark, twice as long as the column, after Han
# and after a box. The browser breaks before none of these marks (UAX #14
# LB13: no break before a closing punctuation or stop), so after Han
# the run runs past the column's end in Chrome and Firefox alike, and holding
# it to a box cannot bound it. What the renderer owes is that the box adds no
# more than its own length to how far the run reaches. `！` is left out:
# two of it are set as one slot in one cell (5.1.1.3).
CLOSING = "。，、」）》"


def without_overflow_wrap(css):
    """The stylesheet on a page that does not break an overlong word, unlike
    pandoc's, whose body sets `overflow-wrap: break-word`."""
    return css + "\nbody { overflow-wrap: normal !important; }\n"


def closing_runs(n):
    return "\n\n".join(f"{'永' * 5}{head}{mark * (2 * n)}{'永' * 5}"
                         for mark in CLOSING for head in ("好", "sayin"))


def closing_runs_hold_no_further(m, where):
    """A run of closing marks after a box reaches past the column's end no
    further than the same run after Han, by more than the box is long; and
    each column copies as written."""
    fails = []
    n = round(m["heights"][0] / m["cell"]) if m["heights"] else 0
    if len(m["spans"]) != 2 * len(CLOSING):
        return [f"{where}: {len(m['spans'])} columns for {2 * len(CLOSING)} runs"]
    for k, mark in enumerate(CLOSING):
        han, box = m["overrun"][2 * k], m["overrun"][2 * k + 1]
        word = [end - start for kind, text, start, end, _ in m["spans"][2 * k + 1]
                if text == "sayin"]
        if not word:
            fails.append(f"{where}: no `sayin` before the run of `{mark}`")
            continue
        if box > han + word[0] + 0.5:
            fails.append(f"{where}: after a box the run of `{mark}` runs {box:.0f}px past "
                         f"the column's end, after Han {han:.0f}px, the box {word[0]:.0f}px")
        for j, head in enumerate(("好", "sayin")):
            written = "永" * 5 + head + mark * (2 * n) + "永" * 5
            if m["copied"][2 * k + j] != written:
                fails.append(f"{where}: copying the run of `{mark}` after `{head}` gives "
                             f"{m['copied'][2 * k + j]!r}")
    if not fails:
        m["gap"] = (m.get("gap", "") + f"a run of {' '.join(CLOSING)} runs past the "
                    f"column's end by {max(m['overrun']):.0f}px at most, after a box no "
                    f"further than after Han by more than the box, and each copies as written").strip()
    return fails


def long_latin(n):
    """Han, then words wider than a line's pitch, then Han: lines whose width
    the words set, side by side, so words in neighbouring lines meet at the
    same height."""
    words = ("Ulaanbaatar Karakorum Erdenet Darkhan " * n).split()[:2 * n]
    return "永" * n + " ".join(words) + "永" * (2 * n)


def latin_keeps_the_gap(m, where):
    """A word wider than the pitch sets its line's width, and keeps the gap an
    upright line keeps beside its glyph: two such words at the same height in
    neighbouring lines are at least that gap apart, not touching (#136)."""
    cell = m["cell"]
    gap = cell * m["lineGap"]
    words = m["latin"]
    wide = [w for w in words if w[1] - w[0] > cell * (1 + m["lineGap"])]
    if len(wide) < 4:
        return [f"{where}: {len(wide)} words wider than the pitch; the check needs four"]
    closest, pairs = None, 0
    for i, a in enumerate(words):
        for b in words[i + 1:]:
            if min(a[3], b[3]) - max(a[2], b[2]) <= 0:
                continue
            if abs((a[0] + a[1]) / 2 - (b[0] + b[1]) / 2) < cell / 4:
                continue
            pairs += 1
            apart = max(a[0], b[0]) - min(a[1], b[1])
            closest = apart if closest is None else min(closest, apart)
    if pairs == 0:
        return [f"{where}: no two words in neighbouring lines meet at the same height"]
    if closest < gap - 0.5:
        return [f"{where}: words in neighbouring lines {closest:.1f}px apart; "
                f"the gap is {gap:.1f}px"]
    m["gap"] = (m.get("gap", "") + f"{pairs} pairs of words side by side, "
                f"at least {closest:.1f}px apart").strip()
    return []


def middling_latin(n):
    """Han, then words wider than a cell but no wider than the pitch, the
    technical words of a lesson page, then Han."""
    words = ("Lua CSS API GPU OK Go " * n).split()[:2 * n]
    return "永" * n + " ".join(words) + "永" * (2 * n)


def latin_line_widths(m, where):
    """A Latin word's box is the pitch or its letters and the gap, whichever
    is wider (#136): a word no wider than a cell keeps its line one pitch
    wide, and one between a cell and the pitch widens it by up to the gap."""
    cell = m["cell"]
    gap = cell * m["lineGap"]
    pitch = cell + gap
    words = m["latin"]
    middling = [w for w in words if cell < w[1] - w[0] <= pitch]
    if len(middling) < 4:
        return [f"{where}: {len(middling)} words between a cell and the pitch; "
                f"the check needs four"]
    off = [w for w in words if abs(w[4] - max(pitch, w[1] - w[0] + gap)) > 0.5]
    if off:
        w = off[0]
        return [f"{where}: a word {w[1] - w[0]:.1f}px wide sets a {w[4]:.1f}px box; "
                f"want {max(pitch, w[1] - w[0] + gap):.1f}px"]
    widest = max(w[4] for w in middling)
    m["gap"] = (m.get("gap", "") + f"{len(middling)} words between a cell and the "
                f"pitch, boxes up to {widest:.1f}px against a {pitch:.1f}px pitch").strip()
    return []


# Bichig alone, in its own progression: no upright mark on any line.
BICHIG = "ᠮᠣᠩᠭᠣᠯ ᠪᠢᠴᠢᠭ " * 24


def short_latin(n):
    """A Han line, then about two and a half lines of short Latin words, then
    Han again: still a vertical paragraph (3n Han characters outvote 2n
    words), with whole lines that hold nothing but Latin. The words are
    narrower than a cell, so their lines are exactly one pitch wide."""
    words = ("of in to is at by on or an a " * n).split()[:2 * n]
    return "永" * n + " ".join(words) + "永" * (2 * n)


# Prose whose lines break at word spaces: Chinese with romanized words, as the
# lesson pages have them; bichig of words of every length, in two orders, so
# that the lines end at different distances from the column's end; and bichig
# with Han words in it. And bichig with doubled spaces, which only a host that
# hands the renderer its text as it is can give.
SPACED_CHINESE = ("“sayin baina uu”是问候语，意思是“你好”。回答时说 sayin baina 即可。"
                  "表示感谢说 bayarlalaa ，告别时说 bayartai 。" * 6)
WORDS = ("ᠮᠣᠩᠭᠣᠯ ᠪᠢᠴᠢᠭ ᠦᠨ ᠬᠡᠯᠡ ᠪᠣᠯ ᠡᠪᠦᠭᠡ ᠡᠮᠡᠭᠡ ᠬᠦᠮᠦᠨ ᠦ ᠭᠠᠵᠠᠷ ᠣᠯᠠᠨ ᠨᠣᠮ ᠢᠷᠡᠬᠦ ᠦᠵᠡᠬᠦ "
         "ᠮᠣᠷᠢ ᠲᠠᠪᠤᠨ ᠬᠣᠶᠠᠷ ᠭᠤᠷᠪᠠ ᠳᠥᠷᠪᠡ ᠨᠢᠭᠡ ᠪᠢᠳᠡᠨ ᠡᠭᠦᠳᠡ ᠨᠠᠢᠮᠠ ᠰᠠᠶᠢᠨ ᠤᠷᠲᠤ ᠬᠣᠲᠠ "
         "ᠡᠨᠡ ᠲᠡᠷᠡ ᠶᠠᠭᠤ ᠮᠢᠨᠦ ᠴᠢᠨᠦ ᠪᠠᠭᠰᠢ ᠨᠣᠮᠤᠳ ᠤᠰᠤᠨ ᠠᠷᠪᠠ ᠶᠢᠰᠦ ᠨᠣᠬᠠᠢ ᠮᠣᠷᠢᠰ ᠳᠡᠭᠦᠦ "
         "ᠡᠭᠡᠴᠢ ᠢᠳᠡᠬᠦ ᠠᠶᠢᠯ ᠣᠬᠣᠷ ᠥᠭᠬᠦ ᠦᠭᠡᠢ ᠨᠠᠳᠠ ᠪᠠᠲᠤ ᠬᠡᠳᠦᠨ ᠵᠢᠵᠢᠭ").split()
SPACED_BICHIG = "\n\n".join(
    [" ".join(WORDS[i:] + WORDS[:i]) + "᠃" for i in (0, 17)]
    + [" ".join(w if i % 7 else f"{w} 蒙古文字" for i, w in enumerate(WORDS)) + "᠃"])
DOUBLED = Raw("  ".join(WORDS[:20]) + " " + " ".join(WORDS[20:]) + "᠃")


def lines_with_kinds(spans, cell):
    """A column's slots as lines, as `lines_of` makes them, each slot as its
    kind, text and extent along the line."""
    lines, previous = [], None
    for kind, text, top, bottom, x in spans:
        if previous is None or abs(x - previous) > cell / 2:
            lines.append([])
        lines[-1].append((kind, text, top, bottom))
        previous = x
    return lines


def no_line_begins_with_a_space(text):
    """No line begins with a word space, and each column copies as written. A
    line that broke before a space would begin with it, and its first word
    would stand half a cell down from the head of the line (MLReq 7.2: the
    words at a paragraph's upper boundary align). The page must break at a
    space somewhere, a line ending in one or the next beginning with one, or
    the check proves nothing."""
    def check(m, where):
        fails, breaks = [], 0
        paragraphs = text.split("\n\n")
        if len(m["spans"]) != len(paragraphs):
            return [f"{where}: {len(m['spans'])} columns for {len(paragraphs)} paragraphs"]
        for spans, copied, written in zip(m["spans"], m["copied"], paragraphs):
            lines = lines_with_kinds(spans, m["cell"])
            for line in lines[1:]:
                if line[0][0] == "space":
                    fails.append(f"{where}: a line begins with a space, before "
                                 f"{''.join(t for _, t, _, _ in line[1:4])!r}")
            breaks += sum(a[-1][0] == "space" or b[0][0] == "space"
                          for a, b in zip(lines, lines[1:]))
            if copied != written:
                fails.append(f"{where}: copying a column gives {copied[:40]!r}…, "
                             f"not {written[:40]!r}…")
        if not breaks:
            fails.append(f"{where}: no line broke at a space")
        if not fails:
            m["gap"] = (m.get("gap", "") + f"{breaks} breaks at a space, no line "
                        f"beginning with one, and every column copies as written").strip()
        return fails
    return check


# Firefox justifies a line whose preserved trailing space hangs after atomic
# inlines a little wrong, ours or not: a justified line of bichig ended up
# to 5.9px past an 18px-cell column's end in Firefox 140 and 7.8px in Firefox
# 153, and a line ending in a doubled space 9px short of it.
# Twenty-two 37.13px boxes with `pre-wrap` spaces between them in a plain
# horizontal paragraph ran 2.27px past its end, where `white-space: normal`
# ran 0, and Chrome ran 0 either way. `normal` would join a doubled space, so
# the spaces stay preserved. In Firefox a justified line's end is held to
# this many cells more than in Chrome; everything else is checked as in Chrome.
GECKO_LINE_END = 0.5
# Where a justified line ends in a doubled space, Firefox makes its other
# spaces differ by up to 1.2px in Firefox 140 and 0.3px in Firefox 153; Chrome
# makes them one width. In Firefox they are held to this many cells more than
# in Chrome, not to the line end's half a cell, which let one space be 9px
# wider than another.
GECKO_SPACES = 0.1


def set_lines(m, where, justify):
    """Each column's lines, checked as justified where `justify(c)` says
    column `c` is, and as not justified elsewhere. Either way every line
    begins at the head of its column and a Han character is one cell
    (MLReq 7.3.4: no space is added between Han). Justified (MLReq 7.2),
    every line but the last ends at the column's end, its last slot that is
    not a space there (a space after it hangs past the end and is not
    stretched), and a line's other spaces are one width, no narrower than
    half a cell. Any other space, a paragraph's last line's among them, is
    half a cell, whatever face the page sets it in. Where some column is
    justified, lines that all happened to fill it would prove nothing, so
    some spaces must have grown."""
    fails, justified_lines, stretched, plain, worst, uneven = [], 0, 0, 0, 0.0, 0.0
    cell = m["cell"]
    end_slack, spread = 0.5, 0.1
    if m["browser"] == "firefox":
        end_slack, spread = end_slack + cell * GECKO_LINE_END, spread + cell * GECKO_SPACES
    for c, (spans, (top, bottom)) in enumerate(zip(m["spans"], m["ends"])):
        lines = lines_with_kinds(spans, cell)
        for i, line in enumerate(lines):
            at = f"{where}: column {c}, line {i}"
            words = [s for s in line if s[0] != "space"]
            last = max(j for j, s in enumerate(line) if s[0] != "space")
            spaces = [s[3] - s[2] for s in line[:last] if s[0] == "space"]
            widths = sorted({round(s, 1) for s in spaces})
            if abs(line[0][2] - top) > 0.5:
                fails.append(f"{at} begins {line[0][2] - top:.1f}px from the column's head")
            for kind, text, start, end in words:
                if kind == "upright" and abs(end - start - cell) > 0.1:
                    fails.append(f"{at}: `{text}` is {end - start:.1f}px, not one cell")
            if justify(c) and i < len(lines) - 1:
                justified_lines += 1
                worst = max(worst, abs(words[-1][3] - bottom))
                if abs(words[-1][3] - bottom) > end_slack:
                    fails.append(f"{at} ends {bottom - words[-1][3]:.1f}px from the column's end")
                uneven = max(uneven, max(spaces) - min(spaces) if spaces else 0.0)
                if spaces and max(spaces) - min(spaces) > spread:
                    fails.append(f"{at}: its spaces are {widths}px")
                if spaces and min(spaces) < cell / 2 - 0.1:
                    fails.append(f"{at}: a space is {min(spaces):.1f}px, under half a cell")
                stretched += any(s > cell / 2 + 1 for s in spaces)
                continue
            plain += len(spaces)
            if any(abs(s - cell / 2) > 0.1 for s in spaces):
                fails.append(f"{at}{', the last,' if justify(c) else ''} has spaces of "
                             f"{widths}px, not half a cell")
    if any(justify(c) for c in range(len(m["spans"]))) and not stretched:
        fails.append(f"{where}: no line's spaces grew, so nothing was justified")
    if not fails:
        m["gap"] = (m.get("gap", "") + (f"; {justified_lines} lines justified at their "
                    f"spaces, {stretched} of them stretched, each ending within {worst:.1f}px "
                    f"of its column's end, its spaces within {uneven:.1f}px of each other," if justified_lines else ";")
                    + f" {plain} other spaces half a cell").strip("; ")
    return fails


def justified(m, where):
    """Every column justified: a page of Mongolian paragraphs. Where the
    browser does not apply `text-justify`, as WebKit does not, the stylesheet
    justifies only a column of bichig alone, so that is what is checked
    there; `justified_without_text_justify` checks the same in every browser."""
    if not m["textJustify"]:
        plain = [not {s[0] for s in spans} & TEXT_KINDS for spans in m["spans"]]
        return set_lines(m, where, lambda c: plain[c])
    return set_lines(m, where, lambda c: True)


def not_justified(m, where):
    """No column justified: a page of Chinese, which CLReq 6.2.2 would adjust
    in an order of its own."""
    return set_lines(m, where, lambda c: False)


# Slots set as inline text, which a browser may space apart when it justifies
# a line. A Mongolian run, a Latin word and a number are boxes.
TEXT_KINDS = {"upright", "neutral", "vform", "quote", "corner", "combine"}


def justified_without_text_justify(m, where):
    """As a browser that does not apply `text-justify` sets the page (#108):
    a column of bichig alone, whose only text is its spaces, is justified
    still, and a column with Han in it is not, so that nothing is added
    between the Han (MLReq 7.3.4). The page must hold both kinds."""
    kinds = [{s[0] for s in spans} for spans in m["spans"]]
    plain = [not k & TEXT_KINDS for k in kinds]
    if all(plain) or not any(plain):
        return [f"{where}: no column of each kind, bichig alone and with Han"]
    return set_lines(m, where, lambda c: plain[c])


def without_text_justify(css):
    """The stylesheet as a browser that does not know `text-justify` reads it:
    every `@supports (text-justify: ...)` false, and the property dropped.
    Comments go first, as they name the property too."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@supports\s*\(\s*text-justify\s*:[^)]*\)", "@supports (not (display: block))",
                 css)
    return re.sub(r"text-justify\s*:[^;}]*;?", "", css)


# Sections long enough that the page scrolls, each opened by a heading. The
# filter keeps a copy of every heading beside the strip, as a real Header, so
# that the table of contents has something to list and link to.
HEADED = "".join(f"## 第{n}節\n\n{PROSE}\n\n" for n in "一二三四")


def heading_drawn_once(m, where):
    """A heading is drawn once, in its column. Its copy for the table of
    contents is not seen, takes no more room than the empty line it sits on,
    and a link to it still brings the heading into the window.

    The rules that hide the copy were written for document mode only, so a
    page under `vertext-page: true` drew every heading twice: once in its
    column and once as a column of bold text beside it, with the copy's own
    margins around it. The empty line stays: between two strips it is the
    only space before a heading, as it always was in document mode."""
    fails = []
    if not m["anchors"]:
        return [f"{where}: no heading copy on the page, so nothing was measured"]
    for text, width, height in m["anchors"]:
        if width > 1 or height > 1:
            fails.append(f"{where}: the copy of `{text}` is drawn, {width:.0f}x{height:.0f}px")
    room = len(m["anchors"]) * m["anchorLine"]
    if m["anchorShift"] > room + 0.5:
        fails.append(f"{where}: the copies take {m['anchorShift']:.1f}px, more than "
                     f"their {len(m['anchors'])} empty lines of {m['anchorLine']:.1f}px")
    reach = m["anchorReach"]
    if reach is None:
        fails.append(f"{where}: the last heading has no column on the page")
    elif not (0 <= reach[0] and reach[1] <= reach[2]):
        fails.append(f"{where}: following the last heading's link leaves its column at "
                     f"x={reach[0]:.0f}..{reach[1]:.0f} in a {reach[2]}px window")
    else:
        m["gap"] = (f"{len(m['anchors'])} headings drawn once, their copies taking "
                    f"{m['anchorShift']:.1f}px; the last link lands its column at "
                    f"x={reach[0]:.0f}..{reach[1]:.0f}")
    return fails


# Boxes and images (#135, #124): a row of small boxes an author named, an
# image in a sentence and a figure on its own. Both images are taller than
# any column here, so that the rules that keep them to the column's length
# have something to do.
TALL_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">'
            '<rect width="{w}" height="{h}" fill="#888"/></svg>')
IMAGES = {"in-a-sentence.svg": (30, 900), "on-its-own.svg": (160, 900)}
BOXED = f"""{PROSE}

::: {{.crew-card}}
<p class="desc">卡片裏的中文，寄诸佛子，共结来缘。</p>

<div class="head"><span class="name">甲某</span> <span class="role">編輯</span></div>

<div class="skills"><span>協調</span><span>治理</span><span>校對</span></div>
:::

句中有圖 ![小](in-a-sentence.svg) 在此，山川异域，风月同天。

![單獨的圖](on-its-own.svg)

{PROSE}
"""


def boxes_keep_their_places(m, where):
    """A row of small boxes begins its text at the columns' head, and each
    box after the first begins its text closer than a space to the end of
    the one before it: the first keeps
    the space a strip keeps before its first character, the ones after it do
    not. An image in a sentence stays inside its column, no longer than the
    column is; a figure stands between the columns, overlapping none, no
    deeper than the longest column."""
    fails, cell = [], m["cell"]
    head = m["head"]
    rows = followers = 0
    if not m["inlines"]:
        return [f"{where}: no small box on the page"]
    for i, (top, bottom, slot, after_box) in enumerate(m["inlines"]):
        if not after_box:
            rows += 1
            if slot is None or abs(slot - head) > 0.5:
                fails.append(f"{where}: small box {i}, first in its row, begins its text "
                             f"at {slot}px, the columns at {head:.1f}px")
        elif slot is None:
            fails.append(f"{where}: small box {i} has no text in a column")
        else:
            followers += 1
            gap = slot - m["inlines"][i - 1][1]
            if not 0 <= gap < cell / 2:
                fails.append(f"{where}: small box {i} begins its text {gap:.1f}px after the "
                             f"box before it, not within half a cell")
    longest = max(c[3] - c[1] for c in m["allColumns"])
    if not m["images"]:
        fails.append(f"{where}: no image in a sentence")
    tall = max(h for w, h in IMAGES.values())
    for (l, t, r, b), (cl, ct, cr, cb), natural in m["images"]:
        if natural != tall or not cell <= b - t < natural:
            fails.append(f"{where}: the image in a sentence is {b - t:.0f}px of {natural}px "
                         f"drawn, so it was not loaded, not capped or not drawn")
        if l < cl - 0.5 or r > cr + 0.5 or t < ct - 0.5 or b > cb + 0.5:
            fails.append(f"{where}: the image in a sentence, x={l:.0f}..{r:.0f} "
                         f"y={t:.0f}..{b:.0f}, leaves its column, x={cl:.0f}..{cr:.0f} "
                         f"y={ct:.0f}..{cb:.0f}")
    if not m["figures"]:
        fails.append(f"{where}: no figure")
    for l, t, r, b, image, natural in m["figures"]:
        if natural != tall or not cell <= image < natural:
            fails.append(f"{where}: the figure's image is {image:.0f}px of {natural}px drawn, "
                         f"so it was not loaded, not capped or not drawn")
        if image > longest + 0.5:
            fails.append(f"{where}: the figure's image is {image:.0f}px deep, the longest "
                         f"column {longest:.0f}px")
        for cl, ct, cr, cb in m["allColumns"]:
            if min(r, cr) - max(l, cl) > 0.5 and min(b, cb) - max(t, ct) > 0.5:
                fails.append(f"{where}: the figure, x={l:.0f}..{r:.0f}, overlaps a column "
                             f"at x={cl:.0f}..{cr:.0f}")
                break
    if not fails:
        m["gap"] = (f"{rows} rows of small boxes from the columns' head, {followers} boxes "
                    f"following on; an image in a sentence inside its column; a figure "
                    f"between the columns, no deeper than {longest:.0f}px")
    return fails


# Callouts and a tabset of prose, as Quarto builds them (#124, #156, #160):
# the five kinds, the simple and minimal appearances, one left to Quarto to
# title, and a collapsible one; a tabset of three panes. Each callout's and
# each pane's text carries a character no other has, to find it by.
CALLOUTS = [(".callout-note", "注意", "甲"), (".callout-tip", "提示", "乙"),
            (".callout-warning", "警告", "丙"), (".callout-caution", "小心", "丁"),
            (".callout-important", "要緊", "戊"), ('.callout-note appearance="simple"', "簡單", "己"),
            ('.callout-note appearance="minimal"', "極簡", "庚"), (".callout-note", None, "辛"),
            ('.callout-note collapse="true"', "摺疊", "壬")]
PANES = "子丑寅"
# The first callout also holds a table and a row of small boxes, whose
# columns are as long as their text, not as the box.
SHORT = "| 蒙古文 | 漢字 |\n|---|---|\n| 蒙古文字 | 中文 |\n\n[協調]{.tag} [治理]{.tag}\n\n"
FRAMED = PROSE + "\n\n" + "".join(
    f"::: {{{attrs}}}\n" + (f"## {title}\n\n" if title else "")
    + (SHORT if mark == "甲" else "")
    + f"標註框{mark}的中文。{PROSE[:60]}\n:::\n\n" for attrs, title, mark in CALLOUTS
) + "::: {.panel-tabset}\n" + "".join(
    f"## {mark}\n\n標籤頁{mark}的中文。{PROSE[:60]}\n\n" for mark in PANES
) + ":::\n\n" + PROSE


def rgba(colour):
    """A computed colour as 0-255 channels and alpha. Chrome serialises a
    `color-mix()` as `rgb()`, Firefox as `color(srgb ...)` in 0-1."""
    numbers = [float(n) for n in re.findall(r"[-\d.]+", colour.split("(", 1)[1])]
    if colour.startswith("color("):
        r, g, b, *a = numbers
        return (r * 255, g * 255, b * 255, a[0] if a else 1.0)
    r, g, b, *a = numbers
    return (r, g, b, a[0] if a else 1.0)


def same_colour(a, b):
    return all(abs(x - y) < 1 for x, y in zip(rgba(a)[:3], rgba(b)[:3])) and \
        abs(rgba(a)[3] - rgba(b)[3]) < 0.01


def before(a, b, mode):
    """Box `a` lies wholly before box `b` across the columns: to its right
    under `vertical-rl`, to its left under `vertical-lr`."""
    if mode == "vertical-lr":
        return a[2] <= b[0] + 0.5
    return a[0] >= b[2] - 0.5


def inside(a, b):
    return (a[0] >= b[0] - 0.5 and a[2] <= b[2] + 0.5
            and a[1] >= b[1] - 0.5 and a[3] <= b[3] + 0.5)


def extent(columns):
    return [min(c[0] for c in columns), min(c[1] for c in columns),
            max(c[2] for c in columns), max(c[3] for c in columns)]


def columns_inside(columns, outer, cell, what, where):
    """Each column lies inside `outer` and is a whole number of cells long."""
    fails = []
    if not columns:
        return [f"{where}: {what} has no column"]
    for l, t, r, b, height, _ in columns:
        if not inside((l, t, r, b), outer):
            fails.append(f"{where}: a column of {what}, x={l:.0f}..{r:.0f} y={t:.0f}..{b:.0f}, "
                         f"leaves it, x={outer[0]:.0f}..{outer[2]:.0f} "
                         f"y={outer[1]:.0f}..{outer[3]:.0f}")
        cells = height / cell
        if cells < 1 or abs(cells - round(cells)) > 0.01:
            fails.append(f"{where}: a column of {what} is {height:.2f}px, "
                         f"{cells:.2f} cells of {cell}px")
    return fails


def callout_kept(c, mark, cell, where, opened):
    """One callout: a border drawn, its header and its title's text inside
    it, the title before its text, the text in whole-cell columns inside it.
    A collapsible one shows its header alone until its header is clicked."""
    what = f"callout {mark} ({c['classes']})"
    fails = []
    if not any(width > 0 for width, _ in c["borders"].values()):
        fails.append(f"{where}: {what} has no border on any side")
    # The accent bar runs along the start of every line (#159): the top,
    # under either vertical progression. The other edges share one width
    # and one colour.
    start, rest = c["borders"]["top"], [c["borders"][e] for e in ("right", "bottom", "left")]
    if (start[0] <= max(w for w, _ in rest) or len({w for w, _ in rest}) != 1
            or not all(same_colour(colour, rest[0][1]) for _, colour in rest)
            or same_colour(start[1], rest[0][1])):
        fails.append(f"{where}: {what} has no accent bar at the start of its lines: "
                     + ", ".join(f"{e} {w:g}px {col}" for e, (w, col) in c["borders"].items()))
    if c["header"] and not inside(c["header"], c["box"]):
        fails.append(f"{where}: the header of {what}, y={c['header'][1]:.0f}..{c['header'][3]:.0f}, "
                     f"leaves the box, y={c['box'][1]:.0f}..{c['box'][3]:.0f}")
    if not c["title"]:
        fails.append(f"{where}: {what} has no title drawn")
    elif not inside(c["title"][1:], c["box"]):
        fails.append(f"{where}: the title of {what}, x={c['title'][1]:.0f}..{c['title'][3]:.0f}, "
                     f"leaves the box, x={c['box'][0]:.0f}..{c['box'][2]:.0f}")
    if c["collapsible"] and not opened:
        if c["bodyShown"]:
            fails.append(f"{where}: {what} is collapsible but shows its text before a click")
        return fails
    if not c["bodyShown"]:
        return fails + [f"{where}: {what} does not show its text"
                        + (" after a click on its header" if c["collapsible"] else "")]
    fails += columns_inside(c["columns"], c["box"], cell, what, where)
    for text, height in c["short"]:
        if abs(height - len(text) * cell) > 0.5:
            fails.append(f"{where}: in {what}, the column of `{text}` is {height:.1f}px, "
                         f"not its {len(text)} cells")
    if mark == "甲" and len(c["short"]) != 6:
        fails.append(f"{where}: {what} has {len(c['short'])} columns of cells and small "
                     f"boxes, not 6: {[t for t, _ in c['short']]}")
    if c["columns"]:
        if f"框{mark}" not in "".join(col[5] for col in c["columns"]):
            fails.append(f"{where}: the columns of {what} do not hold its text")
        if c["title"] and not before(c["title"][1:], extent(c["columns"]), c["mode"]):
            fails.append(f"{where}: the title of {what}, x={c['title'][1]:.0f}..{c['title'][3]:.0f}, "
                         f"is not before its text under {c['mode']}")
    return fails


def tabset_kept(t, k, cell, where, moment):
    """A tabset showing pane `k` and no other, its tabs before the frame
    Quarto draws, the pane's columns inside that frame in whole cells."""
    mark = PANES[k]
    if t["tabs"] != list(PANES) or len(t["panes"]) != len(PANES):
        return [f"{where}: {moment} the tabset has tabs {t['tabs']} and {len(t['panes'])} "
                f"panes, not {', '.join(PANES)} and {len(PANES)}"]
    shown = [i for i, p in enumerate(t["panes"]) if p["shown"]]
    if shown != [k]:
        return [f"{where}: {moment} the tabset shows panes {[PANES[i] for i in shown]}, "
                f"not {mark} alone"]
    if not t["frame"] or not t["frameSides"]:
        return [f"{where}: {moment} the tabset's panes have no frame drawn"]
    fails = columns_inside(t["panes"][k]["columns"], t["frame"], cell,
                           f"the frame of pane {mark}", where)
    if t["panes"][k]["columns"] and f"頁{mark}" not in "".join(
            col[5] for col in t["panes"][k]["columns"]):
        fails.append(f"{where}: {moment} the shown pane's columns do not hold pane {mark}")
    if not t["nav"] or not before(t["nav"], t["frame"], t["mode"]):
        fails.append(f"{where}: {moment} the tabs are not before the frame of pane {mark} "
                     f"under {t['mode']}")
    return fails


# A table between two paragraphs (#164): a header row, a row with a cell
# too long for one column and a Latin cell, and a row of short cells.
TABLE = ("| 名 | 說明 | 英文 |\n|---|---|---|\n"
         "| 蒙古文 | 這一格的文字比一欄長得多，看它在格子裏怎樣接著排下去："
         + PROSE[:40] + " | Mongolian script |\n| 漢字 | 短 | Han |\n")
TABLED = PROSE[:40] + "\n\n" + TABLE + "\n" + PROSE[:40]
TABLED_BICHIG = ("ᠮᠣᠩᠭᠣᠯ ᠪᠢᠴᠢᠭ\n\n| ᠨᠡᠷ᠎ᠡ | ᠲᠠᠢᠯᠪᠤᠷᠢ |\n|---|---|\n| ᠮᠣᠩᠭᠣᠯ | "
                 + BICHIG[:120].strip() + " |\n| ᠬᠢᠲᠠᠳ | ᠬᠢᠲᠠᠳ |\n\nᠮᠣᠩᠭᠣᠯ ᠪᠢᠴᠢᠭ")


def tables_kept(mode, count):
    """`count` tables set in `mode`, each cell as long as its text needs or
    as the longest cell beside it in the same place of another row, its
    columns inside it, the cells of a row one after another down the column
    and the rows advancing as the page's columns do (#164)."""
    def check(m, where):
        fails = []
        if len(m["tables"]) != count:
            return [f"{where}: {len(m['tables'])} tables, not {count}"]
        for n, t in enumerate(m["tables"], 1):
            if t["mode"] != mode:
                fails.append(f"{where}: table {n} is set in {t['mode']}, not {mode}")
                continue
            longest = {}
            for c in t["cells"]:
                longest[c["index"]] = max(longest.get(c["index"], 0), c["needs"])
            for c in t["cells"]:
                what = f"table {n}, cell `{c['text'][:12]}` (row {c['row']}, place {c['index']})"
                length = c["box"][3] - c["box"][1]
                if length > longest[c["index"]] + 1:
                    fails.append(f"{where}: {what} is {length:.0f}px long; its text and the "
                                 f"longest beside it need {longest[c['index']]:.0f}px")
                for col in c["columns"]:
                    if not (col[0] >= c["box"][0] - 0.5 and col[2] <= c["box"][2] + 0.5
                            and col[1] >= c["box"][1] - 0.5 and col[3] <= c["box"][3] + 0.5):
                        fails.append(f"{where}: in {what}, the column of `{col[4][:12]}`, "
                                     f"x={col[0]:.0f}..{col[2]:.0f} y={col[1]:.0f}..{col[3]:.0f}, "
                                     f"leaves the cell, x={c['box'][0]:.0f}..{c['box'][2]:.0f} "
                                     f"y={c['box'][1]:.0f}..{c['box'][3]:.0f}")
            rows = {}
            for c in t["cells"]:
                rows.setdefault(c["row"], []).append(c)
            for r, cells in rows.items():
                cells.sort(key=lambda c: c["index"])
                for a, b in zip(cells, cells[1:]):
                    if b["box"][1] < a["box"][3] - 1:
                        fails.append(f"{where}: table {n}, row {r}: `{b['text'][:12]}` starts at "
                                     f"y={b['box'][1]:.0f}, above the end of `{a['text'][:12]}` "
                                     f"at y={a['box'][3]:.0f}")
            order = sorted(rows)
            for ra, rb in zip(order, order[1:]):
                a, b = rows[ra][0]["box"], rows[rb][0]["box"]
                if not before(a, b, mode):
                    fails.append(f"{where}: table {n}: row {ra}, x={a[0]:.0f}..{a[2]:.0f}, is not "
                                 f"before row {rb}, x={b[0]:.0f}..{b[2]:.0f}, under {mode}")
        return fails
    return check


# A paragraph of Han with a link, an emphasis, a strong emphasis, a span with
# a class, and a subscript and a superscript inside Latin words (#167).
RANGED = ("山川异域，**风月同天**。寄诸佛子，*共结来缘*。見[鑑真 Jianzhen](https://example.com/jianzhen)"
          "東渡，[所司]{.role}在此。[**Ganjin**](https://example.com/ganjin)。H~2~O 與 x^2^。"
          + PROSE[:40])
RANGED_WANT = [("strong", "风月同天", None), ("em", "共结来缘", None),
               ("a", "鑑真 Jianzhen", "https://example.com/jianzhen"), ("span", "所司", None),
               ("a", "Ganjin", "https://example.com/ganjin"), ("strong", "Ganjin", None),
               ("sub", "2", None), ("sup", "2", None)]
# The same in bichig under `vertical-lr`: a link around a word, and a strong
# emphasis around part of one, which takes the whole word so the word stays
# joined.
RANGED_BICHIG = ("ᠮᠣᠩᠭᠣᠯ [ᠪᠢᠴᠢᠭ](https://example.com/bichig) **ᠮᠣᠩ**ᠭᠣᠯ ᠪᠢᠴᠢᠭ " + BICHIG[:60])
RANGED_BICHIG_WANT = [("a", "ᠪᠢᠴᠢᠭ", "https://example.com/bichig"), ("strong", "ᠮᠣᠩᠭᠣᠯ", None)]


def ranges_kept(want):
    """Each element of `want`, (tag, text, target), on the page in order, with
    its text and target, every box it draws inside its column, and a click
    at its middle landing on it (#167)."""
    def check(m, where):
        got = [(r["tag"], r["text"], r["href"]) for r in m["ranges"]]
        if got != want:
            return [f"{where}: the links, emphases and spans are {got}, not {want}"]
        fails = []
        for r in m["ranges"]:
            if not r["inside"]:
                fails.append(f"{where}: <{r['tag']}> `{r['text']}` holds a slot outside its column")
            if r["undecorated"]:
                fails.append(f"{where}: <{r['tag']}> `{r['text']}` is drawn with "
                             f"`{r['line']}` but not over {r['undecorated']}")
            if not r["hit"]:
                fails.append(f"{where}: a click at the middle of <{r['tag']}> `{r['text']}` "
                             f"does not land on it")
        return fails
    return check


def frames_kept(mode):
    """Every callout kept (callout_kept), before and after a click on each
    collapsible one's header; the tabset kept (tabset_kept) as the page
    opens with its first pane, and after a click on each other tab with
    that tab's pane; all of them set in `mode`, the progression asked for."""
    def check(m, where):
        modes = {c["mode"] for c in m["callouts"]} | {t["mode"] for t in m["tabsets"]}
        if modes != {mode}:
            return [f"{where}: the callouts and tabsets are set in {sorted(modes)}, not {mode}"]
        return kept(m, where)
    return check


def kept(m, where):
    fails, cell = [], m["cell"]
    for phase, opened in (("callouts", False), ("calloutsOpened", True)):
        if len(m[phase]) != len(CALLOUTS):
            fails.append(f"{where}: {len(m[phase])} callouts on the page, not {len(CALLOUTS)}")
            continue
        for c, (_, _, mark) in zip(m[phase], CALLOUTS):
            fails += callout_kept(c, mark, cell, where, opened)
        # Each kind its own accent colour.
        accents = [c["borders"]["top"][1] for c in m[phase][:5]]
        if any(same_colour(a, b) for i, a in enumerate(accents) for b in accents[i + 1:]):
            fails.append(f"{where}: two of the five kinds of callout share an accent "
                         f"colour: {accents}")
        # Quarto sets callouts 1.25rem apart, along the block axis.
        for (a, (_, _, ma)), (b, (_, _, mb)) in zip(zip(m[phase], CALLOUTS),
                                                    zip(m[phase][1:], CALLOUTS[1:])):
            gap = (a["box"][0] - b["box"][2] if a["mode"] != "vertical-lr"
                   else b["box"][0] - a["box"][2])
            if gap < 1.25 * m["rem"] - 0.5:
                fails.append(f"{where}: callouts {ma} and {mb} are {gap:.1f}px apart across "
                             f"the columns, not 1.25rem ({1.25 * m['rem']:.1f}px)")
    if len(m["tabsets"]) != 1:
        return fails + [f"{where}: {len(m['tabsets'])} tabsets on the page, not 1"]
    fails += tabset_kept(m["tabsets"][0], 0, cell, where, "as the page opens")
    clicks = [(k, t) for _, k, t in m["tabClicks"]]
    if [k for k, _ in clicks] != list(range(1, len(PANES))):
        fails.append(f"{where}: tabs clicked {[k for k, _ in clicks]}, "
                     f"not {list(range(1, len(PANES)))}")
    for k, t in clicks:
        fails += tabset_kept(t, k, cell, where, f"after a click on {PANES[k]}")
    if not fails:
        modes = sorted({c["mode"] for c in m["callouts"]})
        m["gap"] = (f"{len(CALLOUTS)} callouts under {', '.join(modes)}, each bordered, its "
                    f"title before its text, the collapsible one opened by a click; a tabset's "
                    f"{len(PANES)} panes in turn, each in whole-cell columns after its tabs")
    return fails


# A body that sets Latin first: a space is then the Latin face's, which has
# no vertical metrics, unless the stylesheet sizes the space itself.
LATIN_FIRST = {"body": ["Noto Sans", "Noto Sans SC"]}


CASES = [
    # name, text (or a builder given the column's cells), metadata, window,
    # the faces that must load (the first is the body's), checks, and options:
    # `body`, the body's font stack instead; `stylesheet`, a change to the
    # stylesheet the page links
    ("document-short", PROSE, {}, (900, 700), ["Noto Sans SC"], [whole_cells, line_gap]),
    ("page-short", PROSE, {"vertext-page": "true"}, (900, 500), ["Noto Sans SC"],
     [whole_cells, line_gap]),
    ("headings-document", HEADED, {}, (900, 700), ["Noto Sans SC"], [heading_drawn_once]),
    ("headings-page", HEADED, {"vertext-page": "true"}, (900, 500), ["Noto Sans SC"],
     [heading_drawn_once]),
    ("marks-together", TOGETHER, {}, (900, 700), ["Noto Sans SC"], [marks_together]),
    ("boxes-and-images", BOXED, {}, (900, 700), ["Noto Sans SC"], [boxes_keep_their_places]),
    ("callouts", FRAMED, {}, (900, 700), ["Noto Sans SC"], [frames_kept("vertical-rl"), tables_kept("vertical-rl", 1)],
     {"quarto": True}),
    ("callouts-page", FRAMED, {"vertext-page": "true"}, (900, 700), ["Noto Sans SC"],
     [frames_kept("vertical-rl"), tables_kept("vertical-rl", 1)], {"quarto": True}),
    ("callouts-lr", FRAMED, {"vertext-progression": "lr"}, (900, 700), ["Noto Sans SC"],
     [frames_kept("vertical-lr"), tables_kept("vertical-lr", 1)], {"quarto": True}),
    ("ranges", RANGED, {}, (900, 700), ["Noto Sans SC"], [whole_cells, ranges_kept(RANGED_WANT)]),
    ("ranges-quarto", RANGED, {}, (900, 700), ["Noto Sans SC"],
     [whole_cells, ranges_kept(RANGED_WANT)], {"quarto": True}),
    ("ranges-bichig", RANGED_BICHIG, {"vertext-progression": "lr"}, (900, 700),
     ["Noto Sans SC", "Vertext Noto Sans Mongolian"], [ranges_kept(RANGED_BICHIG_WANT)]),
    ("tables", TABLED, {}, (900, 700), ["Noto Sans SC"], [tables_kept("vertical-rl", 1)]),
    ("tables-page", TABLED, {"vertext-page": "true"}, (900, 700), ["Noto Sans SC"],
     [tables_kept("vertical-rl", 1)]),
    ("tables-bichig", TABLED_BICHIG, {"vertext-progression": "lr"}, (900, 700),
     ["Noto Sans SC", "Vertext Noto Sans Mongolian"], [tables_kept("vertical-lr", 1)]),
    ("number-affixes", affixes, {}, (900, 700), ["Noto Sans SC"], [numbers_keep_affixes]),
    ("line-start", line_start, {}, (900, 700), ["Noto Sans SC"], [no_mark_starts_a_line]),
    ("line-end", line_end, {}, (900, 700), ["Noto Sans SC"], [no_mark_ends_a_line]),
    ("beside-a-box", beside_boxes, {}, (900, 700),
     ["Noto Sans SC", "Vertext Noto Sans Mongolian"], [no_mark_beside_a_box_breaks]),
    ("beside-a-box-in-cells", beside_boxes_in_cells, {}, (900, 700),
     ["Noto Sans SC", "Vertext Noto Sans Mongolian"], [no_mark_in_a_cell_breaks],
     {"table": True}),
    ("runs", runs, {}, (900, 700), ["Noto Sans SC"], [no_run_overruns]),
    ("closing-runs", closing_runs, {}, (900, 700), ["Noto Sans SC"],
     [closing_runs_hold_no_further]),
    ("closing-runs-no-wrap", closing_runs, {}, (900, 700), ["Noto Sans SC"],
     [closing_runs_hold_no_further], {"stylesheet": without_overflow_wrap}),
    ("bichig-lines", BICHIG, {"vertext-progression": "lr"}, (900, 700),
     ["Noto Sans SC", "Vertext Noto Sans Mongolian"], [line_pitch(["mongolian"])]),
    ("latin-lines", short_latin, {}, (900, 700), ["Noto Sans SC"],
     [line_pitch(["latin", "upright"])]),
    ("long-latin", long_latin, {}, (900, 700), ["Noto Sans SC"], [latin_keeps_the_gap]),
    ("middling-latin", middling_latin, {}, (900, 700), ["Noto Sans SC"], [latin_line_widths]),
    ("spaces-chinese", SPACED_CHINESE, {}, (900, 700), ["Noto Sans SC"],
     [no_line_begins_with_a_space(SPACED_CHINESE), not_justified]),
    ("spaces-bichig", SPACED_BICHIG, {"vertext-progression": "lr"}, (900, 700),
     ["Noto Sans SC", "Vertext Noto Sans Mongolian"],
     [no_line_begins_with_a_space(SPACED_BICHIG), justified]),
    ("doubled-spaces", DOUBLED, {"vertext-progression": "lr"}, (900, 700),
     ["Noto Sans SC", "Vertext Noto Sans Mongolian"],
     [no_line_begins_with_a_space(DOUBLED), justified]),
    # The same, in a body whose font stack puts a Latin face first, as
    # Bootstrap's and Quarto's do.
    ("spaces-chinese-latin-first", SPACED_CHINESE, {}, (900, 700), ["Noto Sans", "Noto Sans SC"],
     [no_line_begins_with_a_space(SPACED_CHINESE), not_justified], LATIN_FIRST),
    ("spaces-bichig-latin-first", SPACED_BICHIG, {"vertext-progression": "lr"}, (900, 700),
     ["Noto Sans", "Noto Sans SC", "Vertext Noto Sans Mongolian"],
     [no_line_begins_with_a_space(SPACED_BICHIG), justified], LATIN_FIRST),
    ("doubled-spaces-latin-first", DOUBLED, {"vertext-progression": "lr"}, (900, 700),
     ["Noto Sans", "Vertext Noto Sans Mongolian"],
     [no_line_begins_with_a_space(DOUBLED), justified], LATIN_FIRST),
    # The bichig again, as Safari or a Chrome before 145 sets it.
    ("spaces-bichig-no-text-justify", SPACED_BICHIG, {"vertext-progression": "lr"}, (900, 700),
     ["Noto Sans SC", "Vertext Noto Sans Mongolian"],
     [no_line_begins_with_a_space(SPACED_BICHIG), justified_without_text_justify],
     {"stylesheet": without_text_justify}),
]


# The cases a browser is known to fail, each with the open issue that tracks
# why, what every one of its problems says and how many it has. Measured in
# Playwright WebKit 2405 (WebKit 27.2, WPE 2.55.0) on Linux, on the pages
# Debian 12's pandoc makes.
# Each space is a slot, in a span of its own, and of two at a line's end WebKit
# hangs only the second: the first counts in the line and is stretched with the
# others, so the line ends that much short, 10.4px and 12.3px here. Firefox
# hangs only the second too, 9px short, which GECKO_LINE_END lets by. Two spaces
# reach the page only from a host that passes its text as it is; pandoc makes
# them one.
DOUBLED_SPACE = ("WebKit hangs only the second of two spaces at a line's end (#183)",
                 r": column \d+, line \d+ ends 1[02]\.\dpx from the column's end$")
KNOWN_RED = {
    ("webkit", "doubled-spaces"): _kr.Known(*DOUBLED_SPACE, 2),
    ("webkit", "doubled-spaces-latin-first"): _kr.Known(*DOUBLED_SPACE, 2),
}

def address(name, families):
    """The page's name with the faces it must wait for before it measures."""
    return name + "?" + urllib.parse.urlencode({"face": families}, doseq=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pandoc", default="pandoc")
    ap.add_argument("--chrome")
    ap.add_argument("--firefox", help="also run every case in this Firefox")
    ap.add_argument("--webkit", help="also run every case in this WebKit, Playwright's "
                    "pw_run.sh")
    ap.add_argument("--quarto", help="the Quarto that renders the callout and the tabset; "
                    "without it those cases fail")
    ap.add_argument("--fonts", default=str(pathlib.Path.home() / ".cache" / "vertext-fonts"))
    args = ap.parse_args()
    if not BINARY.exists():
        sys.exit(f"no binary at {BINARY} -- cargo build --release -p vertext-cli")
    if args.quarto:
        found = shutil.which(args.quarto)
        if not found:
            sys.exit(f"no quarto at {args.quarto}")
        args.quarto = str(pathlib.Path(found).resolve())
    browsers = [("chrome", _ps.find_chrome(args.chrome))]
    if args.firefox:
        browsers.append(("firefox", pathlib.Path(args.firefox)))
    if args.webkit:
        browsers.append(("webkit", pathlib.Path(args.webkit)))
    fonts = fetch_fonts(pathlib.Path(args.fonts))

    work = browser_process.workspace("vertext-geometry-")
    shutil.copy(STYLESHEET, work / STYLESHEET.name)
    shutil.copy(MONGOLIAN, work / MONGOLIAN.name)
    for family, path in fonts.items():
        shutil.copy(path, work / path.name)
        FONTS_IN_WORK[family] = path
    for image, (w, h) in IMAGES.items():
        (work / image).write_text(TALL_SVG.format(w=w, h=h), encoding="utf-8")
    results, lines = {}, []
    measured = {}
    for (kind, browser), (case, text, meta, window, families, checks, *options) in (
            (b, c) for b in browsers for c in CASES):
        # Chrome's cases keep their names; the other browsers' are told apart.
        name = case if kind == "chrome" else f"{kind}: {case}"
        options = options[0] if options else {}
        # A case that never measured fails the gate whether or not it is a
        # known red: its problem is not the one the list excuses.
        unmeasured = results.setdefault((kind, f"{case}, unmeasured"), [])
        body = options.get("body", families[:1])
        stylesheet = STYLESHEET.name
        if options.get("quarto"):
            if not args.quarto:
                unmeasured.append(f"{name}: needs --quarto, a callout and a tabset are Quarto's")
                continue
            m = _ps.measure(browser, work, address(
                quarto_page(args.quarto, work, case, text, meta, body,
                            options.get("stylesheet")), families), window, kind)
        if "stylesheet" in options and not options.get("quarto"):
            stylesheet = f"{case}.css"
            (work / stylesheet).write_text(options["stylesheet"](
                STYLESHEET.read_text(encoding="utf-8")), encoding="utf-8")
        if callable(text):
            # Measure the column this window and mode give, then build for it.
            key = (kind, window, tuple(sorted(meta.items())))
            if key not in measured:
                probe = _ps.measure(browser, work, address(
                    page(args.pandoc, work, f"{case}-probe", PROSE, meta, families[:1]),
                    families[:1]), window, kind)
                measured[key] = probe and round(max(probe["heights"]) / probe["cell"])
            if not measured[key]:
                unmeasured.append(f"{name}: the probe page reported no column")
                continue
            cells = measured[key]
            text, checks = text(cells), [built_for(cells, options.get("table")), *checks]
        if not options.get("quarto"):
            m = _ps.measure(browser, work, address(
                page(args.pandoc, work, case, text, meta, body, stylesheet), families),
                window, kind)
        if m is None:
            unmeasured.append(f"{name}: the page reported nothing within 120s")
            continue
        m["browser"] = kind
        missing = [f for f in families if f not in m["fonts"]]
        if missing:
            unmeasured.append(f"{name}: {', '.join(missing)} did not load ({m['fonts']}), so "
                              f"nothing here measured a real glyph")
            continue
        results[(kind, case)] = [f for check in checks for f in check(m, name)]
        lines.append(f"{name} at {window[0]}x{window[1]}: columns "
                     f"{sorted(set(m['heights']))}px of a {m['cell']}px cell"
                     + (f"; {m['gap']}" if "gap" in m else ""))
    fails, reds = _kr.settle(results, KNOWN_RED, {c[0] for c in CASES},
                             {kind for kind, _ in browsers})
    _kr.report(reds)
    for line in fails:
        print("FAIL: " + line)
    if fails:
        return 1
    named = {"chrome": "Chrome", "firefox": "Firefox", "webkit": "WebKit"}
    print(f"PASS in {' and '.join(named[kind] for kind, _ in browsers)}"
          + (f", but for the {len(reds)} known red case(s) above" if reds else "") + ": "
          "every column on a short window is a whole number of cells long, "
          "the lines of a paragraph sit within CLReq's usual gap, and one pitch "
          "apart when they hold only Mongolian or only Latin, a word wider "
          "than the pitch keeps the gap beside it, one between a cell and the "
          "pitch widens its line by no more than the gap, marks used "
          "together share a cell, a number keeps its sign and unit, no "
          "closing mark starts a line or opening mark ends one, no run of "
          "one mark runs past a column's end, no line begins with a word space, "
          "a space is half a cell whatever face the body puts first, and a "
          "Mongolian paragraph is justified at its spaces, one with Han in it "
          "only where the browser applies `text-justify`, and in both modes a "
          "heading is drawn once, its hidden copy takes no more than its empty "
          "line, and a link to it reaches its column; a row of small boxes "
          "begins at the columns' head and follows on, an image in a sentence "
          "stays in its column and a figure between the columns; in both modes "
          "and both progressions every kind and appearance of callout keeps its "
          "border, its header and title inside it and before its text, 1.25rem "
          "from the next, a collapsible one opening on a click, and a tabset its "
          "frame, showing each pane alone when its tab is clicked, all in "
          "whole-cell columns inside their box")
    if args.firefox:
        print(f"      In Firefox a justified line's end is held to {GECKO_LINE_END:g} cell "
              f"more, its spaces to {GECKO_SPACES:g} cell more: Gecko misplaces a line "
              f"whose preserved trailing space hangs")
    for line in lines:
        print("      " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

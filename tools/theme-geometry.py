#!/usr/bin/env python3
"""On a page in vertext-theme, the page's table of contents stands under the
text, at any window height.

A horizontal page's TOC stands beside the text however wide the window is.
The theme set the vertical page's TOC strip at the window's bottom edge, and
the text stops at its measure (`vertext-column-chars:` cells, 34 by default),
so a taller window opened a gap between the two: at 1600x2200 the text ended
at 638px and the strip began at 1921px. The region now runs no deeper than
the text needs, and the strip is pinned under the region.

Two pages through Quarto, the theme and the binary, each at four window sizes
in each browser: a page with no section sidebar, and a book's chapter under its
chapter strip. At each size the strip must begin under the text's last column,
no further than CLEARANCE below it, and end inside the window; where the window
has room, a column must keep its whole measure. One window with room, 900x1600,
is too narrow for the text, so the text scrolls there and a scroll bar may
stand under it. It guards the measure against the bar: the bar comes out of the
gap under the text, where Firefox's once took a character off every column
(#185). Shown red in Firefox with the stylesheet from before that rule. A bar
that takes no room there tests nothing, so in Firefox that fails.

Two more pages, in that window. One has boxes, Divs with a class, one padded
and one of a fixed height: a column must end inside the strip that holds it.
The other declares the space for its columns itself, 300px
(`--vertext-column-theme-height`), and must be given that. Both shown red with
the stylesheet that first kept the bar out of the text: it made every column on
the page as long as the page's, whatever box it stood in or budget it was
given.

Three more, each shown red in all three browsers with the stylesheet from
before its rule. A page with no heading has no TOC, and no strip may stand on it:
the empty one drew its border across the text (#188). A table with a cell longer
than a column must wrap the cell inside the table's box, in a window with room to
spare: it was given the window's height, and in Chrome ran 503px past the box (#192). And a
book's chapter with a box deeper than a low window's region must not let the page
be scrolled down after it, which the next check reads (#192). On the table's page
a long listing must also end where a column does: the first rule for such a box
took the listing's own limit away.

Each page must also have been opened in the window it was asked for, and have
nothing under the region's end: the page scrolls along its columns only.

A scroll bar that takes room stands between the text and the strip, and its
height is added to CLEARANCE. Chrome runs without one (`--hide-scrollbars`),
WebKit's floats over the text, and Firefox's is 12px. A case a browser is known
to fail is listed in KNOWN_RED with its issue (tools/known-red.py).

No face is asked for: every length here is the stylesheet's, a cell of 18px
whatever the character in it looks like.

CI runs it with the Quarto it pins, after `examples/test-extension.sh`.

Usage
-----
    cargo build --release -p vertext-cli
    python3 tools/theme-geometry.py --quarto PATH [--chrome PATH] [--firefox PATH]
                                    [--webkit PATH] [--stylesheet SCSS]

--webkit is Playwright's WebKit for Linux, its `pw_run.sh`: WebKit's layout
engine, not Safari.
"""

import argparse
import importlib.util
import os
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / "tools"))
import browser_process  # noqa: E402

BINARY = ROOT / "target" / "release" / "vertext"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_bg = _load("browser_golden", "browser-golden.py")
_ps = _load("progression_scroll", "progression-scroll.py")
_kr = _load("known_red", "known-red.py")

CELL = 18
CHARS = 34
# The gap the theme keeps between a column's end and the region's (2rem), the
# wrapper's border and padding, and the rounding of a line to the cell.
CLEARANCE = 64
# The window whose text scrolls though it is tall enough for the whole measure.
SCROLLED = (900, 1600)
SIZES = [(1280, 700), SCROLLED, (1600, 1600), (1600, 2200)]
PARA = "鬱鬱澗底松，離離山上苗。以彼徑寸莖，蔭此百尺條。世冑躡高位，英俊沉下僚。地勢使之然，由來非一朝。" * 2
SECTIONS = "".join(f"## {h}\n\n{PARA}\n\n{PARA}\n\n" for h in ["第一節", "第二節", "第三節"])
FORMAT = "format:\n  vertext-theme-html:\n    theme: [cosmo, vertext-theme.scss]\n"
# The space the "budget" page declares for its columns: 16 cells and a part.
BUDGET = 300
PAGES = {
    "page": {
        "_quarto.yml": "project:\n  type: default\nlang: zh-Hant\n",
        "page.qmd": f"---\ntitle: \"目錄位置\"\n{FORMAT}---\n\n{SECTIONS}",
    },
    "book": {
        "_quarto.yml": ("project:\n  type: book\nlang: zh-Hant\nbook:\n  title: \"試驗書\"\n"
                        f"  chapters:\n    - index.qmd\n    - chapter.qmd\n{FORMAT}"),
        "index.qmd": f"# 前言\n\n{PARA}\n",
        "chapter.qmd": f"# 目錄位置\n\n{SECTIONS}",
    },
    "boxes": {
        "_quarto.yml": "project:\n  type: default\nlang: zh-Hant\n",
        "page.qmd": (f"---\ntitle: \"盒子\"\n{FORMAT}---\n\n{SECTIONS}"
                     f"::: {{.card .p-5}}\n{PARA}\n:::\n\n"
                     f"::: {{.short style=\"height: 300px\"}}\n{PARA}\n:::\n"),
    },
    "budget": {
        "_quarto.yml": "project:\n  type: default\nlang: zh-Hant\n",
        "own.css": f"body {{ --vertext-column-theme-height: {BUDGET}px; }}\n",
        "page.qmd": f"---\ntitle: \"預算\"\n{FORMAT}    css: own.css\n---\n\n{SECTIONS}",
    },
    # Page mode, with a strip the author fenced, in a window too low.
    "fence": {
        "_quarto.yml": "project:\n  type: default\nlang: zh-Hant\n",
        "page.qmd": (f"---\ntitle: \"頁面模式\"\nvertext-page: true\n{FORMAT}---\n\n{SECTIONS}"
                     f"::: {{.vertext}}\n{PARA}\n:::\n\n{PARA}\n"),
    },
    "bare": {
        "_quarto.yml": "project:\n  type: default\nlang: zh-Hant\n",
        "page.qmd": f"---\ntitle: \"沒有目錄\"\n{FORMAT}---\n\n{PARA}\n\n{PARA}\n",
    },
    "table": {
        "_quarto.yml": "project:\n  type: default\nlang: zh-Hant\n",
        "page.qmd": (f"---\ntitle: \"長表格\"\n{FORMAT}---\n\n{SECTIONS}"
                     f"| 名目 |\n|---|\n| {PARA * 2} |\n| 短 |\n\n"
                     "```python\n" + "".join(f"line_{n} = {n}\n" for n in range(120)) + "```\n"),
    },
    "low": {
        "_quarto.yml": ("project:\n  type: book\nlang: zh-Hant\nbook:\n  title: \"試驗書\"\n"
                        f"  chapters:\n    - index.qmd\n    - chapter.qmd\n{FORMAT}"),
        "index.qmd": f"# 前言\n\n{PARA}\n",
        "chapter.qmd": (f"# 矮視窗\n\n{SECTIONS}"
                        f"::: {{.deep style=\"height: 500px\"}}\n{PARA}\n:::\n"),
    },
}
OPENED = {"page": "page.html", "book": "_book/chapter.html", "boxes": "page.html",
          "budget": "page.html", "fence": "page.html", "bare": "page.html",
          "table": "page.html", "low": "_book/chapter.html"}
# The other pages stand in the window whose text scrolls.
WINDOWS = {"page": SIZES, "book": SIZES, "fence": SIZES[:1], "low": SIZES[:1],
           "bare": [SIZES[0], SIZES[2]], "table": [SIZES[2]]}
CASES = [(name, size) for name in PAGES for size in WINDOWS.get(name, [SCROLLED])]

KNOWN_RED = {}

MEASURE = """<script>
window.addEventListener('load', () => document.fonts.ready.then(() => setTimeout(() => {
  const columns = [...document.querySelectorAll('main .vertext-column')]
    .filter(c => c.textContent.trim());
  const strip = document.querySelector('#quarto-margin-sidebar');
  const s = strip && strip.getBoundingClientRect();
  const region = document.querySelector('main');
  // Each box's columns, and how far the longest runs past the end of the strip
  // it stands in, its padding left out.
  const boxes = [...document.querySelectorAll('main .vertext')]
    .filter(v => v.parentElement !== region).map(v => {
      const end = v.getBoundingClientRect().bottom - parseFloat(getComputedStyle(v).paddingBottom);
      const inside = columns.filter(c => c.parentElement === v);
      return { name: v.parentElement.className, columns: inside.length,
               past: Math.max(...inside.map(c => c.getBoundingClientRect().bottom)) - end };
    });
  // The longest column of each strip that stands in the page's flow and has a
  // whole paragraph in it: all of them have the same room.
  const flow = [...document.querySelectorAll('main > .vertext')].map(v => [...v.querySelectorAll(
    '.vertext-column')].filter(c => c.textContent.trim().length > 60 && !c.closest('td, th'))
    .map(c => parseFloat(getComputedStyle(c).height))).filter(h => h.length)
    .map(h => Math.max(...h));
  // How far each table runs past the end of the box it scrolls in.
  const tables = [...document.querySelectorAll('main .vertext-table')].map(t => {
    const box = t.closest('.vertext-hstack') || t;
    return box.scrollHeight - box.clientHeight;
  });
  const raws = [...document.querySelectorAll('main .vertext-raw')].map(r => r.offsetHeight);
  fetch('/result', { method: 'POST', body: JSON.stringify({
    window: innerHeight,
    asked: [outerWidth, outerHeight],
    columns: columns.length,
    boxes,
    flow,
    tables,
    raws,
    bar: region.offsetHeight - region.clientHeight,
    under: region.scrollHeight - region.clientHeight,
    textEnd: Math.max(...columns.map(c => c.getBoundingClientRect().bottom)),
    measure: Math.max(...columns.map(c => parseFloat(getComputedStyle(c).height))),
    strip: s && s.height ? [s.top, s.bottom] : null,
  }) });
}, 500)));
</script>"""


def render(quarto, work, name, stylesheet):
    site = work / name
    (site / "_extensions").mkdir(parents=True)
    shutil.copytree(ROOT / "extensions" / "vertext-theme", site / "_extensions" / "vertext-theme")
    shutil.copytree(ROOT / "extensions" / "vertext", site / "_extensions" / "vertext")
    shutil.copy(stylesheet, site / "vertext-theme.scss")
    for file, text in PAGES[name].items():
        (site / file).write_text(text, encoding="utf-8")
    env = dict(os.environ, PATH=f"{BINARY.parent}:{pathlib.Path(quarto).parent}:{os.environ['PATH']}")
    done = browser_process.run([str(quarto), "render", "--quiet"], timeout=600, cwd=site,
                               env=env)
    if done.returncode != 0:
        sys.exit(f"{name}: quarto render failed:\n{done.stderr[-2000:]}")
    page = site / OPENED[name]
    page.write_text(page.read_text(encoding="utf-8").replace("</body>", MEASURE + "</body>"),
                    encoding="utf-8")
    return site


def problems(where, kind, name, size, m):
    if m is None:
        return [f"{where}: the page reported nothing within 120s"]
    if not m["columns"]:
        return [f"{where}: no column on the page, so this measured nothing"]
    if name == "bare":
        if m["strip"]:
            return [f"{where}: an empty TOC strip stands on a page with no heading, its border at "
                    f"{m['strip'][0]:.0f}px (the text ends at {m['textEnd']:.0f}px)"]
    elif not m["strip"]:
        return [f"{where}: no TOC strip on the page"]
    if m["asked"] != list(size):
        return [f"{where}: the window is {m['asked'][0]}x{m['asked'][1]}, not the one asked for"]
    fails = []
    if kind == "firefox" and size == SCROLLED and not m["bar"]:
        fails.append(f"{where}: no scroll bar takes room, so nothing here tests what one does "
                     f"to the measure")
    if not m["flow"]:
        return [f"{where}: no strip with a paragraph stands in the page's flow"]
    if max(m["flow"]) - min(m["flow"]) > 0.5:
        fails.append(f"{where}: the strips of the page's flow have columns of "
                     f"{min(m['flow']):.0f}px to {max(m['flow']):.0f}px, though all have "
                     f"the same room")
    if name == "fence":
        if len(m["flow"]) < 2:
            fails.append(f"{where}: one strip in the flow, so nothing compares the fenced one")
        return fails
    want = CHARS * CELL
    if name == "budget":
        want = BUDGET // CELL * CELL
    if name == "boxes":
        if [b["name"] for b in m["boxes"] if b["columns"]] != ["card p-5", "short"]:
            fails.append(f"{where}: the boxes with columns are not the two it has: {m['boxes']}")
        fails += [f"{where}: a column runs {b['past']:.0f}px past the strip of the box "
                  f"\"{b['name']}\"" for b in m["boxes"] if b["columns"] and b["past"] > 0.5]
    if name == "low" and [b["name"] for b in m["boxes"] if b["columns"]] != ["deep"]:
        fails.append(f"{where}: the box with columns is not the one it has: {m['boxes']}")
    if name == "table":
        if len(m["tables"]) != 1:
            fails.append(f"{where}: {len(m['tables'])} tables on a page of one")
        fails += [f"{where}: the table runs {past}px past the box it stands in"
                  for past in m["tables"] if past > 1]
        if len(m["raws"]) != 1 or not CELL * CHARS // 2 < m["raws"][0] <= CELL * CHARS + 1:
            fails.append(f"{where}: the long listing is {m['raws']}px deep, not one of up to a "
                         f"column's {CELL * CHARS}px")
    # With no strip, the text has to end inside the window.
    top, bottom = m["strip"] or [m["window"]] * 2
    gap = top - m["textEnd"]
    room = CLEARANCE + m["bar"]
    # The "budget" page's text ends where it says, however deep the region is.
    if gap < 0 or gap > room and name not in ("budget", "bare"):
        fails.append(f"{where}: the TOC strip begins {gap:.0f}px under the text's end, "
                     f"want 0 to {room}px (text ends at {m['textEnd']:.0f}px, "
                     f"the window at {m['window']}px)")
    if m["under"]:
        fails.append(f"{where}: {m['under']}px stand under the region's end, where a link can "
                     f"scroll the page and the wheel cannot scroll it back")
    if bottom > m["window"] + 0.5:
        fails.append(f"{where}: the TOC strip ends at {bottom:.0f}px, past the window's "
                     f"{m['window']}px")
    if size[1] >= 1600 and abs(m["measure"] - want) > 0.5:
        fails.append(f"{where}: a column is {m['measure']:.0f}px long, not "
                     + (f"the {want}px that fit in the {BUDGET}px the page declares"
                        if name == "budget" else f"its whole measure of {want}px"))
    return fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quarto", required=True)
    _ps.add_browsers(ap)
    ap.add_argument("--stylesheet", default=str(ROOT / "extensions" / "vertext-theme" /
                                                "vertext-theme.scss"),
                    help="the theme's scss to render with (to prove the gate on another)")
    args = ap.parse_args()
    if not BINARY.exists():
        sys.exit(f"no binary at {BINARY} -- cargo build --release -p vertext-cli")
    browsers = _ps.browsers(args, _bg.find_chrome)
    quarto = shutil.which(args.quarto)
    if not quarto:
        sys.exit(f"no quarto at {args.quarto}")
    args.quarto = pathlib.Path(quarto).resolve()
    work = browser_process.workspace("vertext-theme-geometry-")
    results, seen = {}, []
    for name in PAGES:
        site = render(args.quarto, work, name, args.stylesheet)
        for (kind, browser), size in ((b, s) for b in browsers for n, s in CASES if n == name):
            case = f"{name} at {size[0]}x{size[1]}"
            m = _ps.measure(browser, site, OPENED[name], size, kind)
            results[(kind, case)] = problems(f"{_ps.NAMES[kind]}: {case}", kind, name,
                                             size, m)
            if m and m["columns"] and m["strip"]:
                seen.append(f"{_ps.NAMES[kind]}: {case}: text ends {m['textEnd']:.0f}, "
                            f"strip {m['strip'][0]:.0f}-{m['strip'][1]:.0f}, "
                            f"window {m['window']}, column {m['measure']:.0f}, "
                            f"scroll bar {m['bar']}, strips {len(m['flow'])}"
                            + "".join(f", \"{b['name']}\" ends {-b['past']:.0f} inside"
                                      for b in m["boxes"] if b["columns"]))
    cases = {f"{name} at {w}x{h}" for name, (w, h) in CASES}
    fails, reds = _kr.settle(results, KNOWN_RED, cases, {kind for kind, _ in browsers})
    _kr.report(reds)
    if fails:
        print(f"FAIL: {len(fails)} problem(s)")
        for f in fails:
            print(f"  {f}")
        sys.exit(1)
    print(f"PASS in {_ps.named(browsers)}"
          + (f", but for the {len(reds)} known red case(s) above" if reds else "") + ": "
          f"on a page and on a book's chapter in vertext-theme, at {len(SIZES)} window "
          f"sizes, the TOC strip begins within {CLEARANCE}px under the text, and a scroll "
          f"bar that takes room, and ends inside the window, a window with room keeps "
          f"the whole measure, a box's columns end inside it, and a page's own budget holds")
    for line in sorted(seen, key=lambda s: s.split(":")[0]):
        print(f"      {line}")


if __name__ == "__main__":
    main()

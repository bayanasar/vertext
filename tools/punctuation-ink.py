#!/usr/bin/env python3
"""Where each pause or stop mark's ink, and each curly quote's, lands in its
character frame.

CLReq 2.1.2 and appendix A: the pause and stop marks (、，。．；：！？) keep the
direction of a character in vertical writing, so none of them turns. In the
Mainland style they sit in the upper-right corner of their frame; in Taiwan
and Hong Kong they sit in its centre. A CJK face carries that placement in
its vertical forms, so the style is the face's: a Mainland face puts the marks
in the corner, a Taiwan or Hong Kong face centres them. vertext's part is to
leave them alone, never turn them, and not override the face.

One thing measured here and deliberately not asserted: a face that serves
every region does not always switch with the language. Noto Sans CJK SC under
`zh-TW` centres `！` and `？` and still sets `、，。．；：` in the Mainland corner.
Its `locl` covers the one and not the other. Forcing the centre by switching
`vert` off does not help: Chrome then draws the vertical presentation forms,
which sit in the corner whatever the language. A Taiwan page wants a Taiwan
face.

For each mark and each style this sets `口<mark>口` exactly as the binary
renders it, with the shipped stylesheet and a pinned face (Noto Sans SC for
the Mainland, TC for the centred style), at a 96px cell, and screenshots it in
each browser it is given. The frame of the mark is known without asking the
page: along the line it is the second cell from the column's top, and across
the line it is centred on the ink of the `口` beside it, which is drawn centred
in its em square. A browser may draw every character off the cell it takes, as
WebKit on Linux does: that is a problem of its own, reported once for the page,
and the frames are then moved as far, so that each mark is still judged. The
mark's ink is located in that frame, as fractions from the frame's left and top
edges, and checked against its style:

  * Mainland: the ink to the right of centre, and a short mark's ink in the
    upper half (GB/T 15834: below the character it follows, to the right);
  * centred: the ink's centre within 15% of the frame's centre;
  * either: a colon's two dots one above the other (its ink taller than wide),
    since a turned colon lays them side by side.

The curly quotes (‘ ’ “ ”) are set the same way and must be the face's
vertical form, its ink within 5% of where HarfBuzz puts that glyph: a corner
bracket in Noto Sans SC and Noto Sans CJK SC, a small mark in a corner in
Noto Sans TC. A quote turned on its side, or standing in its horizontal form,
lands far from either. They are set twice: with the shipped stylesheet, and
with every `text-orientation: mixed` in it turned into `sideways`, which is
what a browser on Unicode 15's data does to a quote left to `mixed`
(`as_unicode_15`), as Firefox 140 and Chromium 141 do. Chrome 152 would draw
the face's form either way.

Run with --report to print every measurement as well.

Usage
-----
    cargo build --release -p vertext-cli
    python3 tools/punctuation-ink.py [--chrome PATH] [--firefox PATH] [--webkit PATH]
                                     [--fonts DIR] [--report]

--webkit is Playwright's WebKit for Linux, its `pw_run.sh`, not Safari.
"""

import argparse
import importlib.util
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
BINARY = ROOT / "target" / "release" / "vertext"
STYLESHEET = ROOT / "extensions" / "vertext" / "vertext.css"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_bg = _load("browser_golden", "browser-golden.py")
_pg = _load("page_geometry", "page-geometry.py")
_ps = _pg._ps
_kr = _pg._kr

CELL = 96
MARKS = "、，。．；：！？"
# (style, lang attribute or None, face)
STYLES = [
    ("mainland", None, "Noto Sans SC"),
    ("mainland", "zh-CN", "Noto Sans CJK SC"),
    ("centred", "zh-TW", "Noto Sans TC"),
    ("centred", "zh-HK", "Noto Sans TC"),
    ("centred", "zh-Hant", "Noto Sans TC"),
]
# The curly quotes, and the vertical form each face draws for them: a
# Mainland face the corner brackets GB/T 15834 sets vertical quotes in, a
# Taiwan face a small upright mark in a corner of the frame.
QUOTES = "“”‘’"
QUOTE_STYLES = [
    ("bracket", None, "Noto Sans SC"),
    ("bracket", "zh-CN", "Noto Sans CJK SC"),
    ("corner", "zh-Hant", "Noto Sans TC"),
]
# Where the ink of the 口 before each mark is centred along the line, as a
# fraction of its cell from the cell's start: measured in Chrome and Firefox,
# where it is the same to within 0.01 in all three faces. Further off than
# REFERENCE_SLACK, two pixels, the browser does not draw a character in the
# cell it gave it. That is a problem of its own, and the marks are then judged
# in frames moved as far, against the characters they stand beside.
REFERENCE, REFERENCE_SLACK = 0.54, 0.02
BOX_W, BOX_H = 3 * CELL, 4 * CELL
TOP = CELL // 2


def column_html(text):
    done = subprocess.run([str(BINARY), "html"], input=text, capture_output=True,
                          text=True, check=True)
    return done.stdout


def as_unicode_15(css):
    """The stylesheet as a browser on Unicode 15's orientation data sets it.

    Unicode 15 gave the curly quotes the orientation R, turn on the side, and
    Unicode 17 changed them to Tr, the face's vertical form where it has one.
    Firefox 140 and Chromium 141 still turn them under `text-orientation:
    mixed`, and Chrome 152 takes the vertical form, so in Chrome 152 alone a
    quote left to `mixed` looks right whatever the stylesheet says. Turning
    every `mixed` into `sideways` turns what the stylesheet leaves to the
    browser, as those browsers turn these."""
    return re.sub(r"text-orientation:\s*mixed", "text-orientation: sideways", css)


def build(fonts, marks=MARKS, styles=STYLES, extra_css="", hide_marks=False,
          stylesheet=None):
    cells = []
    for style, lang, face in styles:
        for mark in marks:
            cells.append((style, lang, face, mark, column_html(f"口{mark}口")))
    faces = "".join(f'@font-face {{ font-family: "{f}"; src: url("{p.name}"); }}\n'
                    for f, p in fonts.items())
    body = "".join(
        f'<div class="box"{f" lang={lang}" if lang else ""} '
        f'style="font-family: &quot;{face}&quot;">{html}</div>'
        for _, lang, face, _, html in cells)
    page = f"""<!doctype html><meta charset="utf-8">
<style>
{faces}
{stylesheet if stylesheet is not None else STYLESHEET.read_text(encoding="utf-8")}
:root {{ --vertext-cell: {CELL}px; }}
html, body {{ margin: 0; padding: 0; background: #fff; color: #000; }}
body {{ display: grid; grid-template-columns: repeat({len(marks)}, {BOX_W}px); }}
.box {{ position: relative; width: {BOX_W}px; height: {BOX_H}px; overflow: hidden; }}
.box .vertext {{ position: absolute; top: {TOP}px; right: 0; padding: 0; border: 0;
                 gap: 0; min-block-size: 0; overflow: visible; }}
{".vertext-column > :nth-child(2) { visibility: hidden; }" if hide_marks else ""}
{extra_css}
</style>
{body}
{_bg.COVER}"""
    return cells, page


def ink(rows, blank, channels, x0, y0, x1, y1):
    """The bounding box of the pixels that differ between the shot with the
    marks and the shot with them hidden, in [x0, x1) x [y0, y1). Everything
    else on the page is identical in the two, so this is the mark alone."""
    xs, ys = [], []
    for y in range(max(0, y0), min(len(rows), y1)):
        a, b = rows[y], blank[y]
        for x in range(max(0, x0), x1):
            k = x * channels
            if a[k:k + 3] != b[k:k + 3] and min(a[k:k + 3]) < 160:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


def dark(rows, channels, x0, y0, x1, y1):
    """The bounding box of dark pixels, for the reference character."""
    found = [(x, y) for y in range(max(0, y0), min(len(rows), y1))
             for x in range(max(0, x0), x1)
             if min(rows[y][x * channels:x * channels + 3]) < 128]
    if not found:
        return None
    xs, ys = zip(*found)
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


def measure(rows, blank, channels, index, columns=len(MARKS)):
    bx, by = (index % columns) * BOX_W, (index // columns) * BOX_H
    # The first 口 occupies the first cell of the line; its ink fixes the
    # centre of the frames across the line.
    ref = dark(rows, channels, bx, by + TOP, bx + BOX_W, by + TOP + CELL)
    if ref is None:
        return None, "the reference character drew nothing"
    # Its place along the line is read where the marks are hidden, half a cell
    # further, so that one drawn past its own cell is seen whole.
    whole = dark(blank, channels, bx, by, bx + BOX_W, by + TOP + CELL * 3 // 2)
    off = ((whole[1] + whole[3]) / 2 - (by + TOP)) / CELL - REFERENCE
    moved = off if abs(off) > REFERENCE_SLACK else 0
    fx0, fy0 = (ref[0] + ref[2]) / 2 - CELL / 2, by + TOP + CELL + moved * CELL
    got = ink(rows, blank, channels, bx, by, bx + BOX_W, by + BOX_H)
    if got is None:
        return None, "the mark drew nothing"
    x0, y0, x1, y1 = got
    return {
        "cx": ((x0 + x1) / 2 - fx0) / CELL,
        "cy": ((y0 + y1) / 2 - fy0) / CELL,
        "w": (x1 - x0) / CELL,
        "h": (y1 - y0) / CELL,
        "off": off,
        "moved": moved,
    }, None


def judge(style, mark, m):
    fails = []
    # GB/T 15834, which CLReq follows for the Mainland: the marks sit below the
    # character they follow, to the right. A short mark (、，。．) therefore
    # sits in the upper-right quarter of its own frame; a full-height one
    # (；：！？) can only be to the right.
    if style == "mainland" and m["cx"] < 0.6:
        fails.append(f"ink centre at ({m['cx']:.2f}, {m['cy']:.2f}), not to the right")
    if style == "mainland" and m["h"] < 0.5 and m["cy"] >= 0.5:
        fails.append(f"ink centre at ({m['cx']:.2f}, {m['cy']:.2f}), not in the upper half")
    if style == "centred" and not (abs(m["cx"] - 0.5) <= 0.15 and abs(m["cy"] - 0.5) <= 0.15):
        fails.append(f"ink centre at ({m['cx']:.2f}, {m['cy']:.2f}), not at the centre")
    if mark == "：" and not m["h"] > m["w"]:
        fails.append(f"the dots lie side by side ({m['w']:.2f} wide, {m['h']:.2f} tall): "
                     f"the colon turned")
    return fails


# Where each face's vertical form of a quote puts its ink: HarfBuzz's extents
# of the glyph `vert` substitutes, per mille of the em, the frame's top at the
# vertical origin (880). A Mainland face draws a corner bracket across most of
# the frame; a Taiwan face a small mark, opening ones in the lower right and
# closing ones in the upper left. A quote turned on its side, or standing in
# its horizontal form, lands far from both.
QUOTE_FORMS = {
    # (cx, cy, w, h) as fractions of the frame
    ("bracket", "“"): (0.63, 0.79, 0.66, 0.35),
    ("bracket", "”"): (0.37, 0.21, 0.66, 0.35),
    ("bracket", "‘"): (0.62, 0.81, 0.71, 0.32),
    ("bracket", "’"): (0.38, 0.20, 0.71, 0.32),
    ("corner", "“"): (0.77, 0.83, 0.41, 0.28),
    ("corner", "”"): (0.23, 0.18, 0.41, 0.28),
    ("corner", "‘"): (0.83, 0.83, 0.22, 0.28),
    ("corner", "’"): (0.17, 0.18, 0.22, 0.28),
}


def judge_quote(style, mark, m):
    want = QUOTE_FORMS[(style, mark)]
    got = (m["cx"], m["cy"], m["w"], m["h"])
    if all(abs(a - b) <= 0.05 for a, b in zip(got, want)):
        return []
    return [f"ink at ({got[0]:.2f}, {got[1]:.2f}), {got[2]:.2f} x {got[3]:.2f}: not the "
            f"face's vertical form, at ({want[0]:.2f}, {want[1]:.2f}), "
            f"{want[2]:.2f} x {want[3]:.2f}"]


def shots(kind, browser, fonts, work, tag, marks, styles, extra_css, stylesheet):
    """The cells of one page, and its two pictures: with the marks, and with
    them hidden. Each page stays black until its own load has every face the
    marks are set in, and `shoot` raises NoShot on one that is: ink alone
    cannot tell the pinned faces from another CJK face that is installed."""
    faces = list(dict.fromkeys(face for _, _, face in styles))
    pictures = []
    for hide in (False, True):
        cells, html = build(fonts, marks, styles, extra_css, hide, stylesheet)
        page = work / f"{tag.replace(' ', '-')}{int(hide)}.html"
        page.write_text(html, encoding="utf-8")
        picture, _ = _bg.shoot(kind, browser, page, faces, work / f"{kind}-{page.stem}.png",
                               len(marks) * BOX_W, len(styles) * BOX_H)
        pictures.append(picture)
    return cells, pictures


def pages(css):
    """The three pages, by case: marks, styles, stylesheet, the extra CSS and
    what judges them. The quotes are set as shipped and as a browser on Unicode 15 would."""
    shipped = STYLESHEET.read_text(encoding="utf-8")
    return {
        "marks": (MARKS, STYLES, shipped, css, judge),
        "quotes shipped": (QUOTES, QUOTE_STYLES, shipped, css, judge_quote),
        "quotes as Unicode 15": (QUOTES, QUOTE_STYLES, as_unicode_15(shipped),
                                 as_unicode_15(css), judge_quote),
    }


def problems(kind, browser, fonts, work, css, case, report):
    """Everything wrong with one page in one browser."""
    marks, styles, stylesheet, extra_css, judged = pages(css)[case]
    said = f"{_ps.NAMES[kind]}: {case}"
    try:
        cells, ((_, _, rows, channels), (_, _, blank, _)) = shots(
            kind, browser, fonts, work, case, marks, styles, extra_css, stylesheet)
    except _bg.NoShot as problem:
        return [f"{said}: {problem}"]
    fails, moved = [], []
    for i, (style, lang, face, mark, _) in enumerate(cells):
        where = f"{said}: {mark} {style} ({lang or 'no lang'}, {face})"
        m, problem = measure(rows, blank, channels, i, len(marks))
        if problem:
            fails.append(f"{where}: {problem}")
            continue
        report.append(f"{where}: centre ({m['cx']:.2f}, {m['cy']:.2f}), "
                      f"{m['w']:.2f} x {m['h']:.2f} of the frame, after a 口 "
                      f"{m['off']:+.2f} from its place")
        if m["moved"]:
            moved.append(m["moved"])
        fails += [f"{where}: {f}" for f in judged(style, mark, m)]
    if moved:
        fails.append(f"{said}: {len(moved)} of the {len(cells)} characters before a mark are "
                     f"drawn {min(moved):+.2f} to {max(moved):+.2f} of a cell along the line "
                     f"from the cell they take")
    return fails


# WebKit on Linux draws every upright character of a vertical line, and with it
# every mark, from its horizontal origin: 0.12 em too far along the line and
# 0.06 em too far to the right, on a page without vertext too.
VERTICAL_ORIGIN = _kr.Known("WebKit on Linux ignores a face's vertical origin (#187)",
                            r": (\d+) of the \1 characters .* drawn \+0\.13 to \+0\.13 of", 1)
KNOWN_RED = {("webkit", case): VERTICAL_ORIGIN for case in pages("")}


def main():
    ap = argparse.ArgumentParser()
    _ps.add_browsers(ap)
    ap.add_argument("--fonts", default=str(pathlib.Path.home() / ".cache" / "vertext-fonts"))
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--css", default="", help="extra CSS, for experiments")
    args = ap.parse_args()
    if not BINARY.exists():
        sys.exit(f"no binary at {BINARY} -- cargo build --release -p vertext-cli")
    browsers = _ps.browsers(args, _bg.find_chrome)
    fonts = _pg.fetch_fonts(pathlib.Path(args.fonts))

    work = pathlib.Path(tempfile.mkdtemp(prefix="vertext-punctuation-"))
    results, report = {}, []
    try:
        for path in fonts.values():
            shutil.copy(path, work / path.name)
        for (kind, browser), case in ((b, c) for b in browsers for c in pages("")):
            results[(kind, case)] = problems(kind, browser, fonts, work, args.css, case, report)
    finally:
        if args.keep:
            print(f"pages and screenshots left in {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    if args.report:
        print("\n".join(report))
    fails, reds = _kr.settle(results, KNOWN_RED, set(pages("")), {kind for kind, _ in browsers})
    _kr.report(reds)
    for f in fails:
        print("FAIL: " + f)
    if fails:
        return 1
    print(f"PASS in {_ps.named(browsers)}"
          + (f", but for the {len(reds)} known red case(s) above" if reds else "") + ": "
          f"none of the {len(MARKS)} pause and stop marks "
          f"turns, and each sits where its style puts it, in {len(STYLES)} language "
          f"settings; the {len(QUOTES)} curly quotes take the face's vertical form in "
          f"{len(QUOTE_STYLES)} faces, also where the browser would turn what "
          f"`mixed` leaves to it")
    return 0


if __name__ == "__main__":
    sys.exit(main())

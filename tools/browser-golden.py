#!/usr/bin/env python3
"""The browser golden: does a real browser actually join what we deliver?

Why this is a third gate
------------------------
`tools/shaping-golden.py` proves the FONT joins, by shaping strings with
HarfBuzz directly. `tools/delivery-golden.py` proves the ENGINE hands the font
a whole word, by taking the text back out of the binary's HTML. Neither has
ever asked a browser to draw anything, and a browser is what readers use.

The obvious rig does not work, and the reason is worth stating so nobody builds
it twice. Measuring geometry cannot tell joined from isolated with this font:
every letter of Noto Sans Mongolian carries the same vertical advance in every
positional form, so across all 168 runs in the golden the joined advance sum
equals the per-character isolated sum, and the only advances the golden holds
are 0 and 1000. A height measurement is identical whether the browser joined
anything or not.

So this gate compares INK. Each run is rendered twice through the real
stylesheet and the real binary output: once normally, and once with
`font-feature-settings: "init" 0, "medi" 0, "fina" 0` — the browser-side form of
the `--prove` the other two gates run on every build, because those three
features ARE joining. Then the two screenshots are compared cell by cell.

  a run of two or more letters MUST differ    -- the browser joined it
  a run of exactly one letter MUST NOT differ -- the rig is discriminating,
                                                 not merely noisy

Thirteen of the corpus runs are a single letter, which is what makes the second
assertion free. A rig that reports a difference everywhere proves nothing.

LETTERS, counted by `_sg.letters()`, not codepoints. A run is lifted from the
lessons with whatever rides along inside it -- sentence punctuation, the vowel
separator, a variation selector -- and none of those takes a positional form.
Counting codepoints would file a one-letter run under "must change", and it
would not change, and this gate would blame the browser for it.

No --prove here, and that is deliberate
---------------------------------------
The other two gates carry one because they compare against RECORDED
expectations: if the recording were wrong, or the comparison stopped happening,
every run would still be green, so they re-establish on every build that they
can still go red. This gate is a differential experiment — it compares two
renders of the same page taken minutes apart — and its negative control runs
every time: the single-letter runs that MUST NOT change are the proof that the
rig discriminates. Adding a `--prove` would be adding a second copy of an
assertion this gate already makes on every run. (A reviewer's point.)

What it does not prove
----------------------
That the shapes are the right ones for a reader. This gate says the browser
applied contextual forms to what we delivered; the shaping golden says those
forms are the ones the font intends. Whether a page reads as writing rather
than as marks in the right places is layer 3 of #7, and it is a person.

Usage
-----
    cargo build --release -p vertext-cli
    python3 tools/browser-golden.py [--chrome PATH] [--firefox PATH] [--webkit PATH]
    python3 tools/browser-golden.py --keep   # leave the pages and PNGs behind

Needs a Chrome. Point --chrome at it, or let it search ~/.cache/puppeteer.
--webkit is Playwright's WebKit for Linux, its `pw_run.sh`, not Safari. The two
renders are always of one browser, so no antialiasing is compared with another.

Other gates that read ink take their pictures through this file: `COVER` at the
end of the page, then `shoot`, then `read_png`'s rows.
No Python packages: the PNG is decoded with zlib from the standard library.
"""

import argparse
import contextlib
import functools
import http.server
import importlib.util
import json
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
BINARY = ROOT / "target" / "release" / "vertext"
STYLESHEET = ROOT / "extensions" / "vertext" / "vertext.css"

FONT = ROOT / "goldens" / "fonts" / "NotoSansMongolian-Regular.ttf"
# What the shipped stylesheet calls the face, and asks for by that file name.
FACE = "Vertext Noto Sans Mongolian"

sys.path.insert(0, str(ROOT / "tools"))
import browser_process  # noqa: E402


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_sg = _load("shaping_golden", "shaping-golden.py")
_ps = _load("progression_scroll", "progression-scroll.py")
_ws = _load("webkit_shot", "webkit-shot.py")

# Cells are fixed so that one clipped run cannot shift every cell after it and
# report the whole grid as different. The longest corpus run is 11 characters.
FONT_PX = 32
CELL_W, CELL_H = 72, 480
COLUMNS = 24

# Disabling these three features IS a non-joining font, which is exactly what
# tools/shaping-golden.py --prove relies on. Same lever, applied in the browser.
JOINING_OFF = 'font-feature-settings: "init" 0, "medi" 0, "fina" 0;'


def find_chrome(given):
    if given:
        return pathlib.Path(given)
    cache = pathlib.Path.home() / ".cache" / "puppeteer"
    found = sorted(cache.glob("chrome/*/chrome-linux64/chrome"))
    if not found:
        sys.exit("no chrome found -- npx @puppeteer/browsers install chrome@stable, "
                 "or pass --chrome")
    return found[-1]


def version(browser):
    """What the browser says it is.

    Asked rather than inferred from the path: under ~/.cache/puppeteer the
    version is the grandparent directory, and an unzipped chrome-for-testing in
    /tmp makes that same expression print "tmp". This line is part of the
    evidence the gate leaves behind, so it should come from the binary.
    """
    with tempfile.NamedTemporaryFile() as said:
        with browser_process.opened(logged([str(browser), "--headless", "--version"],
                                           said.name)) as process:
            process.wait(timeout=60)
        return said.read().decode().strip() or f"{browser} (no --version)"


def logged(command, out, err="/dev/null"):
    """`command`, writing what it prints to the file `out` and its errors to
    `err`, which `browser_process.opened` would let go."""
    return ["sh", "-c", 'out=$1 err=$2; shift 2; exec "$@" >"$out" 2>"$err"', "sh",
            str(out), str(err), *command]


def read_png(path):
    """(width, height, rows) for an 8-bit RGB/RGBA PNG. Enough for a screenshot."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a PNG")
    pos, idat, width = 8, [], None
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width, height, depth, colour = struct.unpack(">IIBB", body[:10])
            if depth != 8 or colour not in (2, 6):
                raise ValueError(f"unsupported PNG: depth {depth}, colour {colour}")
            channels = 3 if colour == 2 else 4
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
        pos += 12 + length
    if width is None:
        raise ValueError(f"{path} has no IHDR")

    raw = zlib.decompress(b"".join(idat))
    stride = width * channels
    rows, previous = [], bytearray(stride)
    at = 0
    for _ in range(height):
        filt = raw[at]
        line = bytearray(raw[at + 1:at + 1 + stride])
        at += 1 + stride
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = previous[i]
            corner = previous[i - channels] if i >= channels else 0
            if filt == 1:
                line[i] = (line[i] + left) & 0xFF
            elif filt == 2:
                line[i] = (line[i] + up) & 0xFF
            elif filt == 3:
                line[i] = (line[i] + (left + up) // 2) & 0xFF
            elif filt == 4:
                p = left + up - corner
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
                best = left if (pa <= pb and pa <= pc) else (up if pb <= pc else corner)
                line[i] = (line[i] + best) & 0xFF
            elif filt != 0:
                raise ValueError(f"unknown PNG filter {filt}")
        rows.append(bytes(line))
        previous = line
    return width, height, rows, channels


def cell_ink(rows, channels, column, row, width, cell_w=CELL_W, cell_h=CELL_H):
    """The bytes of one grid cell, as a single blob to compare."""
    x0, y0 = column * cell_w, row * cell_h
    out = []
    for y in range(y0, min(y0 + cell_h, len(rows))):
        line = rows[y]
        out.append(line[x0 * channels:min((x0 + cell_w), width) * channels])
    return b"".join(out)


# Part of every page that is shot. The page is black until every face its
# address names has loaded, so a shot taken earlier, or in another face, shows
# nothing to judge rather than something to pass. When the faces have settled
# it POSTs which loaded, with what `measured()` returns when the page defines
# it. `held` is a script the server of `shoot` answers only then: the page's
# load event waits for it, and each browser takes its shot after that event.
# Firefox would otherwise shoot before a face had come, every time.
COVER = """<style>#unproven { position: fixed; inset: 0; background: #000; }</style>
<div id="unproven"></div>
<script async src="held"></script>
<script>""" + _ps.FACES_SETTLED + """
(async () => {
  // As `facesSettled`, but without `document.fonts.ready`, which in WebKit
  // comes only after the load event this holds back.
  const wanted = new URLSearchParams(location.search).getAll('face');
  const proven = () => wanted.length && wanted.every(f => facesLoaded().includes(f));
  const deadline = performance.now() + 20000;
  while (performance.now() < deadline && !proven()) {
    document.body.getBoundingClientRect();
    await new Promise(r => setTimeout(r, 20));
  }
  const fonts = facesLoaded();
  if (proven()) document.getElementById('unproven').remove();
  const more = typeof measured === 'function' ? measured() : null;
  fetch('result', { method: 'POST', body: JSON.stringify({ fonts, measured: more }) });
})();
</script>
"""


def build_page(cells, extra_css):
    stylesheet = STYLESHEET.read_text(encoding="utf-8")
    body = "".join(f'<div class="cell">{html}</div>' for _, html in cells)
    return f"""<meta charset="utf-8">
<style>
/* The face is the stylesheet's own, which names a file beside the page: `main`
   puts the vendored copy there. Pinning it matters for the same reason the
   shaping golden checksums it: a different Mongolian font is a different set
   of glyphs. */
{stylesheet}
html, body {{ margin: 0; padding: 0; background: #fff; }}
body {{ display: grid; grid-template-columns: repeat({COLUMNS}, {CELL_W}px); }}
/* Fixed cells with the overflow clipped: one long run must not be able to
   shift every cell after it and report the whole grid as changed. */
.cell {{ width: {CELL_W}px; height: {CELL_H}px; overflow: hidden; }}
.cell .vertext {{ font-size: {FONT_PX}px; }}
{extra_css}
</style>
{body}
{COVER}"""


# A horizontal line is a line, not a column: it needs a cell wide enough to hold
# a sentence of English. Reusing the 72px grid above clipped everything but the
# first two characters and compared white to white -- which is exactly the trap
# the blank check exists for, and it is worth saying that the first run of this
# probe fell into it.
LINE_W, LINE_H = 1200, 140

# Applied with !important and naming both classes on purpose. `.vertext-mongolian`
# declares its own `font-feature-settings`, so a `*` rule loses on specificity and
# the lever silently does nothing -- the first measurement of the horizontal path
# reported "nothing joins anywhere", and it was measuring that mistake.
LEVER = ('*, .vertext-mongolian, .vertext-mongolian-inline '
         '{ font-feature-settings: "init" 0, "medi" 0, "fina" 0 !important; }')


def build_line_page(cells, extra_css):
    stylesheet = STYLESHEET.read_text(encoding="utf-8")
    body = "".join(f'<div class="line">{html}</div>' for _, html in cells)
    return f"""<meta charset="utf-8">
<style>
{stylesheet}
html, body {{ margin: 0; padding: 0; background: #fff; }}
.line {{ width: {LINE_W}px; height: {LINE_H}px; overflow: hidden; font-size: 28px; }}
{extra_css}
</style>
{body}
{COVER}"""


class NoShot(Exception):
    """A browser gave no picture a gate can judge; the message says why."""


class _Handler(http.server.SimpleHTTPRequestHandler):
    """Serves a page's directory, and `held` once the page has reported."""

    def __init__(self, *args, reports, reported, **kwargs):
        self.reports, self.reported = reports, reported
        super().__init__(*args, **kwargs)

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/held":
            return super().do_GET()
        # Longer than a page waits for its faces, so a page that lacks one
        # reports first. A page whose script never ran is shot at last too,
        # and still covered.
        self.reported.wait(60)
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.reports.append(json.loads(body))
        self.send_response(204)
        self.end_headers()
        self.reported.set()


@contextlib.contextmanager
def _serve(directory):
    """Serve `directory` on a free local port for the length of a `with`, and
    yield its base URL and the list its pages' reports go to."""
    reports = []
    handler = functools.partial(_Handler, directory=str(directory), reports=reports,
                                reported=threading.Event())
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", reports
    finally:
        server.shutdown()


def shot_command(kind, browser, profile, png, url, width, height):
    """The command that has Chrome or Firefox write a screenshot of `url`."""
    # --disable-dev-shm-usage is not boilerplate: a container gets a 64MB
    # /dev/shm by default, and at that size this grid (1728x3360) does not fail,
    # it HANGS -- measured inside the CI image, where the same shot is 1.0s
    # with the flag and still running at 120s without it. The gate's own
    # timeout then reports a timeout rather than a cause. Writing the shared
    # memory to /tmp instead costs nothing here and is what lets this run
    # anywhere but a developer's host.
    if kind == "chrome":
        return [str(browser), "--headless", "--disable-gpu", "--no-sandbox",
                "--disable-dev-shm-usage",
                "--force-device-scale-factor=1", "--hide-scrollbars",
                f"--window-size={width},{height}", f"--screenshot={png}", url]
    # Unlike a headless window's, a screenshot's size is taken from
    # --window-size, and it is drawn at one pixel to a CSS pixel.
    return [str(browser), "--headless", "--no-remote", "--profile", profile,
            f"--window-size={width},{height}", "--screenshot", str(png), url]


def shoot(kind, browser, page, faces, png, width, height):
    """Screenshot `page`, a file that ends in COVER, at `width` x `height` into
    `png`, in `browser`, of the kind `_ps.browser_command` knows it by. Returns
    what `read_png` does and what `measured()` returned on that very load.
    Raises NoShot when there is no picture, or one of another size, or one
    without `faces`."""
    png.unlink(missing_ok=True)
    said = ""
    profile = tempfile.mkdtemp(prefix="vertext-shot-profile-")
    errors = pathlib.Path(f"{profile}.log")
    try:
        with _serve(page.parent) as (base, reports):
            url = f"{base}/{_ps.address(page.name, faces)}"
            if kind == "webkit":
                png.write_bytes(_ws.shoot(browser, url, width, height))
            else:
                command = shot_command(kind, browser, profile, png, url, width, height)
                with browser_process.opened(logged(command, "/dev/null", errors)) as process:
                    process.wait(timeout=300)
                said = errors.read_text("utf-8", "replace")[-2000:]
    except _ws.WebKitError as error:
        raise NoShot(f"no screenshot of {page.name}: {error}") from None
    except subprocess.TimeoutExpired:
        raise NoShot(f"no screenshot of {page.name} within 300s") from None
    finally:
        shutil.rmtree(profile, ignore_errors=True)
        errors.unlink(missing_ok=True)
    if not png.exists():
        raise NoShot(f"no screenshot of {page.name}: {said}")
    image = read_png(png)
    if image[:2] != (width, height):
        raise NoShot(f"the screenshot of {page.name} is {image[0]}x{image[1]}, not "
                     f"{width}x{height}")
    if not reports:
        raise NoShot(f"{page.name} never reported its faces")
    if missing := _ps.not_loaded(faces, reports[0]["fonts"]):
        raise NoShot(f"{page.name}: {missing}")
    # What the page says of its faces and what the picture shows are two
    # things: the cover, still there when the shot came first, leaves the top
    # row black, where every page here has white or a grey border.
    top, channels = image[2][0], image[3]
    if max(top[i] for i in range(len(top)) if i % channels < 3) < 64:
        raise NoShot(f"the screenshot of {page.name} was taken before its faces loaded")
    return image, reports[0]["measured"]


def pair(kind, browser, work, page, css, lever, width, height):
    """The two pictures of one page, with `css` added: as it is, and with
    joining turned off by `lever`. `page` builds it from the CSS to add."""
    shots = []
    for label, extra in (("joined", ""), ("isolated", lever)):
        path = work / f"{page.__name__}-{label}.html"
        path.write_text(page(css + extra), encoding="utf-8")
        png = work / f"{kind}-{path.stem}.png"
        shots.append(shoot(kind, browser, path, [FACE], png, width, height)[0])
    if shots[0][3] != shots[1][3]:
        raise NoShot("the two screenshots differ in their channels")
    return shots


def runs_problems(kind, browser, work, cells, texts, css):
    """What is wrong with the runs, each in a cell of the grid."""
    def runs(extra_css):
        return build_page(cells, extra_css)

    height = (len(cells) + COLUMNS - 1) // COLUMNS * CELL_H
    (width, _, r1, channels), (_, _, r2, _) = pair(
        kind, browser, work, runs, css, f".vertext-mongolian {{ {JOINING_OFF} }}",
        COLUMNS * CELL_W, height)
    blank, blind, noisy, wordless = [], [], [], []
    for index, (name, _) in enumerate(cells):
        column, row = index % COLUMNS, index // COLUMNS
        a = cell_ink(r1, channels, column, row, width)
        b = cell_ink(r2, channels, column, row, width)
        if a == bytes([0xFF]) * len(a):
            blank.append(name)
            continue
        letters = _sg.letters(texts[name])
        if letters == 0:
            # Neither assertion applies, so such a run would go through
            # this gate unexamined. It cannot come from today's corpus,
            # whose every entry carries a letter -- but extract()'s range
            # is the whole block and _sg.LETTERS is only the part of it
            # that joins, so the two can part company on a re-extract.
            # Say so rather than pass quietly.
            wordless.append(name)
            continue
        if letters >= 2 and a == b:
            blind.append(name)
        if letters == 1 and a != b:
            noisy.append(name)

    fails = []
    if blank:
        fails.append(f"{len(blank)} cells rendered nothing at all: {blank[:5]}\n"
                     f"      an empty cell compares equal to an empty cell; the gate "
                     f"would pass for the wrong reason")
    if blind:
        fails.append(f"joining disabled, yet these {len(blind)} runs render "
                     f"identically: {blind[:5]}\n"
                     f"      the browser is not applying the joining features")
    if noisy:
        fails.append(f"single-letter runs changed too: {noisy[:5]}\n"
                     f"      a rig that differs everywhere is not discriminating")
    if wordless:
        fails.append(f"{len(wordless)} runs carry no letter that can take a "
                     f"positional form: {wordless[:5]}\n"
                     f"      neither assertion applies to them, so this gate would "
                     f"not be looking at them\n"
                     f"      widen tools/shaping-golden.py's LETTERS, or drop the "
                     f"entries from the corpus")
    return fails


def lines_problems(kind, browser, work, cells, css):
    """What is wrong with the horizontal lines, one above the other."""
    def lines(extra_css):
        return build_line_page(cells, extra_css)

    (width, _, r1, channels), (_, _, r2, _) = pair(
        kind, browser, work, lines, css, LEVER, LINE_W, LINE_H * len(cells))
    blank, blind = [], []
    for index, (name, _) in enumerate(cells):
        a = cell_ink(r1, channels, 0, index, width, LINE_W, LINE_H)
        b = cell_ink(r2, channels, 0, index, width, LINE_W, LINE_H)
        if a == bytes([0xFF]) * len(a):
            blank.append(name)
        elif a == b:
            blind.append(name)
    fails = []
    if blank:
        fails.append(f"{len(blank)} horizontal lines rendered nothing: {blank}")
    if blind:
        fails.append(f"joining disabled, yet these horizontal lines render "
                     f"identically: {blind}\n"
                     f"      on that path the bichig is not getting a face that "
                     f"joins -- see #35, and check the stylesheet before the browser")
    return fails


def main():
    ap = argparse.ArgumentParser()
    _ps.add_browsers(ap)
    ap.add_argument("--binary", default=str(BINARY))
    ap.add_argument("--css", default="", help="extra CSS, to show the gate red")
    ap.add_argument("--keep", action="store_true",
                    help="leave the generated pages and screenshots in place")
    args = ap.parse_args()

    browsers = _ps.browsers(args, find_chrome)
    binary = pathlib.Path(args.binary)
    if not binary.exists():
        sys.exit(f"no binary at {binary} -- cargo build --release -p vertext-cli")
    golden = json.loads(_sg.GOLDEN.read_text(encoding="utf-8"))

    texts = {n: t for n, t in _sg.CASES if " " not in t}
    texts.update({f"corpus:{r}": r for r in golden["corpus"]["runs"] if " " not in r})
    names = sorted(texts)

    cells = []
    for name in names:
        done = subprocess.run([str(binary), "--progression", "lr"],
                              input=texts[name], capture_output=True, text=True)
        if done.returncode != 0:
            sys.exit(f"binary failed on {name}: {done.stderr.strip()}")
        cells.append((name, done.stdout))

    # The other layout path (#34). Every cell above is a bare run, so every
    # one of them is VERTICAL: until this, layer 2's claim held for half the
    # engine. A measure whose Latin outweighs its vertical script lays out
    # horizontally and the run stays in the line rather than becoming a
    # slot, which is a different structure handed to the font -- and it was
    # hiding a real defect until #35 (the face never arrived there).
    lines = [(f"line:{name}", text)
             for name, path, text in _sg.LINE_CASES if path == "horizontal"]
    lines += [(f"line:{e['file']}:{e['line']}", e["text"])
              for e in golden["corpus"].get("lines", [])
              if e.get("path") == "horizontal"]
    line_cells = []
    for name, text in lines:
        done = subprocess.run([str(binary), "--progression", "lr"],
                              input=text, capture_output=True, text=True)
        if done.returncode != 0:
            sys.exit(f"binary failed on {name}: {done.stderr.strip()}")
        if "vertext-horizontal" not in done.stdout:
            sys.exit(f"{name} is pinned horizontal and did not lay out that "
                     f"way; tools/delivery-golden.py owns that assertion")
        line_cells.append((name, done.stdout))

    work = pathlib.Path(tempfile.mkdtemp(prefix="vertext-browser-"))
    shutil.copy(FONT, work / FONT.name)
    fails = []
    try:
        for kind, browser in browsers:
            for check in (lambda: runs_problems(kind, browser, work, cells, texts, args.css),
                          lambda: lines_problems(kind, browser, work, line_cells, args.css)):
                try:
                    fails += [f"{_ps.NAMES[kind]}: {f}" for f in check()]
                except NoShot as problem:
                    fails.append(f"{_ps.NAMES[kind]}: {problem}")
    finally:
        if args.keep:
            print(f"      pages and screenshots left in {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    for fail in fails:
        print(f"FAIL: {fail}")
    if fails:
        return 1

    multi = sum(1 for n in names if _sg.letters(texts[n]) >= 2)
    single = len(names) - multi
    print(f"PASS in {_ps.named(browsers)}: the browser draws joined forms. {multi} "
          f"multi-letter runs all change when init/medi/fina are off, and all {single} "
          f"single-letter runs do not.")
    print(f"      and {len(line_cells)} horizontal lines change too, where "
          f"the run stays in the line instead of becoming a slot.")
    rows = (len(cells) + COLUMNS - 1) // COLUMNS
    for kind, browser in browsers:
        print(f"      {_ps.NAMES[kind]}: {version(browser)}, {COLUMNS * CELL_W}x"
              f"{rows * CELL_H} at {FONT_PX}px, font {golden['font']['sha256'][:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

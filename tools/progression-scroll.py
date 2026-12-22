#!/usr/bin/env python3
"""A document opens at its first column, in either progression (#52).

Columns advance right-to-left for CJK (`vertical-rl`) and left-to-right for
traditional Mongolian (`vertical-lr`). In document mode the content region is
a scroller, and its writing mode decides where the scroll starts: the right
edge under `vertical-rl`, the left edge under `vertical-lr`. A region that
does not follow the declared progression still renders every column in the
right order -- it just opens at the end of the text, with the first column
scrolled out of view. Nothing about that looks broken until someone tries to
start reading.

For each progression this renders a document long enough to overflow through
pandoc, the real filter and the binary, sets it in the structure Quarto gives
a page (`main.content`) with the filter's own document-mode style and the
shipped stylesheet, opens it in each browser it is given, and requires that
the first column is inside the viewport on load while the text as a whole
overflows it. The Mongolian page must have loaded the face the stylesheet
names; the Han page asks for none, as where a scroller starts does not depend
on how its characters are drawn.
Shown red by writing `vertical-rl` back into the document-mode region: the
`lr` document then opens with its first column off the left edge.

The page POSTs its measurements back and this waits for them in real time; a
virtual-time budget does not wait for fonts (see tools/wasm-caret.py).

Usage
-----
    cargo build --release -p vertext-cli
    python3 tools/progression-scroll.py [--pandoc PATH] [--chrome PATH]
                                        [--firefox PATH] [--webkit PATH]

--webkit is Playwright's WebKit for Linux, its `pw_run.sh`: WebKit's layout
engine, not Safari.

Other browser gates open their pages through this file: `browsers` for the
browsers they are given, `measure` for a page, `address` and `FACES_SETTLED`
for the faces it needs.
"""

import argparse
import functools
import http.server
import json
import os
import pathlib
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / "tools"))
import browser_process  # noqa: E402

BINARY = ROOT / "target" / "release" / "vertext"
SHIM = ROOT / "tools" / "quarto-shim.lua"
STYLESHEET = ROOT / "extensions" / "vertext" / "vertext.css"
FONT = ROOT / "goldens" / "fonts" / "NotoSansMongolian-Regular.ttf"
WINDOW = (900, 700)
# The faces each page is set in, which must have loaded.
FACES = {"rl": [], "lr": ["Vertext Noto Sans Mongolian"]}
# What a gate's output calls each kind of browser.
NAMES = {"chrome": "Chrome", "firefox": "Firefox", "webkit": "Playwright WebKit on Linux"}

TEXT = {
    "rl": "山川异域，风月同天。寄诸佛子，共结来缘。",
    "lr": "ᠮᠣᠩᠭᠣᠯ\u202fᠤᠨ ᠪᠢᠴᠢᠭ ᠪᠣᠯ ᠡᠷᠲᠡ ᠦᠶ\u180eᠡ\u202fᠡᠴᠡ ᠤᠯᠠᠮᠵᠢᠯᠠᠭᠰᠠᠨ ᠪᠢᠴᠢᠭ ᠮᠥᠨ᠃",
}

# `facesSettled` waits until every face the address names has loaded, and
# `facesLoaded` lists those that have. By name, because WebKit asks for a face
# only once layout has found a character that needs it, so `document.fonts.ready`
# can settle before the face has begun to load. A face that has not come in 20s
# is left out of the list, and the gate fails on it.
FACES_SETTLED = """
const facesLoaded = () => [...document.fonts].filter(f => f.status === 'loaded')
  .map(f => f.family.replace(/["']/g, ''));
const facesSettled = async () => {
  const wanted = new URLSearchParams(location.search).getAll('face');
  const deadline = performance.now() + 20000;
  while (performance.now() < deadline && !wanted.every(f => facesLoaded().includes(f))) {
    document.body.getBoundingClientRect();
    await new Promise(r => setTimeout(r, 20));
  }
  await document.fonts.ready;
  document.body.getBoundingClientRect();
  await new Promise(r => requestAnimationFrame(() => setTimeout(r, 0)));
};
"""

MEASURE = "<script>" + FACES_SETTLED + """
facesSettled().then(() => {
  const region = document.querySelector('main.content');
  const columns = [...document.querySelectorAll('.vertext-column')]
    .filter(c => c.textContent.trim());
  const box = c => { const r = c.getBoundingClientRect(); return [r.left, r.right]; };
  const result = {
    writingMode: getComputedStyle(region).writingMode,
    scrollWidth: region.scrollWidth,
    clientWidth: region.clientWidth,
    viewport: innerWidth,
    first: box(columns[0]),
    last: box(columns[columns.length - 1]),
    columns: columns.length,
    fonts: facesLoaded(),
  };
  fetch('result', { method: 'POST', body: JSON.stringify(result) });
});
</script>
"""


def find_chrome(given):
    if given:
        return pathlib.Path(given)
    found = sorted((pathlib.Path.home() / ".cache" / "puppeteer")
                   .glob("chrome*/*/chrome*-linux64/chrome*"))
    found = [f for f in found if f.is_file() and f.name in ("chrome", "chrome-headless-shell")]
    if not found:
        sys.exit("no chrome found -- pass --chrome")
    return found[-1]


def add_browsers(ap):
    """Give a gate the flags that name its browsers."""
    ap.add_argument("--chrome")
    ap.add_argument("--firefox", help="also run in this Firefox")
    ap.add_argument("--webkit", help="also run in this WebKit, Playwright's pw_run.sh")


def browsers(args, find=find_chrome):
    """The browsers `add_browsers` was given, as (kind, path): Chrome always,
    looked for by `find` when no path names it."""
    return [("chrome", find(args.chrome))] + [
        (kind, pathlib.Path(path)) for kind, path in (("firefox", args.firefox),
                                                      ("webkit", args.webkit)) if path]


def named(browsers):
    """The names of `browsers` for a gate's PASS line."""
    names = [NAMES[kind] for kind, _ in browsers]
    return ", ".join(names[:-2] + [" and ".join(names[-2:])])


def address(name, faces):
    """The address of page `name`, asking it to wait for `faces`."""
    query = urllib.parse.urlencode({"face": faces}, doseq=True)
    return f"{name}?{query}" if query else name


def not_loaded(faces, loaded):
    """What to say when a page measured without a face it needs, else nothing."""
    missing = [f for f in faces if f not in loaded]
    return missing and (f"{', '.join(missing)} did not load ({loaded}), so nothing here "
                        f"measured a real glyph")


def page(pandoc, progression, work):
    """The rendered document, set the way a Quarto page sets it."""
    source = work / f"doc-{progression}.md"
    paragraphs = "\n\n".join(TEXT[progression] * 3 for _ in range(30))
    source.write_text(f"---\nvertext: true\nvertext-progression: {progression}\n---\n\n"
                      f"{paragraphs}\n", encoding="utf-8")
    env = dict(os.environ, PATH=f"{BINARY.parent}:{os.environ['PATH']}")
    done = subprocess.run([pandoc, "-s", "-f", "markdown", "-t", "html", "--wrap=none",
                           "--metadata", "title=progression", f"--lua-filter={SHIM}",
                           str(source)], capture_output=True, text=True, env=env, timeout=120)
    if done.returncode != 0:
        sys.exit(f"pandoc failed:\n{done.stderr[-2000:]}")
    out = done.stdout
    if 'id="vertext-document-mode"' not in out:
        sys.exit(f"{progression}: the filter emitted no document-mode style")
    head, _, rest = out.partition("<body>")
    body, _, tail = rest.partition("</body>")
    head = head.replace("</head>", '<link rel="stylesheet" href="vertext.css">\n'
                        f'<style>@font-face {{ font-family: "Noto Sans Mongolian"; '
                        f'src: url("{FONT.name}"); }}</style>\n</head>', 1)
    return (f'{head}<body><main class="content" id="quarto-document-content">'
            f'{body}</main>{MEASURE}</body>{tail}')


def browser_command(kind, browser, profile, window, url):
    """The command that opens `url` headless in `browser`, a "chrome", a
    "firefox" or a "webkit" as `kind` says, with a window of `window` pixels.
    Firefox ignores `--window-size=W,H` and keeps a 1366x768 window, so it is
    given the width and height as two flags of its own. WebKit is Playwright's
    Linux build, run through its own `pw_run.sh`, which under `--headless`
    starts the WPE MiniBrowser with complex text forced on, as Playwright
    does. Chrome is kept out of /dev/shm: with the 64 MB a container gives it,
    a tall window or a few browsers at once fill it and Chrome hangs."""
    if kind == "webkit":
        return [str(browser), "--headless", f"--size={window[0]}x{window[1]}",
                f"--user-data-dir={profile}", url]
    if kind == "firefox":
        return [str(browser), "--headless", "--no-remote", "--profile", profile,
                "-width", str(window[0]), "-height", str(window[1]), url]
    return [str(browser), "--headless", "--no-sandbox", "--disable-gpu",
            "--disable-dev-shm-usage", "--hide-scrollbars",
            f"--window-size={window[0]},{window[1]}", f"--user-data-dir={profile}", url]


def measure(browser, work, name, window=WINDOW, kind="chrome"):
    """Open `name`, a page in `work` with any query it takes, in headless
    `browser`, of the kind `browser_command` knows it by, and return what the
    page POSTs, or None if nothing arrives in time or the browser does not
    start: the caller fails that page and goes on with the other browsers."""
    reports = queue.Queue()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(204)
            self.end_headers()
            reports.put(json.loads(body))

    handler = functools.partial(Handler, directory=str(work))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    profile = tempfile.mkdtemp(prefix="vertext-progression-profile-")
    command = browser_command(kind, browser, profile, window,
                              f"http://127.0.0.1:{server.server_address[1]}/{name}")
    try:
        with browser_process.opened(command):
            return reports.get(timeout=120)
    except queue.Empty:
        return None
    except OSError as error:
        print(f"{browser} did not start: {error}", file=sys.stderr)
        return None
    finally:
        server.shutdown()
        shutil.rmtree(profile, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pandoc", default="pandoc")
    add_browsers(ap)
    args = ap.parse_args()
    if not BINARY.exists():
        sys.exit(f"no binary at {BINARY} -- cargo build --release -p vertext-cli")
    opened = browsers(args)

    work = pathlib.Path(tempfile.mkdtemp(prefix="vertext-progression-"))
    shutil.copy(STYLESHEET, work / STYLESHEET.name)
    shutil.copy(FONT, work / FONT.name)
    fails, lines = [], []
    pages = {p: page(args.pandoc, p, work) for p in TEXT}
    for progression, html in pages.items():
        (work / f"page-{progression}.html").write_text(html, encoding="utf-8")
    for kind, browser in opened:
        for progression, mode in (("rl", "vertical-rl"), ("lr", "vertical-lr")):
            where = f"{NAMES[kind]}: {progression}"
            faces = FACES[progression]
            m = measure(browser, work, address(f"page-{progression}.html", faces), kind=kind)
            if m is None:
                fails.append(f"{where}: the page reported nothing within 120s")
                continue
            if missing := not_loaded(faces, m["fonts"]):
                fails.append(f"{where}: {missing}")
                continue
            left, right = m["first"]
            if m["scrollWidth"] <= m["clientWidth"]:
                fails.append(f"{where}: the text does not overflow the region "
                             f"({m['scrollWidth']} <= {m['clientWidth']}), so this proves nothing")
            if m["writingMode"] != mode:
                fails.append(f"{where}: the region is {m['writingMode']}, not {mode}")
            if right <= 0 or left >= m["viewport"]:
                fails.append(f"{where}: the first column opens at x={left:.0f}..{right:.0f}, "
                             f"outside the {m['viewport']}px viewport; the last is at "
                             f"x={m['last'][0]:.0f}")
            lines.append(f"{where}: {m['columns']} columns in a {m['clientWidth']}px region "
                         f"scrolling {m['scrollWidth']}px; the first opens at x={left:.0f}")
    shutil.rmtree(work, ignore_errors=True)
    for line in fails:
        print("FAIL: " + line)
    if fails:
        return 1
    print(f"PASS in {named(opened)}: in both progressions a document that overflows "
          f"opens at its first column")
    for line in lines:
        print("      " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())

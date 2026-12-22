"""A screenshot from Playwright's WebKit on Linux, which has no flag for one.

Its browser takes `--inspector-pipe` instead, the way Playwright's own client
drives it: WebKit's inspector protocol, each message a JSON object ended by a
NUL, read from file descriptor 3 and written to 4. This sends the few messages
a screenshot needs, in the order Playwright's wkBrowser.ts and wkPage.ts send
them, with the standard library alone. The build's own protocol.json describes
each of them.

A message goes to the browser, to a page (its `pageProxyId`), or, wrapped in
`Target.sendMessageToTarget`, to the document inside the page (its target). A
page may change targets when it navigates: the new one is announced paused and
provisional, and takes over when it commits.
"""

import base64
import contextlib
import json
import os
import pathlib
import select
import shutil
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import browser_process  # noqa: E402


class WebKitError(Exception):
    """WebKit gave no screenshot; the message says what happened instead."""


def shoot(browser, url, width, height, timeout=120):
    """The PNG of `url` in `browser`, Playwright's `pw_run.sh`, headless, in a
    viewport of `width` x `height` CSS pixels at one device pixel each, taken
    once the page's load event has fired. Raises WebKitError when WebKit does
    not start, answers with an error, crashes, cannot load the page, or takes
    longer than `timeout` seconds in all."""
    with _connected(str(browser), timeout) as webkit:
        webkit.open(width, height)
        webkit.load(url)
        rect = {"x": 0, "y": 0, "width": width, "height": height,
                "coordinateSystem": "Viewport", "omitDeviceScaleFactor": False}
        answer = webkit.call("Page.snapshotRect", rect, to="target")
        head, _, data = answer.get("dataURL", "").partition(",")
        if head != "data:image/png;base64":
            raise WebKitError(f"Page.snapshotRect answered with {head[:60]!r}, not a PNG")
        return base64.b64decode(data)


@contextlib.contextmanager
def _connected(browser, timeout):
    """A `_WebKit` talking to a browser started for the length of a `with`."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="vertext-webkit-shot-"))
    commands, answers, log = work / "commands", work / "answers", work / "log"
    os.mkfifo(commands)
    os.mkfifo(answers)
    # Opened so that neither waits for the browser: the shell below opens the
    # other ends as descriptors 3 and 4 and then becomes `pw_run.sh`. The
    # answers end when the last process of the browser is gone.
    into = os.open(commands, os.O_RDWR)
    out = os.open(answers, os.O_RDONLY | os.O_NONBLOCK)
    start = 'cd "$0" && exec "$@" 3<commands 4>answers >log 2>&1'
    try:
        with browser_process.opened(["sh", "-c", start, str(work), browser, "--inspector-pipe",
                                     "--headless", "--no-startup-window"]):
            yield _WebKit(into, out, log, timeout)
    finally:
        os.close(into)
        os.close(out)
        shutil.rmtree(work, ignore_errors=True)


class _WebKit:
    """The messages to and from one browser, over the pipes `into` and `out`."""

    def __init__(self, into, out, log, timeout):
        self.into, self.out, self.log, self.timeout = into, out, log, timeout
        self.end = time.monotonic() + timeout
        self.sent = 0         # the last message's id
        self.buffer = b""     # what has been read past the last whole message
        self.answers = {}     # id to the reply that answered it
        self.doing = "WebKit to start"
        self.page = self.target = None
        self.url, self.loaded = "", False

    def open(self, width, height):
        """Open a page with a viewport of the asked size."""
        self.call("Playwright.enable")
        context = self.call("Playwright.createContext")["browserContextId"]
        self.page = self.call("Playwright.createPage",
                              {"browserContextId": context})["pageProxyId"]
        self.until(lambda: self.target, "the page to open")
        self.call("Emulation.setDeviceMetricsOverride",
                  {"width": width, "height": height, "fixedLayout": False,
                   "deviceScaleFactor": 1}, to="page")

    def load(self, url):
        """Go to `url` and wait for its load event."""
        self.call("Playwright.navigate", {"url": url, "pageProxyId": self.page})
        self.until(lambda: self.url not in ("", "about:blank") and self.loaded,
                   f"{url} to load")

    def call(self, method, params=None, to="browser"):
        """Send `method` to the browser, the page or the page's target, and
        return its result."""
        message = self.send(method, params, to)
        self.until(lambda: message in self.answers, f"an answer to {method}")
        answer = self.answers.pop(message)
        if "error" in answer:
            raise WebKitError(f"{method} failed: {answer['error'].get('message')}")
        return answer.get("result", {})

    def send(self, method, params=None, to="browser", target=None):
        self.sent += 1
        message = {"id": self.sent, "method": method, "params": params or {}}
        if to == "target":
            self.send("Target.sendMessageToTarget",
                      {"targetId": target or self.target, "message": json.dumps(message)}, "page")
            return message["id"]
        if to == "page":
            message["pageProxyId"] = self.page
        data = json.dumps(message).encode() + b"\0"
        while data:
            data = data[os.write(self.into, data):]
        return message["id"]

    def until(self, done, what):
        """Read messages until `done()` holds."""
        self.doing = what
        while not done():
            self.take(self.read())

    def read(self):
        while b"\0" not in self.buffer:
            left = self.end - time.monotonic()
            if left <= 0 or not select.select([self.out], [], [], left)[0]:
                raise WebKitError(f"waited {self.timeout}s in vain for {self.doing}"
                                  f"{self.last_words()}")
            data = os.read(self.out, 1 << 20)
            if not data:
                raise WebKitError(f"WebKit went away while this waited for {self.doing}"
                                  f"{self.last_words()}")
            self.buffer += data
        message, _, self.buffer = self.buffer.partition(b"\0")
        return json.loads(message)

    def take(self, message):
        """Note what one message says: an answer, or an event."""
        if "id" in message:
            self.answers[message["id"]] = message
            return
        method, params = message.get("method"), message.get("params", {})
        if method == "Target.dispatchMessageFromTarget":
            self.take(json.loads(params["message"]))
        elif method == "Target.targetCreated" and params["targetInfo"]["type"] == "page":
            info = params["targetInfo"]
            # The page this belongs to may not have been named yet: the event
            # comes before the answer to the call that made the page.
            self.page = message["pageProxyId"]
            if not info.get("isProvisional"):
                self.target = info["targetId"]
            self.send("Page.enable", to="target", target=info["targetId"])
            if info.get("isPaused"):
                self.send("Target.resume", {"targetId": info["targetId"]}, "page")
        elif method == "Target.didCommitProvisionalTarget":
            self.target = params["newTargetId"]
        elif method == "Target.targetDestroyed" and params.get("crashed"):
            raise WebKitError(f"the page crashed while this waited for {self.doing}"
                              f"{self.last_words()}")
        elif method == "Playwright.provisionalLoadFailed":
            raise WebKitError(f"the page did not load: {params.get('error')}")
        elif method == "Page.frameNavigated" and not params["frame"].get("parentId"):
            self.url, self.loaded = params["frame"]["url"], False
        elif method == "Page.loadEventFired":
            self.loaded = True

    def last_words(self):
        """The end of what WebKit printed, for an error to carry."""
        text = self.log.read_text("utf-8", "replace").strip() if self.log.exists() else ""
        return f"; it printed: {text[-600:]}" if text else ""

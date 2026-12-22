"""Open a browser for a gate and leave nothing of it running.

A browser is many processes, and what a gate starts may be a script in front
of them: Playwright's `pw_run.sh` starts WebKit as its child, so killing the
script alone left a whole WebKit, 3 processes and 79 threads, behind every
page measured. A gate opens a page for each case, and a few runs of it in one
container used up the threads of the machine.

So the browser gets a process group of its own, and the group is killed when
the page is done with, also when the gate itself is told to stop. What is
still alive in it after that is an error, not something to find later.

A group of its own also means that what kills the gate's group, `kill -9` or
`timeout -k`, misses the browser. So a small watcher, in a third group, holds
one end of a pipe to the gate: however the gate ends, the pipe closes with it,
and the watcher kills the browser's group. A process that leaves the group
with `setsid` escapes both.
"""

import atexit
import contextlib
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time


def alive(group):
    """The processes of `group` that are running. One that ended and was not
    collected holds no thread or memory; collecting it is up to PID 1."""
    found = []
    for stat in pathlib.Path("/proc").glob("[0-9]*/stat"):
        try:
            pid, rest = stat.read_text(errors="replace").split(" (", 1)
        except OSError:
            continue  # it ended while we looked
        name, fields = rest.rsplit(") ", 1)
        state, _, pgrp = fields.split()[:3]
        if int(pgrp) == group and state not in "ZX":
            found.append(f"{name} ({pid})")
    return found


# Waits until the gate is gone, then kills the group it is given and removes
# the directory that group kept its temporary files in.
WATCH = 'read -r _; kill -s KILL -- "-$1"; rm -rf -- "$2"'


# What stops a gate. By default these end Python without running any `finally`
# or `atexit`.
STOPS = (signal.SIGTERM, signal.SIGHUP)


def _stop(signum, frame):
    sys.exit(128 + signum)


def workspace(prefix, keep=False):
    """A new temporary directory for a gate's pages, removed when the gate
    ends: when it is done, fails, or is stopped by a signal, though not by
    SIGKILL. What the gate runs, Quarto for one, keeps its temporary files in
    it too. With `keep` it stays, for a look at what the gate read."""
    for s in STOPS:
        signal.signal(s, _stop)
    path = pathlib.Path(tempfile.mkdtemp(prefix=prefix))
    (path / "tmp").mkdir()
    os.environ["TMPDIR"] = str(path / "tmp")
    if keep:
        atexit.register(print, f"      pages and screenshots left in {path}")
    else:
        atexit.register(shutil.rmtree, path, ignore_errors=True)
    return path


def _end(process):
    """Kill the group `process` leads, and return what of it is still running
    10 seconds later."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()
    deadline = time.monotonic() + 10
    while (left := alive(process.pid)) and time.monotonic() < deadline:
        time.sleep(0.05)
    return left


def _watched(process, scratch=""):
    """End `process`'s group, and remove `scratch`, when this gate is gone."""
    return subprocess.Popen(["sh", "-c", WATCH, "sh", str(process.pid), scratch],
                            stdin=subprocess.PIPE, start_new_session=True)


def _unwatched(watcher):
    # Before its pipe closes, or it would kill a group that is gone.
    watcher.kill()
    watcher.wait()
    watcher.stdin.close()


def run(command, timeout, **options):
    """`subprocess.run` with the output captured as text, for a program that
    starts others, as Quarto does: when it is cut short, or the gate is killed,
    all of them end. Left alone they go on writing into the directory the gate is removing."""
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          start_new_session=True, **options) as process:
        watcher = None
        try:
            watcher = _watched(process)
            out, err = process.communicate(timeout=timeout)
        except BaseException:
            _end(process)
            raise
        finally:
            if watcher is not None:
                _unwatched(watcher)
    return subprocess.CompletedProcess(command, process.returncode, out, err)


@contextlib.contextmanager
def opened(command):
    """Run `command` for the length of a `with`, then end all it started. Its
    temporary files go with it: a browser that is killed leaves its own in
    TMPDIR, Chrome a directory for every page, so it gets one to itself."""
    before = [signal.signal(s, _stop) for s in STOPS]
    process = watcher = None
    left = []
    scratch = tempfile.mkdtemp(prefix="vertext-tmp-")
    try:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True,
                                   env=dict(os.environ, TMPDIR=scratch))
        watcher = _watched(process, scratch)
        yield process
    finally:
        # A second signal must not cut this short.
        for s in STOPS:
            signal.signal(s, signal.SIG_IGN)
        if process is not None:
            left = _end(process)
        if watcher is not None:
            _unwatched(watcher)
        shutil.rmtree(scratch, ignore_errors=True)
        for s, handler in zip(STOPS, before):
            signal.signal(s, handler)
        if left:
            raise RuntimeError(f"{command[0]} left running: {', '.join(left)}")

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

import contextlib
import os
import pathlib
import signal
import subprocess
import sys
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


# Waits until the gate is gone, then kills the group it is given.
WATCH = 'read -r _; kill -s KILL -- "-$1"'


def _stop(signum, frame):
    sys.exit(128 + signum)


@contextlib.contextmanager
def opened(command):
    """Run `command` for the length of a `with`, then end all it started."""
    # By default these end Python without running any `finally`.
    signals = (signal.SIGTERM, signal.SIGHUP)
    before = [signal.signal(s, _stop) for s in signals]
    process = watcher = None
    left = []
    try:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        watcher = subprocess.Popen(["sh", "-c", WATCH, "sh", str(process.pid)],
                                   stdin=subprocess.PIPE, start_new_session=True)
        yield process
    finally:
        # A second signal must not cut this short.
        for s in signals:
            signal.signal(s, signal.SIG_IGN)
        if process is not None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            deadline = time.monotonic() + 10
            while (left := alive(process.pid)) and time.monotonic() < deadline:
                time.sleep(0.05)
        if watcher is not None:
            # Before its pipe closes, or it would kill a group that is gone.
            watcher.kill()
            watcher.wait()
            watcher.stdin.close()
        for s, handler in zip(signals, before):
            signal.signal(s, handler)
        if left:
            raise RuntimeError(f"{command[0]} left running: {', '.join(left)}")

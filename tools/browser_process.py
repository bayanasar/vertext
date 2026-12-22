"""Open a browser for a gate and leave nothing of it running.

A browser is many processes, and what a gate starts may be a script in front
of them: Playwright's `pw_run.sh` starts WebKit as its child, so killing the
script alone left a whole WebKit, 3 processes of 77 threads, behind every
page measured. A gate opens a page for each case, and a few runs of it in one
container used up the threads of the machine.

So the browser gets a process group of its own, and the group is killed when
the page is done with, also when the gate itself is told to stop. What is
still alive in it after that is an error, not something to find later.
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


def _stop(signum, frame):
    sys.exit(128 + signum)


@contextlib.contextmanager
def opened(command):
    """Run `command` for the length of a `with`, then end all it started."""
    # By default SIGTERM ends Python without running any `finally`.
    before = signal.signal(signal.SIGTERM, _stop)
    process = None
    try:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        yield process
    finally:
        if process is not None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            deadline = time.monotonic() + 10
            while (left := alive(process.pid)) and time.monotonic() < deadline:
                time.sleep(0.05)
        signal.signal(signal.SIGTERM, before)
        if process is not None and left:
            raise RuntimeError(f"{command[0]} left running: {', '.join(left)}")

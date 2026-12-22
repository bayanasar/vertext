"""The cases a browser is known to fail, each tied to the open issue that
tracks it, and the rule that keeps such a list honest.

A gate that runs in a new browser measures before anyone has fixed what it
finds, so some of its cases are red on the day it is added. A case on the list
fails without failing the gate, and is printed as a known red with its issue.
The list cannot turn into a place where failures go to be forgotten:

- a listed case that passes fails the gate, so the entry is taken off the day
  its issue is fixed;
- a listed case is excused the problems it was listed for and no others: each
  must match the entry's pattern, and there must be as many as it counts. One
  more of the same kind, one fewer, or one of another kind fails the gate, as
  the browser then does something the issue does not say;
- an entry naming a case the gate does not have, or one that did not run, fails
  it too;
- a case off the list that fails, fails the gate as before.

A list is a dict from (browser, case) to a `Known`.

    python3 tools/known-red.py --self-test   # the rule on made-up results
"""

import re
import sys
from typing import NamedTuple


class Known(NamedTuple):
    issue: str    # the open issue, by its name and number
    problem: str  # a regular expression, found in each of the case's problems
    count: int    # how many problems the case has


def settle(results, known, cases, ran):
    """Split a gate's results into what fails it and what is known.

    `results` maps each (browser, case) that ran to the list of its problems,
    empty when it passed. `known` is the gate's list, `cases` every case name the
    gate has, `ran` the browsers that ran. Returns (fails, known_reds): the
    lines that fail the gate, and for each listed case that failed as listed,
    a line naming the case and its issue, with the case's problems."""
    fails, reds = [], []
    for (browser, case), red in known.items():
        if case not in cases:
            fails.append(f"{browser}: {case}: listed as a known red ({red.issue}), but the gate "
                         f"has no such case")
        elif browser in ran and (browser, case) not in results:
            fails.append(f"{browser}: {case}: listed as a known red ({red.issue}), but it did "
                         f"not run")
    for (browser, case), problems in results.items():
        red = known.get((browser, case))
        if red is None:
            fails += problems
            continue
        if not problems:
            fails.append(f"{browser}: {case}: passes, but is listed as a known red "
                         f"({red.issue}); take it off the list")
            continue
        alike = [p for p in problems if re.search(red.problem, p)]
        others = [p for p in problems if p not in alike]
        fails += [f"{p} -- not a problem its known red lists ({red.issue})" for p in others]
        if len(alike) != red.count:
            fails.append("\n    ".join([
                f"{browser}: {case}: {len(alike)} problem(s) of the kind its known red lists, "
                f"which lists {red.count} ({red.issue}):", *alike]))
        if not others and len(alike) == red.count:
            reds.append((f"{browser}: {case}: {red.issue}", problems))
    return fails, reds


def report(reds):
    """Print the known reds, each with its problems, so the log still shows
    what a listed case measured."""
    for line, problems in reds:
        print("KNOWN RED: " + line)
        for problem in problems:
            print("    " + problem)


def self_test():
    """Every way a list could hide a failure fails the gate, saying why, and a
    case that is red as it was listed does not."""
    listed = {("b", "case"): Known("an issue (#1)", r"^b: case: line \d", 2)}
    one, two, three = (f"b: case: line {n} ends short" for n in (1, 2, 3))
    space = "b: case: a space is wide"
    off = "b: other: anything"
    # What is wrong, the results, the browsers that ran, the list, and what
    # each line that fails the gate must say, none where it must pass.
    table = [
        ("red as listed", {("b", "case"): [one, two]}, {"b"}, listed, []),
        ("one more of the same", {("b", "case"): [one, two, three]}, {"b"}, listed,
         ["3 problem(s)"]),
        ("one fewer", {("b", "case"): [one]}, {"b"}, listed, ["1 problem(s)"]),
        ("another kind beside them", {("b", "case"): [one, two, space]}, {"b"}, listed, [space]),
        ("another kind in the place of one", {("b", "case"): [one, space]}, {"b"}, listed,
         [space, "1 problem(s)"]),
        ("only another kind", {("b", "case"): [space, space]}, {"b"}, listed,
         [space, space, "0 problem(s)"]),
        ("passes", {("b", "case"): []}, {"b"}, listed, ["take it off the list"]),
        ("did not run", {}, {"b"}, listed, ["did not run"]),
        ("its browser did not run", {}, {"a"}, listed, []),
        ("off the list and red", {("b", "case"): [one, two], ("b", "other"): [off]}, {"b"},
         listed, [off]),
        ("red in another browser", {("a", "case"): ["a: case: line 1 ends short"]}, {"a"},
         listed, ["a: case: line 1"]),
        ("lists no such case", {}, {"a"}, {("b", "gone"): listed[("b", "case")]},
         ["no such case"]),
    ]
    wrong = []
    for what, results, ran, known, want in table:
        fails, reds = settle(results, known, {"case", "other"}, ran)
        if len(fails) != len(want) or any(w not in f for w, f in zip(want, fails)):
            wrong.append(f"{what}: expected {want or 'nothing'} to fail the gate, got {fails}")
        held = [line for line, _ in reds]
        as_listed = ("b", "case") in results and results[("b", "case")] == [one, two]
        if held != (["b: case: an issue (#1)"] if as_listed else []):
            wrong.append(f"{what}: printed as known reds: {held}")
    for line in wrong:
        print("FAIL: " + line)
    if wrong:
        return 1
    print(f"PASS: {len(table)} ways a listed case can turn out, each failing the gate or "
          f"not as the rule says")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] != ["--self-test"]:
        sys.exit("a gate loads this; run it with --self-test")
    sys.exit(self_test())

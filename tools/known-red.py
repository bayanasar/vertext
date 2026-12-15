"""The cases a browser is known to fail, each tied to the open issue that
tracks it, and the rule that keeps such a list honest.

A gate that runs in a new browser measures before anyone has fixed what it
finds, so some of its cases are red on the day it is added. A case on the list
fails without failing the gate, and is printed as a known red with its issue.
The list cannot turn into a place where failures go to be forgotten: a listed
case that passes fails the gate, so the entry is taken off the day its issue is
fixed, and a case off the list that fails, fails the gate as before. An entry
naming a case the gate does not have fails it too.

A list is a dict from (browser, case) to the issue, by its name and number.
"""


def settle(results, known, cases, ran):
    """Split a gate's results into what fails it and what is known.

    `results` maps each (browser, case) that ran to the list of its problems,
    empty when it passed. `known` is the gate's list, `cases` every case name the
    gate has, `ran` the browsers that ran. Returns (fails, known_reds): the
    lines that fail the gate, and for each listed case that failed as listed,
    a line naming the case and its issue, with the case's problems."""
    fails, reds = [], []
    for (browser, case), issue in known.items():
        if case not in cases:
            fails.append(f"{browser}: {case}: listed as a known red ({issue}), but the gate "
                         f"has no such case")
        elif browser in ran and (browser, case) not in results:
            fails.append(f"{browser}: {case}: listed as a known red ({issue}), but it did "
                         f"not run")
    for (browser, case), problems in results.items():
        issue = known.get((browser, case))
        if issue is None:
            fails += problems
        elif problems:
            reds.append((f"{browser}: {case}: {issue}", problems))
        else:
            fails.append(f"{browser}: {case}: passes, but is listed as a known red "
                         f"({issue}); take it off the list")
    return fails, reds


def report(reds):
    """Print the known reds, each with its problems, so the log still shows
    what a listed case measured."""
    for line, problems in reds:
        print("KNOWN RED: " + line)
        for problem in problems:
            print("    " + problem)

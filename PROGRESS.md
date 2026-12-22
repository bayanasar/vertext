# PROGRESS — vertext

<!-- progress -->
updated: 2026-12-22
owner: maintainer
stage: 0.5.0 released: tagged, on crates.io (#137) and on GitHub (#140); main is 0.6.0-dev, with M26 (the wasm archive builds the same on any machine, #131) and M27 (each paragraph takes its own way, #119); M28 measures the page's geometry in Firefox too (#145, #146); M29 puts M24's boxes and images in that gate (#148); M30 bounds the marks held to a slot (#150) and runs the demo's script (#151); M31 renders the extension with a pinned Quarto in CI (#155) and measures a callout and a tabset as Quarto builds them (#156, #157); M32 draws callouts along the vertical reading: spaced apart (#162), their columns inside them (#163), the accent bar at the start of the lines (#159), every kind measured in both modes and progressions (#160); M33 sets a table's cells in the table's own writing mode, so Firefox no longer stretches them (#164); M34 keeps links, emphases and spans in vertical columns (#167); M35 measures the page's geometry and a mark's cell in WebKit too (#170); M36 mends what WebKit showed: marks after a box stay on its line (#173, #179) and a justified bichig line ends at the column's end (#174); the Dart binding builds for Android as well as Linux, and has been run on an Android emulator (#171); M37 runs all eight browser gates in Chrome, Firefox and WebKit (#180, #181) and gives the theme's columns their whole measure beside a scroll bar (#185); M38 mends five small defects found in review: rarer marks at a line's edge (#189), marks in a long table cell (#193), the theme's empty TOC strip (#188), its long table cells and deep boxes (#192), and what a gate leaves in the temporary directory (#190)
<!-- /progress -->

## What this is

A vertical-text layout engine (`vertext-core`), a renderer (`vertext-html`), and
a 37-line stdin→stdout binary (`vertext-cli`) that a Quarto Lua filter shells
out to, and `vertext-wasm`, the same renderer for a browser. The core is pure
layout so that the two hosts share it byte for byte. CJK ships first; Mongolian `vertical-lr` is the destination, and
nothing in the core may foreclose it.

## Sealed

- `cargo test --workspace` on `0e38451` — 53 green (32 core + 21 html).
- **U+202F crosses the pandoc → filter → binary boundary.** pandoc 3.9 → the
  real `vertext.lua` (4 `quarto.*` calls shimmed) → the real binary emits
  `ᠮᠣᠩᠭᠤᠯ ᠤᠨ` as ONE `vertext-mongolian` span; the old engine emitted two with a
  `vertext-space` between. Run by a reviewer. That is the crossing, not the
  pipeline — the first real `quarto render` is the release-archive check below.
- **The collapse control is clickable.** the lesson site's `tools/check-nav-toggle.py`,
  headless Chrome 152, real `Input.dispatchMouseEvent` — theme-shaped page
  (strip 201→59, columns 549→691) and one of its own lessons (96→34, 486→548), both
  PASS. Same rig on `bedecdb`: `FAIL: strip did not shrink (757 → 757)`. A rig
  that cannot reproduce the failure is not evidence that it is gone.
- **CI runs on every pull request, and the gate has been shown to fail.** The
  runner (a container, not the host — see below),
  `.forgejo/workflows/ci.yml`: run **3** green on `673692f9`, run **4** red on
  `8067c09e` with `MODE_CODE`'s assertion deliberately changed to
  `'\u{E0FF}'`, run **5** green again on `67afac27` after the revert. Both
  commits are in `main`'s history.

  Those were recorded here as runs 15/16/17 until 2026-09-03. The SHAs and the
  outcomes were right and the numbers were not — the instance says 3, 4 and 5.
  It matters now because 15, 16 and 17 have since been issued to real runs, and
  two of them are red: 15 on `a38f3bc` and 16 on `7bf49cc` failed because the
  shaping step assumed a host runner, and 17 on `6e416d3` is green after the
  fix. Anyone reading "run 16 red" as the deliberate one would be reading my
  mistake as the seal.

  A gate that has never gone red is a gate whose every green is untested. This
  one has now gone red twice without anyone asking it to, which is the stronger
  version of the same evidence.
- `node examples/test-nav-toggle.js` — 7 green; 3 fail against `bedecdb`.
- `npx sass@1.77.8` — theme compiles clean, `--vertext-nav-target` published.

- **The bichig joins, and a gate says so.** `tools/shaping-golden.py`,
  172 runs — 160 distinct Mongolian runs lifted from the lesson corpus at
  `409d212`, plus 12 constructed cases for the two in-word separators.
  `PASS`. The golden records the positional form the shaper picks for each
  letter (`uni1828.N.init uni1823.O.medi uni182E.M.fina` for `ᠨᠣᠮ`), not a
  picture, so nobody has to read bichig to run it. Shown red three ways:
  `--prove` disables `init`/`medi`/`fina` — a non-joining font in all but name —
  and every joined run diffs while no already-isolated run does; a byte appended
  to the font trips the checksum gate ahead of any glyph comparison; and a
  hand-edited expectation diffs. Font and shaper are both pinned
  (`805a55e1…`, harfbuzz 14.4.0), because either can move the glyphs alone.

  That gate proves the FONT joins. It does not prove the engine hands the font
  a whole word, because the binary is nowhere in its chain — see the next item,
  which is issue #7's layer 1b.

- **And the engine delivers the whole word to it** (#7, layer 1b).
  `tools/delivery-golden.py`, run by CI: 168 single-run strings — the 160 corpus
  corpus runs plus the 8 constructed cases that contain no plain space — go
  through the release binary, and the text is taken back OUT of the emitted
  `vertext-mongolian` span before it is shaped. Exactly one span per run,
  byte-identical, and shaping what came back matches the shaping golden's own
  expectation, so the two gates cannot drift apart. The U+202F joint survives:
  `ᠮᠣᠩᠭᠣᠯ<U+202F>ᠤᠨ` arrives as one span.

  Shown red twice, and the second time is the argument for the layer existing.
  Split `Slot::MongolianRun` per character in the core: this gate fails 155 of
  168 while **`shaping-golden.py` still passes all 172** — it is shaping raw
  strings, so it cannot see an engine at all. Then a subtler cut, in
  `vertext-html` alone, dropping U+180E on the way out of the span: **`cargo
  test --workspace` stays 59 green and this gate fails 34 of 168.** A break past
  the core, in a corpus word no unit test names, is invisible to everything else
  in the repository.

  Honest boundary: the crude per-character split IS caught by 4 core unit tests.
  What this gate adds is the seam beyond core — the html layer, the escaping,
  the binary — measured against 160 real words rather than the handful any test
  spells out.

  **And the same question in context** (#29). Those 168 strings arrive with no
  neighbours, so what they pin is that a LONE run is not cut — while #4 and #3
  were both adjacency defects. Ten whole lines from the lessons at `409d212`, a reason
  recorded per line, plus four built for shapes the lessons lack, now go through
  the same binary: the spans it emits must be EXACTLY that line's runs, in
  order, byte for byte, and each is shaped against the expectation the golden
  already holds. 38 runs in context, no new expectations, because the corpus was
  extracted from those same files.

  Shown red by a cut that fires only next to a FULL-WIDTH bracket, the one the lessons
  writes: `cargo test` 59 green, shaping 172 green, browser 168 green, the 168
  bare runs green, **the lines red on 3**. The ASCII version of the same cut is
  caught by `the_measure_counts_the_slots_the_layout_produces` on
  `sayin(ᠰᠠᠶᠢᠨ) good`, which is the boundary: this adds the brackets no test
  spells out, on real lines.

  Two absences in the lessons, both of them edges, are covered by constructed lines
  instead: not one line contains U+202F, and not one line STARTS with bichig.

  The U+202F half of that was false until #39. Two of the three constructed
  lines named for the joint held U+0020 from the day they were written, so what
  they checked was an ordinary word break, and the count was 40 because each
  counted the stem and the suffix as two runs. The joints are `\u202f` escapes
  now, since the two characters cannot be told apart by eye, and a case named
  for the joint that does not contain one stops the tools at import. Shown red
  by making the renderer's scan stop joining U+202F: with the old cases the gate
  is red on 1 line, with the fixed ones on 3.

  **A layout path nothing had looked at.** A measure whose Latin outweighs its
  vertical script lays out horizontally — #4's mechanism — and carries no
  `vertext-mongolian` span at all. Each line now declares the path it must take,
  so a flip is a red; the horizontal one asserts that the run still appears
  whole, since a mid-run tag would hand the font two fragments. Undeclared, a
  change that sent every line horizontal would leave the gate green and empty.

  **And every vertical line is asked the horizontal question too** (#38). Where
  a run starts and ends is defined twice — `Slot::MongolianRun` in the core,
  `mark_mongolian_runs` in the renderer — and the edges that could split them
  (U+1802/U+1803 after a word, U+180E) were only in the vertical lines. Each of
  the 13 now also goes through with enough Latin words appended to flip it, and
  the gate checks that it did flip; the inline-marked runs must equal the same
  `runs_in()` list: 2
  horizontal lines checked became 15. Shown red by a cut in the renderer's scan
  alone, ending a run at U+180E: `cargo test` 63 green, the gate as it was on
  `main` green, **the pushed lines red on 4** (`ᠪᠠᠶᠢᠨ<U+180E>ᠠ` came back as two
  runs), every vertical assertion still green. The red lands only on the side
  that split. Merging the two definitions into one was left for the day they
  actually disagree, as the issue asks.

- **And a real browser joins what we deliver** (#7, layer 2).
  `tools/browser-golden.py`: each of the 168 runs is rendered through the real
  binary and the real `vertext.css`, in headless Chrome 152, twice — once
  normally and once with `font-feature-settings: "init" 0, "medi" 0, "fina" 0`,
  which is the browser-side form of the lever `shaping-golden.py --prove`
  already pulls. The two screenshots are compared cell by cell. All 155
  multi-letter runs change; all 13 single-letter runs do not, which is what
  makes the rig discriminating rather than merely noisy, and a cell that
  rendered nothing fails ahead of either check so the gate cannot pass by
  comparing blank to blank.

  Shown red the way that matters: split `Slot::MongolianRun` per character in
  the core and all 155 multi-letter runs render identically with joining on and
  off — the browser has nothing left to join. Font substitution lands in the
  same trap, since a fallback face with no Mongolian features cannot differ
  either.

  It does not say the shapes are the RIGHT ones — that is the shaping golden's
  job, and this gate deliberately reads pixels it cannot interpret.

  **Both layout paths, not one** (#34). Every cell above is a bare run, so every
  one of them is vertical; the horizontal path — where a Latin-majority measure
  keeps the run in the line instead of making it a slot — had never been
  rendered by this gate, and that is where #35's defect was living. Two
  horizontal lines are now in the grid, in their own wider cells (the 72px
  column clipped a sentence of English down to white, and compared white to
  white: the blank check exists for exactly that). Both must change when joining
  is switched off.

  The lever names both classes and carries `!important`, because
  `.vertext-mongolian` declares its own `font-feature-settings` and beats a `*`
  rule on specificity — the first measurement of the horizontal path reported
  "nothing joins anywhere" and was measuring that mistake.

  Shown red twice, and the two reds are distinguishable, which is what #34 asked
  for: drop the face from `.vertext-mongolian-inline` and only the 2 horizontal
  lines report identical, pointing at the stylesheet; drop it from
  `.vertext-mongolian` and the 155 vertical runs report identical instead.

  **And it runs in CI** (#28), which it did not when it was written.
  The CI image has no browser and no `npx`, so the step brings its own:
  chrome-for-testing at a pinned version, cached by that version, plus the 14
  apt packages holding the 16 shared libraries it is otherwise missing. Shown
  red the way #20 requires — run **23** green on `3190420` with the step added,
  run **24** red on `0ff915b` with `JOINING_OFF` replaced by a declaration that
  changes nothing, run **25** green on `1c9b055` after the revert.

  The attribution matters because this instance's logs cannot be read back (see
  Open), so the red has to be placed by what the API does answer: the same suite
  without this step takes 12–15s (runs 20, 21, 22), the two accidental reds this
  repository has had failed at 5s, and run 24 failed at **30s** — the suite,
  plus the cache restoring 391MiB of browser, plus apt, plus the gate running
  and failing. 99s cold to 30s warm is the cache proving itself as well. The
  only difference between 23 and 24 is one constant that nothing but that step
  reads, and the same break reproduces locally with the message the step must
  have printed.

  Two traps are handled in the step rather than left to be discovered: the zip
  alone does not run, so the step fails with `ldd`'s list rather than letting
  the gate time out; and the runner's container gets the default 64MB
  `/dev/shm`, at which size this grid does not fail but HANGS — `browser-golden`
  passes `--disable-dev-shm-usage` for that, and `privileged: false` means the
  shm size is not ours to set.

  The class a run falls in is decided by LETTERS, not codepoints (`e3eb138`).
  A run arrives from the lessons with what rides along inside it, and 46 of the
  160 corpus runs already have more codepoints than letters — sentence
  punctuation, the vowel separator. None of the 46 crosses the "two or more"
  line, so the first version of this gate was green for the right reason by
  luck: a single letter plus a free variation selector is two codepoints and one
  letter, it cannot change when joining is switched off, and the gate would have
  reported `the browser is not applying the joining features` about a correct
  browser. Shown red both ways — the old `len()` fails on `("fvs-single", "ᠠ᠋")`
  while the new count passes the same corpus, and a run with no letter at all
  now fails loudly instead of passing through unexamined. The counter lives next
  to `shape()` in `shaping-golden.py`, one definition for all three gates.

  The measurement route was tried first and abandoned: every letter of this font
  carries the same vertical advance in every positional form, so across all 168
  runs the joined advance sum equals the per-character isolated sum, and the
  only advances in the golden are 0 and 1000. Geometry cannot see joining here.

- **The bichig on the HORIZONTAL path now gets a face that joins** (#35). A
  measure whose Latin outweighs its vertical script lays out horizontally — #4's
  mechanism — and that path emits no `vertext-mongolian` span, which is the class
  the stylesheet hangs the Mongolian `font-family` on. So bichig inside an
  English sentence was rendering in whatever face the browser fell back to.

  Measured before it was written and again after, with the lever
  `browser-golden.py` already uses (`init`/`medi`/`fina` off, compare ink —
  forced with `!important`, because `.vertext-mongolian` declares its own
  `font-feature-settings` and wins on specificity otherwise):

  | | joining off |
  |---|---|
  | vertical run | changes — a joining face is applied |
  | horizontal line, before | **identical** — nothing was joining it |
  | horizontal line, after | changes |

  The fix marks each run on that path with `vertext-mongolian-inline`, a class
  carrying the face and nothing else: reusing `.vertext-mongolian` would also
  bring `writing-mode: vertical-lr` and stand the run upright inside a line of
  English, trading a font defect for a layout one. U+202F stays inside the run
  for the reason it stays inside `Slot::MongolianRun`. Code blocks keep their
  monospace face deliberately.

  `delivery-golden.py` now asserts on that path too — the marked runs must be
  exactly the line's runs, in order — shown red by removing the marking: `want
  ['ᠡᠨᠡ','ᠮᠢᠨᠦ','ᠡᠵᠢ'] got []`. Four unit tests cover the markup, the joint, the
  escaping and the code exemption.

  Found because #33 pinned the horizontal path's existence and #34 asked what it
  looks like; the answer was a defect, not a test gap. **What is still missing is
  the image evidence** — see Not sealed.
- **The filter half of the chain runs, and CI says so** (#30). Every gate above
  starts at the binary — they hand it text on stdin. A real document goes
  pandoc → `vertext.lua` → the PUA wire protocol → the binary, and that first
  half had never been executed by anything that can fail. It is also the half
  that moves: #25 found the theme's copy a whole commit behind, and the
  assertion that would have caught it needed `quarto render`.

  `tools/filter-golden.py` runs the real filter under plain pandoc.
  `tools/quarto-shim.lua` supplies the three `quarto.*` functions the filter
  calls — `doc.add_html_dependency`, `doc.is_format`, `log.warning` — and
  nothing else, then `dofile`s the filter unmodified. That is the route a reviewer
  took by hand for the U+202F crossing recorded above; this makes it a gate
  rather than a memory. 160 corpus runs cross the whole chain as one span each
  and shape as the golden recorded, every block kind the wire encodes comes back
  as itself (heading at its level, table with cells, both list kinds, code), and
  **stderr must be empty**: the filter's own fallback warns and then ships plain
  horizontal text, which looks like a clean render to everything else.

  Shown red twice. `--prove` takes the binary off PATH — the accident this gate
  exists for — and the chain falls back to plain text with 0 spans, which the
  gate reports. And an off-by-one in the filter's `MODE_HEADING_BASE`, the same
  class as #17's `RESERVED_END`: `cargo test` 59 green, shaping 172 green,
  delivery 168 green, browser 168 green, **this gate red**, because headings
  stopped arriving as headings.

  pandoc is Debian's 2.17 rather than Quarto's 3.x. Both were run against these
  fixtures and the HTML came back byte-identical, so the ~5s apt package is
  bought instead of a 33MiB tarball; pin a 3.x the way the browser is pinned if
  they ever diverge. The theme's vendored copy is not run separately — the step
  above proves the two are byte-identical, so running one runs both.

- **The theme's vendored filter is byte-identical to its source, and CI says so**
  (#25). `extensions/vertext-theme/_extensions/vertext/` carries its own copy of
  the content extension because Quarto requires an extension that uses another
  to embed it, and the two had drifted twice: once by a whole commit, and again
  by comments edited in the copy rather than refreshed from the source, which
  left it describing the old 8-codepoint block four lines from the constant that
  says 13. Refreshed with `cp -R`, which is the only way it should ever change.

  The assertion already existed, in `examples/test-extension.sh`, and had never
  once executed: that script needs `quarto render` and no runner here has
  Quarto, so the copies sat unequal with every gate green. The comparison needs
  nothing but `diff`, so it is now its own CI step. Shown red by appending one
  line to the copy, green again after the refresh.

- **issue #4 is closed, and so is the U+202F debt it carried.** `3df71a8` let
  the measure say which script owns the open word. Both orders of the
  transliteration pair now lay out horizontal — checked again on `35aab87`
  through the release binary, not only in the unit test.
  The invariant that made it worth fixing is pinned rather than described:
  `the_measure_counts_the_slots_the_layout_produces` walks 21 shapes and
  asserts the measure's slot count equals `layout_text`'s for each. Three of
  them carry U+202F, including `ᠢᠢ<U+202F>is written` — the exact shape the
  2026-08-29 decision below left standing as debt. It is discharged.

- **No strip ends in a blank column any more.** `35aab87`. The blank column
  fires on a paragraph break the author typed, which is what it was always for;
  it no longer fires on the newline that ends the file, which every file has.
  Three tests, shown red against the old condition.

- **The column budget's theme hook is live in both modes, and tested.**
  `examples/test-column-budget.js`, run by CI. `page_style()` never declared
  `--vertext-column-height` at all, so `--vertext-column-theme-height` — the
  documented way a theme states its strip depth — went into a variable no rule
  read, and vertext.css fell through to its own fallback without saying so.
  Two people hit that separately before it was found. Both modes now declare
  it on `body` and route it through the hook, with a fallback each, **in both
  copies of the filter** — the gate reads the engine's and the theme's vendored
  one, because the first cut of the fix went into the engine's alone. Shown red
  three ways: page mode's declaration removed (the shipped state), document
  mode's hook bypassed rather than merely absent, and the theme copy's
  declaration removed while the engine's stands.

  The test was itself wrong first, and the way it was wrong is the reason to
  say so here: both stylesheets explain this variable in a comment that writes
  `body { --vertext-column-height: ... }` as an example, and the first draft
  matched that sentence instead of the code. It reported the hook present on a
  stylesheet stripped of it. Comments are removed before anything is read now.

- **The runner is a container, and the whole job has been run inside
  it.** Its label maps to a docker image, so a job sees
  that image's toolchain — cargo 1.98, node 18, python3.11 — and not the
  machine's. `ci.yml`'s header asserted the opposite ("there is no container")
  from the day it was written, and the first step written to its word went red:
  runs 15 and 16 (tasks 70, 71) failed on `a38f3bc` and `7bf49cc`, because
  Debian splits `venv` and `pip` out of `python3` into `python3-venv` and the
  image does not carry it. Every one of the five steps has now been executed
  against the CI image on this machine, in order, and the shaping step
  installs what it is missing before using it. The header says what the runner
  is.

  The failure is worth keeping in view: the belief was three weeks old, written
  in a comment nobody had reason to doubt, and it cost two red runs to find —
  which is the same shape as the dead theme hook and the blank column above.
  None of the three was a hard bug. All three were something true that stopped
  being true with nothing watching.

- **The repository no longer commits its own generated artifacts** (#15).
  Sixteen files left the index: `examples/_extensions/vertext/` (three) and the
  `quarto render` output (`examples/quarto-demo.html` plus twelve under
  `examples/quarto-demo_files/libs/`, ~850KB of it minified third-party
  bootstrap, popper, tippy, clipboard and anchor carrying no licence or
  attribution). Three things were checked before they went, not after:
  the committed filter was blob `9938d18b` against a source at `0c24c158`, and
  `9938d18b` is the same revision a downstream documentation site vendored — the drift was real
  and was the known-bad one; `diff -rq` puts it in `vertext.lua` alone, with
  `_extension.yml` and `vertext.css` identical; and nothing in the repository
  reads either path — the one hit for `_extensions` in a test is
  `examples/test-column-budget.js` reading `extensions/vertext-theme/`'s
  vendored copy, which is a different, legitimately committed file.

  `.gitignore` had named `/examples/_extensions/` since 2026-08-22 and it never
  took effect: git applies the file to untracked paths only, and `git
  check-ignore` answers for a tracked path as though the rule were absent, so
  the one command anyone would run to test the rule reported it working. An
  ignore rule added after the fact needs `git rm --cached` in the same commit.

- **Romanization with `ɣ`/`γ`, and Cyrillic, stay whole words** (#42). Found by
  a reader, not a gate: `(mongɣol-un)` in a vertical line came out as `(mong`,
  an upright `ɣ` and `ol-un`, because the Latin-word class stopped at U+024F and
  IPA `ɣ` is U+0263. The same rule laid `Монгол` out one upright letter per
  slot. The class now also takes letters (not punctuation) from IPA, Greek,
  Cyrillic, the phonetic and the later Latin extensions. `cargo test --workspace`
  65 green; the two new tests fail on the old rule; delivery, browser and
  column-budget gates green. The lessons romanize with `G`, which is why no
  gate ever saw it.

- **A reader of the script has read the pages** (#7, layer 3), 2026-09-12, the
  reader the issue names, in a browser over the network rather than a
  screenshot. Read: lesson 6 of the lessons (built with vertext 0.2.0 and the
  golden's pinned font, U+180E in 26 places) — "looks good"; and the U+202F
  constructed lines — the bare run, the joint in brackets and the joint on the
  horizontal path read as written. The fourth, the joint in a sentence, was
  reported wrong, and the fault was beside the bichig rather than in it: the
  romanization `(mongɣol-un)` split around its `ɣ`, which is #42. The comparison
  columns with init/medi/fina switched off read as isolated letters, which is
  what they are for.

  Layers 1a, 1b and 2 said the font joins, the engine hands it whole words and
  a browser applies the joining. This is the one that says the result is
  writing, and it found a defect none of the three could see.

- **0.2.0 is on crates.io** (#9, step 1). `cargo publish --workspace` from
  `a10ff22`, tagged `v0.2.0`; crates.io lists all three crates at 0.2.0,
  uploaded 2026-09-13 02:26 UTC, each package 6 files. `cargo install
  vertext-cli --version 0.2.0 --locked` from crates.io into an empty root prints
  `vertext 0.2.0`, which the filter's `^vertext%s+(%d+%.%d+)` reads as `0.2`, its
  `WIRE_VERSION`.

  The first real publish failed verification with `E0603: function
  is_mongolian is private`, although the tree was right. A dry-run from before
  the horizontal-path MR (#36) made that function public had left a
  `vertext-core 0.2.0` build in `target/debug`, and cargo keys a
  registry crate's build by name and version, not by content, so it checked the
  new `vertext-html` against the old core. Deleting that unit fixed it. Before
  publishing a version that was dry-run on an older tree, remove
  `target/package` and the `vertext-core-*` units it built, or `cargo clean`.

- **`quarto add` installs the filter from a release zip, and real Quarto
  renders with it** (#9). `tools/quarto-archive.py` builds
  `vertext-quarto-0.2.0.zip` (`_extensions/vertext/`, three files, sha256
  `877e7e26…`, byte-identical across builds) from `extensions/vertext`, and CI
  builds it on every run. Quarto 1.10.18's Linux release, unpacked outside the
  tree: `quarto add http://127.0.0.1:…/vertext-quarto-0.2.0.zip --no-prompt`
  installs three files byte-identical to the source; `quarto render` of a page
  with Han and `ᠮᠣᠩᠭᠣᠯ<U+202F>ᠤᠨ ᠨᠣᠮ᠃`, with the binary from `cargo install
  vertext-cli --version 0.2.0` first on PATH, gives 8 upright slots and 2
  Mongolian spans, the joint inside the first, and no warning. The same render
  with a stub answering `vertext 0.1.0` prints the refusal and emits no spans.

  The public `v0.2.0` release now carries the zip (sha256 as above, release
  tag at `a10ff22`), and the README's command was run as written:
  `quarto add https://github.com/bayanasar/vertext/releases/download/v0.2.0/vertext-quarto-0.2.0.zip`
  installs three files identical to `v0.2.0:extensions/vertext`, and the render
  above repeats with the joint in one span.

  The format follows Quarto's installer source, not a guess: a URL that is not
  a GitHub repository or archive is saved as `extension.zip` whatever it is, and
  the name chooses the unpacker, so a tarball there fails; and `_extensions/`
  at the archive root is used as is.

- **A column is a declared number of characters, capped by the space there
  is** (#26). Both mode stylesheets budget
  `min(calc(var(--vertext-column-chars, 34) * 18px), <space>)`, the space being
  the theme hook or the mode's own fallback, and `vertext-column-chars:` in the
  YAML sets the count. Rendered with Quarto 1.10.18 and measured in headless
  Chrome, against the same documents on `main`:

  | document | window | `main` | now |
  |---|---|---|---|
  | page mode, nothing declared | 1280×2000 | 612px | 612px |
  | page mode, nothing declared | 1280×500 | 612px, bottom at 638 | 449px |
  | document mode, nothing declared | 1280×2000 | 1796px | 612px |
  | document mode, nothing declared | 1280×500 | 296px | 296px |
  | page mode, `vertext-column-chars: 20` | both | — | 360px |
  | a fenced strip on an ordinary page, 20 | both | — | 360px |
  | page mode, `vertext-column-chars: abc` | both | — | default, with a warning |

  `tools/measure-column-budget.py --cjk-font …` reports 612px and 34
  characters, 18.0px each, in both modes wherever the window has room.
  `examples/test-column-budget.js` now also requires the count, the cap, one
  default and one cell size across both modes and both filter copies, and that
  the cell is the upright glyph size; shown red by restoring the old
  document-mode declaration, and by setting the upright size to 20px.

  **A correction to what was recorded before.** The first measurement for this
  issue said `34em` holds 29 characters because a cell is ~21.2px. That was the
  measuring machine, not the page: it has no CJK font, and Chrome's tofu box
  advances 21px where the 18px cell does. With a CJK font loaded the same column
  holds 34. Every character count recorded for #26 before this was low by about
  a sixth, and the measuring tool now refuses to report when its probe does not
  advance by the cell.

- **Every slot maps back to its source, and a caret moves both ways** (#12).
  `vertext_core::source_map` walks a layout over the text it came from and
  records each slot's column, position, byte range and grapheme boundaries;
  `SourceMap::caret` and `SourceMap::offset` convert between a source offset
  and `(column, slot, grapheme)`. `cargo test -p vertext-core`: on 20 texts
  covering CRLF and blank lines, U+202F joints and trailing separators, U+180E,
  a variation selector, ZWJ emoji, combining marks, buffered connectors, split
  long words and IPA/Cyrillic words, every slot's range holds exactly its text,
  the uncovered bytes are exactly the line breaks, and every grapheme boundary
  goes to a distinct caret and back. A Mongolian run of 9 graphemes is one slot
  with 9 caret positions inside it. The only character layout adds, the hyphen
  that splits a long word, is flagged and has no bytes. A layout that changes a
  tab into a space fails both property tests, and a layout of a different text
  is refused. `cargo build -p vertext-core --target wasm32-unknown-unknown`
  builds.

- **The browser build renders the CLI's bytes, and a caret uses the source
  map** (#13, #12). `vertext-wasm` exports `render_document` and the source map
  through a C ABI with no imports (129KB release). `node tools/wasm-parity.mjs`:
  895 renders — the 160 corpus runs, the 13 lines, and wire-protocol, CRLF, code
  and escaping inputs, under 5 flag sets — equal to `target/release/vertext`
  byte for byte, and on the 353 mapped strips one span per slot with 3239 carets
  converting to offsets and back. Red when the glue sends the page flag as the
  wrong bit, and when the wasm ignores it. `python3 tools/wasm-caret.py`: in
  headless Chrome, `examples/wasm/caret.html` clicks each of 35 graphemes
  through `caretRangeFromPoint` and the textarea caret lands on that character,
  including each letter inside a 9-grapheme Mongolian run; 23 caret moves outline
  their slot. Red when the grapheme index is fixed at 0: every click inside the
  run lands at its start. Both run in CI. The caret check waits for the page to
  POST its result rather than dumping the DOM after a virtual-time budget,
  which did not wait for the font and reported nothing in 3 of 12 runs (#47);
  15 of 15 green since.

- **The module and its glue refuse each other across releases, and ship as one
  archive** (#46). `vertext_version` exports the crate version; the glue's
  `load()` throws `VersionMismatch` unless its wire version is the glue's
  (MAJOR.MINOR for a release, the whole version for a pre-release), so a patch
  release may not change an export or the source
  map's meaning. `tools/wasm-caret.py` loads the page three more times — glue
  changed by one digit, the version inside the `.wasm` changed by one digit,
  the export renamed away — and each is refused, naming both sides. Red
  with the check disabled (all three render), and with only the missing-export
  branch removed (the refusal is a `TypeError`, not the versions).
  `tools/wasm-archive.py` builds `vertext-wasm-<version>.zip` (`vertext.mjs`,
  `vertext.wasm`) in CI on every run, refusing when the version declarations
  disagree (shown with the glue at `0.3`), when the module does not
  load through the glue, or when it carries a build-machine path. The last is
  real: a release `.wasm` keeps panic locations, and dependency paths sit under
  `$CARGO_HOME` — a home directory in a published file. Built with the prefixes
  remapped, the archive has the same sha256 from two checkout paths; without
  the remap it is refused.

- **The upright cell is declared once** (#48). `--vertext-cell: 18px` on
  `:root` in `vertext.css` is the glyph size and the unit the column budget
  counts in; the stylesheet's 10 restatements now read it, and the filter's 2
  budgets read it with an 18px fallback for a page without the stylesheet.
  `examples/test-column-budget.js` requires the fallback to equal the
  declaration and no other px equal to the cell in the stylesheet or filter;
  red for a restated `18px` in `.vertext-corner`, for a declaration changed to
  20px, and for one fallback changed to 20px. Real render, Chrome with Noto
  Sans SC: `tools/measure-column-budget.py` gives the same table as `main` on
  4 windows × 2 modes, and the 4 measurement pages screenshot byte-identical
  to `main`'s. Declared at 20px, both modes give 680px columns holding 34
  characters at 20px each. The tool now reads the cell from the page.

- **A document mode page opens at its first column in either progression**
  (#52). The content region took `vertical-rl` whatever the document declared,
  so a Mongolian (`vertical-lr`) document opened at its end: measured through
  the real filter, the first column at x=-100 in a 900px window and the last in
  view. The region now follows the progression, as page mode already did.
  `tools/progression-scroll.py`, in CI: one overflowing document per
  progression through pandoc, the filter and the binary, in headless Chrome;
  the first column must be in the viewport on load. Red with the region written
  back to `vertical-rl`: the `lr` document's first column at x=-2359.

- **Conformance to CLReq and MLReq is written down** (#10).
  `docs/CONFORMANCE.md` classifies every section; the measurements behind its
  line-length and line-gap rows, taken in headless Chrome with Noto Sans SC:
  34 declared characters give a 612px column, 18.0px per character, so the
  setting is solid; in a 1280×713 viewport (`--window-size=1280,800`) the
  document-mode column is capped at 521px (713 − 12rem), which is not a whole
  number of 18px cells; and the lines of one wrapped paragraph sit 24.2px
  apart, a 6.2px gap, 34% of the 18px frame, against CLReq's usual 50–100%.
  The last is not in CI. Both have since been met, and a gate measures them:
  see "The page keeps CLReq's geometry".

- **Main no longer claims a released version** (#55). From `v0.2.0` until
  this change main still said 0.2.0, so a half built from a checkout and a half
  from the release passed each other's handshake. Main now says `0.3.0-dev`,
  and a pre-release speaks its whole version (`tools/versions.py` states the
  rule; the filter and the glue apply it). Run through pandoc 3.9 and the shim:
  the `v0.2.0` release's filter against this binary, `vertext 0.3.0-dev`, warns
  "the filter speaks wire version 0.2 and the binary on PATH speaks 0.3" and
  emits no spans; this filter against a binary built at `v0.2.0` warns "the
  filter is 0.3.0-dev (wire version 0.3.0-dev) and the binary on PATH is 0.2.0
  (wire version 0.2)" and emits no spans. `tools/filter-golden.py` adds a stub
  reporting the release this pre-release is heading for (`vertext 0.3.0`):
  refused, and accepted once the pre-release branch is removed from the rule.
  `tools/wasm-parity.mjs` checks the glue's rule on four pairs; red with the
  same branch removed. The `version` gate: the four declarations are one
  string, and a version an existing tag names is built only at that tag. Red
  with all four set back to `0.2.0` (tagged `v0.2.0`, HEAD elsewhere), and with
  only the glue left at `0.3.0-dev`; both archives refuse the first case too.

  Review then found two holes, both closed. The rule had three
  implementations and no shared cases: Python's `wire()` had no caller or
  test, and nothing reached the filter's release branch. The pairs are now
  data, `tools/wire-pairs.json` (8 pairs), and each implementation is held to
  all of them: `version-gate.py` for Python, `wasm-parity.mjs` for the glue,
  and `filter-golden.py` for the filter, running a copy whose only change is
  its `VERSION` against a stub that reports the other side. Red with a
  release's wire changed to MAJOR.MINOR.PATCH, in the filter and in the glue
  separately: each gate names `0.3.0`/`0.3.1` both ways, and the old
  `filter-golden.py` stays green through the filter's cut. And the gate only
  stopped a version EQUAL to a tag, so an untagged `0.2.1` would have passed
  and paired with `v0.2.0`. Off a tag it now refuses any version whose wire a
  tag already speaks: red with all four at `0.2.1` and at `0.2.0`, green at
  `0.3.0` (no tag speaks 0.3 yet) and `0.3.0-dev`.

  That green at `0.3.0` was the last hole: between setting a new minor and
  cutting its tag, every commit that lands builds halves claiming the release.
  Off a tag the gate now refuses every release version, so a release commit
  is red until its review approves and its tag is pushed onto it; the tag
  push runs CI on that commit again (it did for `v0.2.0`), and main then
  fast-forwards to it. A tag pushed before the approval would have to move if
  the review asked for a change, and a moved public tag is two releases under
  one name; docs/ARCHITECTURE.md gives the order. The rule's 7 cases run in the gate itself
  (`RELEASE_CASES` in `tools/version-gate.py`), so the cases are red whatever
  version main carries: with the release branch removed, the gate fails on
  exactly the untagged `0.3.0`. In a scratch clone with all four declarations
  set: `0.3.0` untagged red, `0.3.0` with `v0.3.0` on HEAD green, `0.3.1`
  untagged red.

- **The lesson site builds from the 0.2.0 release** (#9, step 2). Merged in
  that site's repository: `build.py` pins `VERTEXT_VERSION = "0.2.0"`, and its
  fetch tool installs the binary from crates.io and the filter from the
  release zip, checked against a pinned sha256. On its merge request its 13
  pages were byte-identical to the build from the 0.2.0 source, and a tampered
  zip and a 0.1 binary were both refused. It no longer reads a sibling checkout.

- **A native host gets the slots the page draws** (#62, #63, #64). The
  backend of chaji, the Flutter theme: `crates/vertext-ffi` hands each slot's
  kind, text and source range over a C ABI, and `bindings/dart` binds it, with
  a build hook that compiles the library, so a consumer places no file by
  hand. The strip and the kinds come from `vertext-html` itself
  (`strip_layout`, `slot_kind`), shared with the wasm host and the renderer.
  `cargo test -p vertext-ffi` 8 green, including the slots against the spans
  `render_document` emits; `dart test` 7 green; an empty project outside the
  repository depending on the binding by path builds and lays text out. The
  CI gate `dart-parity` (`bindings/dart/tool/parity.dart`) lays out 178
  inputs, the shaping golden's corpus plus edge cases, under 3 flag sets
  through the binding and through the release CLI: 530 vertical layouts give
  the page's 1693 slots in order, each slot's UTF-16 range is its own text,
  and the 4 horizontal ones have no column on the page either. Green in CI on
  `eaf11c5`, where the image keeps rustup outside $HOME, so the hook found the
  toolchain from PATH alone. Shown red three ways: U+180E dropped in the Dart
  decoding, 222 findings with `cargo test` all green; a code point above
  U+FFFF counted as one UTF-16 unit, caught on `𠀋` by the range check; U+180E
  dropped where the slot's text is taken, red here and in the crate's own
  tests. (Dropped in the JSON writing instead, the crate's tests stayed
  green, since none of them read the JSON back; see below.)
  The binding refuses a library from another release, naming both versions
  (shown with the binding set to `0.2.0`), and its wire rule is held to
  `tools/wire-pairs.json`.

  **The binding gives the page's columns, not only its slots** (#82). The
  gate compared one flattened run of slots, so a blank column on one side
  and not the other compared equal, and its own input `第一行\r\n\r\n第三行\n\n`
  gave 3 columns through the binding and 4 on the page. `strip_layout` cut
  every trailing line break, where the page drops only the file's last one
  and draws one blank column for any before it; and it refused every
  private-use character as a mode marker, where the page reads only the
  protocol's markers, and none in code (`山川\u{E0A0}字` and the table
  separator U+E009 outside a table are text on the page). It now follows the
  page on both, and the gate compares column by column, with blank lines at
  the end and private-use characters added to its inputs: 184 inputs under 3
  flag sets and 2 more in code, 550 vertical layouts giving the page's 565
  columns and 1769 slots. With the old `strip_layout` the gate is red on 17
  cases: 9 blank columns at the end, which the flattened comparison passed on
  the same inputs, and 8 private-use inputs, which the old gate fails as well
  (the binding said horizontal where the page has columns), so it is the new
  inputs that find those.
  `vertext-html` has a test of its own for the column counts.

  **The C boundary does not unwind.** A panic inside `vertext_layout` would
  have aborted the host process; it now returns null with length 0, as input
  that is not UTF-8 does, and the Dart binding throws. Where a panic aborts
  there is nothing to catch, so the crate refuses to compile under
  `panic = "abort"` (shown with `-C panic=abort`).

  **The crate's tests read the JSON back.** They compare the JSON the export
  returns, parsed with `serde_json`, with the page's spans column by column,
  so U+180E dropped in the JSON writing is red there now.

  **The build hook rebuilds when a source changes, and only then.** It listed
  the crates' directories as dependencies, without the trailing slash that
  marks a directory, so the hook runner took each for a missing file and
  reported "File modified during build" on every run, and a directory's hash
  covers only the names in it, so an edit inside `src/` would not have
  rebuilt. It now lists the manifests and every source file from the depfile
  cargo writes beside the library: two runs in a row print nothing, and an
  edit to a core source rebuilds the library. For the toolchain it uses
  `RUSTUP_HOME` and `CARGO_HOME` as given when a hook runner passes them, and
  infers them only when the cargo on PATH has a `rustup` beside it, so a
  distribution's cargo is not handed `CARGO_HOME=/usr`.

  **CI pins the Dart toolchain and the binding's dependencies.** It checks the
  Dart SDK against the archive's published sha256 (checked against a download
  of the zip) and its version when the cache serves it, and resolves the
  binding from a committed `pubspec.lock` with `--enforce-lockfile`. The cache
  key carries the checksum as well as the version: the old key was first
  written by a download nobody checked, and restoring it skipped the check.
  The step says which happened in its status, as a note the reporter now adds
  to a gate's description, since this instance serves no log through the API:
  the first run under the new key, in the scratch repository of the #88 entry
  below, reads `downloaded, sha256sum -c: /tmp/dart.zip: OK`. A mismatch
  writes its note before the step fails, since that is the case a reviewer
  needs it for.

- **The page keeps CLReq's geometry** (#71, #72, #73, #74, #75, #77). `tools/page-geometry.py`,
  CI gate `page-geometry`: documents through pandoc, the real filter and the
  binary, in headless Chrome 152 with Noto Sans SC pinned by tag and sha256.
  A short window ends a column on a whole cell: 504px (28 cells) in document
  mode at 900x700 and 450px (25) in page mode at 900x500, where the space is
  508px and 452px; red with the rounding's `@supports` made unsatisfiable.
  The lines of a paragraph sit 27.0px apart, a 50% gap of the 18px frame,
  where they sat 24.0px apart (33%) before. Setting the line height alone gave
  32.5px: every slot is centred with `vertical-align: middle`, half an
  x-height off the column's own baseline, and the column's strut added that
  to every line. The slots now carry the pitch and the strut is zero. The
  browser gates (`browser-golden`, `progression-scroll`, `wasm-caret`) stay
  green, and a mixed page screenshotted before and after differs only in the
  spacing of its lines.

  **A line of Latin or bichig alone is a pitch too** (#83). With the strut at
  zero, only the slots that carry the pitch as a line height held it; the Latin and
  Mongolian slots are boxes, and a line of nothing but bichig measured 18.0px
  from the next, its runs almost touching. The Mongolian run now takes the
  pitch as its line height and a Latin word is at least a pitch wide, so
  `page-geometry` measures 8 lines of bichig alone (`vertical-lr`, Noto Sans
  Mongolian) and 6 lines around two of short Latin words alone at 27.0px; red
  before at 18.0px. A paragraph mixing Han, bichig and Latin words up to
  `internationally` keeps its line pitches to the tenth of a pixel in both
  progressions (87.0 and 72.9px, set by the long words), so a mixed page does
  not move. A space is a fixed 1em box, so a line of nothing but spaces is
  still 1em wide; it takes a line's worth of spaces in a row.

  The line-edge paragraphs (#75, #77) put a mark exactly at the end of a line,
  which holds only for the column length they were built for. They were built
  for 28 cells and never checked it: on a host whose 900x700 window gives
  360px (20 cells), every one passed without asking anything, and kept passing
  with `line-break: anywhere`. The gate now measures the column first, builds
  the paragraphs for it, and fails if the column is another length; with that,
  `line-break: anywhere` is red on all 16 marks. `punctuation-ink` now also
  asks the page which of its faces loaded, since ink alone cannot tell a
  pinned face from an installed one: red with Noto Sans TC emptied.

  **The pause and stop marks never turn, and sit where the face puts them**
  (#73). `tools/punctuation-ink.py`, CI gate `punctuation-ink`: `口<mark>口`
  for each of `、，。．；：！？`, as the binary renders it, at a 96px cell,
  screenshotted twice, once with the mark hidden, so the difference is the
  mark's ink alone. Measured before changing anything: Noto Sans SC's vertical
  forms already place the short marks at (0.80, 0.19) of the frame, the
  Mainland corner, and `；：！？` to the right; Noto Sans TC's centre all of
  them. The stylesheet's `translate(.32em, -.34em)` then moved them again,
  to (0.93, -0.15) in SC, past the top of the frame, and to (0.82, 0.17) in TC,
  the Mainland corner on Taiwan text. The translate is gone and the colon is a
  pause mark in the core. Green in 5 language settings (no `lang` and `zh-CN`
  on SC faces, `zh-TW`, `zh-HK`, `zh-Hant` on TC); red on 18 with the translate
  put back, on 5 with the marks rotated, and `the_punctuation_contract` red
  with the colon reclassified as turning. Two things measured and not gated:
  Noto Sans CJK SC under `zh-TW` centres `！？` but not `、，。．；：`, a gap in
  that face's `locl`; and turning `vert` off to force the centre makes Chrome
  draw the vertical presentation forms, which sit in the corner regardless.

  **Question and exclamation marks used together share a cell** (#74). The
  core pairs `？！`, `！？`, `？？` and `！！`, and their halfwidth forms, into
  one slot, `combine`, and the page sets it with `text-combine-upright: all`;
  three marks are a pair and a single, so they take two cells as GB/T 15834
  asks. Prose only, and a run of halfwidth marks after a Latin word, spaced
  or not, stays apart: inline code in a paragraph reaches the layout as prose
  (`x!!`, `x!!!`, `a ?? b`), as does a Latin sentence (`Really?!`); a pair
  with a fullwidth mark in it pairs anywhere (the core test was red on its
  Kotlin and JS sentence before the guard). The guard reads where the run
  starts, so `x!!!` is three marks, not a mark and a pair, and a word of
  digits and signs is not Latin to it, so `共100?!` and `增长5%?!` pair as the
  Chinese sentences they are (both red under the first guard, which looked
  only at the slot before each mark and counted any word and any space).
  Looking back it passes over ASCII punctuation as well as spaces, so
  `getValue()!!`, `C++!!` and `"s"!!` stay apart (red before: the `)`, `+`
  or `"` stopped it), and it counts a Mongolian word with a Latin one: GB/T
  15834 rules Chinese, MLReq gives Mongolian no pairing, and `ᠮᠣᠩᠭᠣᠯ ?!` had
  begun to pair once spaces were passed over. In the `page-geometry` gate each of 4
  pairs (one of them `?!`) is one 18px cell along the line; red at 36px with
  the property removed, and the core test red with the pairing pass skipped. The new kind reaches the Dart binding, and `dart-parity` holds it
  to the page's class (179 inputs, 1726 slots).

  **A number keeps its sign and unit** (#75). Measured before changing
  anything: each paragraph left the end of its first line room for `50` and
  not `%` (and so on for `30℃`, `¥100`, `-5`), and Chrome split all four
  across lines, because the number and the sign were two boxes. The core now
  joins a sign or unit to the number's own slot (CLReq 6.1.2.2's list, and the
  currency symbols either side). The same four cases in `page-geometry` now
  keep each pair on one line. A sign with a word on its other side joins
  neither (`30°C`, `US$100`, `5−3`): joined, it set two Latin slots side by
  side, which the slot census behind the horizontal decision counts as two
  words and the layout as one. Six such inputs broke that invariant while its
  test stayed green, because the test had none of them; with them added it was
  red on all six and on `1990－2000年`, whose fullwidth hyphen-minus was read
  as the sign of `2000`. It is a range mark and keeps its vertical form.

  **No closing mark starts a line, no opening mark ends one** (#77). Found in
  a screenshot taken for #73: `。` at the top of a column. Each paragraph in
  `page-geometry` fills a line and puts one mark where the next begins (or an
  opening mark in the last cell): with the pause marks and brackets as
  `inline-block`, 10 of `、，。．；：！？）」』》` began a line and all 4 of `（「『《`
  ended one; only `！？`, already plain inline, held. An atomic inline box may
  break on either side, so the browser's rules never saw those characters. As
  plain inline text, all 16 hold beside Han characters. Beside a Latin, digit
  or Mongolian slot they did not until #85 (below). Screenshots before and after: the brackets
  keep their vertical forms and the arrows still turn, and a two-em dash that
  was split across two lines now moves whole.

- **Every upright CJK block counts as CJK** (#68). Found through the Dart
  binding: `𠀋` (extension B) came back `neutral`, because the core's CJK
  test stopped at U+9FFF. It now takes planes 2 and 3 whole (extensions B to J,
  the compatibility supplement and the small seal script), bopomofo, the
  radicals, the description characters, the strokes, hangul jamo and the kana
  supplements from kana extension B on, each checked against
  `VerticalOrientation.txt` from Unicode 18.0: all 171,898 code points `U` or
  `Tu` but U+30A0 and U+30FC in the kana block, which are `Tr` and stand up
  only through the font's `vert`; the 4 plane-end noncharacters are left out. The page drew them the
  same either way (the two classes share a style); what changed is the vote.
  `佢哋𠵱家 use the new app`, written Cantonese, was 3 vertical slots against
  4 Latin words and went horizontal; it is 4 against 4 now and stays vertical.
  Both new tests red with the old ranges.

- **Han, Latin and digits are centred on the Mongolian stem** (#80).
  `tools/script-centres.py`, CI gate `script-centres`: six lines mixing
  bichig with Han, Latin and digits, both progressions, the golden Mongolian
  face and Noto Sans SC, each script coloured apart and screenshotted. The
  stem is the centre of the band of columns with the most Mongolian ink.
  Measured first: at cells of 24, 48, 96 and 192px every Han and Latin centre
  sat 0.15 to 0.17 of a cell right of the stem, about 0.19 em of the run's
  own size. The run's box is centred on the face's content area (0.582 em
  above the baseline in this face) and the stem is drawn lower, about 0.39 em,
  which no metric reports. The run now moves by `--vertext-mongolian-stem-shift`
  (.19em): all lines within 0.04 of a cell at 18 to 192px, the gate's bound is
  0.05, and with the shift removed 7 checks are red. The other browser gates
  stay green, the caret clicks on bichig included.

  **The face the shift was measured in ships with it** (#86). The shift holds
  for Noto Sans Mongolian only, and the stylesheet used to name that face and
  ship nothing: a reader without it got a fallback face, 0.03 of a cell off
  the stem unshifted and 0.20 with the shift. The extension now carries the
  golden font file and its OFL licence beside `vertext.css` and loads it
  under a family of its own, the filter lists the file as a resource of its
  HTML dependency, and the release archive refuses a font that differs from
  `goldens/fonts/` by a byte. Rendered with Quarto 1.10.19, a standalone
  document and a website both put the font next to the stylesheet they link,
  and Chrome reports the face loaded in each. `script-centres` now sets every
  line from the shipped stylesheet and font alone, asks the page which faces
  loaded, and is red, naming the face, with the font file missing. The filter
  lists the licence as a resource as well, so a rendered document and a
  website carry `NotoSansMongolian-OFL.txt` beside the font, which
  `examples/test-extension.sh` checks in both (86 checks under Quarto
  1.10.19; the two licence checks red with the licence dropped from
  `resources`). The README's licence section names the font's OFL, and says
  what a site that copies `vertext.css` by hand must copy with it.

  The gate also checks more since review. Each line names the scripts it must
  show, so a script that stops drawing is red rather than skipped (red on 4
  lines with Latin made transparent). Digits are measured in both
  progressions, and every line's stem is compared with the centre of the
  line's box from the DOM, bichig alone in both progressions included: the
  box's centre lies 0.03 of a cell left of the stem at 48px and 0.04 at 24px.
  Both cells run in CI; at 24px the worst offset is 0.04.

  **The screenshot is the load that was checked.** `script-centres` and
  `punctuation-ink` asked a served copy of the page which faces loaded and
  took the screenshot from `file://`, a second load nobody asked about. Both
  now take it from the same local server, and each page stays black until its
  own load has every face it is set in, so a shot in another face has nothing
  to judge. With a face moved away while only the screenshot loads, both gates
  are red and say so; `punctuation-ink` before the change judged the fallback
  glyphs instead, red on all 24 cells of the missing face for where their ink
  sat, with no word of the face. Green on 6 runs of each gate in a row.
  Under the same Quarto, `examples/test-extension.sh`, which needs `quarto
  render` and so had never run on any runner here, passed all 82 of its
  checks.

- **The layout keeps every character in its place, whatever the input**
  (#89). Found in review with random input: `(a()` came out as `(a)` and
  `(`, and `(etc.)` as `(etc)` and `.`. A closing bracket that closes one
  the word opened joins the word at once, and it was appended ahead of the
  marks still waiting to learn whether letters follow. The page showed the
  brackets in an order nobody typed with every gate green, and the source
  map, which walks the slots over the text, panicked, so through the C
  export such text returned null and before that aborted the host. Waiting
  marks now go into the word first, and a bracket that closes one of them
  waits with them. `layout_keeps_every_character_in_its_place` lays out
  20,000 random strings of brackets, Latin, spaces, Han and bichig in prose
  and in code and has the source map accept each: red on the core of
  `97b300b` (on `-{a=(})}Zᠮ`, with the fixed cases taken out), green now,
  and clean on 1,000,000 inputs a mode over a wider alphabet. The FFI crate
  lays the same inputs out through the export and reads them back from the
  JSON (red, null, without the fix), and `dart-parity` has them: 188 inputs,
  558 vertical layouts, 573 columns, 1812 slots.

  **The census agrees with the layout on a doubled suffix separator** (#90).
  `ᠮᠣ`, U+202F twice, `ᠣ` was one vertical slot to `measure_slots` and two
  to the layout. The layout's reading stands: a separator joins a stem and a
  suffix only with bichig on both sides, which neither of two in a row has,
  so both are spaces and the letters after them open a run of their own. The
  census now ends the word at the second, so only the vote changes, and only
  for such text. A random test over bichig, both separators, a variation
  selector, Latin, digits, signs, marks and line breaks (50,000 inputs, each
  character escaped in the source) holds the two together: red on `97b300b`,
  green now, and clean on 1,000,000 inputs over a wider alphabet.

- **A release commit is reviewed with its evidence** (#88). The `version`
  gate was the first step and every step after it ran only on success, so on
  a release commit, red there by design until its tag is pushed, every other
  gate was skipped: the commit a review approved had run nothing else, and
  the first full run came after the tag, when a red would mean moving a
  published tag. Every step after `version` now runs whatever came before it,
  and the job still fails if any did. A release version that no tag names yet
  is the one refusal the release archives build through, named `+untagged`; a
  version whose tag is on another commit is refused with its own message.
  Rehearsed in a scratch repository that mirrors nowhere, from `4e71457` with
  these changes:
  - version `0.3.0`, untagged, with a core test made to fail: on the gates
    before the change, `version` red and all 19 gates after it skipped,
    `engine` included; after it, `version` and `engine` red and the other 18
    green, both archives built as `+untagged`.
  - the whole order, with a clean release commit: the push and pull request
    runs red on `version` alone; the tag pushed, and its run green throughout
    while `CI / tests (pull_request)` stayed red on the same commit; the pull
    request closed and reopened, and its new run green, `version` included,
    so a pull request run checks out the commit itself; then a fast-forward,
    and main's run green.
  `docs/ARCHITECTURE.md` gives the order, the approval condition and the
  repeated pull request run.

  The gate's status now says whether `version` only awaits its tag
  (`awaits its tag v0.3.1, nothing else`) or else names the first problem,
  since this instance serves no log through the API. The gate runs after a
  tag fetch that failed, and is red there with "no v* tags are visible"
  rather than skipped. Both archives take their names from one rule,
  `archive_suffix()`, whose cases state each outcome. In the same scratch
  repository: a clean release commit was red on `version` alone with that
  status; a broken release case and a wrong Dart checksum were each named in
  their gate's status; a failed tag fetch was red on `version`. No visible
  tag is then refused by `archive_suffix()` itself rather than by its caller,
  with a case for a release and one for a pre-release: with the refusal
  removed, both cases are red, where before a release commit whose tags did
  not arrive read as awaiting its tag and both archives came out
  `+untagged`.

- **Line-edge rules hold beside a Latin, digit or Mongolian slot** (#85).
  Those slots are boxes (`inline-block`), and a line may break on either side
  of a box, so a mark next to one escaped the rules that hold it beside Han
  characters. In prose the renderer now puts a box in one
  `vertext-nobreak` span, which does not wrap, with the closing and pause
  marks right after it and the opening marks right before it. The slots, their
  order and their text are unchanged; a slot span's parent is its column or
  that span. In code the marks are code, and nothing is grouped.
  `page-geometry` places 11 probes (`sayin，`, `sayin！？`, `50%。`, `2026」`,
  `ᠮᠣᠩᠭᠣᠯ》`, `（sayin）`, `「50%」`, `《ᠮᠣᠩᠭᠣᠯ》` and three more) at 1 to 8
  cells from a line end, 73 paragraphs, and copies each column through a
  selection: red in 15 places before, at least once for each probe (the 8
  cases of #85, the two Mongolian closing marks it saw hold at the distance
  it tried, and `sayin！？`), green after, and every column copies as written
  both times. A paired `？！` after Han held already; after a Latin word it
  began a line, and it is grouped as a closing mark. Two readers counted
  slots by position and changed with it: the wasm caret example found a slot
  as the column's n-th child, and `wasm-parity` counted every `vertext-`
  span. The example now counts slot spans and its text has a line that
  groups (with the old lookup the page threw before it reported);
  `wasm-parity` counts slot spans too (the old count was red on 8 strips of
  the golden corpus). `dart-parity` reads slot spans by kind and needed only
  the new input. Each probe must also reach a line edge at one of its
  distances, or the check fails; red for all 8 closing probes with their
  placements moved to 5 to 8 cells from the end. The renderer's tests fail
  if a run of opening marks is cut to one or a table cell is grouped.
  These probes are not the whole basic rule: connector marks, interpuncts,
  solidi and the quotation marks `〝〞〟` are left out of the group and can
  still reach the wrong end of a line beside a box, and four of them beside
  Han (#94, the next entry).

- **Connector marks, interpuncts and solidi do not begin a line** (#94).
  CLReq 6.1.1's basic rule keeps them off a line's start with the closing
  marks, and CLReq's tables list them: `～ - – —`, `· ・ ‧`, `/ ／`. The
  renderer holds each to the slot before it in a `vertext-nobreak` span,
  beside Han as beside a box, and adds `〞` and `〟` to the closing marks and
  `〝` to the opening ones. A lone `—` is a connector; two are a dash, which
  the basic rule lets begin a line, and they are left to the browser.
  `page-geometry` now places every mark of those tables at a line edge: 32
  that may not begin a line beside Han, 13 that may not end one, and 31
  probes beside a box at 233 placements (the vertical quotation marks and
  every bracket pair around `sayin`, `2000～2010`, and `sayin` before each
  connector, interpunct and solidus). Red in 18 places before: beside Han
  `～`, a lone `—`, `·` and `／` began a line (the browser holds `〜`, `-`,
  `–`, `・`, `‧` and `/` itself); beside a box all ten began one, `〞` and
  `〟` began one and `〝` ended one. Green after, and every column copies as
  written. A probe now also counts as reaching a line edge when the line
  breaks one slot before it: `“` and `”` hold to both sides, so the Han
  before `“sayin”` goes to the next line with it, and the stricter count
  called those two probes unreached although they held. The renderer test
  is red with Han left ungrouped, with `〞` or `〝` out of the sets, and with
  every `—` taken as a connector. The wasm and Dart parity inputs gain a
  line with each kind. CONFORMANCE 6.1.1 conforms again, now measured
  against the whole basic rule.

- **`~` and `－` do not begin a line either** (#97). The set above missed two
  connectors: the `~` CLReq's text on the connector mark gives beside `～`
  as Taiwan's second form, and the `－` this repository sets as a range mark
  between numbers (`1990－2000`). Both began a line beside Han, and beside a
  number or a word one cell from the line end. `joins()` now holds them too.
  `page-geometry` places them where the second line begins (34 marks) and
  adds `1990~2000`, `1990－2000` and `sayin~` beside a box (34 probes, 257
  placements): red in 5 places before (`~` and `－` beside Han, all three
  probes at 1 cell), green after, every column copying as written. The
  renderer test renders each of the 12 marks after a Han character and is
  red with any one of them taken out of `joins()`.

- **A run of one connector mark is held at its first mark only** (#100).
  Held whole, `好～～～` was one `vertext-nobreak` span as long as the run, and
  the renderer does not know the column's length, so a run longer than the
  column ran past its end. The fix let only the first mark of a run of one
  mark join (since #173 the first eight do), as a second `—` makes a dash. `page-geometry`'s `runs` case puts a
  run of each of the 12 marks, twice the column's length, between Han:
  before, 11 ran past the column's end, by 378px and `–` by 44px (a run of
  `—` is a dash and was never held); after, none, and every column copies
  as written. The browser breaks each run once it is not held, `·` and `・`
  included. The `~` and `-` runs are escaped in the Markdown: pandoc reads
  `~~` as strikeout and `--` as a dash, so written plain neither reaches
  the renderer. The renderer test renders `好` and three of each mark, red
  with the cap taken off any one of the 11; and `〝`, `〞` and `〟` around a
  box, red with any of the three out of its set. CONFORMANCE 6.1.1 is
  Partial again: a later mark of such a run may begin a line, which CLReq's
  rule does not allow.

- **0.3.0 is released** (#98). The review approved `1d060c2` on #99 with
  `version` its only red gate, reading `awaits its tag v0.3.0, nothing
  else`. `v0.3.0`, a lightweight tag like `v0.2.0`, was pushed on that
  commit and its run was green throughout; #99 was closed and reopened and
  its new run was green, `version` included; main was fast-forwarded to it.
  That is the order `docs/ARCHITECTURE.md` gives (#88), run on a release for
  the first time. The public mirror's main and `v0.3.0` are at `1d060c2`.
  `cargo publish --workspace` from a clean checkout of the tag put all three
  crates on crates.io at 0.3.0, 2026-10-27 02:09 UTC. Each `.crate`,
  downloaded back, names `1d060c2` in its `.cargo_vcs_info.json`, and
  `cargo install vertext-cli --version 0.3.0 --locked` into an empty root
  prints `vertext 0.3.0`. Both archives were built in a clean checkout of
  the tag, `vertext-quarto-0.3.0.zip` (sha256 `bb10bcf5…`) and
  `vertext-wasm-0.3.0.zip` (`6f5796f1…`), the same bytes as the `+untagged`
  pair the review built.

  `1bb6113` (`release: 0.3.0`) also declares 0.3.0 and is not the release.
  #100 was found in its review and fixed on top of it (Decisions), so the
  tag went to `1d060c2`. The release archives now refuse to build there
  (`already tagged v0.3.0 on another commit`), but a binary built from it
  with cargo prints `vertext 0.3.0`, which a 0.3 filter accepts, and holds a
  run of one connector mark whole. 0.3.0 is the tag or crates.io, never that
  commit.

- **A word space never begins a line** (#104). The space was an
  `inline-block` box, and a line may break before a box as well as after it:
  the browser broke before the space, which then began the next line and
  stood its first word half a cell down from the line's head. In prose the
  space is now text, `white-space: pre-wrap`, half a cell long (the entry on
  its face, below). The line breaks after it, and at a line's end it hangs
  past the column's end, taking none of the line; the strip does not scroll
  for it.
  Code keeps the box. `page-geometry` adds three cases: Chinese with
  romanized words; bichig in two paragraphs and in one with Han words; and
  bichig with doubled spaces, rendered by the binary itself as a wasm or Dart
  host passes them, since pandoc collapses them. Red in 7 places before, each
  a line beginning with a space; green after, with 4, 17 and 6 breaks at a
  space and every column copying as written. With `white-space: normal` the
  doubled spaces copy as single ones, and the third case is red. A paragraph
  with spaces may now break its lines in other places than before. The other
  browser gates are green: `browser-golden`, `progression-scroll`,
  `punctuation-ink`, `script-centres`, `wasm-parity`, `wasm-caret`.

- **A Mongolian paragraph is justified top and bottom at its spaces**
  (#105). MLReq 7.2's default for multi-line text, with 7.3.4's rule that a
  mixed line is stretched at its spaces and never between Han characters. A
  `vertical-lr` prose column, headings aside, is `text-align: justify` with
  `text-justify: inter-word`, which works because the spaces are text (the
  entry above). The `spaces-bichig` and `doubled-spaces` cases now also check
  that every line begins at the column's head, that every line but the last
  ends at its end within half a pixel, that a line's spaces are one width
  and no narrower than half a cell, that a Han character is one cell, that
  the last line's spaces are half a cell, and that some spaces grew. Red in
  25 places before: 23 lines ending 1.8 to 33.7px short, and no line
  stretched in either case. Green after: 23 lines justified, 18 of them
  stretched. Red without `inter-word`, with 28 Han characters taller than a
  cell; red with the last line justified too. CONFORMANCE MLReq 7.2
  records it, Partial for one browser's sake (#108, below).

- **A space is half a cell whatever face the page's body puts first**
  (#109). As text, a space takes its length from the face it is set in, and
  the page chose the face: a body whose stack puts a Latin face first, as
  Bootstrap's and Quarto's do, made the prose space 15px in Noto Sans, which
  has no vertical metrics, where Noto Sans SC made it 9px; and the gate set
  the body in Noto Sans SC alone. The space is now set in the Mongolian face
  the stylesheet ships, whose vertical advance for U+0020 is one em, less
  half an em of word spacing, so a page with a space loads that face.
  `page-geometry` runs the three space cases again with Noto Sans first in
  the body's stack, pinned like the CJK faces, and checks that every space
  of a line that is not justified, a paragraph's last line and every line
  of the Chinese case, is half a cell. With the stylesheet of `9ba13bd`, red
  in 18 places, every space 15px; green after. Setting the space at no size,
  with all of its half cell as word spacing, was tried and dropped: it
  measured half a cell in every stack, but the space then has no box across
  the line, and `wasm-caret` clicked 59 graphemes instead of 61.

- **A browser without `text-justify` leaves a paragraph with Han in it
  unjustified** (#108). `inter-word` is what keeps the Han of a mixed line
  unspaced, and per caniuse Safari, so every browser on iOS, does not apply
  it, nor did Chrome before 145; the review measured Chromium 141 spacing
  such Han from 18px to 24.1px. A column with any text the browser could
  space apart (an `upright`, `neutral`, `vform`, `corner` or `combine` slot)
  is now justified only under `@supports (text-justify: inter-word)`. A
  column of bichig, Latin words and numbers holds no text but its spaces,
  so a rule without `text-justify` justifies it in any browser that knows
  `:has()`. `page-geometry` adds `spaces-bichig-no-text-justify`: the bichig
  page, its stylesheet as such a browser reads it, every `@supports
  (text-justify: ...)` false and the property dropped. The two columns of
  bichig alone must be justified and the mixed one not, its Han one cell and
  its spaces half a cell. With the stylesheet of `2cfcbb2`, red in 35
  places: 28 Han taller than a cell and 7 lines stretched. Green after, with
  10 lines justified. Red without the `@supports`, in the same 35 places;
  red without the `:has()` rule, 10 lines short and none stretched.
  CONFORMANCE MLReq 7.2 is Partial again, and the summary MLReq 4/11/7/4.

- **A formula in vertical text is set by the page's math engine** (#111).
  The filter flattened a Math node to its text, so a formula reached the
  column as its TeX source, `\pi_\theta` and the like. Now only its place
  crosses the wire, U+E00D. The binary sets the place as one box,
  `vertext-math`, horizontal in the column like a Latin word and held to a
  closing mark after it. The filter puts the Math node back at each place,
  and pandoc writes it for whichever engine the document asks for. A display
  formula is a segment of its own, U+E00E, set as a horizontal block between
  the columns. Author text loses both codepoints with the rest of the
  reserved range; when the places that come back do not match the formulas
  sent, the block is left horizontal with a warning. `filter-golden` adds a
  page with formulas in its title, a paragraph, two display blocks, a
  heading, a list item, a table cell and an English paragraph, and a U+E00D
  typed by the author. With main's filter, red in 5 places: of 10 inline
  formulas only the table-of-contents anchor's came back, no display formula
  did, and the typed U+E00D stayed on the page. Green after under pandoc 3.9
  and CI's 2.17.1.1: 10 inline and 2 display formulas in order, 8 of them
  boxed. The renderer test checks that the places and the text around them
  come out in the order they went in, red with a held run written backwards.
  Chrome 152 with MathJax, under Quarto 1.11.9, typeset 8 formulas with no
  `mjx-merror`; the review's Chromium 141 with MathJax 3.2.2 did the same in
  `vertical-rl` and `vertical-lr`. The review also checked the order against
  the Math nodes pandoc read, in 11 documents (adjacent formulas, formulas
  against Latin and digits, in bold, links, footnotes, nested lists, a quote,
  bichig), and found 5 documents without formulas rendered byte for byte as
  main renders them, but for U+E00D and U+E00E typed by an author. A labelled
  formula was not cross-referenced until #114. A long inline formula widens
  its line. KaTeX, MathML, Safari and Firefox were not run.

- **A block holding raw HTML is set horizontally, whole** (#112).
  `relayout_raw`, which was to lay out the text beside such a block's HTML,
  was never called: on main only it called itself. It is removed rather than
  wired in. Wired into the loop, it took the `vertext-raw` wrapper off, and a
  raw block beside text may be only an opening tag, which no wrapper can
  close around. `filter-golden` adds a panel of hand-written cards between
  two paragraphs: one `vertext-raw` block holding the card and its Chinese
  unbroken, the card's tag once, the prose around it in columns. Green
  before and after; with `relayout_raw` wired in, red, with no `vertext-raw`
  block. Pages are unchanged.

- **A footnote in vertical text keeps its mark and its note** (#115). The
  filter dropped every Note before flattening, so a vertical page had no mark,
  no notes and none of their text. A note now goes the way a formula does:
  the wire carries its place, U+E00D, and the filter puts the Note back where
  the place comes out, so pandoc writes the mark there and the note at the end
  of the page. The walk is top-down, so places are written in reading order
  and a formula inside a note stays in the note. A heading's copy for the
  table of contents leaves its notes out; with them it made a second
  footnote. `filter-golden` adds notes in a paragraph beside a formula,
  inline, in a heading and in a list item. With main's filter, red in 7
  places: 1 mark on the page, from the heading's hidden copy, and 1 note.
  Green after under pandoc 3.9 and CI's 2.17.1.1: 4 marks, each boxed in its
  column, and 4 notes, the formula inside the first among them. Quarto
  1.11.9 in Chrome 152, under `vertext: true` and `vertext-page: true`: 4
  marks in the columns and 4 notes at the end, which the browser sets
  vertically; a formula in a note lies on its side, as Latin does there.
  Safari and Firefox were not run.

- **A citation and a cross-reference in vertical text resolve** (#114).
  Quarto's crossref and citeproc both run after this filter, and the filter
  had flattened every Cite into what the author typed: `[@knuth]` and `@eq-x`
  sat in the column as text, a labelled formula had no number, and the
  bibliography was not written. A Cite now goes the way a note does, its
  place over the wire and the node put back. A display formula keeps its
  `{#eq-…}` label beside it, where crossref looks. `filter-golden` adds three
  citations, bracketed, narrative and with a locator, and a labelled display
  formula, with `--citeproc` after the filter as Quarto orders them. With
  main's filter, red in 5 places: no citation formatted or boxed, `@knuth`
  on the page, no bibliography, the label not beside its formula. Green
  after under pandoc 3.9 and CI's 2.17.1.1: 3 citations, each boxed, the
  entry for knuth, the label once, after the formula. The crossref is Quarto's alone, so
  `examples/test-extension.sh` checks it: the formula numbered `\tag{1}` and
  `id="eq-x"`, its reference linking there, the citation linking to its
  entry, the bibliography written and no `{#eq-x}` left. Red in 6 of those
  with the filter before this change, green after, under Quarto 1.11.9; CI
  has no Quarto, so that half runs only where Quarto is installed. In Chrome
  152 under `vertext: true` and `vertext-page: true`: 2 references reading
  "Equation 1", 3 citations, the entry for Knuth, the formula numbered, no
  `mjx-merror`. A citation is one horizontal box, like an inline formula, so
  a long one widens its line: "(Knuth 1984, 頁 12)" made its line 123px. The
  bibliography is set by the browser like the footnotes. Safari and Firefox
  were not run.
  Review found two gaps, closed before merge. A list item, a quote or a
  table cell is not cut at its formula as a paragraph is, so the formula is a
  box in the column, and its label stayed behind as text; the label is now
  read the way crossref reads it, an `alt` included, and kept with its
  formula wherever it stands. The heading's copy for the table of contents
  kept its citations, and under a note style citeproc made the heading's
  citation a second footnote and moved every one after it; the copy leaves
  citations out, so the table of contents lists that heading without them.
  `filter-golden` adds the label in a list item, a quote, a table cell and
  with an `alt`, and a note style with a citation in a heading: red in 6
  places with the filter before, green after under pandoc 3.9 and 2.17.1.1.
  `test-extension.sh` checks those four under Quarto, 13 checks red before
  and green after. Its footnote split also takes pandoc 3.1's `<aside>`. The
  47 documents compared above are unchanged. The second review found the
  binding walking into footnotes: a footnote is kept whole, so a labelled
  formula in one went out to the page inside the filter's Span, and under
  Quarto it lost its number and `@eq-n` printed as `?@eq-n`, where
  `9cf7dfa` and horizontal Quarto numbered it. The binding now stops at a
  footnote, a citation and its own Span. `filter-golden` adds the case, red
  in 1 place before and green after under pandoc 3.9 and 2.17.1.1;
  `test-extension.sh` adds 3 checks, red before and green after, 108 in all.
  Without the stop at its own Span the walk recursed until pandoc failed.

- **A heading is drawn once in page mode** (#116). Both modes keep a hidden
  copy of every heading beside its strip, for the table of contents, but only
  the document-mode stylesheet had the rules that hide it. Under
  `vertext-page: true` each heading was drawn twice, in its column and as a
  column of bold text beside it. The rules are now one string both
  stylesheets carry. The copy still opens an empty line, which is the only
  space between a strip and the heading that starts the next; it stays, and
  page mode now spaces its sections as document mode always has.
  `page-geometry` adds a document of four headed sections in each mode, set
  as Quarto sets it, with section divs: each copy no larger than 1px, taking
  no more room than its empty line, and a link to the last heading landing
  its column in the window. With main's filter, red in 5 places in page
  mode: 4 copies drawn at 35×275px, and 299px taken where 4 lines are 96px.
  Green after, and green in document mode before and after.
  `test-extension.sh` checks the page-mode page carries the rule. Under
  Quarto 1.11.9 in Chrome 152, page mode went from 80px between sections to
  document mode's 26px, the link to the last heading landing its column at
  x=306..343 of 1300; document mode is unchanged.

- **A curly quote takes the face's vertical form in every browser** (#118).
  It was reported as a Taiwan face having no vertical form for `“ ” ‘ ’`.
  HarfBuzz says otherwise: every face tried has one, the Google Fonts slices
  and `text=` subsets included. A Mainland face's is a corner bracket, a
  Taiwan face's a small upright mark in a corner of the frame, and the
  Taiwan one is what was reported. What did go wrong was the browsers'
  data. The quotes were left to `text-orientation: mixed`, and Unicode gave
  them R, turn on the side, until 17.0 made them Tr, the face's form.
  Chrome 152 draws the face's form; Firefox 140 turned them, so the docs
  site's quotes lay on their side whatever face it tried. The renderer now
  names a curly quote's slot `quote` (the layout's slot is unchanged), and
  the stylesheet stands it upright, so the face's form is the only one asked
  for. `punctuation-ink` sets the 4 quotes in Noto Sans SC, Noto Sans CJK SC
  and Noto Sans TC and requires each one's ink within 5% of the face's
  vertical form as HarfBuzz puts it, also with every `mixed` turned into
  `sideways`, as a browser on Unicode 15 sets them. Before, that leg was red
  in all 12; after, green, and the shipped leg green before and after in
  Chrome 152. Review ran the gate in Chromium 141 and found it turning the
  quotes too: the shipped leg red in all 12 before, both legs green after.
  By hand in Firefox 140, the same faces now draw the same forms as
  Chrome 152, and Chrome 152 draws what it drew. A Latin face first in the
  font stack draws the quote upright in its horizontal form, as Chrome 152
  did before and Firefox 140 now does too; the README says to put the CJK
  face first. Firefox gives a bracket or quote in Noto Sans SC half a cell,
  not a whole one, as it did before (#122); Safari was not run.

- **CONFORMANCE reads CLReq of 4 November 2026** (#106). It had read the
  1 September 2026 draft. Against the dated copies on w3.org, 7 October
  changed only the date. 4 November adds section 4.2 (grapheme, word and
  sentence segmentation); names solidi in the English of the basic line-start
  rule, where the Chinese already had 分隔號 and row 6.1.1 already held them;
  and in 6.3.3 widens the marks beside which no Western spacing is added from
  commas and full stops to every pause or stop mark, which changes nothing
  here, since vertext adds no such spacing. Two rows are new: 4.2.1 grapheme
  clusters, Partial, as the layout and the source map keep to cluster
  boundaries and arrow keys, Backspace and Delete are the host's; and
  4.2.2–4.2.3 words and sentences, Not implemented by design. The summary is
  CLReq 7/16/22/3. `every_grapheme_boundary_round_trips_through_a_caret` now
  also requires no caret at a character boundary inside a cluster, which its
  comment claimed and it checked only inside `\r\n`: with the map's boundaries
  taken per character, the old suite passed all 48 tests, and the new check
  fails, first on a Mongolian letter with its free variation selector. The gap
  analysis row on punctuation glyphs still said vertext placed the corner
  marks itself, untrue since October. MLReq (10 July 2025) and the gap
  analysis (31 October 2025) have no newer version.

- **A mark takes one cell in Firefox too** (#122). Firefox set a bracket,
  quote or pause mark in half a cell on a page that sets `font-kerning:
  normal`, as pandoc's standalone template does on the body: Firefox 140
  then applies the face's `vpal`, its proportional vertical metrics, which
  HarfBuzz and Chrome leave off. Noto Sans SC set `说「好` with the bracket in
  half a cell, and `，` and `。` too. Quarto's pages, with or without a
  theme, set no kerning and were whole. The stylesheet turns kerning off for
  the cells; Latin and Mongolian keep theirs. `cell-advance` sets 26 marks
  between two Han characters in Noto Sans SC, Noto Sans CJK SC and Noto Sans
  TC, on a plain page and under pandoc's body rule, in Chrome and in Firefox,
  and requires every slot to be one cell to within half a pixel. With main's
  stylesheet, red in 60, all in Firefox under the kerning rule, in Firefox
  140 and in Debian's Firefox 153 inside the CI image; green after in both,
  and green in Chrome 152 before and after, which is why CI now installs
  Firefox. Chrome narrowed on its own, which the next entry turns off.

- **Two marks side by side take a cell each in Chrome too** (#125). By
  default (`text-spacing-trim: normal`) Chrome 152 set one of two adjacent
  marks in half a cell, with or without the kerning rule: the first in `」，`
  and `）、`, the opening bracket in `」「` and `。「`, and in the SC faces
  the stop in `。」` and `，」`, which the TC faces centre. Firefox 140 trims
  none. vertext counts a column in whole cells, so Chrome's columns came out
  shorter than counted. CLReq 6.3.2 has Mainland and Hong Kong publications
  mostly narrowing such a pair and Taiwan's mostly not; Bayanasar chose whole
  cells on 2026-11-08, and narrowing is not offered. The cells now set
  `text-spacing-trim: space-all` beside `font-kerning: none`. `cell-advance`
  sets 16 adjacent pairs between two Han characters as well: with the
  stylesheet before, red in 74 in Chrome 152, 37 on each page, and none in
  Firefox 140; green after in both. The cost falls on the run of closing
  marks a box holds (Not sealed): `sayin` and 40 of `。`, `」` or `）` now
  run 230px past a 28-cell column, where 80 were needed before.

- **Code on a vertical page is highlighted, and a tabset of code keeps its
  tabs** (#123). On a `vertext: true` or `vertext-page: true` page the filter
  encoded every code block as text, so it came out as a plain code strip,
  and a tabset was flattened: by the time the filter runs it is Quarto's own
  node, a Div typed `Tabset`, and its PyTorch and Burn panels went into the
  strip one after the other, with no tabs. The ML review's vertical Chinese
  copy is this. Code at the top level now goes the way a block of raw HTML
  does: the strip is cut, and the block goes to pandoc whole in a
  `vertext-raw` block, which sets it horizontally. That is a code block, a
  notebook cell (`.cell`, whole, with what it printed or drew), and a tabset
  whose every panel is code. Code in a list, a quote, a block with prose
  beside it or a `::: {.vertext}` fence is still a code strip. The same
  section of the ML review's first module, a fenced block and a tabset of
  two embedded cells, rendered under Quarto 1.11.9 without executing:
  horizontally, 3 highlighted blocks with 425 token spans and tabs; in
  `vertext-theme-html`, before, 5 code strips, no token, no tabs; after, the
  same 3 blocks, 425 spans and tabs, in 2 `vertext-raw` blocks between 3
  strips. `filter-golden` adds a fenced block, a cell, a tabset as Quarto
  hands it to a filter and a block with prose beside its code: red in 2 with
  main's filter (no `vertext-raw`, 6 code strips), green after under pandoc
  3.9. `test-extension.sh` checks the cell and a tabset of Python and Rust
  under Quarto: 8 checks red with main's filter, green after. The structure
  fixture's code block moved into a block with prose, where the code mode
  still crosses the wire. The docs site took this with 0.4.0, and its check
  now counts `<pre>` on each vertical ML page against the horizontal page,
  and passes. In Firefox 140 the page looks as it
  does in Chrome 152; Safari was not run.

- **A title with more Latin than Han stands in a column** (#126). A Chinese
  page titled `2.3 構建系統——Cargo vs CMake / Bazel / Meson / Make` had it
  stand horizontal over the vertical page: a heading was set by its own script,
  though the renderer's comment said headings follow the body, and the title
  always had a strip to itself, since the filter cuts a strip at every
  heading to place its table-of-contents anchor. A heading now goes
  horizontal only when its own text and the body it heads both would: the
  first paragraph or list item after it, past headings, code, tables and
  formulas, or with none, the strip's prose together; with no prose at all,
  its own text. The title, with nothing but anchors before the first
  section, opens that section's strip, whose anchor then lands a column or
  two before the title. Across a Rust course's Chinese chapters and the ML
  review's Chinese pages, 154 files and 2328 headings under pandoc and
  `tools/quarto-shim.lua` with Quarto's code cells rewritten for pandoc: 45
  page titles and 26 section headings, mixed or Latin, turn vertical, and
  none turns horizontal. Following the body alone turned 3 Chinese headings
  horizontal, `解答` over a paragraph of `x`, `+INFINITY` and `-1.0` among
  them, hence the rule on both. Two Latin-majority headings stay horizontal,
  `clangd --version 與 --check-lines` and one other: each is followed at once
  by code the filter passes through whole, so its strip holds no prose to go
  by. `filter-golden` sets that title over a Chinese section and requires
  its column in the section's strip after the section's anchor: red with
  either half from before, the filter or the binary, green with both.
  `test-extension.sh` renders it under Quarto; its Latin heading now has a
  Latin paragraph under it, which is what keeps it horizontal.
  `page-geometry` titles each page with its fixture's name, Latin, which
  is now a column over the vertical body, so it measures the paragraphs'
  columns without the headings'.

- **The page's TOC stands under the text, not at the window's bottom**
  (#127). A horizontal page's TOC stays beside the text however wide the
  window; vertext-theme pinned the vertical page's TOC strip to the
  window's bottom edge while the text stops at its measure, so a taller
  window opened a gap: at 1600x2200 the text ended at 638px and the strip
  began at 1921px. The region now runs no deeper than the text needs, its
  measure plus the wrapper's border and padding and the 2rem gap
  (`--vertext-text-depth`), and the strip is pinned at the region's end,
  in each of the three layouts that keep a TOC and on a phone. A window
  too short for the measure caps the region as before. `theme-geometry`
  renders a page and a book's chapter through Quarto 1.11.9 at three
  window heights in Chrome 152 and requires the strip to begin 0 to 64px
  under the text's last column, end inside the window, and, where the
  window has room, leave a column its whole 612px: with the stylesheet
  before, red in 4, a gap of 496 to 1284px at 1600x1600 and 1600x2200;
  green after, 44px on both pages. Quarto is not on the CI runners, so it
  runs where Quarto is, like `test-extension.sh`, whose check that the
  strip's rule says `bottom: 0` now asks that it place the strip by the
  region. Firefox and Safari were not run.

- **0.4.0 is released** (#128, #130). The review approved `353fd41` on
  #129 with `version` its only red gate, reading `awaits its tag v0.4.0,
  nothing else`. `v0.4.0`, a lightweight tag, was pushed on that commit and
  its push run was green throughout; #129 was closed and reopened, its new
  run was green, `version` included, and main was fast-forwarded to it: 25
  statuses green on `353fd41`. The public mirror's main and `v0.4.0` are at
  `353fd41`. Both archives were built from a clean checkout of the tag in
  the CI image (rustc 1.99.1), and again from a second checkout path with
  the same bytes: `vertext-quarto-0.4.0.zip` (sha256 `263517c3…`), whose
  five files match `v0.4.0:extensions/vertext/` byte for byte, and
  `vertext-wasm-0.4.0.zip` (`4bee9667…`), whose glue matches
  `examples/wasm/vertext.mjs` and whose module carries no build-machine
  path. `cargo publish --workspace --dry-run` from a clean checkout of the
  tag packages and verifies all three crates, each naming `353fd41` in its
  `.cargo_vcs_info.json`. The same command without `--dry-run` put all
  three crates on crates.io at 0.4.0, 2026-11-09 10:06 UTC. Each `.crate`,
  downloaded back, matches crates.io's checksum and names `353fd41`, and
  `cargo install vertext-cli --version 0.4.0 --locked` into an empty root
  prints `vertext 0.4.0`. The public mirror's `v0.4.0` release went up
  2026-11-10 and is Latest. Both of its download URLs answer 200 with the
  sha256s above, so the README's `cargo install` and `quarto add` commands
  work. `v0.3.0`'s release, with both of its archives, went up 2026-11-09,
  and its two URLs answer 200 (#101). The downstream documentation site
  installs from the release (#43): the binary comes from crates.io, the
  filter from the zip, checked against its sha256, and the theme from the
  tag, checked to be `353fd41`. Its full build passes.

- **A vertical page keeps the boxes an author drew** (#135). A Div with a
  class keeps its id, classes and attributes, and its blocks are laid out
  inside it by the same walk as the page's; a Div with no class still joins
  the running text, and Quarto's custom nodes are not boxes. Hand-written
  `<p class>…</p>` and `<h1>`–`<h6>`, which pandoc hands a filter as a tag, the
  text and a tag, are read back as a box and a heading first, and a
  paragraph of nothing but spans is a row of small boxes, one per span, each
  with its classes. Code in a box goes to pandoc whole. Measured on the docs
  site's crew page, its 12-01 source, under Quarto 1.11.9: `vertext-raw`
  blocks 2 → 0, every `.crew-*` class kept but `crew-label`, a span inside
  running text. A row of small boxes begins at the columns' head: the first
  keeps the space a strip keeps before its first character, the ones after
  it follow on; measured on a card, each row's first glyph at 18px, as the
  column beside it, where it was 0px.
  `filter-golden`'s `boxes` set, 10 checks, is red in 10 with
  the filter before and green after, under pandoc 3.10 here and 2.17 in the
  CI image; its two `::: {.aside}` fixtures became `::: {#aside}` so that
  code still crosses the wire in them. The same source rendered as `html`
  and as `vertext-theme-html` with one stylesheet in logical properties has
  the same boxes, screenshotted in Chrome 152.

- **A Latin word wider than a cell keeps the line gap beside it** (#136).
  Its box set its line's width with nothing beside it, so two such words at
  one height in neighbouring lines touched and read as one. Half the gap
  pads each side, inside the box. The price: a word no wider than a cell
  still makes a line one pitch wide, but one between a cell and the pitch
  (`Lua`, `CSS`, `API`) widens its line by up to the gap, so such lines
  stand a few pixels wider than their neighbours. `page-geometry`'s
  `long-latin` measures the letters of side-by-side words: 0px apart
  before, 9px, the gap at an 18px cell, after, over 32 pairs; its
  `middling-latin` checks 33 words between a cell and the pitch, each box
  the pitch or the word and the gap, whichever is wider: 27px for a 27px
  word before, 36px after. Both in Chrome 152; `progression-scroll`,
  `script-centres`, `punctuation-ink` and `browser-golden` stay green.

- **Images, callouts and tabsets of prose are set on a vertical page** (#124).
  An image in a sentence is kept like a formula, a box in its column; a
  figure (pandoc's `Figure`, a paragraph of images, Quarto's numbered float
  holding one) goes to pandoc whole between the columns; a callout or a
  tabset stays Quarto's node with only its text slots laid out, so Quarto
  builds the frame, the title and the tabs. `test-extension.sh` adds 9
  checks under Quarto 1.11.9. With main's filter, its handshake passing
  and the run's 119 older checks green, so that the page is vertical, 8
  are red: no figure, no number, the figure's alternative text laid out,
  the image in a sentence not a box, no callout frame, title or text in
  columns, no tabs. The tab's text was in columns then too, flattened into
  the strip. The callout's check looks only in the callout's body, for a
  character only its text has (#139): before that it passed on the
  page's title alone, and it is red with callouts left flat.
  `filter-golden`'s `figures` set, hand-built nodes, is red in 7 with
  main's filter and green after, under pandoc 3.10 and 2.17. A count of
  the checks red before is only worth taking on a page that is vertical:
  with the filter's handshake failing the whole page falls back to
  horizontal, and 3 of the 9 came out red instead.

- **0.5.0 is tagged and on crates.io** (#137). The review approved
  `0d8e29a` on #138 with `version` its only red gate, reading `awaits its
  tag v0.5.0, nothing else`. `v0.5.0`, a lightweight tag, was pushed on that
  commit; #138 was closed and reopened, its run was green, `version`
  included, 25 statuses, and main was fast-forwarded to it. The public
  mirror's main and `v0.5.0` are at `0d8e29a`. Both archives were built
  from a clean checkout of the tag in the CI image (rustc 1.99.1), and
  again from two more checkout paths with the same bytes:
  `vertext-quarto-0.5.0.zip` (sha256 `2e32a3cf…`), whose five files match
  `v0.5.0:extensions/vertext/` byte for byte, and `vertext-wasm-0.5.0.zip`
  (`a6206449…`), whose glue matches `examples/wasm/vertext.mjs` and whose
  module carries no build-machine path. `cargo publish --workspace` from a
  clean worktree of the tag put all three crates on crates.io at 0.5.0,
  2026-12-02 07:50 UTC. Each `.crate`, downloaded back, matches crates.io's
  checksum and names `0d8e29a` in its `.cargo_vcs_info.json`, and
  `cargo install vertext-cli --version 0.5.0 --locked` into an empty root
  prints `vertext 0.5.0`. The public mirror's `v0.5.0` release went up
  2026-12-02 08:08 UTC and is Latest (#140). Both of its download URLs
  answer 200 without a login, with the sha256s above, so the README's
  `quarto add` command for 0.5.0 works and the documentation site can
  take it.

- **The wasm archive builds the same on any machine** (#131). With the
  `rust-src` component installed, rustc names the standard library's
  generic code by its local copy of the source, under the sysroot, instead
  of `/rustc/<commit-hash>/`. `tools/wasm-archive.py` now remaps that copy
  back to `/rustc/<commit-hash>`, taken from the rustc cargo runs, and its
  leak check looks for a prefix followed by one of its entries, so a
  checkout at `/src` no longer matches the standard library's own
  `library/core/src/...`. In the CI image (rustc 1.99.1) the archive has one
  sha256 from `/build/vt` and `/src`, and the same after `rustup component
  add rust-src`. Before, the checkout at `/src` was refused, and with
  `rust-src` the archive went out carrying the sysroot path under
  `/usr/local/rustup`, which no check looked for. The remaps go longest
  prefix last, since rustc applies the last that matches: a cargo home
  inside the checkout still becomes `/cargo`. `gate/wasm-archive-paths`,
  last in the job, runs the path rules' `--self-test` (7 cases, each of four
  broken rules turns it red), installs `rust-src`, builds again from a
  worktree at `/src` and requires the same bytes. Run as written in the CI
  image it is green, and red with the `rust-src` remap removed, naming the
  sysroot.

- **Each paragraph takes its own way** (#119). The filter joins the
  paragraphs between two blocks of another kind with newlines, and the
  binary set the whole run one way: a short Chinese paragraph beside a long
  English one stood horizontal, and an English one between two Chinese ones
  stood in columns, against the README's "each block decides". The binary
  now decides each paragraph and cuts the segment only where neighbours
  disagree, so a run that agrees renders as before. `filter-golden` holds
  the three cases from the issue through pandoc, the real filter and the
  binary; main's binary is red in all three. Over the documentation site's
  45 Chinese pages and the example, in both document and page mode,
  rendered with main's binary and this one under pandoc 3.10: 72 of 92
  renders are byte for byte the same, and 10 pages change. Each change is a
  Latin-majority paragraph now set apart: on 8 pages a paper's author and
  arXiv line at the head of the page (no longer in a column, or no longer
  pulling the Chinese line after it horizontal), on one an English prompt
  template and quote, and on one a paragraph of build-target names.

- **Boxes and images keep their places, in Chrome and Firefox** (#148).
  What M24 measured by hand in Chrome is a `page-geometry` case:
  a row of small boxes begins its text at the columns' head and each box
  after the first begins its text within half a cell of the one before; an
  image in a sentence stays inside its column, no longer than it; a figure
  stands between the columns, overlapping none, no deeper than the longest.
  Both images are 900px tall, so the caps have work to do. Each of five
  broken rules turns it red in both browsers: the first box without the
  strip's head space, the boxes after it with it, either image uncapped,
  and the figure moved over the columns.

- **A word space is half a cell in Firefox too** (#145), **and the page's
  geometry is measured there** (#146). In Firefox 140 every word space in a
  prose column was 22.5px against an 18px cell: the space is upright text in
  the shipped Mongolian face, and `word-spacing: -.5em` assumed an advance
  of one em. Chrome takes it from the face's `vmtx` (18px); Firefox gives an
  upright space the face's ascent and descent (31.5px). The space is now
  turned as Latin is, so its advance is the face's horizontal one, .26em,
  and .24em of spacing makes it half a cell (word spacing here, letter
  spacing since #174): 9px in Chrome 152,
  Firefox 140 and Firefox 153. `calc(.5em - 100%)`, tried first, gave 9px
  in Firefox 140 and 22.5px in 153, which resolves the percentage against
  18px. `page-geometry` runs every case in Chrome and in Firefox, in CI
  with Debian's `firefox-esr`; with the old stylesheet its Firefox space
  cases are red and Chrome's green. Firefox ignores `--window-size=W,H` and
  kept a 1366x768 window, which `cell-advance` had run at all along; it now
  gets `-width` and `-height`. The local default browser of the gates is
  the newest Chrome under `~/.cache/puppeteer`, which here is
  `chrome-headless-shell` 158, not the pinned Chrome 152: there the turned
  space measured 9.33px, its advance taken as 5px.

- **No group of marks held to a slot is longer than its bound** (#150): a
  box and four marks when this was written, a box and nine since #173. Two kinds of group had no bound. A run of two connector marks,
  interpuncts or solidi in turn was held whole, as only a run of one mark
  repeated was let go (#100): twice a 20-cell column of `～·`, `-/` or
  `・／` between Han ran 378px past its end in Chrome 152, `—·` 340px. Now a
  connector joins only where the slot before it is not one, and none runs
  past. And a box held every closing mark after it and every opening mark
  before it. The browser breaks before no closing mark or stop and after no
  opening mark (UAX #14 LB13, LB14), so a run of one twice the column's
  length runs past its end after Han too: 378px in Chrome 152, 446px in
  Firefox 140. Only a page that breaks an overlong word breaks it, as
  pandoc's does with `overflow-wrap: break-word`; there it ran 0 after Han,
  and held after a box 374px in Chrome 152 and 446px in Firefox 140. A box
  now holds one mark on each side, since the browser keeps the second mark
  beside the first itself; and a connector after the closing mark, which
  the browser would let begin a line there (`（1990）～`), and a pair set in
  one cell after the group (`sayin」！？`, `好～！？`), which Chrome 152
  breaks before as before a box (#153, found in review): one connector and
  one pair, in either order. Of a longer run of them the rest is the
  browser's, as of a run of one connector, and a later one may begin a
  line in Chrome 152. `page-geometry` checks both runs in both
  browsers, with and without `overflow-wrap`: after a box no further past
  the end than after Han, by more than the box. Probes of two marks on a
  side (`sayin」。`, `「（sayin）」`), of a closing mark and a connector
  (`（1990）～`), of a pair after a group (`sayin」！？`, `sayin」！？～`) and
  of a pair beside Han or an unheld mark (`好」！？`, `sayin」。！？`) join
  the line-edge probes, 62 at 466 placements, all holding. In Chrome 152, with
  the marks made `inline-block` the second mark begins or ends a line in
  each, with only the closing mark held the connector began a line, and
  with the pair left out of the group the pair began one; Firefox 140 kept
  the pair either way. With the group stopping at the pair, a connector
  after it began a line in both browsers. With the old renderer the runs in
  turn are red, and the closing runs on pandoc's page; with a box made to
  hold the Han after its run, the closing runs are red with and without
  `overflow-wrap`.

- **`examples/render.sh` regenerates what it was trusted to** (#151). It
  had been read, not run (#15), as no machine had Quarto. Run with Quarto
  1.11.9 after removing `examples/_extensions/`, `examples/quarto-demo.html`
  and `examples/quarto-demo_files/`, it exits 0 and both come back: the
  extension a copy of `extensions/vertext` identical byte for byte, and
  the demo rendered through the binary into vertext's columns.

- **CI renders with Quarto** (#155). `examples/test-extension.sh`,
  `examples/render.sh` and `theme-geometry` need `quarto render`, and the
  CI image has no Quarto, so all three ran only where someone had fetched
  it by hand. CI now fetches Quarto 1.11.9, checks the tarball against
  the sha256 the release publishes (`9d037baa…1530`, the same as the copy
  these were last run with), and caches it under a key that carries the
  checksum, as it does the Dart SDK. Run inside the CI image as the
  steps are written: the extension test passed its 126 checks and the
  nav-toggle logic's 7 cases, in 25s with the build, the
  demo rendered, and `theme-geometry` gave the numbers it gives on this
  host. Red with one assertion of the extension test changed to markup no
  page has, and `theme-geometry` red in 4 with the theme's stylesheet
  from before #127, a gap of 496 to 1284px, as recorded when it was
  written.

- **A callout's header stays inside the callout** (#157). Quarto styles
  the header for a horizontal page in physical terms: `margin-bottom:
  -0.2em` draws the body up under it and `border-top-right-radius` rounds
  it into the callout's corner. On a vertical page the header is a strip
  down the callout's block-start side, so the margin lengthened it past
  the callout's bottom edge, 3px at `.9rem` (y=22..385 in a callout of
  21..383 in Chrome 152, 22..430 in 21..428 in Firefox 140), and its
  square end showed outside the rounded corner, in a screenshot at four
  times the scale. Both vertical modes now give the header the same
  intent in logical properties (`margin-block-end`, `padding-block-start`,
  `border-start-start-radius`, `border-start-end-radius`), and a
  collapsible header none, as Quarto does. Measured by the callout check
  in the next entry: red in both browsers before, the header at
  22..382 and 22..427 after, and the corner rounded with the callout's.

- **`page-geometry` measures a callout and a tabset** (#156). They are
  Quarto's own nodes, which the shim the gate renders with does not
  build, so this case goes through `quarto render` (`--quarto`, the
  Quarto CI pins) with the extension installed as a project installs it.
  In Chrome 152 and Firefox 140, at 900x700: the callout has a border, its
  header and its title's text inside it, the title before the text, the
  text in columns inside it, each a whole number of cells; the tabset
  shows its first pane and hides the other, its tabs before the frame
  Quarto draws (`.tab-content`, not the pane, which has neither border
  nor background), the pane's columns inside the frame and whole cells;
  after a click on the last tab the other pane shows instead. Each part is
  red, in both browsers, with one change to the page: the callout's border
  removed, its title put after the text or out of the box, its columns
  350px long, both panes shown, the first pane kept after the click, the
  frame's border removed, the tabs put after the frame, and the frame
  200px long; and the header with the filter before #157. Showing both
  panes needs `.panel-tabset .tab-content > .tab-pane:not(.active)`:
  Quarto's Bootstrap hides an inactive pane with `!important`, and a
  weaker selector changed nothing, so the case passed. The full gate, 25
  cases in each browser, is green.

- **Callouts stand apart, and a simple one's text in its box** (#162).
  Quarto spaces callouts with `margin-top` and `margin-bottom: 1.25rem`,
  and a simple or minimal callout's text from its title with `margin-top:
  .5em; margin-bottom: -0.4em`: block spacing on a horizontal page, on the
  line on a vertical one. Nine callouts in a row stood 0px apart across the
  columns in Chrome 152 and Firefox 140, each 2.5rem short along them; a
  simple and a minimal callout's columns began half an em down and ran
  13px past the box (y=54..396 in 21..383, Chrome), and the minimal one's
  title met its text, 2px over. Both vertical modes now say the same in
  `margin-block`. Measured by the callout cases of the entry after next,
  red before this, green after.

- **A column in a callout or a tab is no longer than the box** (#163). A
  column is as long as the window allows, rounded down to the cell, which
  fits the page and not a box shorter than the page. In document mode at
  900x700 that was 342px and fit by chance; in page mode 504px, and every
  callout's text ran past its bottom edge (y=56..560 in 47..510 in Chrome
  152, 56..614 in 47..555 in Firefox 140) and every tab's past its frame.
  In a callout or a tab the column now takes the strip's height when that
  is shorter, rounded down to the cell as the page's is (CLReq 7.1.1.5):
  486px in a default callout and 450px in a tab in page mode, 342px in a
  callout and 306px in a tab in document mode, where the tab's had run 7px
  past the pane. Only the strip's own columns: a table cell's and a small
  box's stay as long as their text, which a rule for every column in the
  box had made 558px in page mode, and where `round()` is not known the
  column takes the strip's height unrounded, as the page's does. Measured
  by the callout cases of the next entry: with this rule taken out, 17
  columns of callouts and 3 of tabs leave their box in page mode, in each
  browser; with it on every column in the box, the table's and the small
  boxes' six columns are 558px.

- **`page-geometry` measures every kind of callout, in both modes and both
  progressions** (#160). The callout cases render, through `quarto
  render`, the five kinds, the simple and minimal appearances, one Quarto
  titles itself and a collapsible one, and a tabset of three panes: in
  document mode, in page mode and under `vertical-lr`, each in Chrome 152
  and Firefox 140. Each callout has a border, its header and its title's
  text inside it, its title before its text across the columns (to the
  right under `vertical-rl`, to the left under `vertical-lr`), its text in
  whole-cell columns inside it, and stands 1.25rem from the next. The
  first also holds a table and a row of small boxes, each column as long
  as its text. The collapsible one shows its header alone, and its text
  after a click on the header. The tabset shows its first pane alone, then
  each other pane alone after a click on its tab, its tabs before its
  frame and the pane's columns inside it. A column not drawn, in a
  collapsed callout or a hidden tab, is left out of the page's own counts.
  Each case checks that its callouts and tabset are set in the progression
  it asked for. On main's filter the cases are red for #162's and #163's
  defects in both browsers, and for each one alone with only its rule
  taken out (the entries above). The full gate, 27 cases in each browser,
  is green.

- **A callout's accent bar runs along the start of its lines** (#159).
  Quarto draws it as `border-left: 5px solid`, coloured by kind, which on
  a horizontal page is where every line starts. On a vertical page the
  left edge is the end of the reading across the columns, and every line
  starts at the top, under either progression. The bar is now
  `border-inline-start` in both vertical modes, in the colours Quarto
  takes by default (Bootstrap's `--bs-blue` for a note, `--bs-green` for a
  tip, `--bs-yellow` for a warning, `--bs-orange` for a caution, `--bs-red`
  for an important one), and the left edge takes the grey of the other
  edges. The header's corner beside the bar is square, as it is on a
  horizontal page. A document that sets `$callout-color-*` in its own SCSS
  keeps Bootstrap's colour on a vertical page. The callout cases check
  that the top edge is wider than the other three, which share one width
  and colour, and that the five kinds differ: red on the filter before
  this in Chrome 152 and Firefox 140, every callout with its 5px bar on
  the left and the five kinds' tops one grey; green after.

- **A table is as long as its cells' text in Firefox too** (#164). A cell
  was `horizontal-tb` inside the table's `vertical-rl`, a choice from when
  the cell was a flex column. An orthogonal flow like that takes its
  length along the column from the page in Firefox, not from its text: on
  a page through pandoc and the filter a three-character cell was 627px
  long in Firefox 140 and 85px in Chrome 152, so the cell after it fell
  below the columns beside the table; on a Quarto page the table was 821px
  long, and in a callout its second row left the box. A cell now keeps the
  table's writing mode, and is as long as its text in both browsers. Its
  minimum stays a width. `page-geometry` measures tables: a table of Han
  text with a long cell and a Latin one in document and page mode, one of
  Mongolian under `vertical-lr`, and the one in the callout cases. Each
  cell is no longer than its text or the longest cell in the same place of
  another row, its columns inside it, the cells of a row one after another
  down the column, and the rows advancing as the page's columns do. On
  main's stylesheet all six cases are red in Firefox and green in Chrome;
  with this, green in both.

- **Links, emphases and spans stay what they are on a vertical page**
  (#167). The filter flattened a paragraph with `stringify`, which keeps a
  link's words and drops its target: a vertical column had no link to
  click, no emphasis, no span's classes, and nothing on the page showed
  they had been there. Now a link, an emphasis, a strong emphasis, a span,
  an underline, a strikeout, small caps, a superscript and a subscript
  cross the wire as a pair of marks around their text (U+E00F, U+E010).
  The binary writes them back among the slots and the filter builds each
  element again around what lies between them, so the element holds
  exactly its slots. One that covers part of a Latin word stays inside the
  word's slot (`H~2~O`); one that covers part of a bichig word takes the
  whole word, which a tag in its middle would break, in a column and in a
  paragraph that goes horizontal, where a mark in the word had cut its span
  and left a suffix's U+202F joint in the body's face, so that the suffix
  took its word-initial form in Chromium 158 (#169); one that runs into the
  next column is cut at the column's end (U+E011, U+E012), and the pieces
  after the first lose the id, as does a link or a span in a heading's
  hidden copy for the table of contents. Code reads no marks. A Latin word and a bichig run are
  inline-blocks, which a text decoration does not reach into, so a link
  over one showed no underline in either browser: they now take the
  decoration of what holds them, through any emphasis between. `filter-golden`
  checks sixteen elements in a heading, a paragraph, a list item, a table
  cell and an English paragraph, each around its own text, with no mark
  left, and a binary from before the marks; `page-geometry`
  checks a Han paragraph through pandoc and through Quarto and a bichig one
  under `vertical-lr`: each element present, its slots in its column, a
  click at its middle landing on it, and its decoration over each
  inline-block inside it. Both are red on the filter before this, in
  Chrome 152 and Firefox 140; without the decoration rule the links over a
  Latin word and a bichig run are red, and with it reaching one level only,
  the link around a strong emphasis around a Latin word. The filter's reserved range grows
  to 19; the wire version does not change, since a 0.5.0 binary is refused
  by the version handshake already, and a dev binary from before this is
  caught by its output (see Not sealed).

- **The page's geometry and a mark's cell are measured in WebKit too**
  (#170). No gate had run WebKit. CI now unpacks Playwright WebKit 2405
  (WebKit 27.2, WPE 2.55.0), its Linux build for Debian 12, checked against
  the zip's sha256 (Playwright publishes none, so it is the one first
  downloaded), with the checksum in the cache key, and prints that version.
  `page-geometry` runs its 33 cases and `cell-advance` its marks there, as in
  Chrome and Firefox. This is WebKit's layout engine on Linux, not Safari:
  the font back end, shaping and system faces are not macOS's or iOS's, and
  the faces are the pinned ones. `cell-advance` is green. `page-geometry`
  was red in 6 cases, for two reasons, each with its issue: WebKit broke
  inside a group held to a box when a second closing mark follows it, so
  the mark began a line (`beside-a-box`, #173), and it ended a justified
  bichig line 4.3px short of the column (five `spaces-` and
  `doubled-spaces` cases, #174); both are mended since, see below. A gate may list such a case with its
  issue (`tools/known-red.py`): it is printed with its problems, a listed
  case that passes fails the gate, and a case that never measured cannot
  be listed. Two checks had assumed Chrome or Firefox. The page waited for
  `document.fonts.ready` once, and WebKit loads a face later in the stack
  only after layout finds a character it needs, so with a Latin face first
  the Han face had not loaded when the page measured; it then waited until
  no face was loading (since #184, for each face by name). And a page of bichig with Han words was expected
  justified in every column, where the stylesheet justifies a column with
  Han only if `text-justify` is supported, which WebKit does not. Shown red:
  with `word-spacing` taken off the prose space, `spaces-chinese` is red in
  WebKit (spaces of 4.7px) as in Chrome and Firefox; with the cells' kerning
  and trim rule taken out, `cell-advance` is red in Chrome (74) and Firefox
  (139) and stays green in WebKit, which applies neither; and a green case
  put on the list fails the gate. Running all three browsers on the page
  pandoc 3.10 builds also showed the `ranges` check calling a link's slot
  outside its column in Firefox 153 for a space at a line's end, 0px long
  and 2px wider than the column; a box that takes no room is now left out
  (#175).

- **Five small defects found in review** (#188, #189, #190, #192, #193).
  - Guillemets, `‼ ⁇ ⁈ ⁉`, `⦅⦆` and the small forms were not in the
    renderer's tables of marks that may not begin or end a line, so beside a
    Latin word, a number or a Mongolian run they could; `﹑` could begin a
    line after Han as well. `page-geometry` places each at a line's edge:
    before, 37 of the marks so placed were on the wrong side of a line's end in
    Chrome and in Firefox and 32 in WebKit, none after.
  - A table's cell was taken never to wrap, so no line edge was kept in it
    (#193). A long one wraps at a column's length, and there a mark could
    begin or end a line as above. `page-geometry` has 64 probes in
    cells, red before in all three browsers.
  - In vertext-theme a page with no heading showed an empty TOC strip, whose
    border crossed the text; a table's long cell took the window's height, not
    the column's, and ran 503px past the box it scrolls in; and a box deeper
    than a low window's region let the page be scrolled down and not back by
    the wheel. `theme-geometry` has a page for each, red before in all three
    browsers. A row of several long cells is still longer than a column, and
    scrolls in the table's box; a deep box inside another one, or with margins
    of its own, can still push the page down.
  - A gate stopped by a signal left its directory in the temporary directory,
    and Chrome left one for every page even when a gate passed. The gates
    and `measure-column-budget` now take theirs from
    `browser_process.workspace`, a browser gets a temporary directory of its
    own, and both are removed however the gate ends, but for SIGKILL, which
    leaves the gate's directory and the browser's profile.
- **All eight browser gates run in Chrome, Firefox and WebKit** (#180, #181):
  Chrome 152, Firefox ESR 153 and Playwright WebKit 2405 (WebKit 27.2) on
  Linux. `progression-scroll`, `theme-geometry`, `wasm-caret`,
  `browser-golden`, `punctuation-ink` and `script-centres` had run in Chrome
  alone. The first three read what the page reports. The other three read a
  screenshot, which WebKit takes over its inspector pipe
  (`tools/webkit-shot.py`, the standard library alone), as it has no flag for
  one. A page that reports nothing, a shot that is missing or of the wrong
  size, and a face that never loads are red.
  - Firefox takes its shot at the load event, 9 times of 9 before the faces
    were in, so the page holds that event back until each face it names has
    loaded.
  - Shown red in all three: a document that always runs `vertical-rl`, a
    caret that always finds slot 0, the theme before its TOC was pinned,
    joined forms turned off, marks set sideways and the stem shift taken out.
  - `script-centres` finds the Mongolian stem by colour, and its tolerance is
    100 of 255 in Firefox and WebKit where Chrome keeps 90: they draw one
    column of the stem's edge lighter, and without it the stem read .06 of a
    cell off. What it allows of a centre, .05 of a cell, is the same in all.
  - Every browser a tool opens now goes through `tools/browser_process.py`.
  - In vertext-theme a scroll bar no longer costs a column of the page's own
    flow a character (#185): in a window with room for the whole measure the
    bar comes out of the gap above the TOC. Before, a column had 33 of its 34
    characters in Firefox (12px bar) and in Chrome with a visible bar (15px);
    the gates had not seen it, as their Chrome hides its bars. The first fix
    set the column's length and so ran columns in a padded card or a box of
    fixed height past the box, with no bar at all (found in review); the one
    kept gives the room to the flow's own strips, and without a bar 1884
    columns and tables measure as before. `theme-geometry` holds both, a page
    that declares its own budget, and that `main` does not scroll down. A
    column in a card, a callout or a tab, or in a window too low, may still
    have a character less beside a bar than without one.

- **In WebKit the marks after a box stay on its line, and a justified bichig
  line ends at the column's end** (#173, #174, #179). Measured in Playwright
  WebKit 2405 (WebKit 27.2) on Linux.
  - A group held the box and one mark after it, as between two marks a
    browser's own rules hold. WebKit moves text those rules hold together as
    one piece and asks the element around the piece whether it may wrap: for
    `sayin」。`, with `。` outside the group, that is the column, so it broke
    inside the group and `」。` began a line. A group now takes up to eight
    marks after the box that may not begin a line, and one opening mark
    before it. Eight is a bound on purpose: a run held whole ran past the
    column's end (#150). In WebKit alone a zero-width space ends the group,
    for an opening quotation mark after it (`“GPT”“中文”`); a copy does not
    have it.
  - The marks that hold to a box lacked `〚〛`, the halfwidth `｢｣｡､` and `･`,
    which stood at line edges beside a box in all three browsers. So did the
    gate's own lists, with `〘〙｟｠`, which is why it had stayed green.
    `beside-a-box` now has 94 probes at 692 placements, all holding in
    Chrome 152, Firefox 153 and WebKit; before the added marks were held 16
    to 18 were red in each, and before this at all 39 more in WebKit.
  - At a line's end WebKit hangs a space's advance and letter spacing but
    counts its word spacing in the line, so .24em of it left every justified
    line 4.3px short. The prose space is now made up with letter spacing,
    and its word spacing is 0: 0.0px short in WebKit, Chrome and Firefox as
    before. A line that ends in two spaces is still short (#183).
  - The cost: in Chrome 152 a line ends early before a box right after a
    held closing quotation mark, `sayin。”Rust`, as it did for `sayin”Rust`.

- **A gate that opens a page leaves no browser running, and excuses only what
  it lists** (#178,
  #182, #184). Playwright's WebKit is started by a script, and the gates
  killed the script alone, so every page measured left a WebKit of 3
  processes and 79 threads; a few runs in one container used up the threads
  of the machine. `tools/browser_process.py` gives a browser a process group
  of its own, kills the group when the page is done or the gate is stopped,
  and fails if anything in it is alive afterwards. A watcher in a third group
  kills it when the gate itself is killed, `kill -9` to its whole group
  included, which a separate group would otherwise have made worse (found in
  review). Three pages of each browser now leave 0; with only the script killed the check is red. A known
  red names the problem and how many there are, so another problem in the
  same case fails the gate. `page-geometry` waits for each face a case names:
  WebKit asks for a fallback face only after layout, and the old wait, until
  no face was loading, could end before that. With the Han face 0.4s late
  the old wait fails 3 runs of 3 and the new one none; a face that never
  loads is still red. `cell-advance`, never
  shown red in WebKit before, is: with 2px of letter spacing on the marks
  it reports 306 problems there, and as many in Chrome.

- **The Dart binding builds for the platform the host asks for, and CI
  holds it to three Android ABIs** (#171). The build hook refused every
  target but Linux, so `package:vertext` was reachable from a desktop
  Flutter app and from nowhere a Flutter app usually goes; nothing in CI
  built for any other platform, so the Android half could have been written
  wrong and every gate would still have been green. The hook now maps
  `(targetOS, targetArchitecture)` to a Rust target — Linux, Android's four
  ABIs, iOS device and simulator, macOS — links Android through the NDK's
  per-API clang wrapper, which is how `minSdkVersion` reaches the linker,
  and stops with what is missing named (`rustup target add <triple>`, a
  macOS host with Xcode, the NDK, the API levels the NDK does hold) rather
  than falling back to the host's library or an empty one. cargo's build
  directory is divided by the platform floor as well as the triple, because
  two builds of one triple at different API levels wrote one path, and the
  library is copied into the configuration's own output directory, so what
  the hook returns cannot be rewritten afterwards. `test/hook_test.dart`
  runs the hook for each target and reads the library back as a binary: its
  ELF machine, the NDK's `.note.android.ident`, no glibc soname, and the API
  level out of that note at 21 and at 35 — 21 tests, of which 11 go red
  against the hook before this and 2 against a hook that ignores the
  asked-for API level. `gate/android-toolchain` unpacks NDK r28c, pinned by
  Google's published sha1 and by the sha256 of the bytes that matched it
  (the version Flutter 3.47.2 itself defaults to), adds the three ABIs'
  standard libraries and asserts the NDK is there so the Android cases
  cannot skip; `gate/dart-parity` gained `dart analyze`. Run 268, 6m12s with
  the NDK downloaded. Nothing loads the library on Android in CI: the runner
  is a container with no `/dev/kvm` and no privileged flag, so it cannot host
  an emulator, and no device is attached to that machine or reachable from it
  for `adb` to use — checked, not assumed. Run by hand on
  the commit that divides the build directory by the platform floor: a
  Flutter application built against the binding and run on an
  Android emulator (API 36, x86-64, `flutter build apk --target-platform
  android-x64`) laid `山川异域，风月同天` out as the same nine slots Linux
  gives, with the library reporting 0.6.0-dev; with the binding's version
  set to 0.4.0 and the library left at 0.6.0-dev the same application was
  refused, naming both. The arm64 library was built and bundled into an APK
  by hand and loaded nowhere: there is no arm64 device here.

## Not sealed

- **Inline code is still flattened in a vertical column, and a range is
  only kept, not restyled** (#167). `` `x` `` arrives as its text. A
  superscript or a subscript is raised by the browser, which makes its
  line taller: measured, a column with `H~2~O` in it stood further from
  the next than CLReq's usual gap, and moving it without the extra height
  pulled its line too close; `page-geometry` does not hold such a
  paragraph to the gap. A superscript in a Latin word at a column's head
  reaches 4px above the column on a Quarto page in Chrome 152, where the
  browser raises it; the gate measures the word's slot, not the raised
  figure. A partial emphasis in a Latin word followed in the same word
  by a link that runs on past it takes the whole word, as the link does:
  the filter takes the ranges in the order their marks come back, and in
  the word the emphasis would come second. A link or emphasis broken across two columns is two
  elements, and only the first keeps the id. Two `0.6.0-dev` builds accept
  each other by design, so a dev binary from before this is not refused:
  it sets each mark in a slot of its own, and an element built around them
  opened in one slot and closed in another. The filter now finds a slot
  holding nothing but a mark, warns, and keeps the text alone, with an
  empty slot where each mark stood; `filter-golden` runs such a binary.
  Safari was not run.

- **The binding is built for Apple's targets nowhere, and run on Android
  only by hand** (#171). iOS and macOS are mapped by the hook and have never
  been built: Rust emits their code anywhere and links them only on a macOS
  host, and there is none here. Whether this project gets a macOS runner is
  Bayanasar's to decide, not this binding's. On Android, CI shows that the
  library cross-compiles and is the library it claims to be, and nothing
  more; the emulator run above is one person's, on one ABI, on one API
  level, and it is not repeated by any gate. armeabi-v7a has been built and
  never loaded. A phone's own run — a real device, not an emulator — has not
  happened.

- **Callouts and tabsets are measured at one window, and Safari not at
  all.** `page-geometry` checks every kind and appearance of callout and a
  three-pane tabset of prose, in both modes and both progressions, at
  900x700, with Han text in each (#160). A callout or a tab holding code
  or an image, a callout nested in another, and Mongolian text in them are
  not measured. The cap on a column in a box without `round()` was not run
  in a browser that lacks it. Safari was not run for any of M24. A
  callout's accent bar takes Quarto's default colours, not a document's
  own `$callout-color-*` (#159). The docs site's crew cards need their
  stylesheet in logical properties to look right vertically; that change
  is the site's, after it takes 0.5.0.

- **The lesson site built on this engine has not moved to the declared
  measure** (#26). It sets `--vertext-column-height: calc(100% - 2rem)`
  directly, which overrides the engine's budget, so its pages still follow the
  window: 30 to 96 characters a column on one lesson across the windows
  measured. Moving it means declaring only the space
  (`--vertext-column-theme-height`) and rebuilding and re-sealing its pages,
  which is a change in that repository.
- **A mismatched pair is now refused, not rendered** (#9, step 3). The rule
  below was tightened for pre-releases and a fourth declaration; see "Main no
  longer claims a released version". `vertext --version` printed `vertext
  0.2.0` at the time, and the filter asks for it once per document before it
  sends anything: if the binary does not speak the filter's `WIRE_VERSION` —
  MAJOR.MINOR, because the protocol is what has to match and a patch does not
  move it — the document is left horizontal with a warning naming both
  versions. Degrade, never raise: the same path a missing binary already took,
  for the same reason.

  `tools/filter-golden.py` presents two binaries it must refuse — one reporting
  another release, one too old to know `--version` at all, which reads the empty
  stdin and prints an empty render, and is why the filter's pattern is anchored
  to the word `vertext` rather than hunting for digits. Both are refused, with
  no spans emitted.

  The three version declarations — `Cargo.toml`, `_extension.yml`, the filter's
  `WIRE_VERSION` — were equal by coincidence, all three hand-typed. The same
  gate now asserts they are one version: shown red by setting `WIRE_VERSION` to
  `0.2`, where the handshake refuses the very binary it ships with.

  **It guards ONE direction, and the wording matters.** A 0.2 filter refuses a
  binary that is not 0.2. A 0.1 filter has no handshake in it at all and will
  drive a 0.2 binary straight into misplaced text, exactly as before — the old
  half cannot be taught. So "the two refuse each other" is false, and saying it
  would leave the next person believing both directions are held. The direction
  that is not held closes only by release discipline: both halves installed from
  one artifact, which is #9's steps 1 and 2.

  The binary this really guards against is 0.1, which has no `--version` branch
  and reads stdin instead — so asking it for a version could have meant asking
  it to WAIT, and a hung site build is harder to attribute than wrong text,
  because wrong text at least appears. It does not hang, and that is measured,
  not assumed: a real 0.1 binary built from `4f6ea5b`, first on PATH, through
  the real filter under pandoc — **exit 0 in under a second, no spans, and the
  refusal on stderr**. `pandoc.pipe` closes the child's stdin, so the read
  returns at once. The gate keeps that shape under a stub with a 60s timeout, so
  a host whose pipe stops closing stdin shows up as a red test rather than a
  build that hangs for as long as someone will wait.

  What this does NOT do is make the mismatch impossible, which is what #9 is
  actually for: two consumers still install the two halves separately, so there
  is still a pair to mismatch. This is the second line of defence the issue
  asks for, built before the first.
- **A sign between two words breaks from its number.** `30°C` is three slots,
  and a line may fall after `30`. Joining `°` to either word would set two
  Latin slots side by side, which the slot census forbids; CLReq 6.1.2.2 is
  Partial for it.

- **The pause marks' regional placement is the page's to supply.** vertext
  ships no CJK face, and pandoc writes `lang=""` for a document that declares
  no language; Noto Sans SC keeps the Mainland corner under `zh-TW`. A Taiwan
  or Hong Kong page needs a Taiwan face and its language declared, so CLReq
  2.1.2 is Partial.

- **Justification is measured in Chrome, Firefox and Linux WebKit, not in
  Safari.** Firefox's is off where a line's kept trailing space hangs after
  boxes: a justified line of bichig ended up to 5.9px past the column's end
  in Firefox 140 and 7.8px in 153, one ending in a doubled space a space
  short, and twenty-two 37.13px boxes with `pre-wrap` spaces in plain
  horizontal text ran 2.27px past (0 with `white-space: normal`, which would
  join a doubled space; 0 in Chrome either way). The other spaces of the
  line short by a space differ by up to 1.2px in Firefox 140 and 0.3px in
  153. The gate holds a justified line's end in Firefox to half a cell more
  than in Chrome, its spaces to a tenth of a cell more. Playwright WebKit
  2405 (WebKit 27.2) on Linux, which does not apply `text-justify`, justifies
  a column of bichig alone and no other, as the stylesheet asks there. Every
  line but the last ends at the column's end, except one that ends in a
  doubled space: WebKit hangs only the second, so it ends 10.4px and 12.3px
  short in the two cases that have one (#183, a known red). Safari on macOS and iOS was not run.

- **Safari runs no gate.** All eight browser gates run in Playwright WebKit
  2405 (WebKit 27.2) on Linux, which is WebKit's layout engine and not Safari:
  its font back end, shaping and system faces differ, so what an iPhone draws
  is still unmeasured. A gate on macOS needs a macOS runner (#177).
  One rule of the stylesheet is for WebKit alone, so for Safari too, and has
  been seen in the Linux build only: the zero-width space that ends a group
  of marks (`.vertext-nobreak::after`). A page's letter spacing does not
  widen it there: 0px at 2px of spacing.

- **Two known reds in WebKit on Linux.** Neither overlaps text or misorders
  columns.
  - A justified bichig line that ends in a doubled space ends 10px to 12px
    short (#183).
  - An upright character is drawn .12em too far down its column and .06em to
    the right, on a page without vertext too: WebKit there places it by its
    horizontal origin (#187). A mark moves with the character beside it. Han
    then stands .10 of a cell off the Mongolian stem at a 24px cell, .03 at
    48px. CSS that moved it back would move it in Chrome and Firefox.

## Decisions

- 2026-12-02 **A Div with a class is a box on a vertical page; one with no
  class joins the running text.** A class is how an author names a thing to
  style, and with it kept the page and its vertical copy share one structure
  and one stylesheet; the maintainer asked that the two differ by one tag. A
  bare Div is most often a language or an id, which never meant a box, and
  leaving it in the strip keeps code beside prose crossing the wire.

- 2026-10-26 **A Mongolian paragraph is justified by the browser at its
  spaces; a Chinese one is not** (#104, #105). The browser breaks the lines,
  so it justifies them too, as the split in CONFORMANCE has it, and the
  stylesheet now asks it to for `vertical-lr` prose. That took the space out
  of its box: the browser stretches text and not boxes, and a box let a line
  begin with a space. `pre-wrap` rather than `normal`, because `normal`
  collapses a doubled space and a copy loses it. `inter-word` rather than
  `auto`, because `auto` spaces Han apart, which MLReq 7.3.4 rules out.
  Chinese stays unjustified: CLReq 6.2.2 reduces first, a mark at a line's
  end to half a character among them, and only then adds space, while
  `text-justify` only adds; and justifying Chinese would change every
  Chinese page. Revisit if the engine ever measures. A column with text in
  it is justified only where `inter-word` applies (#108): elsewhere it would
  space the Han, which main never did, so there it keeps main's setting. And
  the space is set in the Mongolian face the stylesheet ships (#109) rather
  than at no size, which left it no box across the line.

- 2026-10-14 **A defect found in a release commit's review is fixed on top
  of it, and the tag goes to the new head** (#100, Bayanasar's call).
  Putting the fix before `1bb6113` and rebuilding the release commit would
  have meant force-pushing a branch under review and reviewing again hashes
  already checked. Fixing forward leaves one commit that declares 0.3.0 and
  is not 0.3.0; the version gate refuses to name an archive for it once the
  tag is elsewhere, and the Sealed entry for 0.3.0 names the commit that is
  the release.

- 2026-10-07 **A host finds slots by class, never by their place among a
  column's children** (#85). Each slot is one `span.vertext-<kind>`, in
  document order, and its parent is either the column or a
  `span.vertext-nobreak`, which holds a box and the marks beside it on one
  line and is not a slot. Until 0.3.0 every slot was a direct child of its
  column, and both readers in this tree that found slots by position (the
  caret example and `wasm-parity`) broke when the group was added; a host
  outside it would break the same way, so the 0.3.0 release notes say so.
  Counting `span:not(.vertext-nobreak)`, or any `vertext-` class other than
  that one, finds the slots under either parent. Chosen over setting the
  group's marks some other way because the line may break on either side of
  an inline-block, and only an element around the box and its marks keeps
  the break out (see the #85 entry under Sealed).

- 2026-09-12 **The filter ships to `quarto add` as a zip attached to the tagged
  release, not as an `_extensions/` copy at the repository root** — because the
  tree already holds the source and the copy the theme must vendor, and those
  two have drifted once (#25); a third copy is a third thing to keep equal,
  while an archive built from the source at release time cannot drift. The
  version is in the file name so the filter and the binary are visibly one
  release.

- 2026-09-12 **Column length is a declared number of characters, capped by the
  space on the page, default 34** (#26) — because a length that follows the
  window is not a measure: on one lesson page it ran 30 to 96 characters across
  ordinary windows, so one document was a different page on each screen. A
  fixed length without the cap runs under the chrome on a short window. Chosen
  over following the window and over filling the space after all three were
  built as real pages and read. 34 because 34 cells of 18px is the 612px the
  old `34em` gave, so a page that declares nothing keeps its measure.

- 2026-08-29 **The U+202F fix was merged knowing it left one shape worse than it
  found it**: `ᠢᠢ<U+202F>is written` measured right on `1ac79f0` and wrong on
  `0e38451`. A sealed, correct fix does not wait on an adjacent pre-existing
  defect of the same severity, and `bichig + U+202F + Latin` is rarer in real
  text than the shapes already broken — the separator exists to carry a
  Mongolian suffix. The debt stood until #4 landed; `3df71a8` landed it and
  `ᠢᠢ<U+202F>is written` is now one of the shapes the slot-count invariant
  walks. Closed 2026-09-02.

- 2026-09-02 **Line breaking and kinsoku are the host's, and the boundary is
  now written down** (issue #11, Bayanasar's call). Not a deferral: forbidding a
  column from opening with `。` means owning where the column ends, which means
  measuring, which means fonts at layout time — and a core that holds fonts is
  no longer a core that crosses `wasm32` with no I/O. The alternative on the
  table was pulling break decisions into `vertext-core`; it was not taken, and
  the reason it would ever be taken is print, where there is no browser to
  delegate to. The one state nobody could defend was having neither the feature
  nor the boundary in writing.

- 2026-09-02 **The shaping golden is held to Noto Sans Mongolian, vendored**
  (issue #7). Licensing decided it: Mongolian Baiti has the widest install base
  and Menksoft is what Inner Mongolian print actually looks like, and neither
  can ship with the tests — a golden nobody outside this machine can run is not
  a seal. Noto is OFL 1.1, so `goldens/fonts/` carries the face itself and the
  golden is checksummed against it. Two things the run then settled, neither of
  which the issue had right:
  **U+202F is invisible to the font.** Stem and suffix take the same forms
  across it as across a plain space (`…L.fina nnbsp AO.init A.fina`), and it
  measures a full em, exactly like a space. The font will never carry the
  no-break; keeping the joint in one span is doing all of the work, and the
  golden can only pin `nnbsp` against `space` as glyph names.
  **U+180E detaches, and that is correct.** The issue said the letters either
  side "must still join". They must not: the separator exists to cut a final
  vowel loose, and the font does it at zero advance — `ᠨ` takes `A.fina` and the
  vowel `AA.isol`, against `A.medi` + `A.fina` for the same letters written
  without it. Zero advance means the word measures the same either way.

## Open

- **CI logs still cannot be read back, but a red now names its gate** (#32).
  `actions/runs`, `actions/jobs` and `actions/workflows` all return 404 on this
  instance — Forgejo 11.0.16 — and only `actions/tasks` answers, with status and
  no log text. That is unchanged and is not ours to fix.

  What changed is the question a reviewer can get answered. Every gate step in
  `ci.yml` now carries an `id`, and a last step running under `if: always()`
  writes one commit status per gate through the API that does answer:

      GET /api/v1/repos/{owner}/{repo}/commits/<sha>/statuses
        failure  gate/filter-copies    failure in this run
        warning  gate/delivery-golden  skipped in this run
        success  gate/engine           success in this run

  That is a real run — run **31** on `19ec07a`, red on purpose by appending one
  line to the theme's vendored filter, the exact drift #25 was filed for. Run
  **30** on `33e2519` is the green it followed, and the revert is green again.
  Forgejo hands the job a usable `secrets.GITHUB_TOKEN`; no repository secret
  had to be created, which was the one thing this might have needed a decision
  for. The gate list has no second copy: it is the ids, so a gate added later
  reports itself.

  Two things this does not do. It does not recover the log text, so *why* a gate
  failed is still reproduced locally. And a reporter that cannot report exits
  non-zero rather than passing quietly — it cannot mask a gate failure, since
  the gate's own step has already failed by then.

  CI also runs on **every branch** now, not only `main` and pull requests. Under
  C14 a work branch carries a milestone's commits for days before any MR exists,
  and until this it ran no gate until the MR opened.

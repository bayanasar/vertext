#!/usr/bin/env python3
"""Build the archive a browser host takes vertext-wasm from (#46).

    vertext-wasm-<version>.zip
      vertext.mjs
      vertext.wasm

The module and its glue are two halves of one release, like the Quarto filter
and the binary, and they travel as two files. So they ship together, attached
to the tagged release beside `vertext-quarto-<version>.zip`, and the glue
refuses a module whose MAJOR.MINOR is not its own `WIRE_VERSION`. The crate is
`publish = false`: a C-ABI `.wasm` has no business going out through crates.io,
and this archive is the one official place to take it from.

The builder refuses to write the archive when

- the version declarations disagree (tools/versions.py), or the version is
  already tagged and HEAD is not that tag (a release version no tag names
  yet, a release commit under review, is built and checked in full and the
  archive named `+untagged`),
- the module does not load through the glue, which runs the handshake itself,
- or the module still carries a path from the machine that built it.

The last one is not hypothetical. A release `.wasm` keeps the source location
of every panic site, and for dependencies that is the absolute path of the
crate under `$CARGO_HOME` -- a build-machine home directory, in a published
file. The standard library's own sites read `/rustc/<commit-hash>/library/...`
on every machine, except that a toolchain with the `rust-src` component
installed maps that prefix back to its local copy of the source, and the
generic code instantiated in vertext then names a path under the sysroot. The
module is built here with all three prefixes remapped (cargo home, checkout,
and the sysroot's `rust-src`, back to the `/rustc/<commit-hash>` it stands
for), into its own target directory so the development build is left alone,
and then checked.

The zip is reproducible in the same way as the filter's: sorted entries, fixed
timestamps, constant permissions. With the paths remapped the module no longer
depends on where the checkout or the cargo home is, so one toolchain gives one
sha256 on any machine.

Usage
-----
    python3 tools/wasm-archive.py              # writes target/wasm-archive/
    python3 tools/wasm-archive.py --out DIR
"""

import argparse
import hashlib
import os
import pathlib
import subprocess
import sys
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import versions  # noqa: E402  (tools/versions.py)

ROOT = pathlib.Path(__file__).resolve().parent.parent
GLUE = ROOT / "examples" / "wasm" / "vertext.mjs"
TARGET = ROOT / "target" / "wasm-archive-build"
MODULE = TARGET / "wasm32-unknown-unknown" / "release" / "vertext_wasm.wasm"
# The names a host gets from the archive. tools/wasm-caret.py serves the demo
# under the same ones.
GLUE_NAME = "vertext.mjs"
MODULE_NAME = "vertext.wasm"
# 1980-01-01 is the earliest time a zip entry can carry.
EPOCH = (1980, 1, 1, 0, 0, 0)


def rustc_facts():
    """The sysroot and commit hash of the rustc cargo will run here."""
    rustc = os.environ.get("RUSTC", "rustc")
    sysroot = subprocess.run([rustc, "--print", "sysroot"], cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout.strip()
    version = subprocess.run([rustc, "-vV"], cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout
    commit = next((line.split(":", 1)[1].strip() for line in version.splitlines()
                   if line.startswith("commit-hash:")), "unknown")
    return pathlib.Path(sysroot), commit


def inside(prefix, names):
    """What a path under `prefix` begins with, as bytes to look for.

    A path inside a directory is the directory, a slash and one of its entries.
    Looking for the bare prefix instead finds it inside paths that are fine: a
    checkout at `/src` would match every `library/core/src/...` the standard
    library carries."""
    return [f"{prefix}/{name}/".encode() for name in names]


def build():
    home = pathlib.Path.home()
    cargo_home = pathlib.Path(os.environ.get("CARGO_HOME", home / ".cargo")).resolve()
    sysroot, commit = rustc_facts()
    rust_src = sysroot / "lib" / "rustlib" / "src" / "rust"
    # Each prefix, what it becomes, and the entries a path under it starts with.
    remaps = [(cargo_home, "/cargo", ["registry", "git"]),
              (ROOT, "/vertext", [entry.name for entry in ROOT.iterdir()]),
              (rust_src, f"/rustc/{commit}", ["library"])]
    flags = [f"--remap-path-prefix={prefix}={to}" for prefix, to, _ in remaps]
    env = dict(os.environ, CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags))
    env.pop("RUSTFLAGS", None)
    subprocess.run(["cargo", "build", "--release", "--quiet", "-p", "vertext-wasm",
                    "--target", "wasm32-unknown-unknown", "--target-dir", str(TARGET)],
                   cwd=ROOT, env=env, check=True)
    # What must not survive: a path under any prefix just remapped (unless it
    # was already what it is remapped to, as with a checkout at /vertext), the
    # sysroot, and any home directory. A container may run with HOME=/, which
    # would match every module.
    paths = [p for prefix, to, names in remaps if str(prefix) != to
             for p in inside(prefix, names)]
    paths += inside(sysroot, ["lib"])
    if str(home) != "/":
        paths.append(f"{home}/".encode())
    return paths + [b"/home/", b"/Users/", b"/root/"]


def handshake():
    """The version the module reports through the glue's own load()."""
    script = ("import { readFileSync } from 'node:fs';"
              f"const {{ load }} = await import({GLUE.as_uri()!r});"
              f"console.log((await load(readFileSync({str(MODULE)!r}))).version);")
    done = subprocess.run(["node", "--input-type=module", "-e", script],
                          capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"the module does not load through the glue:\n{done.stderr.strip()[-600:]}")
    return done.stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "target" / "wasm-archive"))
    args = ap.parse_args()

    disagree = versions.check()
    if disagree:
        sys.exit("\n".join(disagree))
    version = versions.version()
    # A release commit under review builds and checks everything, and only
    # the release name waits for the tag.
    suffix, problem = versions.archive_suffix_at_head(version)
    if suffix is None:
        sys.exit(f"refusing to name an archive for {version}: {problem}")

    forbidden = build()
    module = MODULE.read_bytes()
    leaked = sorted({f.decode() for f in forbidden if f in module})
    if leaked:
        sys.exit(f"{MODULE.name} still carries build-machine paths: {leaked}")

    reported = handshake()
    if reported != version:
        sys.exit(f"the module reports {reported}, not {version}")

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    archive = out / f"vertext-wasm-{version}{suffix}.zip"
    files = {GLUE_NAME: GLUE.read_bytes(), MODULE_NAME: module}
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            zf.writestr(info, files[name])

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    shown = archive.relative_to(ROOT) if archive.is_relative_to(ROOT) else archive
    print(f"{shown}  sha256 {digest}")
    if suffix:
        print(f"not the release name: HEAD is not tagged v{version} yet")
    return 0


if __name__ == "__main__":
    sys.exit(main())

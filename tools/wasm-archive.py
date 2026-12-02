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
    python3 tools/wasm-archive.py --self-test  # the path rules, no build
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


def remaps(cargo_home, root, root_entries, rust_src, commit):
    """(prefix, what it becomes, the entries a path under it starts with).

    rustc applies the last `--remap-path-prefix` that matches a path, so the
    longest prefix goes last: with `$CARGO_HOME` inside the checkout, a
    dependency must still become `/cargo/...`, not `/vertext/.cargo/...`."""
    found = [(pathlib.Path(cargo_home), "/cargo", ["registry", "git"]),
             (pathlib.Path(root), "/vertext", list(root_entries)),
             (pathlib.Path(rust_src), f"/rustc/{commit}", ["library"])]
    return sorted(found, key=lambda remap: len(str(remap[0])))


def forbidden_paths(remapped, sysroot, home):
    """What must not survive in the module: a path under any prefix that was
    remapped (unless it already was what it is remapped to, as with a checkout
    at /vertext), the sysroot, and any home directory. A container may run
    with HOME=/, which would match every module."""
    paths = [p for prefix, to, names in remapped if str(prefix) != to
             for p in inside(prefix, names)]
    paths += inside(sysroot, ["lib"])
    if str(home) != "/":
        paths.append(f"{home}/".encode())
    return paths + [b"/home/", b"/Users/", b"/root/"]


def leaks(module, forbidden):
    return sorted({f.decode() for f in forbidden if f in module})


def build():
    home = pathlib.Path.home()
    cargo_home = pathlib.Path(os.environ.get("CARGO_HOME", home / ".cargo")).resolve()
    sysroot, commit = rustc_facts()
    rust_src = sysroot / "lib" / "rustlib" / "src" / "rust"
    remapped = remaps(cargo_home, ROOT, [entry.name for entry in ROOT.iterdir()],
                      rust_src, commit)
    flags = [f"--remap-path-prefix={prefix}={to}" for prefix, to, _ in remapped]
    env = dict(os.environ, CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags))
    env.pop("RUSTFLAGS", None)
    subprocess.run(["cargo", "build", "--release", "--quiet", "-p", "vertext-wasm",
                    "--target", "wasm32-unknown-unknown", "--target-dir", str(TARGET)],
                   cwd=ROOT, env=env, check=True)
    return forbidden_paths(remapped, sysroot, home)


def self_test():
    """The path rules on made-up modules, without a build. Each case is a
    module's bytes and the leaks it must report."""
    std = b"/rustc/abc/library/core/src/fmt.rs"
    dep = b"/cargo/registry/src/index.crates.io-0/unicode-segmentation-1.0/src/lib.rs"
    sysroot = "/opt/rust"
    checkout_at_src = forbidden_paths(
        remaps("/opt/cargo", "/src", ["crates", "tools"], f"{sysroot}/lib/rustlib/src/rust", "abc"),
        sysroot, "/")
    at_vertext = forbidden_paths(
        remaps("/opt/cargo", "/vertext", ["crates"], f"{sysroot}/lib/rustlib/src/rust", "abc"),
        sysroot, "/")
    cases = [
        ("a checkout at /src, clean module", checkout_at_src, std + dep, []),
        ("a checkout at /src, its own path left", checkout_at_src,
         std + b"/src/crates/vertext-core/src/lib.rs", ["/src/crates/"]),
        ("rust-src left unremapped", checkout_at_src,
         b"/opt/rust/lib/rustlib/src/rust/library/std/src/thread/local.rs",
         ["/opt/rust/lib/", "/opt/rust/lib/rustlib/src/rust/library/"]),
        ("cargo home left unremapped", checkout_at_src,
         b"/opt/cargo/registry/src/x/lib.rs", ["/opt/cargo/registry/"]),
        ("a checkout at /vertext is already remapped", at_vertext,
         b"/vertext/crates/vertext-core/src/lib.rs", []),
        ("a home directory", checkout_at_src, b"/home/someone/x.rs", ["/home/"]),
    ]
    failed = [f"{name}: got {got}, want {want}" for name, forbidden, module, want in cases
              if (got := leaks(module, forbidden)) != want]
    order = [to for _, to, _ in remaps("/w/.cargo", "/w", [], "/r/lib/rustlib/src/rust", "abc")]
    if order.index("/cargo") < order.index("/vertext"):
        failed.append(f"cargo home inside the checkout is remapped first: {order}")
    for line in failed:
        print(line)
    print(f"{len(cases) + 1 - len(failed)} of {len(cases) + 1} path cases hold")
    return 1 if failed else 0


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
    ap.add_argument("--self-test", action="store_true",
                    help="check the path rules on made-up modules and exit")
    args = ap.parse_args()
    if args.self_test:
        return self_test()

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
    leaked = leaks(module, forbidden)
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

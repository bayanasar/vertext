# vertext for Dart

The slots vertext lays out, for a Dart or Flutter host that shapes and paints
text itself. It is a binding and nothing else: no widgets, no painting, no
fonts. A Flutter layout theme sits on top of it.

```dart
import 'package:vertext/vertext.dart';

switch (layout('山川异域，风月同天')) {
  case Vertical(:final progression, :final columns):
    // Columns in source order; `progression` says which side the first is on.
    // Each slot has a kind (upright, latin, mongolian, space, vform, corner,
    // neutral, combine), the text it shows, and its range in the string, in
    // UTF-16.
  case Horizontal():
    // vertext would set this text horizontally: draw it as ordinary text.
}
```

The slots are the ones the page renderer draws for the same text, classified
by the same table, so a Flutter page and a web page cut a text the same way.
What needs a font stays with the host: shaping each slot, measuring it,
breaking a column into lines, painting and hit-testing. Three things a host
must not do with them: rotate a whole run (orientation is per slot; a
Mongolian run turns as one slot), substitute a character (a vertical
punctuation form is a view of the author's character, never a replacement),
or assume the progression.

## Building

The native half is `crates/vertext-ffi` in this repository. A build hook
compiles it with cargo for whichever platform the Dart or Flutter SDK asks
for, so a consumer places no library by hand; it needs a Rust toolchain on
PATH, the target's standard library (`rustup target add <triple>`), and, for
Android, the NDK. A platform the hook cannot build stops the build and names
what is missing; it never substitutes the host's library.

### Where each platform has been built, and where it has been run

Two different claims, kept apart on purpose: a library that cross-compiles
is not a library that has been seen to load and answer.

| Platform | Architecture | Rust target | Built | Run |
|---|---|---|---|---|
| Linux | x86-64 | `x86_64-unknown-linux-gnu` | CI, every push | CI, every push (`dart test`, `tool/parity.dart`) |
| Linux | arm64 | `aarch64-unknown-linux-gnu` | never — no arm64 runner | never |
| Android | arm64-v8a | `aarch64-linux-android` | CI, every push | bundled into an APK by hand; not loaded — no arm64 device |
| Android | armeabi-v7a | `armv7-linux-androideabi` | CI, every push | never |
| Android | x86-64 | `x86_64-linux-android` | CI, every push | by hand, on an emulator — see below |
| Android | x86 | `i686-linux-android` | never — Flutter stopped asking for it | never |
| iOS | arm64, device | `aarch64-apple-ios` | never — needs a macOS host | never |
| iOS | arm64, simulator | `aarch64-apple-ios-sim` | never — needs a macOS host | never |
| iOS | x86-64, simulator | `x86_64-apple-ios` | never — needs a macOS host | never |
| macOS | arm64, x86-64 | `*-apple-darwin` | never — needs a macOS host | never |

"Built in CI" means the hook was run for that target and the library it
produced was read back: an ELF for that machine, carrying the NDK's
`.note.android.ident` and no glibc soname, so the host's own library cannot
pass for it (`test/hook_test.dart`). It says nothing about loading.

Nothing here is run on Android by CI. The runner is a container on one Linux
machine with no `/dev/kvm` passed into it and no privileged flag, so it
cannot host an emulator; and no device is attached to that machine or
reachable from it, which is what `adb` would need instead. An Android run is therefore a person's
run, and `PROGRESS.md` records which commit each one ran on: a Flutter
application calling `layout()` on an Android emulator gave the same slots as
Linux, and a deliberately mismatched handshake was refused there with both
versions named.

Apple's targets are listed because the hook maps them, not because they have
been built: Rust emits their code anywhere and links them only on macOS,
where the Apple SDK lives. Whether this project gets a macOS runner is not a
question this binding answers.

In the Dart 3.13 SDK, hooks run with a filtered environment that drops
`RUSTUP_HOME` and `CARGO_HOME`. Where the hook receives either, it uses it as
given; otherwise, if the cargo on PATH is a rustup proxy, it recovers both from
there, and a cargo that is not rustup's needs neither. Where that is wrong,
name them in the application's `pubspec.yaml`:

```yaml
hooks:
  user_defines:
    vertext:
      rustup_home: /path/to/rustup
      cargo_home: /path/to/cargo
```

The binding and the library carry the same version handshake as the Quarto
filter and the binary: a library from another release is refused with both
versions named. The handshake is in Dart and runs wherever the library
loads, so it is the same check on a phone as on a desktop.

For Android the hook needs the NDK. It links through the clang wrapper the
NDK ships for each API level, and names the levels it found when the one the
application asks for is not among them. The one release it has been run with
is r28c (28.2.13676358), in CI and by hand. Flutter passes the NDK it
resolved from the Android SDK. A host that passes no C compiler names it:

```yaml
hooks:
  user_defines:
    vertext:
      android_ndk: /path/to/Android/sdk/ndk/28.2.13676358
```

## Testing

```sh
cd bindings/dart
dart test
```

`dart test` loads a library for the machine it runs on, so the other
platforms are checked in `test/hook_test.dart` by running the hook for each
and reading the library it produced. The Android targets need an NDK and
their Rust standard libraries, and skip themselves without:

```sh
rustup target add aarch64-linux-android armv7-linux-androideabi x86_64-linux-android
VERTEXT_ANDROID_NDK=/path/to/Android/sdk/ndk/28.2.13676358 dart test
```

`ANDROID_NDK_ROOT` and `ANDROID_NDK_HOME` are read too, in that order.

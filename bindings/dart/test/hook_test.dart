// What the build hook builds, for each platform a host can ask for.
//
// `dart test` can only load a library for the machine it runs on, so the
// other platforms are checked at the only place a pure-Dart gate can reach
// them: the hook itself. For each target the hook is run as the SDK runs it,
// and the library it hands back is read as a binary — its container, its
// machine, and whose libc it was linked against. A hook that quietly handed
// back the host's library would pass every test that only calls `layout()`.
//
// The Android builds need an NDK, which no pure-Dart SDK ships. Where
// `VERTEXT_ANDROID_NDK` (or `ANDROID_NDK_ROOT`, or `ANDROID_NDK_HOME`) names
// one, they run; where none does, they are skipped and say so, because a
// silent pass here would read as evidence.

@TestOn('vm')
library;

import 'dart:io';
import 'dart:typed_data';

import 'package:code_assets/code_assets.dart';
import 'package:hooks/hooks.dart';
import 'package:test/test.dart';

import '../hook/build.dart' as hook;

/// ELF `e_machine` values, from the System V ABI.
const _machineArm = 40;
const _machineX64 = 62;
const _machineArm64 = 183;

/// The NDK a host would pass, if this machine has one.
final _ndk = () {
  for (final name in [
    'VERTEXT_ANDROID_NDK',
    'ANDROID_NDK_ROOT',
    'ANDROID_NDK_HOME',
  ]) {
    final value = Platform.environment[name];
    if (value == null || value.isEmpty) continue;
    final prebuilt = Directory(
      '$value/toolchains/llvm/prebuilt',
    ).listSync().whereType<Directory>().toList();
    if (prebuilt.length == 1) return Directory('$value');
  }
  return null;
}();

String? get _needsNdk => _ndk == null
    ? 'no NDK: set VERTEXT_ANDROID_NDK to one to run the Android targets'
    : null;

/// The NDK's `bin`, the way Flutter finds it: one host toolchain under
/// `toolchains/llvm/prebuilt`.
Directory get _ndkBin {
  final hosts = Directory(
    '${_ndk!.path}/toolchains/llvm/prebuilt',
  ).listSync().whereType<Directory>().toList();
  return Directory('${hosts.single.path}/bin');
}

/// The compiler configuration Flutter hands a hook for an Android build.
CCompilerConfig get _ndkCompiler => CCompilerConfig(
  compiler: Uri.file('${_ndkBin.path}/clang'),
  linker: Uri.file('${_ndkBin.path}/ld.lld'),
  archiver: Uri.file('${_ndkBin.path}/llvm-ar'),
);

/// Runs the hook for one target and hands back the library it bundled.
///
/// `testCodeBuildHook` validates the output as the SDK does, which includes
/// reading the library's own architecture: a library for the wrong machine
/// fails before [check] is reached.
Future<Uint8List> _libraryFor({
  required OS targetOS,
  required Architecture targetArchitecture,
  IOSSdk? targetIOSSdk,
  int targetAndroidNdkApi = 24,
  CCompilerConfig? cCompiler,
  PackageUserDefines? userDefines,
}) async {
  late Uint8List bytes;
  await testCodeBuildHook(
    mainMethod: hook.main,
    targetOS: targetOS,
    targetArchitecture: targetArchitecture,
    targetIOSSdk: targetIOSSdk ?? IOSSdk.iPhoneOS,
    targetAndroidNdkApi: targetAndroidNdkApi,
    cCompiler: cCompiler,
    userDefines: userDefines,
    check: (input, output) {
      final assets = output.assets.code.toList();
      expect(assets, hasLength(1));
      bytes = File.fromUri(assets.single.file!).readAsBytesSync();
    },
  );
  return bytes;
}

/// The `e_machine` of an ELF file, checked to be an ELF first.
int _elfMachine(Uint8List bytes) {
  expect(bytes.sublist(0, 4), [
    0x7f,
    0x45,
    0x4c,
    0x46,
  ], reason: 'not an ELF file');
  final endian = bytes[5] == 1 ? Endian.little : Endian.big;
  return ByteData.sublistView(bytes, 0, 20).getUint16(18, endian);
}

/// Whether [haystack] holds [needle] as a byte sequence.
bool _holds(Uint8List haystack, String needle) {
  final bytes = needle.codeUnits;
  outer:
  for (var at = 0; at + bytes.length <= haystack.length; at++) {
    for (var i = 0; i < bytes.length; i++) {
      if (haystack[at + i] != bytes[i]) continue outer;
    }
    return true;
  }
  return false;
}

/// The NDK stamps every library it links with this section; the GNU linker
/// does not. It is what tells an Android x86-64 library from a Linux one,
/// which share a machine value and so look alike to an architecture check.
bool _builtForAndroid(Uint8List bytes) => _holds(bytes, '.note.android.ident');

/// A glibc library names its libc by soname and an Android one does not.
bool _linkedAgainstGlibc(Uint8List bytes) => _holds(bytes, 'libc.so.6');

/// The Android API level a library was linked for, out of the NDK's note:
/// a note named `Android` whose descriptor opens with the level.
int _androidApiOf(Uint8List bytes) {
  final name = Uint8List.fromList('Android\u0000'.codeUnits);
  for (var at = 12; at + name.length + 4 <= bytes.length; at++) {
    var matched = true;
    for (var i = 0; i < name.length && matched; i++) {
      matched = bytes[at + i] == name[i];
    }
    if (!matched) continue;
    final header = ByteData.sublistView(bytes, at - 12, at);
    // namesz 8 ("Android\0"), and NT_VERSION, which is what the NDK writes.
    if (header.getUint32(0, Endian.little) != 8) continue;
    if (header.getUint32(8, Endian.little) != 1) continue;
    return ByteData.sublistView(
      bytes,
      at + name.length,
      at + name.length + 4,
    ).getUint32(0, Endian.little);
  }
  throw StateError('no Android ident note');
}

void main() {
  group('the target is the host\'s, not the machine\'s', () {
    // Only on a Linux x86-64 host: anywhere else this asks for a target the
    // machine has no cross-toolchain for, and the hook would rightly stop.
    // Android's x86-64 library is the one this is here to be told apart from,
    // and that comparison needs both on one machine.
    test(
      'Linux x64 is built against glibc, not Android\'s libc',
      () async {
        final library = await _libraryFor(
          targetOS: OS.linux,
          targetArchitecture: Architecture.x64,
        );
        expect(_elfMachine(library), _machineX64);
        expect(_linkedAgainstGlibc(library), isTrue);
        expect(_builtForAndroid(library), isFalse);
      },
      skip: OS.current == OS.linux && Architecture.current == Architecture.x64
          ? null
          : 'the host is not Linux x86-64',
      timeout: const Timeout(Duration(minutes: 5)),
    );

    for (final (architecture, machine) in [
      (Architecture.arm64, _machineArm64),
      (Architecture.arm, _machineArm),
      (Architecture.x64, _machineX64),
    ]) {
      test(
        'Android $architecture is built by the NDK for $architecture',
        () async {
          final library = await _libraryFor(
            targetOS: OS.android,
            targetArchitecture: architecture,
            cCompiler: _ndkCompiler,
          );
          expect(_elfMachine(library), machine);
          expect(_builtForAndroid(library), isTrue);
          expect(_linkedAgainstGlibc(library), isFalse);
        },
        skip: _needsNdk,
        timeout: const Timeout(Duration(minutes: 5)),
      );
    }

    // The API level is not a label: it picks the NDK wrapper, which is how
    // the floor reaches the linker at all, and the linker records it. Two
    // levels, because one proves nothing about which way the number
    // travelled — and because they share a triple, so they are also the pair
    // whose build directories must not be one.
    for (final api in [21, 35]) {
      test(
        'a library asked for at API $api is linked for API $api',
        () async {
          final library = await _libraryFor(
            targetOS: OS.android,
            targetArchitecture: Architecture.arm64,
            targetAndroidNdkApi: api,
            cCompiler: _ndkCompiler,
          );
          expect(_androidApiOf(library), api);
        },
        skip: _needsNdk,
        timeout: const Timeout(Duration(minutes: 5)),
      );
    }

    test(
      'a host that passes no compiler names the NDK itself',
      () async {
        final library = await _libraryFor(
          targetOS: OS.android,
          targetArchitecture: Architecture.arm64,
          userDefines: PackageUserDefines(
            workspacePubspec: PackageUserDefinesSource(
              defines: {'android_ndk': _ndk!.path},
              basePath: Directory.current.uri,
            ),
          ),
        );
        expect(_elfMachine(library), _machineArm64);
        expect(_builtForAndroid(library), isTrue);
      },
      skip: _needsNdk,
      timeout: const Timeout(Duration(minutes: 5)),
    );
  });

  group('a target it cannot build stops, naming what is missing', () {
    for (final (os, architecture) in [
      (OS.windows, Architecture.x64),
      (OS.fuchsia, Architecture.arm64),
      (OS.linux, Architecture.riscv64),
    ]) {
      test('$os on $architecture is refused as the pair it is', () {
        expect(
          () => _libraryFor(targetOS: os, targetArchitecture: architecture),
          throwsA(
            isA<UnsupportedError>().having(
              (e) => e.message,
              'message',
              allOf(
                contains('no Rust target for'),
                // The pair, not just the half that is unsupported: a reader
                // adding a platform needs to know which architecture of it
                // the host asked for.
                contains('($os, $architecture)'),
              ),
            ),
          ),
        );
      });
    }

    test('iOS from anywhere but macOS says it needs Xcode', () {
      expect(
        () => _libraryFor(
          targetOS: OS.iOS,
          targetArchitecture: Architecture.arm64,
        ),
        throwsA(
          isA<UnsupportedError>().having(
            (e) => e.message,
            'message',
            allOf(contains('macOS host'), contains('Xcode')),
          ),
        ),
      );
    }, skip: OS.current == OS.macOS ? 'this host is macOS' : null);

    test('Android with no NDK in sight says how to name one', () {
      expect(
        () => _libraryFor(
          targetOS: OS.android,
          targetArchitecture: Architecture.arm64,
        ),
        throwsA(
          isA<StateError>().having(
            (e) => e.message,
            'message',
            allOf(contains('needs the NDK'), contains('android_ndk')),
          ),
        ),
      );
    });

    test('a directory that is not an NDK is named as such', () {
      expect(
        () => _libraryFor(
          targetOS: OS.android,
          targetArchitecture: Architecture.arm64,
          userDefines: PackageUserDefines(
            workspacePubspec: PackageUserDefinesSource(
              defines: {'android_ndk': Directory.current.path},
              basePath: Directory.current.uri,
            ),
          ),
        ),
        throwsA(
          isA<StateError>().having(
            (e) => e.message,
            'message',
            allOf(
              contains('no toolchains/llvm/prebuilt'),
              contains('source.properties'),
            ),
          ),
        ),
      );
    });

    test('an API level the NDK has no linker for lists the ones it has', () {
      expect(
        () => _libraryFor(
          targetOS: OS.android,
          targetArchitecture: Architecture.arm64,
          targetAndroidNdkApi: 9,
          cCompiler: _ndkCompiler,
        ),
        throwsA(
          isA<StateError>().having(
            (e) => e.message,
            'message',
            allOf(
              contains('aarch64-linux-android9-clang'),
              contains('minSdkVersion'),
            ),
          ),
        ),
      );
    }, skip: _needsNdk);
  });
}

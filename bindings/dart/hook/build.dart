// Builds the native half of this package: the `vertext-ffi` crate of the Rust
// workspace this package sits in, compiled by cargo and bundled as a code
// asset, so a consumer never places a library by hand.
//
// The target is the one the host asks for, not the machine the hook runs on:
// a Flutter application built for a phone asks for Android and one ABI at a
// time, and gets a library for that ABI. A target this hook cannot build
// fails here, naming what is missing and the command that installs it. It
// never falls back to the host's library and never emits an empty one — a
// library for the wrong architecture does not load, and one that loads but
// answers for another platform is worse than a build that stops.

import 'dart:io';

import 'package:code_assets/code_assets.dart';
import 'package:hooks/hooks.dart';

const _crate = 'vertext-ffi';
const _library = 'vertext_ffi';

/// The manifests the library is built from. Its source files are not listed
/// here: cargo writes them to a depfile beside the library, and the hook
/// reads them from there (see [_compiledFrom]).
const _manifests = [
  'Cargo.toml',
  'Cargo.lock',
  'crates/vertext-core/Cargo.toml',
  'crates/vertext-html/Cargo.toml',
  'crates/vertext-ffi/Cargo.toml',
];

void main(List<String> args) async {
  await build(args, (input, output) async {
    if (!input.config.buildCodeAssets) return;
    final code = input.config.code;
    final triple = _tripleFor(code);

    final workspace = input.packageRoot.resolve('../../');
    final manifest = File.fromUri(workspace.resolve('Cargo.toml'));
    if (!manifest.existsSync() ||
        !manifest.readAsStringSync().contains('"crates/$_crate"')) {
      throw StateError(
        'vertext: expected the Rust workspace two levels above this '
        'package, at ${workspace.toFilePath()}',
      );
    }

    final targetDir = input.outputDirectoryShared.resolve(
      'cargo/${_floorOf(code)}/',
    );
    final environment = {
      ..._rustupEnvironment(input),
      ..._crossCompileEnvironment(input, code, triple),
    };
    final result = await Process.run(
      'cargo',
      [
        'build',
        '--release',
        '--locked',
        '--quiet',
        '-p',
        _crate,
        '--target',
        triple,
        '--target-dir',
        targetDir.toFilePath(),
      ],
      workingDirectory: workspace.toFilePath(),
      environment: environment,
    );
    if (result.exitCode != 0) {
      throw StateError(_cargoFailed(triple, environment, result));
    }

    // And the library is copied out of the build directory, which outlives
    // this build: what the hook returns is then a file in the directory the
    // runner gave this configuration, and nothing that touches the build
    // directory afterwards can change it.
    final name = code.targetOS.dylibFileName(_library);
    final built = File.fromUri(targetDir.resolve('$triple/release/$name'));
    final library = input.outputDirectory.resolve(name);
    await built.copy(library.toFilePath());
    output.assets.code.add(
      CodeAsset(
        package: input.packageName,
        name: 'src/bindings.dart',
        linkMode: DynamicLoadingBundled(),
        file: library,
      ),
    );
    output.dependencies.addAll([
      for (final manifest in _manifests) workspace.resolve(manifest),
      ..._compiledFrom(targetDir.resolve('$triple/release/lib$_library.d')),
    ]);
  });
}

/// The platform floor the host asked for, as a directory name.
///
/// cargo divides its build directory by target triple and by nothing else,
/// and `outputDirectoryShared` is shared by every configuration of this
/// package. The floor — Android's API level, Apple's deployment target —
/// changes the library without changing the triple, so two builds that
/// differ only in it would write one path, and whichever finished last would
/// be the library both of them handed back. It divides the directory too.
String _floorOf(CodeConfig code) => switch (code.targetOS) {
  OS.android => 'android-api${code.android.targetNdkApi}',
  OS.iOS => 'ios-${code.iOS.targetVersion}-${code.iOS.targetSdk}',
  OS.macOS => 'macos-${code.macOS.targetVersion}',
  final os => os.name,
};

/// The Rust target triple for the operating system and architecture the host
/// asked for.
///
/// A pair absent from this table is refused by name. The alternative — build
/// for the host and hope — produces a library the loader rejects on a good
/// day and a library that answers for the wrong platform on a bad one.
String _tripleFor(CodeConfig code) =>
    switch ((code.targetOS, code.targetArchitecture)) {
      (OS.linux, Architecture.x64) => 'x86_64-unknown-linux-gnu',
      (OS.linux, Architecture.arm64) => 'aarch64-unknown-linux-gnu',

      (OS.android, Architecture.arm64) => 'aarch64-linux-android',
      (OS.android, Architecture.arm) => 'armv7-linux-androideabi',
      (OS.android, Architecture.x64) => 'x86_64-linux-android',
      (OS.android, Architecture.ia32) => 'i686-linux-android',

      // The simulator and the device are two Rust targets, not one.
      (OS.iOS, Architecture.arm64) =>
        code.iOS.targetSdk == IOSSdk.iPhoneSimulator
            ? 'aarch64-apple-ios-sim'
            : 'aarch64-apple-ios',
      (OS.iOS, Architecture.x64) => 'x86_64-apple-ios',

      (OS.macOS, Architecture.arm64) => 'aarch64-apple-darwin',
      (OS.macOS, Architecture.x64) => 'x86_64-apple-darwin',

      final target => throw UnsupportedError(
        'vertext: no Rust target for $target. The binding builds for Linux, '
        'Android, iOS and macOS; to grow that list, add the pair here and to '
        'the platform table in bindings/dart/README.md.',
      ),
    };

/// What cargo needs in its environment to emit code for [triple], beyond
/// finding its own toolchain ([_rustupEnvironment]).
///
/// Linux is the host's own target here and needs nothing. Android needs the
/// NDK's linker. Apple's targets need Xcode, which is to say a macOS host;
/// their deployment floor travels in the environment because that is where
/// the linker reads it.
Map<String, String> _crossCompileEnvironment(
  BuildInput input,
  CodeConfig code,
  String triple,
) => switch (code.targetOS) {
  OS.linux => const {},
  OS.android => _androidEnvironment(input, code, triple),
  OS.iOS => {
    ..._onlyOnMacOS(OS.iOS),
    'IPHONEOS_DEPLOYMENT_TARGET': '${code.iOS.targetVersion}',
  },
  OS.macOS => {
    ..._onlyOnMacOS(OS.macOS),
    'MACOSX_DEPLOYMENT_TARGET': '${code.macOS.targetVersion}',
  },
  final os => throw UnsupportedError('vertext: no toolchain rule for $os'),
};

/// Nothing, on a macOS host; otherwise a refusal naming the host.
///
/// Rust emits code for an Apple target from anywhere and links one nowhere
/// else: the linker wants Apple's SDK and its stub libraries, which ship with
/// Xcode and run only on macOS. Saying so here beats leaving cargo to fail on
/// a missing `cc`.
Map<String, String> _onlyOnMacOS(OS target) {
  if (OS.current == OS.macOS) return const {};
  throw UnsupportedError(
    'vertext: building for $target needs a macOS host with Xcode '
    '(xcode-select --install), and this hook ran on ${OS.current}. The '
    'Apple SDK its linker needs ships with Xcode and nothing substitutes '
    'for it.',
  );
}

/// Rust and the NDK spell one of the Android triples differently.
const _ndkTriples = {'armv7-linux-androideabi': 'armv7a-linux-androideabi'};

/// On Windows the NDK's wrappers are batch files; everywhere else they have
/// no extension.
final _ndkWrapperSuffix = Platform.isWindows ? '.cmd' : '';

/// The NDK linker for [triple], at the API level the host asked for.
///
/// cargo links an Android target with the NDK's clang, which the NDK ships
/// once per API level: the level is part of the wrapper's name, and choosing
/// the wrapper is how `minSdkVersion` reaches the linker. Plain `clang` is no
/// substitute — it targets no Android platform at all.
Map<String, String> _androidEnvironment(
  BuildInput input,
  CodeConfig code,
  String triple,
) {
  final bin = _androidToolchainBin(input, code);
  final api = code.android.targetNdkApi;
  final ndkTriple = _ndkTriples[triple] ?? triple;
  final wrapper = '$ndkTriple$api-clang$_ndkWrapperSuffix';
  final clang = File('${bin.path}${Platform.pathSeparator}$wrapper');
  if (!clang.existsSync()) {
    final offered = _androidApiLevels(bin, ndkTriple);
    throw StateError(
      'vertext: ${bin.path} has no $wrapper, the linker for '
      'Android API $api on $triple. '
      '${offered.isEmpty ? 'It holds no clang for $ndkTriple at all, so it is not an NDK '
                'toolchain directory (an NDK keeps them in '
                'toolchains/llvm/prebuilt/<host>/bin).' : 'It holds API ${offered.first}-${offered.last}. Either raise '
                'minSdkVersion into that range, or install an NDK that '
                'covers API $api: sdkmanager "ndk;<version>".'}',
    );
  }

  final variable = triple.replaceAll('-', '_');
  final archiver =
      code.cCompiler?.archiver ??
      Uri.file(
        '${bin.path}${Platform.pathSeparator}'
        'llvm-ar${Platform.isWindows ? '.exe' : ''}',
      );
  return {
    // cargo's linker for the target, and cc-rs's compiler for any dependency
    // that compiles C of its own. vertext-ffi has none today; one added later
    // must not quietly pick up the host's compiler.
    'CARGO_TARGET_${variable.toUpperCase()}_LINKER': clang.path,
    'CC_$variable': clang.path,
    if (File.fromUri(archiver).existsSync())
      'AR_$variable': archiver.toFilePath(),
  };
}

/// The NDK's `bin` directory: where its clang wrappers and llvm tools sit.
///
/// Flutter hands the hook the NDK's own clang as the C compiler for an
/// Android build, and every tool needed here is its neighbour. A host that
/// passes no compiler — a plain `dart` running the hook under test, say —
/// names the NDK in the application's user-defines instead.
Directory _androidToolchainBin(BuildInput input, CodeConfig code) {
  final compiler = code.cCompiler?.compiler;
  if (compiler != null) return File.fromUri(compiler).parent;

  final defined = input.userDefines.path('android_ndk');
  if (defined != null) {
    final root = Uri.directory(defined.toFilePath());
    final prebuilt = Directory.fromUri(
      root.resolve('toolchains/llvm/prebuilt/'),
    );
    final hosts = prebuilt.existsSync()
        ? prebuilt.listSync().whereType<Directory>().toList()
        : const <Directory>[];
    if (hosts.length == 1) {
      return Directory('${hosts.single.path}${Platform.pathSeparator}bin');
    }
    throw StateError(
      'vertext: android_ndk is ${root.toFilePath()}, which holds '
      '${hosts.isEmpty ? 'no toolchains/llvm/prebuilt/<host> directory' : '${hosts.length} host toolchains '
                '(${hosts.map(_basename).join(', ')})'}. Name the NDK\'s own '
      'root, the directory that holds source.properties.',
    );
  }

  throw StateError(
    'vertext: building for Android needs the NDK, and this build was given '
    'no C compiler to find it by. Flutter passes the NDK it resolved from '
    'the Android SDK; a host that does not, name it in the application\'s '
    'pubspec.yaml under hooks: user_defines: vertext: (android_ndk).',
  );
}

/// The API levels the NDK in [bin] ships a clang wrapper for, for
/// [ndkTriple], in order.
List<int> _androidApiLevels(Directory bin, String ndkTriple) {
  if (!bin.existsSync()) return const [];
  final pattern = RegExp(
    '^${RegExp.escape(ndkTriple)}([0-9]+)-clang'
    '${RegExp.escape(_ndkWrapperSuffix)}\$',
  );
  final levels = <int>[];
  for (final entry in bin.listSync()) {
    final match = pattern.firstMatch(_basename(entry));
    if (match != null) levels.add(int.parse(match.group(1)!));
  }
  return levels..sort();
}

String _basename(FileSystemEntity entity) =>
    entity.path.split(Platform.pathSeparator).last;

/// Why cargo failed: the toolchain it ran with, its own words, and — the
/// usual cause the first time a target is asked for — whether that target's
/// standard library is installed at all.
String _cargoFailed(
  String triple,
  Map<String, String> environment,
  ProcessResult result,
) {
  final said = StringBuffer(
    'vertext: cargo build for $triple failed with $environment\n'
    '${result.stderr}\n',
  );
  if (_rustTargetMissing(triple, environment)) {
    said.writeln(
      'The Rust standard library for $triple is not installed: '
      'rustup target add $triple',
    );
  }
  said.write(
    'If the toolchain is not where these say, name it in the root '
    'pubspec.yaml under hooks: user_defines: vertext: (rustup_home, '
    'cargo_home).',
  );
  return said.toString();
}

/// Whether rustup says [triple]'s standard library is not installed.
///
/// False where there is no rustup to ask: a distribution's cargo has whatever
/// targets its packages carry, and reading its silence as an answer would send
/// a reader after the wrong thing.
bool _rustTargetMissing(String triple, Map<String, String> environment) {
  try {
    final installed = Process.runSync('rustup', [
      'target',
      'list',
      '--installed',
    ], environment: environment);
    if (installed.exitCode != 0) return false;
    return !(installed.stdout as String)
        .split('\n')
        .map((line) => line.trim())
        .contains(triple);
  } on ProcessException {
    return false;
  }
}

/// Every source file cargo read to build the library, from the depfile it
/// writes beside it (`<output>: <source> <source> ...`, spaces in a path
/// escaped). A hook dependency must be a file: a directory is hashed by the
/// names of its direct children only, so an edit inside `src/` would not
/// rebuild, and a directory URI without its trailing slash is taken for a
/// missing file that changes on every build.
List<Uri> _compiledFrom(Uri depfile) {
  final sources = <Uri>[];
  for (final line in File.fromUri(depfile).readAsLinesSync()) {
    final colon = line.indexOf(': ');
    if (colon < 0) continue;
    for (final path in line.substring(colon + 2).split(RegExp(r'(?<!\\) '))) {
      if (path.isNotEmpty) sources.add(Uri.file(path.replaceAll(r'\ ', ' ')));
    }
  }
  if (sources.isEmpty) {
    throw StateError(
      'vertext: cargo listed no sources in ${depfile.toFilePath()}',
    );
  }
  return sources;
}

/// Where rustup keeps its toolchains, for the cargo it runs.
///
/// The hook runner of the SDK this was written against (Dart 3.13) starts a
/// hook with a filtered environment that keeps HOME and PATH but drops
/// RUSTUP_HOME and CARGO_HOME, so a toolchain installed anywhere but
/// `$HOME/.rustup` (a container's `/usr/local/rustup`, a home directory that
/// is not $HOME) is invisible to the cargo the hook starts. In order:
///
/// - `rustup_home` and `cargo_home` from the root pubspec's user-defines;
/// - otherwise, either variable as the hook received it: a runner that passes
///   them through knows better than a guess, and cargo inherits them;
/// - otherwise, when the cargo on PATH is a rustup proxy (a `rustup` sits in
///   the same directory): rustup installs its proxies in `$CARGO_HOME/bin`,
///   which gives CARGO_HOME exactly, and RUSTUP_HOME is the sibling `.rustup`
///   or `rustup` that holds `toolchains/` (the two layouts rustup's installer
///   and the official images use);
/// - otherwise nothing. A cargo that is not rustup's, a distribution's in
///   `/usr/bin` say, needs neither variable, and guessing CARGO_HOME=/usr
///   would only break it.
Map<String, String> _rustupEnvironment(BuildInput input) {
  final definedRustup = input.userDefines.path('rustup_home');
  final definedCargo = input.userDefines.path('cargo_home');
  if (definedRustup != null || definedCargo != null) {
    return {
      if (definedRustup != null) 'RUSTUP_HOME': definedRustup.toFilePath(),
      if (definedCargo != null) 'CARGO_HOME': definedCargo.toFilePath(),
    };
  }
  final inherited = Platform.environment;
  if (inherited.containsKey('RUSTUP_HOME') ||
      inherited.containsKey('CARGO_HOME')) {
    return {};
  }
  final path = inherited['PATH'] ?? '';
  final bin = path
      .split(':')
      .firstWhere(
        (dir) => dir.isNotEmpty && File('$dir/cargo').existsSync(),
        orElse: () => '',
      );
  if (bin.isEmpty ||
      !File('$bin/rustup').existsSync() ||
      Directory(bin).uri.pathSegments.lastWhere((s) => s.isNotEmpty) != 'bin') {
    return {};
  }
  final cargoHome = Directory(bin).parent;
  for (final name in ['.rustup', 'rustup']) {
    final candidate = '${cargoHome.parent.path}/$name';
    if (Directory('$candidate/toolchains').existsSync()) {
      return {'CARGO_HOME': cargoHome.path, 'RUSTUP_HOME': candidate};
    }
  }
  return {'CARGO_HOME': cargoHome.path};
}

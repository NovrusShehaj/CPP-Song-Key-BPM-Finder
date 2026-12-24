# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Nothing pending.

## [0.1.2] - 2026-12-24

### Fixed

- **Signed-bitwise uses in the POSIX process layer.** `set_nonblocking()` OR-ed an `fcntl` result
  with `O_NONBLOCK`, and the poll loop tested `pollfd::revents` (a `short` per POSIX) against the
  event masks. clang-tidy flags both. The `fcntl` error is now checked before the flags are widened
  to `unsigned long`, so the conversion cannot carry a `-1`, and the poll masks are `constexpr
  unsigned` constants. No behaviour change.
- **A redundant `environ` declaration.** `<unistd.h>` already declares it on Linux glibc. The
  declaration is now guarded to the platforms that need it.

### Added

- **clang-tidy in CI.** A `lint-cpp` job lints against a CMake-generated compile database with
  `--warnings-as-errors='*'`, so it fails on findings instead of reporting green. Wiring it found the
  four issues above, all in code that cannot be compiled on a Windows host.
- **Test coverage for paths that had none.** SIGTERM forwarding, the child-dies-by-signal branch,
  the C++ `KEY_BPM_MAX_BYTES` cap including a boundary case at exactly the limit, CLI-level JSON
  schema completeness, `_parabolic_peak_offset`'s flat-denominator and clamp branches,
  `_probe_native`'s fallback, and `EAGAIN` on both child output pipes. The pipe tests have a child
  write 256 KiB — four times the 64 KiB Linux pipe buffer — and a second one fills stdout and stderr
  at once, which is the case a per-pipe loop can deadlock on.

### Changed

- `actions/checkout` and `actions/setup-python` are on v7 across all six jobs; the Node.js 20
  deprecation warning is gone.
- `.clang-tidy` records a reason for every disabled check, and keeps the cognitive-complexity check
  enabled with the threshold just above the current peak rather than switching it off.
- The README's JSON field table documents `max_bytes`, `max_duration_sec` and `min_duration_sec`,
  which the bridge emits but the table omitted. The schema test now reads that table instead of
  keeping its own copy of the list, so a field cannot be added to one and not the other.

## [0.1.1] - 2026-12-23

The first tagged release. Annotated tag `v0.1.1`.

### Fixed

- **A missing analysis dependency no longer prints a Python traceback.** The README and the CLI
  tests promise one `Error:` line. When `librosa`, `numpy`, or `soundfile` was absent, the
  interpreter died during module-scope import and the runner glued `Error: ` onto
  `Traceback (most recent call last):`. Worse, `ModuleNotFoundError:` contains the substring
  `Error:`, so a consumer counting error lines saw two and a consumer parsing the text saw a
  traceback. The imports are now guarded and emit one actionable line naming the missing module.
- **The runner collapses any surviving traceback itself.** `single_error_line()` turns a
  multi-line traceback into one line naming the exception, so the invariant holds even if a future
  child dies somewhere unexpected. An internal build path no longer leaks into user-facing output.
- **A child that exits non-zero without printing anything no longer yields a bare `Error: `.**
  The message now names the exit status.
- **The binary-gated test suite can no longer skip silently.** A run with no build and no
  `KEY_BPM_BINARY` reported green while exercising none of the C++ layer. CI now sets
  `KEY_BPM_REQUIRE_BINARY=1`, so a missing build fails instead.

### Added

- **A structured error channel across the process boundary.** In `--json` mode the bridge reports a
  failure as one-line JSON on stdout — `{"ok":false,"error_code":...,"message":...}` — with the
  prose still on stderr. The runner parses that envelope and relays the message through a new
  `keybpm::AnalysisError` carrying the code, so a caller can branch on the cause instead of matching
  error text. Default output is unchanged: still one `Error:` line, with the code added on stderr
  only under `KEYBPM_DEBUG`. The success payload carries `"ok": true`, so `ok` is a working
  discriminator instead of a key present on failure and absent on success. Failures that cannot
  produce an envelope (a crash before the guard, a signal, a timeout, or a pre-envelope script)
  still fall back to collapsing the child's output.

### Changed

- `KEYBPM_VERSION` has a single source of truth. `include/bridge_runner.hpp` no longer carries a
  fallback version string; a build without the CMake-injected macro now fails to compile rather
  than reporting a stale version.
- `--help` and the README environment table both list `KEY_BPM_MAX_DURATION_SEC` and
  `KEY_BPM_MIN_DURATION_SEC`, which the limits table had named but neither reference documented.
- The JSON payload echoes the effective `max_bytes`, `max_duration_sec`, and `min_duration_sec`, so
  the C++ and Python halves of the size cap can be compared without a shared config file.
- `.gitattributes` makes the stored line-ending form explicit. Every tracked file was already LF in
  the index; a contributor's `core.autocrlf` no longer decides, and shell scripts stay LF.

### Added

- Test coverage for the paths above: a traceback-producing stub mode and a silent-fail mode, a CLI
  test for each, a test that `--json` is not injected without the flag, and direct unit tests for
  `_format_human_readable` and `_confidence_label` at their 0.05 and 0.12 cutovers.
- `docs/ROADMAP.md`, replacing an 82 KB point-in-time audit that had been committed to `.cursor/`
  with every checklist box unchecked. The still-true content is separated into done, open, and
  deliberately deferred.

### Removed

- `.cursor/production-readiness-plan.md` (81,920 bytes), the repository's largest file.
- `samples/test-tone-a-minor-120bpm.wav` (1,058,444 bytes). No test read it; every fixture is
  generated into `tests/.generated/` by `tests/generate_fixture.py`.

## [0.1.0] - 2026-09-12

First reviewed release. A thin POSIX C++ CLI that spawns `scripts/PyBridge.py` for tempo and key
estimation via librosa, numpy, and soundfile.

- Key detection from Krumhansl–Schmuckler profiles over CQT chroma, with a documented runner-up
  and an explicitly unvalidated confidence label.
- Tempo from `beat_track` with local onset-autocorrelation refinement and a ½×/1×/2× octave fold
  into 56–200 BPM.
- Single JSON object on stdout, human-readable report otherwise, warnings confined to stderr.
- Guards on file size, analyzed duration, minimum duration, silence, and child wall time.
- `posix_spawnp` with an argv vector, no shell.
- CMake build with optional ASan/UBSan and an install layout of `bin/Key-BpmFinder` plus
  `share/keybpm/PyBridge.py`.

[Unreleased]: https://github.com/NovrusShehaj/CPP-Song-Key-BPM-Finder/compare/v0.1.2...HEAD
[0.1.2]: https://github.com/NovrusShehaj/CPP-Song-Key-BPM-Finder/releases/tag/v0.1.2
[0.1.1]: https://github.com/NovrusShehaj/CPP-Song-Key-BPM-Finder/releases/tag/v0.1.1
[0.1.0]: https://github.com/NovrusShehaj/CPP-Song-Key-BPM-Finder/tree/8a6be90

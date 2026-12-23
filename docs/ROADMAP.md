# Roadmap

Extracted on 2026-12-22 from `.cursor/production-readiness-plan.md`, a point-in-time audit of
`ff823fb` that was committed to tool-local scratch space and had grown to 82 KB with every
checklist box still unchecked. Most of its P0/P1 items have since been implemented. This file
keeps what is still true and drops the audit scaffolding, the duplicated blocker write-ups, and
the sections that only described the state of a commit that no longer exists.

The full assessment of the current tree, with evidence, is in
[docs/DESIGN-REVIEW-2026-12.md](DESIGN-REVIEW-2026-12.md).

## Product contract

A POSIX CLI that takes a regular audio file and prints either a single JSON object or a
human-readable report: BPM with octave-aware candidates and a confidence, key with a runner-up
and a documented confidence, duration, native and analysis sample rates. Failures are one line
on stderr and never contaminate stdout. `--help`, `--version` and `--json` work in any order.
Hard limits on file size, duration and child wall time.

Key detection is Krumhansl–Schmuckler correlation on CQT chroma. It is **not** a measured-accuracy
claim on a labeled corpus, and the confidence labels are unvalidated. That framing is deliberate
and should survive into any rewrite.

## Done

Fixture generation (`tests/generate_fixture.py`, stdlib only, no committed audio needed) ·
stdout/stderr split so warnings never reach the JSON · RAII fd handling with checked `posix_spawn`
file actions · timeout with SIGKILL then reap · `--help`/`--version`/`--json` in any order ·
documented JSON field set · size, duration and silence caps · pinned DSP parameters with a comment
explaining why · K1–K5 corpus with tolerances · edge/malformed-input tests · stub-interpreter CLI
tests · ASan+UBSan job · pinned lockfile · install layout (`bin/` + `share/keybpm/`) with a prefix
smoke test · macOS job · honest platform matrix and error catalog · MIT with `THIRD_PARTY.md`.

Closed during the 2026-12 review, with tests:

- A missing `librosa`/`numpy`/`soundfile` now produces one actionable `Error:` line instead of a
  raw Python traceback. The C++ runner collapses any surviving traceback to one line naming the
  exception, and gives an empty-child failure a real message.
- The binary-gated suite can no longer skip silently: CI sets `KEY_BPM_REQUIRE_BINARY=1`, so a
  missing build fails instead of reporting green.
- The human-readable output path is tested through the binary, and `_format_human_readable` /
  `_confidence_label` have direct unit tests at their 0.05 and 0.12 cutovers.
- `--help` and the README env table list the duration overrides they previously omitted.
- The child's effective limits are echoed in the JSON payload, so the C++ and Python halves of the
  size cap can be compared without a shared config file.

## Open

Ordered by value per unit of effort. Items 1–4 are the ones that make the version number honest.

1. **Release mechanics.** No tags, no releases, no CHANGELOG, while the repo documents
   `cmake --install` and CI proves an install layout works. One annotated `v0.1.0` tag plus a
   CHANGELOG is enough at this stage.
2. **Version in two places.** `CMakeLists.txt` injects `KEYBPM_VERSION` from `PROJECT_VERSION`;
   `include/bridge_runner.hpp` defines a fallback of the same string. Nothing notices when they
   drift. Make the header derive from the macro or drop the fallback.
3. **Structured child error contract.** Errors cross the process boundary as free text: the runner
   takes the child's stderr, strips an `Error:` prefix, and throws it. A status field on stdout
   with stderr reserved for diagnostics would remove the stringly-typed boundary. Medium effort,
   and it is the last place the design is weaker than the implementation.
4. **The identity question.** The repo name implies a C++ analyzer; every line of DSP is Python.
   Either commit to native DSP and let the C++ earn the name, or reframe the README's first line
   as what it is: a CLI wrapper around a librosa-based analyzer. This is a decision, not work, and
   it changes what items 1–3 should look like.
5. **Hygiene.** `.gitattributes` with `eol=lf` (added 2026-12-22), SPDX headers on source files,
   and linter configs (clang-tidy, ruff) once CI is quiet. The pinned GitHub Actions currently
   emit Node.js 20 deprecation warnings; bump `checkout@v4` and `setup-python@v5`.
6. **Coverage gaps.** SIGTERM forwarding (only SIGINT is tested), `EAGAIN`/`EWOULDBLOCK` pipe
   handling, the C++-side `KEY_BPM_MAX_BYTES` path, JSON schema completeness at CLI level
   (`key_score`, `alternate_key`, `bpm_candidates`), the flat-denominator branch of
   `_parabolic_peak_offset`, and `_probe_native`'s fallback.
7. **Relative-major disambiguation.** The KS profiles put the runner-up within ~0.04 of the winner
   on a pure tone, which is the documented ambiguity. Research backlog, not a v0.1 blocker.

## Deferred on purpose

These are decisions, not gaps. Do not "fix" them without changing the product direction.

- Shell-less `posix_spawnp` with an argv vector. Keep it; do not route anything through `popen`.
- MIT for first-party code, and a documented venv instead of a bundle.
- Dual human/JSON output. The cost is one formatter and one test; the value is a CLI that is
  readable by a person.
- Pinned DSP parameters over librosa defaults. Reproducibility beats convenience here.
- Desktop GUI, live or microphone input, DAW plugin, batch mode, Camelot/Open Key notation.
- Native C++ DSP. Months of work versus pinning librosa, justified only if a no-Python ship
  becomes a hard requirement.
- Windows. The runner is POSIX-only by design and the build says so loudly.
- Learned key/tempo models. They need a real labeled corpus and a license review; KS plus
  `beat_track` is enough for v0.x if it stays documented as unvalidated.
- Packaging: CPack, Homebrew, signed binaries, SBOM, releases automation. After Phase 6 equivalent,
  and only if someone will maintain them.
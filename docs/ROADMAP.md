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
and a documented confidence, duration, native and analysis sample rates. Failures are one `Error:`
line on stderr. In `--json` mode the failure is additionally a one-line error object on stdout
carrying `ok`, `error_code` and `message`, so a caller can branch without parsing prose; the human
mode stays prose-only. `--help`, `--version` and `--json` work in any order. Hard limits on file
size, duration and child wall time.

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
- Errors cross the process boundary as a structured envelope rather than free text. In `--json`
  mode the bridge reports `{"ok":false,"error_code":...,"message":...}` on stdout with the prose on
  stderr, and the runner relays it through `keybpm::AnalysisError`. Default output is unchanged.
- `KEYBPM_VERSION` has one definition. The header fallback is gone and a build without the CMake
  macro fails to compile, so the version cannot go stale silently.
- `.gitattributes`, SPDX headers on the four source files, `ruff.toml` with a ruff CI job,
  `.clang-tidy`, and `CHANGELOG.md`.
- The 82 KB `.cursor/` audit and the 1 MB WAV no test read are gone. Their still-true content is
  this file.

## Open

Ordered by value per unit of effort.

1. **Coverage gaps.** The highest-value work left, because this is where a regression would
   actually hide. SIGTERM forwarding is untested (only SIGINT is); the `signal` stub mode exists and
   no test drives it. Also untested: `EAGAIN`/`EWOULDBLOCK` pipe handling, the C++-side
   `KEY_BPM_MAX_BYTES` path, JSON schema completeness at CLI level (`key_score`, `alternate_key`,
   `bpm_candidates`, and the new `ok` flag), the flat-denominator branch of `_parabolic_peak_offset`,
   and `_probe_native`'s fallback.
2. **A GitHub Release.** The tag and CHANGELOG exist; a published release with notes does not. A
   `gh release create` against the tag is enough at this stage.
3. **clang-tidy in CI.** The config is committed and scoped with a reason for each disabled check,
   but not wired into a job. That needs clang-tidy installed on a C++ runner, so it is a new job
   rather than a line in an existing one.
4. **Pinned GitHub Actions.** `actions/checkout@v4` and `actions/setup-python@v5` emit Node.js 20
   deprecation warnings on every run. Bump both; CI is otherwise quiet.
5. **Two commit identities in history.** 13 commits are on the GitHub noreply address and 2 on a
   personal Gmail that is public. Fixing it means rewriting history, which rewrites every SHA and
   invalidates this branch. Only worth doing on a repo with no downstream clones.
6. **Relative-major disambiguation.** The KS profiles put the runner-up within ~0.04 of the winner
   on a pure tone, which is the documented ambiguity. Research backlog, not a v0.1 blocker.

### Resolved, kept for the record

- **Release mechanics.** CHANGELOG.md exists and `v0.1.1` is tagged. A published GitHub Release is
  still open above.
- **Version in two places.** Fixed: the header fallback is gone and the macro is required.
- **Structured child error contract.** Fixed, and then found broken on the success side: the failure
  envelope set `"ok": false` while the success object had no `ok` key, so `payload.get("ok")` was
  falsy on both outcomes. The success payload now carries `"ok": true`.
- **The identity question.** Answered in the direction the code already supports: the README opens
  by calling this a CLI wrapper around a librosa-based analyzer, not a C++ DSP engine. If the intent
  is ever to earn the repo name, that is a native-DSP decision and it belongs in "Deferred" until
  someone commits to it.
- **Hygiene.** `.gitattributes`, SPDX headers, ruff, and `.clang-tidy` all landed.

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
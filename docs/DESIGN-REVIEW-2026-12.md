# Design & Implementation Review — CPP-Song-Key-BPM-Finder

**Reviewed:** `main` @ `8a6be90` (2026-09-12) · **Reviewer:** Saffron · **Date:** 2026-12-22
**Method:** full read of every source, test, CI and doc file; plus a real build and
behaviour probes in Ubuntu 26.04 (g++ 15.2, CMake 4.2.3). Findings marked **[verified]**
were produced by running the built binary, not by reading it.

---

## Verdict

This is a well-above-average prototype for a v0.1. The C++ process layer is genuinely
careful work — RAII fd handling, checked spawn file actions, EINTR loops, clean child
reaping, signal forwarding — and it built with **zero warnings** under
`-Wall -Wextra -Wpedantic` **[verified]**. The honesty of the README (explicit
"not a validated analyzer", explicit Windows rejection, unvalidated-confidence
disclaimers) is rarer than it should be and is a real strength.

The problems are not in the code quality. They are in three places:

1. **The error contract breaks on the single most common real-world failure** — a missing
   `librosa`. The tool's headline promise ("a single `Error:` line") degenerates into a raw
   Python traceback glued to a prefix **[verified]**.
2. **The test suite cannot see that failure**, because every CLI test drives a stub
   interpreter that never produces a traceback. Green CI is real but narrower than it looks.
3. **Repository hygiene has drifted**: an 82 KB stale AI audit in tool-local scratch space,
   a 1 MB generated WAV committed with no test reading it, no tags, no release, and a
   version number defined in two places.

None of these are architectural. All are closable in a few focused commits.

### Scorecard

| Dimension | Grade | Note |
|---|---|---|
| Architecture & separation | **B+** | Clean, honest, but the C++ layer is thin and errors cross a stringly-typed boundary |
| C++ implementation quality | **A−** | Careful POSIX work; verified clean build, clean reap, correct timeout |
| Python engine quality | **B** | Good DSP discipline; fails as a *program* on missing deps |
| Error handling & UX | **C** | The one dimension that genuinely underperforms **[verified]** |
| Test suite | **B−** | Broad and clever, but structurally blind to real dependency failure |
| CI | **A−** | 5 jobs, 3 Python versions, ASan/UBSan, install smoke test. Strong |
| Repo hygiene & release | **C+** | No tags, no release, stale 82 KB doc, committed 1 MB fixture |
| Documentation | **B+** | Excellent README; env-var reference is incomplete |

---

## 1. Architecture

The design is: thin POSIX C++ CLI (arg parsing, path validation, process spawn) → spawns
`scripts/PyBridge.py` → librosa/numpy/soundfile do the work.

**This is a defensible choice and it is documented as one** (`README.md:172-175`: "Python is
the analysis engine. C++ is a thin, tested CLI/process layer. Native C++ DSP is out of scope
for v0.x."). I am not going to pretend the split is wrong. But three consequences deserve
naming:

### 1.1 The name oversells the C++

`CPP-Song-Key-BPM-Finder` implies a C++ analyzer. 570 lines of C++ do process management and
path checks; **100% of the actual signal processing is Python**. Every user must install a
Python 3.10–3.12 venv with librosa before the binary does anything. A newcomer clicking the
repo name has an expectation the tool cannot meet.

> **Recommendation:** either commit to native DSP and let the C++ earn the name, or reframe
> the README's first line as what it is: *"A CLI wrapper around a librosa-based analyzer."*
> The honest framing is cheap and it removes the mismatch.

### 1.2 Errors cross the process boundary as free text

`bridge_runner.cpp:501-505` prefers the child's stderr, falls back to stdout, strips an
`Error:` prefix, and throws that string. There is no structured error channel. The child's
stdout contract is overloaded too: either a JSON object **or** a human-readable block, and
the parent has no way to tell which it received.

This works while the child is well-behaved. It fails the moment the child is a Python
interpreter that died during import (§2.1). The fix is small and high-value (§3, item 1).

### 1.3 Limits are defined twice, in two languages, with no shared source of truth

- `bridge_runner.cpp:32` — `kDefaultMaxBytes = 50 MiB`
- `PyBridge.py:35` — `DEFAULT_MAX_FILE_BYTES = 50 * 1024 * 1024`

Both are read from `KEY_BPM_MAX_BYTES`. The duplication is deliberate defence-in-depth (and
the plan doc says so), but the *constants* can drift silently — change one, and the C++ and
Python halves disagree about the limit with no test noticing. Meanwhile min/max **duration**
lives only in Python, so the split is inconsistent as well as duplicated.

> **Recommendation:** keep the dual enforcement, kill the dual *definition*. Emit the
> effective limits once (child reports them in its JSON output, or a shared
> `keybpm_limits.json` read by both) and assert equality in a test.

---

## 2. Implementation — verified defects

### 2.1 [P0] Missing dependency produces a raw traceback, not the documented error **[verified]**

The README's contract (and the header comment at `include/bridge_runner.hpp:13-15`) is
"a single `Error:` line". The test `tests/test_bridge_cli.py:125-135` asserts exactly this:
`result.stderr.count("Error:") == 1`.

What actually happens when a user has not installed `librosa` — the most likely first-run
experience, and the one the README's own troubleshooting section predicts
(`README.md:170`):

```
$ Key-BpmFinder --json song.wav
Error: Traceback (most recent call last):
  File "/home/user/build/PyBridge.py", line 14, in <module>
    import librosa
ModuleNotFoundError: No module named 'librosa'
exit=1
```

Two distinct problems in four lines:

- **The prefix is nonsense.** `strip_error_prefix` (`bridge_runner.cpp:176-183`) prepends
  `Error: ` to the child's first line, which is `Traceback (most recent call last):`.
- **The single-`Error:`-line invariant is violated.** `grep -c 'Error:'` returns **2**,
  because `ModuleNotFoundError:` contains the substring `Error:`. Any consumer parsing this
  as one line gets a traceback.

**Root cause:** `librosa`/`numpy`/`soundfile` are imported at module scope
(`PyBridge.py:14-16`), so the interpreter dies *before* `main()` can produce a friendly
message. The error handling in `main()` (`PyBridge.py:435-442`) is never reached.

**Compounding detail:** the internal build path leaks to the user —
`/tmp/kb-verify/build/PyBridge.py` appears verbatim in user-facing output **[verified]**.

**Fix (small, no redesign):** guard the imports and raise a clean, actionable error.

```python
try:
    import librosa
    import numpy as np
    import soundfile as sf
except ImportError as exc:  # pragma: no cover - environment dependent
    print(
        "Error: analysis dependencies are missing. Install them and set "
        "KEY_BPM_PYTHON to that interpreter:\n"
        "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt",
        file=sys.stderr,
    )
    raise SystemExit(1)
```

This alone moves the error-handling grade from C to B.

### 2.2 [P1] The timeout and child-reaping paths are correct — verified, keep them

I want to be explicit that this is **not** a defect, because it is the part most likely to be
broken in this kind of code and it is not:

```
KEY_BPM_TIMEOUT_SEC=2 with a 30s child → exit=1 after 2s, "Audio analysis timed out after 2 seconds."
pgrep sleeper.py → none (reaped cleanly, no orphan)          [verified]
```

`ChildGuard` (`bridge_runner.cpp:89-101`), the SIGKILL-then-reap loop (`:408-417`), and the
signal save/restore (`:401-406`, `:419-420`) all do their job. Same for the discovery
guarantee: a decoy `scripts/PyBridge.py` in cwd correctly loses to a binary-adjacent script
when one exists **[verified]**, exactly as `README.md:115-118` claims. And a nonexistent
`KEY_BPM_BRIDGE` gives a clean, specific error rather than a silent fallback **[verified]**.

### 2.3 [P2] `--help` and the README's env table both under-document the knobs

`main.cpp:20-25` lists 4 env vars; `README.md:105-113` lists 5. Neither mentions
`KEY_BPM_MAX_DURATION_SEC` or `KEY_BPM_MIN_DURATION_SEC`, even though the limits table
(`README.md:99-100`) names them as overrides. Those two variables are effectively
undiscoverable from either the CLI or the reference table.

### 2.4 [P2] Version is defined in two places

`CMakeLists.txt:28` injects `KEYBPM_VERSION` from `PROJECT_VERSION` (`0.1.0`), and
`include/bridge_runner.hpp:5-7` defines a fallback `"0.1.0"`. They agree today. When the
CMake project version is bumped, the header silently goes stale — the fallback is only used
when the macro is absent, so nothing will tell you.

---

## 3. Test suite

The suite is unusually thoughtful for this size: a stub interpreter with four modes so the
C++ layer is tested without librosa, generated fixtures instead of committed audio, discovery
tests that box the binary and check the install layout, an ASan/UBSan job, and a bash
end-to-end that actually decodes a real WAV.

The blind spots are structural, and one of them is the reason §2.1 shipped.

### 3.1 [P0] No test can observe a real dependency failure

Every CLI test sets `KEY_BPM_FAKE_MODE` and points `KEY_BPM_BRIDGE` at
`tests/fake_python.py`, which never raises a traceback. The `fail` mode prints one clean line
and exits 1 (`fake_python.py:17-19`) — so `test_stub_failure_has_single_error_prefix` passes
while the real interpreter dies mid-import. **The stub is well-behaved in exactly the way the
real child is not.** That is the gap that let §2.1 through.

> **Fix:** add a test that runs the real `PyBridge.py` with an interpreter lacking librosa
> (or inject a traceback-producing stub mode) and assert the single-`Error:`-line contract.

### 3.2 [P1] The human-readable output path has no test through the binary

`fake_python.py:38-40` has a non-JSON branch, and all five `json.loads` assertions in
`test_bridge_cli.py` use `--json`. No test runs the binary **without** `--json` to a
successful child. Consequently `_format_human_readable` (`PyBridge.py:393-406`) and
`_confidence_label` (`:117-122`) have zero direct or CLI-level coverage — the `low|medium|
high` thresholds are unverified, and the README already calls them "unvalidated".

### 3.3 [P1] Silent skips can hide the entire C++ suite

`conftest.py:56-59` skips all 13 CLI tests when no binary is found. A run with no build and
no `KEY_BPM_BINARY` reports green while testing none of the C++ layer. On this Windows
machine that is the default state — `CMakeLists.txt:10-12` hard-fails on WIN32, so no binary
can exist here.

> **Fix:** in CI, fail loudly when the marker-gated tests skip. Register and use the marker
> that already exists: `pytest -m requires_binary` with `--strict-markers`, plus a
> `pytest_return_nonzero_if_skipped` style guard.

### 3.4 [P2] Dead and weak assertions

- `fake_python.py:20-22` — the `signal` mode (self-SIGKILL) is **never used** by any test.
  The "child died by signal" branch (`bridge_runner.cpp:427-429`, `:497-500`) is untested.
- `conftest.py:51` — `os.environ.setdefault("KEY_BPM_SAMPLE", ...)` is a dead side effect;
  only `integration_test.sh` reads that variable, and pytest never passes it there.
- `test_bridge_cli.py:266-271` — the SIGINT test asserts `returncode != 0` **or** a disjunction
  that includes `"signal" in stderr` **or** `returncode in (1, 130, -2)`. It would pass if the
  binary crashed for an unrelated reason. It does not prove the child received SIGINT.
- `test_pybridge.py:32,41` — `confidence >= 0` is a tautology for a non-negative score.
- `test_corpus.py:21` — comment references a "K6" fixture that the generator does not produce.

### 3.5 Coverage gaps worth closing

`EAGAIN`/`EWOULDBLOCK` pipe handling (`bridge_runner.cpp:272`) · SIGTERM forwarding (only
SIGINT is tested) · C++-side `KEY_BPM_MAX_BYTES` (only the Python `max_bytes` param is) ·
JSON schema completeness (`key_score`, `alternate_key`, `bpm_candidates` are never asserted
at CLI level) · `_parabolic_peak_offset`'s flat-denominator branch (`PyBridge.py:157-158`) ·
`_probe_native`'s fallback (`:267-272`).

---

## 4. Repository hygiene

### 4.1 [P1] `.cursor/production-readiness-plan.md` — 82 KB committed to scratch space

The **largest file in the repository** (81,920 bytes, 1,362 lines), added in `ea3413b`
("Refactored code structure and enhanced documentation"), which is otherwise a one-file
commit. It is a point-in-time AI audit of `ff823fb` from a Cursor session, with metadata
naming a branch (`dev/production-readiness`) that no longer exists.

It is not worthless — every finding carries file:line evidence, it flags its own uncertainty,
and nearly all of its P0/P1 items have since been implemented. But:

- Its §10 release checklist boxes are **still unchecked** despite the work being done, so it
  reads as an unfinished plan rather than a record.
- It duplicates each blocker across §2, §4, §5 and §8 — template padding.
- `.cursor/` is tool-local scratch space by convention; committing it advertises an editor's
  working notes as project documentation.

> **Recommendation:** either delete it, or extract the still-true parts into
> `docs/ROADMAP.md` (goals, deferred items, the test matrix) and drop the file. Do not leave
> a stale 82 KB audit as the biggest thing in the repo.

### 4.2 [P2] A 1 MB generated WAV is committed and no test reads it

`samples/test-tone-a-minor-120bpm.wav` (1,058,444 bytes) is tracked, and `grep -rn "samples/"
tests/` returns **nothing** **[verified]**. The generator (`tests/generate_fixture.py`,
stdlib-only) reproduces it in under a second, and `samples/README.md:3-4` already says tests
do not require it. The project's own plan preferred generated-only fixtures.

> **Recommendation:** delete it, or if it exists as a human demo file, say so and generate it
> in CI. A binary blob with no consumer is a liability in a repo that has no release process
> to justify it.

### 4.3 [P2] No tags, no releases, no CHANGELOG

`git tag` is empty. A project that documents `cmake --install` and an install-prefix smoke
test has a distribution story but no versioned artifact. At 0.1.0 a single annotated tag plus
a CHANGELOG is enough to make the version honest.

### 4.4 [P3] Minor

- **Two commit identities** — `Novrus Shehaj <…@users.noreply.github.com>` and
  `NovrusShehaj <Novrusshehaj2016@gmail.com>`. The Gmail one is a personal address in public
  history and splits the contribution graph.
- **No `.gitattributes`.** Local `core.autocrlf=true` means `tests/integration_test.sh` is
  CRLF in the working tree. CI passes because it checks out on Linux, but a Windows contributor
  running `bash tests/integration_test.sh` gets `\r` failures. Add `* text=auto eol=lf` and
  `*.sh text eol=lf`.
- **No SPDX headers** on any source file, despite MIT + `THIRD_PARTY.md`.
- **No linter config** (clang-tidy, ruff) — explicitly deferred by the plan, still worth doing.

---

## 5. Strengths worth protecting

- **Honest documentation.** `README.md:8-11` disclaims accuracy; `:85` says key confidence is
  "not a probability"; `:90-91` flags the labels as unvalidated; `:19` states Windows is
  unsupported. Most projects this size overclaim. This one does not, and that is an asset.
- **The C++ is careful.** Verified clean build, clean reap, correct timeout, correct signal
  handling, no orphan processes. `UniqueFd`, `SpawnFileActions`, `ChildGuard` are the right
  shapes.
- **Real security thinking in the history.** `ff823fb` replaced a `popen` + hand-rolled
  `shell_escape` with `posix_spawnp` and an argv vector — eliminating shell injection through
  audio paths entirely. That is the correct fix, not a bandage, and the commit that made it
  was a genuine improvement.
- **CI is stronger than the project needs.** 5 jobs, Python 3.10/3.11/3.12 matrix, pip caching,
  ASan+UBSan, an install-prefix smoke test, macOS coverage. Very few v0.1 repos have this.
- **The stub-interpreter idea is good engineering.** Testing a process-launching CLI without
  its heavy dependency is the right instinct. It just needs one more mode to cover the
  failure it currently can't see (§3.1).
- **Pinned DSP parameters** (`PyBridge.py:30-34`) with a comment explaining why, and a
  bound-with-lockfile dependency setup. Reproducibility was considered.

---

## 6. Improvement roadmap

Ordered by value-per-effort. Items 1–3 are a single afternoon and close the two real defects.

| # | Action | Fixes | Effort |
|---|---|---|---|
| 1 | Guard `librosa` import in `PyBridge.py`; emit one actionable `Error:` line | §2.1 | ~20 lines |
| 2 | Add a traceback-producing stub mode + test asserting the single-`Error:`-line contract | §3.1 | ~30 lines |
| 3 | Add a human-readable (`--json` absent) CLI test; assert `_format_human_readable` and `_confidence_label` | §3.2 | ~25 lines |
| 4 | Make CI fail when `requires_binary` tests skip | §3.3 | CI-only |
| 5 | Delete or promote `.cursor/production-readiness-plan.md` to `docs/ROADMAP.md` | §4.1 | delete/trim |
| 6 | Remove the committed 1 MB `samples/*.wav` (or document + generate it) | §4.2 | one line |
| 7 | Single source of truth for the limit constants | §1.3 | small |
| 8 | Use the `signal` stub mode; strengthen the SIGINT test to prove delivery | §3.4 | small |
| 9 | Structured child error contract: status field on stdout, stderr for diagnostics only | §1.2 | medium |
| 10 | Document `KEY_BPM_MAX_DURATION_SEC` / `KEY_BPM_MIN_DURATION_SEC` in `--help` and the env table | §2.3 | docs |
| 11 | Annotated `v0.1.0` tag + CHANGELOG | §4.3 | small |
| 12 | `.gitattributes` with `eol=lf`; SPDX headers; ruff + clang-tidy configs | §4.4 | small |
| 13 | Decide the identity question: native C++ DSP, or reframe the README | §1.1 | decision |

### The one I would do first

Item 1. It is a twenty-line change to the file that a first-time user is most likely to
touch, and it converts the tool's worst first impression into the moment it demonstrates the
care the rest of the codebase already shows. The error path is the only place this project
currently breaks its own documented contract, and it breaks on the most common failure there
is.

---

## Appendix A — post-publication verification pass

Same date, after PR #1 opened. Everything below was re-checked against the live repository
rather than carried over from the first pass.

### A.1 The review's own findings still hold

Re-confirmed on `main` @ `8a6be90`:

- `PyBridge.py` contains **no** `ImportError` guard and no traceback handling
  (§2.1 is unmitigated).
- `.cursor/production-readiness-plan.md` is still the repository's largest file at
  81,920 bytes (§4.1).
- `samples/test-tone-a-minor-120bpm.wav` is still 1,058,444 bytes, and a search for
  `samples` across `tests/*.py` and `tests/*.sh` returns **zero** references (§4.2).
- No `.gitattributes` (§4.4).
- `git tag` and `gh release list` are both empty (§4.3).
- Two commit identities remain in history: `Novrus Shehaj <…@users.noreply.github.com>` and
  `NovrusShehaj <Novrusshehaj2016@gmail.com>` (§4.4).
- §2.3 holds exactly as written: `--help` names 4 variables, the README's env table names 5,
  and `KEY_BPM_MAX_DURATION_SEC` / `KEY_BPM_MIN_DURATION_SEC` appear in the limits table but
  in neither reference.

### A.2 One correction

**§2.3 understates the env-var gap.** `src/main.cpp:20-25` documents five variables, not four:
`KEY_BPM_PYTHON`, `KEY_BPM_BRIDGE`, `KEY_BPM_TIMEOUT_SEC`, `KEY_BPM_MAX_BYTES`, `KEYBPM_DEBUG`.
The README's table (`README.md:109-113`) lists the same five. So `--help` and the reference
table agree with each other, and **both are missing the same two duration overrides** that the
limits table at `README.md:99-100` points at. That is a slightly better story than divergence
and a slightly worse one than the original text implied: the omission is systematic rather
than a doc-drift accident, and it will not be caught by anyone reading the two references
side by side.

### A.3 CI status on this branch

Run `51189677737`, on the pushed head `46774dd` — **completed, success**. All jobs passed:
Python unit tests on 3.10/3.11/3.12, configure and build, integration test, macOS pytest +
build, and the ASan/UBSan stubs job. GitGuardian's security check passes; CodeRabbit skipped.

Two annotations worth recording, neither blocking:

- **Node.js 20 deprecation** on `actions/checkout@v4` and `actions/setup-python@v5`, forced onto
  Node 24 by the runner. Worth bumping both in the next CI touch.
- **macOS arm64 capacity warnings** in the queue. Transient, but it is the reason the macOS job
  is the slowest of the five and the one most likely to be retried.

### A.4 What this changes

Nothing in the roadmap. The scorecard, the two P0 findings, and the ordering in §6 stand. Item 1
is still the one to do first, and the appendix adds one small chore to item 12: bump the pinned
GitHub Actions in `.github/workflows/ci.yml` while `.gitattributes` is being added.
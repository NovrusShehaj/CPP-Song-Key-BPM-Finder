# CPP Song Key + BPM Finder

![CI](https://github.com/NovrusShehaj/CPP-Song-Key-BPM-Finder/actions/workflows/ci.yml/badge.svg)

A CLI wrapper around a librosa-based analyzer, not a C++ DSP engine. The C++ half is a tested
process and argument layer; all signal processing happens in Python. Release notes:
[CHANGELOG.md](CHANGELOG.md). Forward-looking work: [docs/ROADMAP.md](docs/ROADMAP.md).

POSIX command-line tool. A thin C++ process wrapper launches `scripts/PyBridge.py`,
which uses `librosa` + `numpy` + `soundfile` to estimate tempo (BPM) and musical key.

This is a **v0.1** prototype CLI, not a validated commercial analyzer. Key detection
uses Krumhansl–Schmuckler profiles on CQT chroma. That is a different method than an
older tuning-as-key proxy in earlier revisions of this repo; it is **not** a claim of
measured accuracy on a labeled music corpus.

## Platform support

| Platform | Status |
|---|---|
| Linux | Supported; tested in GitHub Actions (`ubuntu-latest`) |
| macOS | Best-effort POSIX; CI job is provided but not a release guarantee |
| Windows / MSVC | **Not supported.** The runner uses `posix_spawnp` |

## Prerequisites

- C++17 compiler (`g++` or `clang++`)
- CMake 3.16+
- Python 3.10–3.12 (3.11 is the CI baseline). CPython 3.14 is **unsupported** until a job proves `librosa`/`numba` work.
- `pip`

Optional: `ffmpeg` for formats `soundfile` cannot decode (for example many MP3 files).

## Repository layout

- `src/main.cpp`: CLI (`--json`, `--help`, `--version`, `-v`)
- `src/bridge_runner.cpp`: POSIX process runner, discovery, timeouts
- `include/bridge_runner.hpp`: public C++ API
- `scripts/PyBridge.py`: analysis engine
- `tests/`: pytest suite, generated fixtures, CLI stub tests, integration script
- `CMakeLists.txt`: POSIX build, optional sanitizers, install rules, and the single definition of
  the project version
- `CHANGELOG.md`: what changed in each release
- `docs/ROADMAP.md`: open work and what is deliberately deferred
- `docs/RELATIVE-KEY-RESEARCH.md`: measured notes on relative-major ambiguity

## Setup

Use a project-local virtualenv. Set `KEY_BPM_PYTHON` to that interpreter when you
run the binary so it does not pick up a system `python3` without `librosa`.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
```

## Usage

Human-readable output:

```bash
KEY_BPM_PYTHON=.venv/bin/python ./build/Key-BpmFinder <audio_file>
```

JSON output (`--json` may appear before or after the path):

```bash
KEY_BPM_PYTHON=.venv/bin/python ./build/Key-BpmFinder --json <audio_file>
KEY_BPM_PYTHON=.venv/bin/python ./build/Key-BpmFinder <audio_file> --json
```

```bash
./build/Key-BpmFinder --help
./build/Key-BpmFinder --version
```

`--json` without a file path prints usage and exits 2; it is not treated as a filename.

## JSON fields

Success stdout is a single JSON object. Warnings go to stderr and must not appear on stdout.

In `--json` mode a failure also prints a single error object on stdout, so a caller can branch on
`error_code` without parsing prose:

```json
{"ok":false,"error_code":"FILE_NOT_FOUND","message":"Audio file not found: song.wav"}
```

The C++ runner reads this envelope and relays the message, so the failure stays machine-readable
end to end. `ok` is `true` on success and `false` on failure; `error_code` is one of `FILE_NOT_FOUND`, `IS_A_DIRECTORY`, `NOT_A_REGULAR_FILE`,
`EMPTY_FILE`, `SIZE_LIMIT`, `TOO_SHORT`, `UNSUPPORTED_AUDIO`, `NO_SAMPLES`, `TOO_SILENT`,
`INTERRUPTED`, `OS_ERROR`, `INVALID_AUDIO`, or `ANALYSIS_FAILED`. With `KEYBPM_DEBUG` set, the
runner also prints the code on stderr. Human-readable mode prints prose only.

| Field | Meaning |
|---|---|
| `ok` | Always `true` on success. Failure payloads set it to `false`, so `payload.get("ok")` is a safe discriminator |
| `bpm` | Selected tempo after local onset-period refinement and ½×/1×/2× octave fold in 56–200 BPM |
| `bpm_candidates` | Candidate tempi that were scored |
| `bpm_confidence` | Uncalibrated gap between the top two tempo scores |
| `key` | Best of 24 major/minor names |
| `alternate_key` | Second-best key (relative-mode ambiguity is common; measured in [docs/RELATIVE-KEY-RESEARCH.md](docs/RELATIVE-KEY-RESEARCH.md)) |
| `key_score` | Cosine similarity of mean chroma to the KS profile |
| `key_confidence` | Score gap to the second-best key; **not** a probability |
| `sample_rate` | Native file rate from `soundfile.info` when available |
| `analysis_sample_rate` | Fixed analysis rate (`22050`) |
| `duration_seconds` | Duration actually analyzed (capped) |
| `max_bytes` | Effective file-size cap the run was checked against, echoing `KEY_BPM_MAX_BYTES` |
| `max_duration_sec` | Effective analyzed-duration cap, echoing `KEY_BPM_MAX_DURATION_SEC` |
| `min_duration_sec` | Effective minimum duration, echoing `KEY_BPM_MIN_DURATION_SEC` |

The three limit fields echo the values the bridge actually enforced, so a caller can tell which
enforcement produced a rejection without reading the limits table. The C++ runner enforces
`KEY_BPM_MAX_BYTES` before it spawns Python; these report the Python side's view of all three.

Human mode also prints `low|medium|high` confidence labels. Those cutovers are
temporary and **unvalidated**.

## Limits and safety

| Limit | Default | Override |
|---|---|---|
| Analysis sample rate | 22050 Hz mono | not configurable |
| File size | 50 MiB | `KEY_BPM_MAX_BYTES` |
| Analyzed duration | first 600 s | `KEY_BPM_MAX_DURATION_SEC` |
| Minimum duration | 2 s | `KEY_BPM_MIN_DURATION_SEC` |
| Child wall time | 120 s then SIGKILL | `KEY_BPM_TIMEOUT_SEC` |

Non-regular files (directories, FIFOs, devices) are rejected before decode.

## Environment

| Variable | Role |
|---|---|
| `KEY_BPM_PYTHON` | Interpreter used to run `PyBridge.py` (required when using a venv) |
| `KEY_BPM_BRIDGE` | Override path to `PyBridge.py` |
| `KEY_BPM_TIMEOUT_SEC` | Child timeout |
| `KEY_BPM_MAX_BYTES` | File-size cap (C++ and Python) |
| `KEY_BPM_MAX_DURATION_SEC` | Analyzed duration cap (Python-side) |
| `KEY_BPM_MIN_DURATION_SEC` | Minimum duration (Python-side) |
| `KEYBPM_DEBUG` | Extra timings and paths on stderr |

Bridge discovery order: `KEY_BPM_BRIDGE`, directory of the real executable
(`/proc/self/exe` on Linux), `share/keybpm/PyBridge.py` next to the install prefix,
then the current working directory. A decoy `scripts/PyBridge.py` in cwd does not
win over the binary-adjacent or installed script.

## Formats

- WAV, FLAC, OGG: via `soundfile` / libsndfile
- MP3 and other containers: only if `ffmpeg`/`audioread` can decode them; otherwise the tool reports `Unsupported or corrupt audio`

## Testing

```bash
.venv/bin/pip install -r requirements-dev.txt
cmake -S . -B build
cmake --build build
mkdir -p .tmp/pytest
KEY_BPM_PYTHON=.venv/bin/python \
  .venv/bin/pytest tests/ -v --basetemp="$PWD/.tmp/pytest"
KEY_BPM_PYTHON=.venv/bin/python bash tests/integration_test.sh
```

Fixtures are generated; see [samples/README.md](samples/README.md). Do not point
docs or CI at a missing binary WAV.

The relative-major experiment is a separate harness, not part of the pytest suite:

```bash
.venv/bin/python tests/relative_key_experiment.py
```

It regenerates its own fixtures and prints the before/after table recorded in
[docs/RELATIVE-KEY-RESEARCH.md](docs/RELATIVE-KEY-RESEARCH.md). CI re-runs it and fails if that
table goes stale. It reads `PyBridge._estimate_key` and `PyBridge._normalize` directly, so
renaming either private helper breaks it.

Optional sanitizer build (C++ runner only):

```bash
cmake -S . -B build-asan -DKEYBPM_SANITIZE=ON -DCMAKE_BUILD_TYPE=Debug
cmake --build build-asan
```

## Install prefix

```bash
cmake --install build --prefix "$PWD/.tmp/prefix"
KEY_BPM_PYTHON=.venv/bin/python .tmp/prefix/bin/Key-BpmFinder --json <audio_file>
```

The install layout is `bin/Key-BpmFinder` plus `share/keybpm/PyBridge.py`.
A matching Python environment is still required. There is no one-file bundle.

## Troubleshooting

- `Error: Audio file does not exist`: the path is missing (C++ check).
- `Error: Expected an audio file, but received a directory`: the path is a directory.
- `Error: Expected a regular audio file`: FIFO/device/non-regular input.
- `Error: Audio file is empty`: zero-byte file.
- `Error: Audio file exceeds size limit`: over `KEY_BPM_MAX_BYTES`.
- `Error: Audio file not found`: Python-only path when C++ checks are bypassed.
- `Error: Unsupported or corrupt audio`: decoder failure or unknown format.
- `Error: Audio is too short for reliable analysis`: under the minimum duration.
- `Error: Audio content is too silent for reliable analysis`: RMS gate.
- `Error: Could not find PyBridge.py`: the bridge script is not next to the binary, in `share/keybpm`, or in `scripts/`.
- `Error: Audio analysis timed out`: child exceeded `KEY_BPM_TIMEOUT_SEC`.
- `Error: analysis dependencies are missing`: the interpreter chosen for `KEY_BPM_PYTHON` (or system `python3`) has no `librosa`/`numpy`/`soundfile`. Install `requirements.txt` into that environment and point `KEY_BPM_PYTHON` at it.

## Architecture

Python is the analysis engine. C++ is a thin, tested CLI/process layer. Native C++
DSP is out of scope for v0.x.

## License

MIT for first-party code — see [LICENSE](LICENSE). Runtime wheels have their own
licenses — see [THIRD_PARTY.md](THIRD_PARTY.md).

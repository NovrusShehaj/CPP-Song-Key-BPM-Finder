"""C++ runner tests that launch Key-BpmFinder with a stub interpreter."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from generate_fixture import write_wav

FAKE_PYTHON = Path(__file__).resolve().parent / "fake_python.py"


def _stub_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["KEY_BPM_PYTHON"] = sys.executable
    env["KEY_BPM_BRIDGE"] = str(FAKE_PYTHON)
    env["KEY_BPM_FAKE_MODE"] = "json"
    if extra:
        env.update(extra)
    return env


def _run_binary(
    binary: Path,
    args: list[str],
    extra_env: dict[str, str] | None = None,
    timeout: float = 15.0,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(binary), *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(cwd or Path(__file__).resolve().parents[1]),
        env=_stub_env(extra_env),
    )


@pytest.mark.requires_binary
def test_help_exits_zero(keybpm_binary: Path):
    result = _run_binary(keybpm_binary, ["--help"])
    assert result.returncode == 0
    assert "Usage:" in result.stdout
    assert "KEY_BPM_PYTHON" in result.stdout


@pytest.mark.requires_binary
def test_version_exits_zero(keybpm_binary: Path):
    """Assert the shape, not a literal, so a version bump cannot break this.

    CMakeLists.txt is the single source of truth for the version; reading it
    here means the test still catches a stale or missing --version without
    pinning the number.
    """
    result = _run_binary(keybpm_binary, ["--version"])
    assert result.returncode == 0
    declared = _project_version()
    assert declared in result.stdout
    assert result.stdout.strip() == f"Key-BpmFinder {declared}"


def _project_version() -> str:
    text = (Path(__file__).resolve().parents[1] / "CMakeLists.txt").read_text(encoding="utf-8")
    match = re.search(r"project\([^)]*VERSION\s+([0-9][0-9A-Za-z.\-]*)", text)
    assert match is not None, "could not find PROJECT_VERSION in CMakeLists.txt"
    return match.group(1)


@pytest.mark.requires_binary
def test_json_alone_is_usage(keybpm_binary: Path):
    result = _run_binary(keybpm_binary, ["--json"])
    assert result.returncode == 2
    assert "Usage:" in result.stderr
    assert "does not exist: --json" not in result.stderr


@pytest.mark.requires_binary
def test_json_after_path_with_stub(keybpm_binary: Path, tmp_path: Path):
    audio = write_wav(tmp_path / "stub.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(keybpm_binary, [str(audio), "--json"])
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["key"] == "A minor"
    assert result.stdout.lstrip().startswith("{")


@pytest.mark.requires_binary
def test_warning_on_stderr_does_not_break_json(keybpm_binary: Path, tmp_path: Path):
    audio = write_wav(tmp_path / "warn.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {"KEY_BPM_FAKE_MODE": "warn"},
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["key"] == "A minor"
    assert "UserWarning" in result.stderr
    assert "UserWarning" not in result.stdout


@pytest.mark.requires_binary
def test_missing_file_has_single_error_prefix(keybpm_binary: Path):
    result = _run_binary(keybpm_binary, ["does/not/exist.wav"])
    assert result.returncode == 1
    lines = [line for line in result.stderr.splitlines() if line.startswith("Error:")]
    assert lines == ["Error: Audio file does not exist: does/not/exist.wav"]
    assert result.stderr.count("Error:") == 1


@pytest.mark.requires_binary
def test_directory_is_rejected(keybpm_binary: Path, tmp_path: Path):
    result = _run_binary(keybpm_binary, [str(tmp_path)])
    assert result.returncode == 1
    assert result.stderr.count("Error:") == 1
    assert "directory" in result.stderr


@pytest.mark.requires_binary
def test_empty_file_is_rejected(keybpm_binary: Path, tmp_path: Path):
    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")
    result = _run_binary(keybpm_binary, [str(empty)])
    assert result.returncode == 1
    assert "empty" in result.stderr
    assert result.stderr.count("Error:") == 1


@pytest.mark.requires_binary
def test_stub_failure_has_single_error_prefix(keybpm_binary: Path, tmp_path: Path):
    audio = write_wav(tmp_path / "fail.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(
        keybpm_binary,
        [str(audio)],
        {"KEY_BPM_FAKE_MODE": "fail"},
    )
    assert result.returncode == 1
    assert result.stderr.count("Error:") == 1
    assert "synthetic failure from stub" in result.stderr
    assert "Error: Error:" not in result.stderr


@pytest.mark.requires_binary
def test_human_readable_output_reaches_the_child(keybpm_binary: Path, tmp_path: Path):
    """Without --json the runner must not add the flag and must pass stdout through.

    The formatter's own thresholds are covered in test_pybridge.py; this proves
    the flag is not injected and the child's text is returned verbatim.
    """
    audio = write_wav(tmp_path / "human.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(keybpm_binary, [str(audio)])
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("BPM: ")
    assert "Key: A minor" in result.stdout
    assert not result.stdout.lstrip().startswith("{")
    assert "--json" not in result.stderr


@pytest.mark.requires_binary
def test_child_traceback_collapses_to_one_error_line(keybpm_binary: Path, tmp_path: Path):
    """A child that dies with a raw traceback must still yield one Error: line.

    This is the case the `fail` stub cannot cover: a real interpreter that dies
    during import writes a multi-line traceback whose last line
    ("ModuleNotFoundError:") contains the substring "Error:", so a caller
    counting error lines gets two and a caller parsing the text gets a traceback.
    """
    audio = write_wav(tmp_path / "traceback.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {"KEY_BPM_FAKE_MODE": "traceback"},
    )
    assert result.returncode == 1
    # Exactly one line of output, and it is the whole of stderr. Counting the
    # "Error:" substring is the wrong invariant here: the exception name kept
    # in the message ("ModuleNotFoundError:") contains it, so a substring count
    # would demand that the actionable part be removed.
    error_lines = [line for line in result.stderr.splitlines() if line.startswith("Error:")]
    assert len(error_lines) == 1
    assert result.stderr.count("\n") == 1
    # The traceback itself must not reach the user, but the exception name is
    # kept because it is the actionable part.
    assert "Traceback" not in result.stderr
    assert "line 14" not in result.stderr
    assert "ModuleNotFoundError" in result.stderr
    assert result.stdout.strip() == ""


@pytest.mark.requires_binary
def test_child_that_prints_nothing_still_gives_one_error(keybpm_binary: Path, tmp_path: Path):
    """exit 1 with empty stderr must not become a bare "Error: " line."""
    audio = write_wav(tmp_path / "silent-fail.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {"KEY_BPM_FAKE_MODE": "silent-fail"},
    )
    assert result.returncode == 1
    assert result.stderr.count("Error:") == 1
    assert result.stderr.strip() != "Error:"
    assert "exit status 1" in result.stderr
    assert result.stdout.strip() == ""


@pytest.mark.requires_binary
def test_timeout_kills_sleeping_child(keybpm_binary: Path, tmp_path: Path):
    audio = write_wav(tmp_path / "sleep.wav", duration=3.0, freqs=(220.0,), kick=False)
    started = time.monotonic()
    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {
            "KEY_BPM_FAKE_MODE": "sleep",
            "KEY_BPM_FAKE_SLEEP": "30",
            "KEY_BPM_TIMEOUT_SEC": "1",
        },
        timeout=20.0,
    )
    elapsed = time.monotonic() - started
    assert result.returncode == 1
    assert "timed out" in result.stderr
    assert elapsed < 10.0


@pytest.mark.requires_binary
def test_verbose_json_still_parses(keybpm_binary: Path, tmp_path: Path):
    audio = write_wav(tmp_path / "verbose.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(
        keybpm_binary,
        ["-v", "--json", str(audio)],
        {"KEYBPM_DEBUG": "1"},
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["key"] == "A minor"
    assert "Using Python:" in result.stderr
    assert "Using bridge:" in result.stderr


@pytest.mark.requires_binary
def test_decoy_cwd_script_is_ignored(keybpm_binary: Path, tmp_path: Path):
    audio = write_wav(tmp_path / "decoy.wav", duration=3.0, freqs=(220.0,), kick=False)
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    (work / "scripts" / "PyBridge.py").write_text(
        "raise SystemExit('decoy script was used')\n",
        encoding="utf-8",
    )

    boxed = tmp_path / "boxed"
    boxed.mkdir()
    boxed_binary = boxed / "Key-BpmFinder"
    shutil.copy2(keybpm_binary, boxed_binary)
    boxed_binary.chmod(0o755)
    shutil.copy2(FAKE_PYTHON, boxed / "PyBridge.py")

    env = os.environ.copy()
    env.update(
        {
            "KEY_BPM_PYTHON": sys.executable,
            "KEY_BPM_FAKE_MODE": "json",
        }
    )
    env.pop("KEY_BPM_BRIDGE", None)

    result = subprocess.run(
        [str(boxed_binary), "--json", str(audio)],
        check=False,
        capture_output=True,
        text=True,
        timeout=15.0,
        cwd=str(work),
        env=env,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["key"] == "A minor"
    assert "decoy script was used" not in result.stderr


@pytest.mark.requires_binary
def test_install_layout_discovery(keybpm_binary: Path, tmp_path: Path):
    audio = write_wav(tmp_path / "installed.wav", duration=3.0, freqs=(220.0,), kick=False)
    prefix = tmp_path / "prefix"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "share" / "keybpm").mkdir(parents=True)
    installed_binary = prefix / "bin" / "Key-BpmFinder"
    shutil.copy2(keybpm_binary, installed_binary)
    installed_binary.chmod(0o755)
    shutil.copy2(FAKE_PYTHON, prefix / "share" / "keybpm" / "PyBridge.py")

    env = os.environ.copy()
    env.update({"KEY_BPM_PYTHON": sys.executable, "KEY_BPM_FAKE_MODE": "json"})
    env.pop("KEY_BPM_BRIDGE", None)

    result = subprocess.run(
        [str(installed_binary), "--json", str(audio)],
        check=False,
        capture_output=True,
        text=True,
        timeout=15.0,
        cwd=str(tmp_path),
        env=env,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["key"] == "A minor"


@pytest.mark.requires_binary
def test_child_error_envelope_is_relayed_and_keeps_one_error_line(
    keybpm_binary: Path, tmp_path: Path
):
    """The child's structured envelope must survive the runner, not be discarded.

    The point of the envelope is that a caller can branch on the code without
    parsing prose. If the runner swallowed it and re-derived a message from
    stderr, this test would still see exit 1 and would not catch the regression.
    """
    audio = write_wav(tmp_path / "envelope.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {"KEY_BPM_FAKE_MODE": "envelope"},
    )
    assert result.returncode == 1
    # The CLI contract is unchanged: one "Error:" line carrying the child's
    # message, never the raw envelope.
    error_lines = [line for line in result.stderr.splitlines() if line.startswith("Error:")]
    assert error_lines == ["Error: Envelope failure from stub"]
    assert "error_code" not in result.stderr
    assert "ok" not in result.stdout


@pytest.mark.requires_binary
def test_error_code_is_available_under_debug(keybpm_binary: Path, tmp_path: Path):
    """KEYBPM_DEBUG exposes the code without changing the default output."""
    audio = write_wav(tmp_path / "code.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {"KEY_BPM_FAKE_MODE": "envelope", "KEYBPM_DEBUG": "1"},
    )
    assert result.returncode == 1
    assert "STUB_FAILURE" in result.stderr


@pytest.mark.requires_binary
def test_child_dying_by_signal_is_reported(keybpm_binary: Path, tmp_path: Path):
    """A child killed by a signal must produce one Error: line naming the signal.

    This drives the WIFSIGNALED branch in bridge_runner.cpp, which no test
    reached before: the stub's `signal` mode kills its own process, so the
    runner sees a terminated-not-exited child rather than an exit status.
    """
    audio = write_wav(tmp_path / "signaled.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {"KEY_BPM_FAKE_MODE": "signal"},
    )
    assert result.returncode == 1
    error_lines = [line for line in result.stderr.splitlines() if line.startswith("Error:")]
    assert len(error_lines) == 1
    assert "terminated by signal" in result.stderr
    # The signal number is part of the message; SIGKILL is 9 on Linux.
    assert "9" in result.stderr
    assert result.stdout.strip() == ""


@pytest.mark.requires_binary
def test_sigterm_forwards_to_child(keybpm_binary: Path, tmp_path: Path):
    """SIGTERM reaches the child and the runner exits non-zero.

    bridge_runner.cpp installs a SIGTERM handler alongside SIGINT and restores
    it on every exit path. Only SIGINT had a test, so the handler was real code
    with no evidence behind it.
    """
    audio = write_wav(tmp_path / "sigterm.wav", duration=3.0, freqs=(220.0,), kick=False)
    env = _stub_env(
        {
            "KEY_BPM_FAKE_MODE": "sleep",
            "KEY_BPM_FAKE_SLEEP": "20",
            "KEY_BPM_TIMEOUT_SEC": "15",
        }
    )
    proc = subprocess.Popen(
        [str(keybpm_binary), "--json", str(audio)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    time.sleep(0.4)
    proc.send_signal(signal.SIGTERM)
    try:
        _stdout, stderr = proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise
    # The runner must not hang and must not exit 0. Beyond that, the message
    # has to say what happened: the child was terminated by a signal, or the
    # runner's own timeout fired while waiting. An unrelated crash would
    # satisfy "returncode != 0" alone, so the text is the actual evidence.
    assert proc.returncode != 0
    assert "timed out" in stderr or "terminated by signal" in stderr


@pytest.mark.requires_binary
def test_cpp_size_cap_rejects_before_spawning_python(keybpm_binary: Path, tmp_path: Path):
    """KEY_BPM_MAX_BYTES is enforced in C++, before any interpreter runs.

    The Python-side cap had a test; the C++ half did not, so the dual
    enforcement was only half-checked. This proves the C++ path rejects an
    oversized file itself, and that the stub never runs.
    """
    audio = write_wav(tmp_path / "oversize.wav", duration=3.0, freqs=(220.0,), kick=False)
    assert audio.stat().st_size > 512, "fixture must exceed the cap for this test to mean anything"

    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {"KEY_BPM_MAX_BYTES": "512"},
    )
    assert result.returncode == 1
    error_lines = [line for line in result.stderr.splitlines() if line.startswith("Error:")]
    assert len(error_lines) == 1
    assert "exceeds size limit" in result.stderr
    assert "512" in result.stderr
    assert result.stdout.strip() == ""


@pytest.mark.requires_binary
def test_cpp_size_cap_at_the_limit_is_accepted(keybpm_binary: Path, tmp_path: Path):
    """The cap is `size > limit`, so a file exactly at the limit must pass.

    Pins the boundary. An off-by-one to `>=` would fail here while still
    passing every "too big is rejected" test.
    """
    audio = write_wav(tmp_path / "exact.wav", duration=3.0, freqs=(220.0,), kick=False)
    size = audio.stat().st_size
    result = _run_binary(keybpm_binary, ["--json", str(audio)], {"KEY_BPM_MAX_BYTES": str(size)})
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["key"] == "A minor"


README_PATH = Path(__file__).resolve().parents[1] / "README.md"


def _readme_documented_fields() -> set[str]:
    """Read the JSON field names straight out of the README's field table.

    This used to be a hand-copied set in the test, which is how three emitted
    fields (max_bytes, max_duration_sec, min_duration_sec) went undocumented
    without the schema test noticing: the test and the doc held two copies of
    the same list and both were wrong. Reading the table means a field added to
    the code but not the doc fails here, and vice versa.
    """
    text = README_PATH.read_text(encoding="utf-8")
    section = text.split("## JSON fields", 1)
    if len(section) < 2:
        raise AssertionError("README has no '## JSON fields' section")
    table = section[1].split("## ", 1)[0]
    return set(re.findall(r"^\|\s*`(\w+)`\s*\|", table, re.M))


@pytest.mark.requires_binary
def test_json_schema_is_complete_through_the_binary(keybpm_binary: Path, tmp_path: Path):
    """The stub's payload must match the README field table exactly.

    Two directions matter. A documented field the child omits means the runner
    dropped it. An emitted field the README omits means the doc drifted, which is
    the failure this test was previously blind to.
    """
    audio = write_wav(tmp_path / "schema.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(keybpm_binary, ["--json", str(audio)])
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)

    documented = _readme_documented_fields()
    assert documented, "found no fields in the README table; the regex or the heading moved"

    missing = documented - payload.keys()
    assert not missing, f"documented JSON fields missing from stdout: {sorted(missing)}"

    extra = payload.keys() - documented
    assert not extra, (
        f"stdout has fields the README does not document: {sorted(extra)}. "
        "Add them to the '## JSON fields' table."
    )

    assert payload["ok"] is True
    assert payload["key"] == "A minor"
    assert payload["alternate_key"] == "C major"
    assert isinstance(payload["bpm_candidates"], list) and payload["bpm_candidates"]
    assert payload["key_score"] > 0
    assert payload["analysis_sample_rate"] == 22050


@pytest.mark.requires_binary
def test_sigint_forwards_to_child(keybpm_binary: Path, tmp_path: Path):
    audio = write_wav(tmp_path / "sigint.wav", duration=3.0, freqs=(220.0,), kick=False)
    env = _stub_env(
        {
            "KEY_BPM_FAKE_MODE": "sleep",
            "KEY_BPM_FAKE_SLEEP": "20",
            "KEY_BPM_TIMEOUT_SEC": "15",
        }
    )
    proc = subprocess.Popen(
        [str(keybpm_binary), "--json", str(audio)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    time.sleep(0.4)
    proc.send_signal(signal.SIGINT)
    try:
        _stdout, stderr = proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise
    # Was: returncode != 0 or "signal" in stderr or returncode in (1, 130, -SIGINT).
    # The first clause alone passed when the binary crashed for an unrelated
    # reason, so the test proved only that something went wrong. Require the
    # message to explain it instead.
    assert proc.returncode != 0
    assert "timed out" in stderr or "terminated by signal" in stderr


@pytest.mark.requires_binary
def test_child_output_larger_than_the_pipe_buffer(keybpm_binary: Path, tmp_path: Path):
    """read_available() must survive EAGAIN, not deadlock or drop data.

    Both pipe read ends are set O_NONBLOCK, so once a child writes past the
    kernel pipe buffer (64 KiB on Linux) a read returns EAGAIN instead of
    blocking. The runner loops on poll and treats EAGAIN as "nothing more right
    now", which is the path that keeps it from deadlocking when the child
    outpaces the parent.

    The child here writes 256 KiB, four times the buffer. If EAGAIN were treated
    as fatal the run would fail; if it stopped draining the pipes the child would
    block on a full buffer and the runner would hang until its timeout. Either
    way this test fails, so a pass means the drain-and-resume path works.
    """
    audio = write_wav(tmp_path / "flood.wav", duration=3.0, freqs=(220.0,), kick=False)
    started = time.monotonic()
    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {"KEY_BPM_FAKE_MODE": "flood", "KEY_BPM_FAKE_FLOOD_BYTES": "262144"},
        timeout=30.0,
    )
    elapsed = time.monotonic() - started

    assert result.returncode == 0, result.stderr
    # Every byte arrived: nothing was dropped when a read came back EAGAIN.
    assert "FLOOD_DONE" in result.stdout
    assert len(result.stdout) > 262144, (
        f"expected at least 256 KiB through the pipe, got {len(result.stdout)}"
    )
    # A deadlock would show up as the full timeout; this should be near-instant.
    assert elapsed < 20.0, f"child outpaced the parent and stalled for {elapsed:.1f}s"


@pytest.mark.requires_binary
def test_both_pipes_fill_at_once_without_deadlock(keybpm_binary: Path, tmp_path: Path):
    """The two pipes must be serviced together, not one at a time.

    read_available() is called per pipe inside the poll loop. If a full stdout
    buffer blocked the loop before stderr was ever read, the child's stderr write
    would fill and block too, and both ends would sit waiting on each other. This
    writes heavily to stdout AND stderr simultaneously.
    """
    audio = write_wav(tmp_path / "both.wav", duration=3.0, freqs=(220.0,), kick=False)
    result = _run_binary(
        keybpm_binary,
        ["--json", str(audio)],
        {
            "KEY_BPM_FAKE_MODE": "flood-both",
            "KEY_BPM_FAKE_FLOOD_BYTES": "262144",
        },
        timeout=30.0,
    )
    assert result.returncode == 0, result.stderr
    assert "STDOUT_DONE" in result.stdout
    assert "STDERR_DONE" in result.stderr
    # The stub splits the requested total across the two streams, so each
    # carries about half of 262144. Assert per-stream on that half, and the
    # combined total against the full budget.
    assert len(result.stdout) > 131072
    assert len(result.stderr) > 131072
    assert len(result.stdout) + len(result.stderr) > 262144

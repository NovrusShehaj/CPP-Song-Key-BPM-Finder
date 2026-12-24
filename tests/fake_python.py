#!/usr/bin/env python3
"""Stub interpreter for C++ bridge tests. Does not import librosa."""

from __future__ import annotations

import json
import os
import sys
import time


def main() -> int:
    mode = os.environ.get("KEY_BPM_FAKE_MODE", "json")
    if mode == "sleep":
        time.sleep(float(os.environ.get("KEY_BPM_FAKE_SLEEP", "30")))
        return 0
    if mode == "fail":
        print("synthetic failure from stub", file=sys.stderr)
        return 1
    if mode == "envelope":
        # Mirrors what the real bridge prints on a failure in --json mode: a
        # one-line error object on stdout and the prose on stderr. The exact
        # key order and separators are what the C++ scanner matches on.
        print("Envelope failure from stub", file=sys.stderr)
        print(
            json.dumps(
                {"ok": False, "error_code": "STUB_FAILURE", "message": "Envelope failure from stub"},
                separators=(",", ":"),
            ),
            flush=True,
        )
        return 1
    if mode == "silent-fail":
        # exit 1 with nothing on either stream: the runner must still produce a
        # usable message instead of a bare "Error: ".
        return 1
    if mode == "traceback":
        # Reproduces what the real child does when an import fails: a raw
        # traceback on stderr, whose last line ("ModuleNotFoundError:")
        # contains the substring "Error:" and so breaks the single-error-line
        # contract the C++ runner is supposed to guarantee.
        print(
            "Traceback (most recent call last):\n"
            '  File "/tmp/kb-verify/build/PyBridge.py", line 14, in <module>\n'
            "    import librosa\n"
            "ModuleNotFoundError: No module named 'librosa'",
            file=sys.stderr,
        )
        return 1
    if mode == "signal":
        os.kill(os.getpid(), 9)
        return 1
    if mode == "flood":
        # Write far more than the pipe buffer (64 KiB on Linux) so the parent's
        # non-blocking read hits EAGAIN rather than draining in one go. The
        # runner must interleave reads across both pipes instead of deadlocking
        # on one full buffer while the other waits to be serviced.
        payload_bytes = int(os.environ.get("KEY_BPM_FAKE_FLOOD_BYTES", "262144"))
        filler = "x" * 4096
        for _ in range(payload_bytes // len(filler)):
            sys.stdout.write(filler)
            sys.stdout.flush()
        print("FLOOD_DONE")
        return 0
    if mode == "flood-both":
        # Interleave stdout and stderr so both pipes are near-full at the same
        # moment. Filling one at a time would not exercise the poll loop's
        # handling of two simultaneously blocked streams.
        payload_bytes = int(os.environ.get("KEY_BPM_FAKE_FLOOD_BYTES", "262144"))
        half = payload_bytes // 2
        filler = "x" * 4096
        rounds = half // len(filler)
        for _ in range(rounds):
            sys.stdout.write(filler)
            sys.stdout.flush()
            sys.stderr.write(filler)
            sys.stderr.flush()
        print("STDOUT_DONE")
        print("STDERR_DONE", file=sys.stderr)
        return 0
    if mode == "warn":
        print("UserWarning: injected warning", file=sys.stderr)

    # Mirrors the real bridge's documented success shape. Keep this in step with
    # the field table in README.md: a stub that omits a field lets the CLI tests
    # pass while the real payload drifts.
    payload = {
        "ok": True,
        "bpm": 120.0,
        "bpm_candidates": [60.0, 120.0, 240.0],
        "bpm_confidence": 0.1,
        "key": "A minor",
        "key_score": 0.9,
        "key_confidence": 0.2,
        "alternate_key": "C major",
        "sample_rate": 22050,
        "analysis_sample_rate": 22050,
        "duration_seconds": 8.0,
        # The effective limits the run was checked against. The README's field
        # table documents these, and the schema test compares the two.
        "max_bytes": 52428800,
        "max_duration_sec": 600.0,
        "min_duration_sec": 2.0,
    }
    if "--json" in sys.argv:
        print(json.dumps(payload))
    else:
        print("BPM: 120.00")
        print("Key: A minor")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

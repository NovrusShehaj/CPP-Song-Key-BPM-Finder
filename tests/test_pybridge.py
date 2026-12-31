"""Unit tests for the Python analysis bridge."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import PyBridge  # noqa: E402


def test_bridge_error_stays_a_value_error():
    """Callers and tests that catch ValueError must keep working."""
    assert issubclass(PyBridge.BridgeError, ValueError)


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (PyBridge.BridgeError("TOO_SHORT", "x"), "TOO_SHORT"),
        (FileNotFoundError("x"), "FILE_NOT_FOUND"),
        (IsADirectoryError("x"), "IS_A_DIRECTORY"),
        (OSError("x"), "OS_ERROR"),
        (ValueError("x"), "INVALID_AUDIO"),
        (RuntimeError("x"), "ANALYSIS_FAILED"),
    ],
)
def test_error_codes_are_stable(error: BaseException, code: str):
    assert PyBridge._error_code(error) == code


def test_success_payload_carries_the_ok_flag(am_120_wav: Path):
    """The ok flag must be present on success, not only on failure.

    The failure envelope carries "ok": false. If the success object omitted the
    key entirely, a caller writing payload.get("ok") would read a missing key as
    falsy and treat a successful analysis as a failure.
    """
    result = PyBridge.analyze_audio(str(am_120_wav))
    assert result["ok"] is True
    assert "error_code" not in result


def test_error_envelope_is_a_single_line_with_pinned_separators():
    """The C++ runner scans for these exact key forms; whitespace would break it."""
    envelope = PyBridge._error_envelope("TOO_SHORT", "  Audio is   too\nshort  ")
    assert "\n" not in envelope
    assert envelope == (
        '{"ok":false,"error_code":"TOO_SHORT","message":"Audio is too short"}'
    )


def test_normalize_produces_unit_vector():
    normalized = PyBridge._normalize(np.array([3.0, 4.0]))
    assert math.isclose(float(np.linalg.norm(normalized)), 1.0, rel_tol=1e-9)


def test_normalize_rejects_silence():
    with pytest.raises(ValueError):
        PyBridge._normalize(np.zeros(12))


def test_estimate_key_matches_rotated_minor_profile():
    chroma = np.roll(PyBridge.MINOR_PROFILE, 9).reshape(-1, 1)
    key, score, confidence, alternate = PyBridge._estimate_key(chroma)
    assert key == "A minor"
    assert score == pytest.approx(1.0, abs=1e-9)
    # The gap to the second-best key is small: the KS major and minor profiles
    # are close to each other, so a pure-tone clip is not a decisive key vote.
    assert confidence == pytest.approx(0.03657762074929105, abs=1e-12)
    assert alternate == "C major"


def test_estimate_key_matches_rotated_major_profile():
    chroma = np.roll(PyBridge.MAJOR_PROFILE, 7).reshape(-1, 1)
    key, score, confidence, alternate = PyBridge._estimate_key(chroma)
    assert key == "G major"
    assert score == pytest.approx(1.0, abs=1e-9)
    assert confidence == pytest.approx(0.03657762074929116, abs=1e-12)
    assert alternate == "E minor"


def test_estimate_key_orders_the_runner_up_by_score():
    """A chroma vector that is not a profile still has a defined runner-up."""
    chroma = np.array([[0.3], [0.1], [0.5], [0.2], [0.4], [0.1],
                       [0.2], [0.6], [0.1], [0.3], [0.2], [0.1]])
    key, score, confidence, alternate = PyBridge._estimate_key(chroma)
    assert key
    assert alternate
    assert key != alternate
    assert score > 0.0
    assert confidence >= 0.0


@pytest.mark.parametrize(
    ("confidence", "label"),
    [(-1.0, "low"), (0.0, "low"), (0.049, "low"), (0.05, "medium"),
     (0.119, "medium"), (0.12, "high"), (1.0, "high")],
)
def test_confidence_label_thresholds(confidence: float, label: str):
    assert PyBridge._confidence_label(confidence) == label


def test_parabolic_peak_offset_signs_toward_the_higher_neighbour():
    """Pin the sign convention, which is easy to invert when reading the code.

    With y0 at -1, y1 the peak at 0 and y2 at +1, a higher right neighbour
    (y2 > y0) puts the vertex right of centre, so the offset is positive, and
    the reverse is negative. Both directions are asserted so a sign flip in
    the formula fails here rather than quietly skewing every refined tempo.
    """
    assert PyBridge._parabolic_peak_offset(0.2, 1.0, 0.8) == pytest.approx(0.3)
    assert PyBridge._parabolic_peak_offset(0.8, 1.0, 0.2) == pytest.approx(-0.3)


def test_parabolic_peak_offset_flat_denominator_returns_zero():
    """y0 - 2*y1 + y2 == 0 is a division by near-zero; the guard must hold.

    A collinear triple has no curvature to interpolate, so the offset is 0
    rather than a garbage or inf value that would move the tempo.
    """
    assert PyBridge._parabolic_peak_offset(1.0, 1.0, 1.0) == 0.0
    assert PyBridge._parabolic_peak_offset(0.5, 1.0, 1.5) == 0.0


def test_parabolic_peak_offset_clamps_a_shift_of_a_whole_bin():
    """|delta| >= 1 means the vertex left the three-point window; keep the peak."""
    assert PyBridge._parabolic_peak_offset(0.0, 1.0, 3.0) == 0.0
    assert PyBridge._parabolic_peak_offset(3.0, 1.0, 0.0) == 0.0


def test_probe_native_returns_none_pair_for_undecodable_input(tmp_path: Path):
    """The fallback must not raise: callers treat (None, None) as "unknown".

    analyze_audio() uses this to decide whether a header-based duration check
    can run at all. An exception here would abort analysis on a file that
    librosa could still decode.
    """
    junk = tmp_path / "not-audio.wav"
    junk.write_bytes(b"RIFF\x00\x00\x00\x00WAVE")
    assert PyBridge._probe_native(junk) == (None, None)


def test_probe_native_reads_rate_and_duration_for_a_real_wav(am_120_wav: Path):
    rate, duration = PyBridge._probe_native(am_120_wav)
    assert rate is not None and rate > 0
    assert duration is not None and duration > 0


def test_format_human_readable_includes_all_fields_and_the_unvalidated_caveat():
    result = {
        "bpm": 120.0,
        "bpm_candidates": [60.0, 120.0, 240.0],
        "bpm_confidence": 0.1,
        "key": "A minor",
        "alternate_key": "C major",
        "key_score": 0.91234,
        "key_confidence": 0.2,
        "sample_rate": 44100,
        "analysis_sample_rate": 22050,
        "duration_seconds": 8.5,
    }
    text = PyBridge._format_human_readable(result)
    assert "BPM: 120.00" in text
    assert "BPM candidates: 60.00, 120.00, 240.00" in text
    assert "BPM confidence: 0.1000 (unvalidated)" in text
    result.update(bpm=0.0, bpm_candidates=[], bpm_confidence=0.0)
    assert "BPM: not detected" in PyBridge._format_human_readable(result)
    assert "BPM candidates: none" in PyBridge._format_human_readable(result)
    assert "Key: A minor" in text
    assert "Alternate key: C major" in text
    assert "Key score: 0.9123" in text
    assert "high, unvalidated" in text
    assert "Duration (seconds): 8.50" in text


def test_analyze_audio_missing_file_raises():
    with pytest.raises(FileNotFoundError, match="Audio file not found"):
        PyBridge.analyze_audio("does/not/exist.wav")


def test_analyze_audio_rejects_directory():
    with pytest.raises(IsADirectoryError, match="directory"):
        PyBridge.analyze_audio(str(Path(__file__).resolve().parent))


def test_dsp_parameters_are_pinned():
    assert PyBridge.ANALYSIS_SAMPLE_RATE == 22050
    assert PyBridge.N_FFT == 2048
    assert PyBridge.HOP_LENGTH == 512
    assert PyBridge.WIN_LENGTH == 2048


@pytest.mark.parametrize("true_bpm", [70.0, 100.0, 120.0, 140.0, 174.0])
def test_refine_bpm_recovers_fractional_onset_period(true_bpm: float):
    sr = PyBridge.ANALYSIS_SAMPLE_RATE
    hop = PyBridge.HOP_LENGTH
    true_lag = (60.0 / true_bpm) * sr / hop
    quantized = 60.0 * sr / (hop * round(true_lag))
    lags = np.arange(96, dtype=float)
    ac = np.exp(-0.5 * ((lags - true_lag) / 1.25) ** 2)
    refined = PyBridge._refine_bpm_from_ac(ac, quantized, sr, hop)
    assert abs(refined - true_bpm) <= 0.5


def test_score_tempo_ac_interpolates_between_integer_lags():
    sr = PyBridge.ANALYSIS_SAMPLE_RATE
    hop = PyBridge.HOP_LENGTH
    true_bpm = 120.0
    true_lag = (60.0 / true_bpm) * sr / hop
    lags = np.arange(96, dtype=float)
    ac = np.exp(-0.5 * ((lags - true_lag) / 1.25) ** 2)
    score_true = PyBridge._score_tempo_ac(ac, sr, true_bpm, hop)
    lag_floor = math.floor(true_lag)
    lag_ceil = math.ceil(true_lag)
    frac = true_lag - lag_floor
    score_floor = PyBridge._score_tempo_ac(
        ac, sr, PyBridge._bpm_from_lag(lag_floor, sr, hop), hop
    )
    score_ceil = PyBridge._score_tempo_ac(
        ac, sr, PyBridge._bpm_from_lag(lag_ceil, sr, hop), hop
    )
    expected = float(ac[lag_floor] * (1.0 - frac) + ac[lag_ceil] * frac)
    assert score_true == pytest.approx(expected)
    assert score_true != score_floor
    assert score_true != score_ceil


def test_octave_choice_keeps_primary_when_subharmonic_is_slightly_stronger():
    candidates = [60.0, 120.0]
    scores = [0.92, 0.88]
    assert PyBridge._choose_tempo_octave(candidates, scores, 120.0) == 1


def test_octave_choice_switches_when_alternate_is_materially_stronger():
    primary = 100.0
    candidates = [100.0, 200.0]
    below = [1.0, PyBridge.TEMPO_OCTAVE_SWITCH_RATIO - 1e-6]
    above = [1.0, PyBridge.TEMPO_OCTAVE_SWITCH_RATIO + 1e-6]
    assert PyBridge._choose_tempo_octave(candidates, below, primary) == 0
    assert PyBridge._choose_tempo_octave(candidates, above, primary) == 1


def test_analyze_audio_on_sample(am_120_wav: Path):
    result = PyBridge.analyze_audio(str(am_120_wav))

    assert result["key"] == "A minor"
    assert 117 <= result["bpm"] <= 123
    assert result["analysis_sample_rate"] == 22050
    assert result["sample_rate"] > 0
    assert result["duration_seconds"] > 0
    assert result["alternate_key"]
    assert "bpm_candidates" in result



@pytest.mark.parametrize(
    ("scores", "selected", "expected"),
    [
        ([0.92, 0.88], 1, 0.0),
        ([0.8, 0.4], 0, 0.4),
        ([0.8, 0.8], 0, 0.0),
        ([0.0], 0, 0.0),
        ([0.12], 0, 0.12),
        ([float("nan"), 0.8], 0, 0.0),
        ([2.0, -0.5], 0, 1.0),
        ([], 0, 0.0),
    ],
)
def test_tempo_confidence_tracks_selected_periodic_evidence(scores, selected, expected):
    assert PyBridge._tempo_confidence(scores, selected) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("tempo", "beats"),
    [
        (np.array([0.0]), np.array([], dtype=int)),
        (np.array([np.nan]), np.array([2, 10])),
        (np.array([np.inf]), np.array([2, 10])),
        (np.array([]), np.array([2, 10])),
        (120.0, np.array([2])),
    ],
)
def test_missing_tempo_evidence_never_claims_confidence(monkeypatch, tempo, beats):
    monkeypatch.setattr(PyBridge.librosa.beat, "beat_track", lambda **kwargs: (tempo, beats))
    assert PyBridge._select_bpm(np.zeros(1024), 22050) == (0.0, [], 0.0)


def test_selected_octave_not_alternate_controls_reported_confidence(monkeypatch):
    monkeypatch.setattr(
        PyBridge.librosa.beat, "beat_track", lambda **kwargs: (np.array([120.0]), np.array([2, 24, 46]))
    )
    monkeypatch.setattr(PyBridge.librosa.onset, "onset_strength", lambda **kwargs: np.tile([0.0, 1.0], 50))
    monkeypatch.setattr(PyBridge, "_refine_bpm_from_ac", lambda *args: 120.0)
    monkeypatch.setattr(PyBridge, "_score_tempo_ac", lambda ac, sr, bpm, hop: {60.0: 0.92, 120.0: 0.88}[bpm])
    bpm, candidates, confidence = PyBridge._select_bpm(np.zeros(1024), 22050)
    assert bpm == 120.0  # a slightly stronger half-time score must not flip tracker octave
    assert candidates == [60.0, 120.0]
    assert confidence == 0.0  # the selected octave did not win on the measured evidence



@pytest.mark.parametrize("onset", [np.zeros(32), np.ones(32), np.array([0.0, np.nan])])
def test_no_rhythmic_variation_yields_no_estimate(monkeypatch, onset):
    monkeypatch.setattr(
        PyBridge.librosa.beat, "beat_track", lambda **kwargs: (120.0, np.array([2, 24]))
    )
    monkeypatch.setattr(PyBridge.librosa.onset, "onset_strength", lambda **kwargs: onset)
    assert PyBridge._select_bpm(np.zeros(1024), 22050) == (0.0, [], 0.0)

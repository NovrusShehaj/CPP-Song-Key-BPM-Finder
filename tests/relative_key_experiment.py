#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Measure relative-major tie-breakers for key detection.

This is a research harness, not part of the pytest suite. It renders
deterministic synthetic corpora, runs the production key estimator over each
one, and prints a before/after table so a claim about a tie-breaker can be
checked against fixtures instead of asserted in prose.

Run it with the project venv:

    .venv/bin/python tests/relative_key_experiment.py

The corpora answer three different questions:

``keyed``
    The K1-K3 fixtures from the main corpus. A tie-breaker that changes any of
    these has broken a case that already worked, so this column is a regression
    guard, not an accuracy measure.

``relative-pair``
    For every pitch class, a major progression (I-IV-V-I) and the relative
    minor progression (i-VI-III-VII-i) built from *the same pitch classes*.
    Krumhansl-Schmuckler sees nearly identical chroma for the two, so the only
    usable evidence is which chord is emphasised: the tonic opens and closes
    the loop and carries the bass. This is the case the roadmap item is about.

``inversions``
    Every major and minor triad in root position, first inversion (third in
    the bass) and second inversion (fifth in the bass), with the triad's own
    pitch classes unchanged. Truth is the triad's key by construction. A
    tie-breaker that assumes the bass is the tonic will pay for it here, which
    is exactly the cost the ``relative-pair`` column cannot show.

Nothing here is a claim about accuracy on real music. Every number is over
generated fixtures, and the report says so.
"""

from __future__ import annotations

import argparse
import sys
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import librosa  # noqa: E402

import PyBridge  # noqa: E402
from generate_fixture import write_named_fixture  # noqa: E402

SAMPLE_RATE = PyBridge.ANALYSIS_SAMPLE_RATE
HOP_LENGTH = PyBridge.HOP_LENGTH
KEY_NAMES = list(PyBridge.KEY_NAMES)

# Low-register chroma used by the bass tie-breaker. C2..C4 keeps the analysis
# under the melody register; it does not isolate a bass line on its own, which
# is one of the findings this harness exists to show.
BASS_FMIN_NOTE = "C2"
BASS_N_OCTAVES = 2

# Harmonic partials above the fundamental, in semitones, with relative gain.
# These are the real partial series (2f, 3f, 4f, 5f -> 12, 19, 24, 28 semitones),
# so a harmonic-folding variant has genuine overtones to fold. An earlier version
# of this harness used 0/7/16/19, which is wrong twice over: 16 semitones is not
# a partial, and 7 and 19 both land on the fifth.
PARTIALS: tuple[tuple[float, float], ...] = (
    (0.0, 1.0),  # fundamental
    (12.0, 0.5),  # 2f, octave
    (19.0, 0.3),  # 3f, octave + fifth
    (24.0, 0.15),  # 4f, two octaves
    (28.0, 0.08),  # 5f, two octaves + major third
)


@dataclass(frozen=True)
class Case:
    """One rendered fixture and the key a listener would name for it."""

    corpus: str
    truth: str
    chroma: np.ndarray
    bass_chroma: np.ndarray


def _hz(semitones_from_a4: float) -> float:
    return 440.0 * 2.0 ** (semitones_from_a4 / 12.0)


def relative_of(label: str) -> str:
    """The relative major/minor of a ``"<key> <mode>"`` label."""
    key, mode = label.rsplit(" ", 1)
    index = KEY_NAMES.index(key)
    if mode == "major":
        return f"{KEY_NAMES[(index + 9) % 12]} minor"
    return f"{KEY_NAMES[(index + 3) % 12]} major"


def _triad(root: int, mode: str) -> tuple[int, int, int]:
    third = root + (4 if mode == "major" else 3)
    return root % 12, third % 12, (root + 7) % 12


def _write_frames(path: Path, samples: np.ndarray) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(frames)
    return path


def _sine(freq: float, t: np.ndarray, gain: float) -> np.ndarray:
    return gain * np.sin(2.0 * np.pi * freq * t)


def render_progression(
    path: Path,
    progression: list[tuple[int, str, int]],
    *,
    bpm: float = 110.0,
    bars_per_chord: int = 1,
    repetitions: int = 2,
) -> Path:
    """Render one chord per bar: a triad, plus an explicit bass note on the root.

    ``progression`` holds ``(root, mode, bass)`` per chord, where ``bass`` is
    the pitch class the bass voice plays. The bass sits two octaves below the
    triad and is given the largest single gain so a bass tie-breaker has
    something real to find.

    The triad's upper voices are rendered with harmonics (see ``PARTIALS``), so
    a harmonic-folding tie-breaker has overtones to fold. The bass note is a
    pure sine at ``bass - 21`` semitones, i.e. A1..G#2, deliberately below the
    C2-C4 window ``chroma_features`` reads as "bass" — otherwise the bass chroma
    would mostly be a second copy of the triad and a bass variant would be
    measuring the renderer rather than the heuristic.
    """
    seconds_per_beat = 60.0 / bpm
    bar_seconds = 4.0 * seconds_per_beat
    chord_seconds = bar_seconds * bars_per_chord
    total_seconds = chord_seconds * len(progression) * repetitions
    beat_frames = int(SAMPLE_RATE * seconds_per_beat)

    t = np.arange(int(SAMPLE_RATE * total_seconds)) / SAMPLE_RATE
    chord_index = ((t / chord_seconds).astype(int)) % len(progression)

    value = np.zeros_like(t)
    for slot, (root, mode, bass) in enumerate(progression):
        mask = chord_index == slot
        if not mask.any():
            continue
        segment = np.zeros(int(mask.sum()))
        segment_t = t[mask]
        for pitch_class in _triad(root, mode):
            for offset, weight in PARTIALS:
                segment += _sine(_hz(pitch_class - 9 + offset), segment_t, 0.6 * weight)
        segment += _sine(_hz(bass - 21), segment_t, 1.4)
        value[mask] = segment

    value /= 3.0
    phase = (t % chord_seconds) / chord_seconds
    value *= 0.32 * (0.55 + 0.45 * np.cos(2.0 * np.pi * phase))
    beat_pos = np.arange(t.size) % beat_frames
    kick = np.clip(1.0 - beat_pos / max(int(0.03 * SAMPLE_RATE), 1), 0.0, 1.0)
    value += 0.10 * kick * np.sin(2.0 * np.pi * _hz(-30) * t)
    return _write_frames(path, value)


def render_triad(
    path: Path, root: int, mode: str, inversion: str, *, bpm: float = 120.0
) -> Path:
    """Render a sustained triad with a chosen note doubled in the bass.

    The triad's pitch classes never change between inversions, so a result that
    differs by inversion is bass evidence winning over harmony evidence. As in
    ``render_progression``, the upper voices carry harmonics and the bass note
    is a pure sine below the analysis window.
    """
    third, fifth = root + (4 if mode == "major" else 3), root + 7
    bass_offset = {"root": 0, "third": third - root, "fifth": fifth - root}[inversion]

    t = np.arange(int(SAMPLE_RATE * 12.0)) / SAMPLE_RATE
    value = _sine(_hz(root + bass_offset - 21), t, 1.2)
    for pitch_class in (root, third, fifth):
        for offset, weight in PARTIALS:
            value += _sine(_hz(pitch_class - 9 + offset), t, weight)
    value *= 0.32 * (0.55 + 0.45 * np.maximum(0.0, np.cos(2.0 * np.pi * (bpm / 60.0) * t)))
    beat_frames = int(SAMPLE_RATE * 60.0 / bpm)
    beat_pos = np.arange(t.size) % beat_frames
    decay = np.clip(1.0 - beat_pos / max(int(0.04 * SAMPLE_RATE), 1), 0.0, 1.0)
    value += 0.45 * decay * _sine(55.0, t, 1.0)
    return _write_frames(path, value)


def chroma_features(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Mean chroma and mean low-register chroma for one file.

    The same ``tuning`` estimate is applied to both CQTs. Passing it to only one
    would bias the bass variants on any audio that is not perfectly in tune.
    """
    y, sr = librosa.load(str(path), sr=SAMPLE_RATE, mono=True)
    tuning = float(librosa.estimate_tuning(y=y, sr=sr, n_fft=PyBridge.N_FFT))
    chroma = librosa.feature.chroma_cqt(
        y=y, sr=sr, hop_length=HOP_LENGTH, tuning=tuning
    )
    bass = librosa.feature.chroma_cqt(
        y=y,
        sr=sr,
        hop_length=HOP_LENGTH,
        tuning=tuning,
        fmin=librosa.note_to_hz(BASS_FMIN_NOTE),
        n_octaves=BASS_N_OCTAVES,
    )
    return np.mean(chroma, axis=1), np.mean(bass, axis=1)


def build_corpus(root_dir: Path) -> list[Case]:
    """Render every corpus and return its cases with cached chroma."""
    cases: list[Case] = []

    for name in ("K1", "K2", "K3"):
        truth = {"K1": "A minor", "K2": "G major", "K3": "C major"}[name]
        path = write_named_fixture(root_dir / "keyed" / f"{name}.wav", name)
        chroma, bass = chroma_features(path)
        cases.append(Case("keyed", truth, chroma, bass))

    for tonic in range(12):
        # Tonic-dominant loops: the tonic chord opens and closes the cycle, so it
        # is both the most frequent chord and the one the ear resolves to. This
        # is the easy case for a tonic-emphasis tie-breaker.
        major = [
            (tonic, "major", tonic),
            ((tonic + 5) % 12, "major", (tonic + 5) % 12),
            ((tonic + 7) % 12, "major", (tonic + 7) % 12),
            (tonic, "major", tonic),
        ]
        minor = [
            (tonic, "minor", tonic),
            ((tonic + 8) % 12, "major", (tonic + 8) % 12),
            ((tonic + 3) % 12, "major", (tonic + 3) % 12),
            ((tonic + 10) % 12, "major", (tonic + 10) % 12),
            (tonic, "minor", tonic),
        ]
        for mode, progression in (("major", major), ("minor", minor)):
            path = render_progression(
                root_dir / "relative" / f"{KEY_NAMES[tonic]}_{mode}.wav".replace("#", "s"),
                progression,
            )
            chroma, bass = chroma_features(path)
            cases.append(Case("relative-pair", f"{KEY_NAMES[tonic]} {mode}", chroma, bass))

    for tonic in range(12):
        # Axis loops: vi-IV-I-V in the major reading, i-VI-III-VII in the relative
        # minor reading. Same four chords, same pitch classes, and the tonic is
        # NOT the most frequent chord in either reading. This is the corpus that
        # can falsify a tonic-emphasis gate instead of confirming it.
        axis_major = [
            ((tonic + 9) % 12, "minor", (tonic + 9) % 12),
            ((tonic + 5) % 12, "major", (tonic + 5) % 12),
            (tonic, "major", tonic),
            ((tonic + 7) % 12, "major", (tonic + 7) % 12),
        ]
        axis_minor = [
            (tonic, "minor", tonic),
            ((tonic + 8) % 12, "major", (tonic + 8) % 12),
            ((tonic + 3) % 12, "major", (tonic + 3) % 12),
            ((tonic + 10) % 12, "major", (tonic + 10) % 12),
        ]
        for mode, progression in (("major", axis_major), ("minor", axis_minor)):
            path = render_progression(
                root_dir / "axis" / f"{KEY_NAMES[tonic]}_{mode}.wav".replace("#", "s"),
                progression,
            )
            chroma, bass = chroma_features(path)
            cases.append(Case("axis", f"{KEY_NAMES[tonic]} {mode}", chroma, bass))

    for tonic in range(12):
        for mode in ("major", "minor"):
            for inversion in ("root", "third", "fifth"):
                path = render_triad(
                    root_dir
                    / "inversions"
                    / f"{KEY_NAMES[tonic]}_{mode}_{inversion}.wav".replace("#", "s"),
                    tonic,
                    mode,
                    inversion,
                )
                chroma, bass = chroma_features(path)
                cases.append(Case("inversions", f"{KEY_NAMES[tonic]} {mode}", chroma, bass))

    return cases


def _ks(vector: np.ndarray) -> tuple[str, float, float, str]:
    return PyBridge._estimate_key(np.asarray(vector, dtype=float).reshape(-1, 1))


def baseline(case: Case) -> str:
    """The shipped estimator: KS correlation on mean chroma, nothing else."""
    return _ks(case.chroma)[0]


def bass_weighted(weight: float) -> Callable[[Case], str]:
    """Add ``weight`` times normalised low-register chroma before scoring.

    The idea: the tonic carries the bass more often than the mediant does, so a
    bass-heavy chroma should separate a relative pair. The measurement below is
    what decides whether that is true for these fixtures.
    """

    def run(case: Case) -> str:
        main = PyBridge._normalize(case.chroma)
        bass = PyBridge._normalize(case.bass_chroma)
        return _ks(main + weight * bass)[0]

    return run


def harmonic_weighted(case: Case) -> str:
    """Fold each pitch class's partials back onto its fundamental, then score.

    A tone at C also puts energy at G, E and Bb, which is what makes a bare triad
    look like a richer chord. Rolling the spectrum down before correlating is the
    standard way to undo that. The renderers synthesize real partials
    (``PARTIALS``), so this variant has something to fold.
    """
    folded = np.zeros(12, dtype=float)
    for offset, weight in PARTIALS:
        folded += weight * np.roll(PyBridge._normalize(case.chroma), -int(offset))
    return _ks(folded)[0]


def leading_tone_gate(case: Case) -> str:
    """Break a relative pair by looking for the raised seventh of the minor.

    Harmonic minor raises the seventh, so a minor key has energy a semitone
    below its tonic that its relative major does not. Only applied when the top
    two candidates are already a relative pair; otherwise the estimator's own
    ordering stands.
    """
    key, score, confidence, alternate = _ks(case.chroma)
    if relative_of(key) != alternate and relative_of(alternate) != key:
        return key
    minor = key if key.endswith("minor") else alternate
    major = key if key.endswith("major") else alternate
    chroma = PyBridge._normalize(case.chroma)
    minor_leading = chroma[(KEY_NAMES.index(minor.split()[0]) + 11) % 12]
    major_leading = chroma[(KEY_NAMES.index(major.split()[0]) + 11) % 12]
    if minor_leading > major_leading * 1.15:
        return minor
    if major_leading > minor_leading * 1.15:
        return major
    return key


def _triad_strength(label: str, chroma: np.ndarray) -> float:
    """Summed normalised chroma on a key's own tonic triad."""
    name, mode = label.rsplit(" ", 1)
    index = KEY_NAMES.index(name)
    third = index + (4 if mode == "major" else 3)
    return float(chroma[index] + chroma[third % 12] + chroma[(index + 7) % 12])


def tonic_triad_gate(case: Case, *, margin: float = 0.0) -> str:
    """Break a relative pair by which candidate's own tonic triad is stronger.

    Only fires when the top two candidates are a relative pair, so it can never
    move a result that was not already the ambiguous case. ``margin`` is the
    lead the runner-up needs before it displaces the winner; at 0.0 the gate is
    a strict comparison, and the sweep in the report shows how flat that is.
    """
    key, score, confidence, alternate = _ks(case.chroma)
    if relative_of(key) != alternate and relative_of(alternate) != key:
        return key
    chroma = PyBridge._normalize(case.chroma)
    if _triad_strength(alternate, chroma) > _triad_strength(key, chroma) + margin:
        return alternate
    return key


VARIANTS: list[tuple[str, Callable[[Case], str]]] = [
    ("baseline", baseline),
    ("bass x0.5", bass_weighted(0.5)),
    ("bass x1.0", bass_weighted(1.0)),
    ("bass x2.0", bass_weighted(2.0)),
    ("harmonic", harmonic_weighted),
    ("leading-tone", leading_tone_gate),
    ("tonic-triad", tonic_triad_gate),
    ("tonic-triad +0.01", lambda case: tonic_triad_gate(case, margin=0.01)),
    ("tonic-triad +0.02", lambda case: tonic_triad_gate(case, margin=0.02)),
    ("tonic-triad +0.05", lambda case: tonic_triad_gate(case, margin=0.05)),
]

CORPORA = ("keyed", "relative-pair", "axis", "inversions")


def score(predict: Callable[[Case], str], cases: list[Case]) -> tuple[int, int, int]:
    """Return ``(exact, relative_confusions, other_errors)``."""
    exact = relative = 0
    for case in cases:
        predicted = predict(case)
        if predicted == case.truth:
            exact += 1
        elif predicted == relative_of(case.truth):
            relative += 1
    return exact, relative, len(cases) - exact - relative


def format_report(cases: list[Case], *, markdown: bool = False) -> str:
    """Render the before/after table plus the baseline miss list."""
    if markdown:
        return _format_markdown(cases)

    lines = [
        "Relative-major disambiguation: measured on generated fixtures",
        "",
        "Each cell is exact / relative-confusion / other-error over the corpus.",
        "A tie-breaker that only moves errors from 'relative' to 'exact' is a win;",
        "one that also raises 'other' is trading one failure mode for another.",
        "",
    ]
    header = f"{'variant':<19}" + "".join(f"{name:>20}" for name in CORPORA)
    lines.append(header)
    lines.append("-" * len(header))
    for name, predict in VARIANTS:
        row = f"{name:<19}"
        for corpus in CORPORA:
            subset = [case for case in cases if case.corpus == corpus]
            exact, relative, other = score(predict, subset)
            row += f"{f'{exact}/{relative}/{other} of {len(subset)}':>20}"
        lines.append(row)
    lines.extend(_baseline_misses(cases))
    lines.append(
        "These are synthetic fixtures, not a labeled music corpus. No accuracy claim "
        "beyond these numbers is supported."
    )
    return "\n".join(lines)


def _baseline_misses(cases: list[Case]) -> list[str]:
    lines = ["", "Baseline misses, by corpus:"]
    for corpus in CORPORA:
        subset = [case for case in cases if case.corpus == corpus]
        misses = [case for case in subset if baseline(case) != case.truth]
        if not misses:
            lines.append(f"  {corpus}: none")
            continue
        lines.append(f"  {corpus}: {len(misses)} of {len(subset)}")
        for case in misses:
            predicted = baseline(case)
            kind = "relative" if predicted == relative_of(case.truth) else "other"
            lines.append(f"    {case.truth:<10} -> {predicted:<10} ({kind})")
    return lines


def _format_markdown(cases: list[Case]) -> str:
    """The table as it appears in docs/RELATIVE-KEY-RESEARCH.md."""
    header = "| Variant | " + " | ".join(CORPORA) + " |"
    rule = "|---|" + "---|" * len(CORPORA)
    lines = [header, rule]
    for name, predict in VARIANTS:
        cells = []
        for corpus in CORPORA:
            subset = [case for case in cases if case.corpus == corpus]
            exact, relative, other = score(predict, subset)
            cells.append(f"{exact}/{relative}/{other} of {len(subset)}")
        lines.append(f"| `{name}` | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=Path(__file__).resolve().parent / ".generated" / "relative-key",
        help="Where to write the generated fixtures.",
    )
    parser.add_argument(
        "--format",
        choices=("text", "markdown"),
        default="text",
        help="text prints the full report; markdown prints only the results table.",
    )
    args = parser.parse_args()

    cases = build_corpus(args.work_dir)
    print(format_report(cases, markdown=args.format == "markdown"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

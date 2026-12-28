"""Offline song preview data for the song browser."""

from __future__ import annotations

import contextlib
import json
import math
import sys
import zipfile
from dataclasses import asdict
from pathlib import Path

import numpy as np
import soundfile as sf

from amadeus import paths, system
from amadeus.audio import analysis, edits, halftime
from amadeus.director.rules import phrase_section

MAX_PEAKS = 16384
BLOCK_FRAMES = 65536


def waveform(source: Path, max_peaks: int = MAX_PEAKS) -> tuple[float, list[float]]:
    """Peak amplitude in evenly spaced bins; never load the whole recording into memory."""
    if max_peaks <= 0:
        raise ValueError("The waveform needs at least one bin.")
    with sf.SoundFile(source) as audio:
        frames, rate = len(audio), audio.samplerate
        if frames <= 0 or rate <= 0:
            raise ValueError("The audio file is empty or has an invalid sample rate.")
        count = min(max_peaks, frames)
        peaks = np.zeros(count, dtype=np.float32)
        offset = 0
        for chunk in audio.blocks(blocksize=BLOCK_FRAMES, dtype="float32", always_2d=True):
            samples = np.max(np.abs(chunk), axis=1)
            if not np.isfinite(samples).all():
                raise ValueError("The audio contains invalid samples.")
            indices = np.arange(offset, offset + len(samples), dtype=np.int64) * count // frames
            starts = np.r_[0, np.flatnonzero(np.diff(indices)) + 1]
            np.maximum.at(peaks, indices[starts], np.maximum.reduceat(samples, starts))
            offset += len(samples)
        if offset != frames:
            raise OSError("The audio changed or could not be read completely.")
        return frames / rate, np.clip(peaks, 0, 1).round(5).tolist()


def prepared_form(
    source: Path, original: Path, cache_dir: Path, *, saved: edits.LoadedEdits | None = None,
    use_saved: bool = False,
):
    npz, metadata = analysis.cache_paths(source, cache_dir)
    if not npz.is_file() or not metadata.is_file():
        return None
    a = analysis._load(npz, metadata)
    tempo = None
    if halftime.heard(a):
        tempo = "half"
        npz, metadata = analysis.cache_paths(source, cache_dir, tempo)
        if not npz.is_file() or not metadata.is_file():
            raise ValueError("The half-time analysis cache is missing. Prepare the song again.")
        a = analysis._load(npz, metadata)
    return analysis._finish(a, source, original, cache_dir, False, tempo, offline_preview=True,
                            saved_edits=saved, use_saved_edits=use_saved)


def section_rows(a) -> list[dict]:
    sections = []
    previous_section = None
    for index, phrase in enumerate(a.phrases):
        if not math.isfinite(phrase.start) or not math.isfinite(phrase.end) or phrase.start >= phrase.end:
            raise ValueError("The cached form contains invalid times.")
        previous_section = phrase_section(a, index, previous_section)
        sections.append({"start": phrase.start, "end": phrase.end,
                         "name": phrase.manual_section or phrase.part or previous_section,
                         "manual": bool(phrase.manual_section)})
    return sections


def preview(path: str | Path, cache_dir: Path = paths.CACHE) -> dict:
    original = Path(path)
    before = original.stat()
    source = analysis.readable_audio(original, cache_dir)
    duration, peaks = waveform(source)
    sections = []
    state, error, snapshot = "missing", None, None
    npz, metadata = analysis.cache_paths(source, cache_dir)
    if npz.is_file() and metadata.is_file():
        try:
            track = edits.identify(original)
            saved = edits.load(track)
            a = prepared_form(source, original, cache_dir, saved=saved, use_saved=True)
            if a is None:
                raise ValueError("The analysis cache disappeared. Prepare the song again.")
            if not math.isfinite(a.duration) or abs(a.duration - duration) > 0.1:
                raise ValueError("The cached analysis duration does not match the audio.")
            sections = section_rows(a)
            if edits.load(track) != saved:
                raise ValueError("Song sections changed while opening. Reopen the song and try again.")
            saved_snapshot = None if saved is None else {
                "scope": saved.scope,
                "edits": {"duration": saved.edits.duration, "sections": [asdict(s) for s in saved.edits.sections]},
            }
            snapshot = {"content": track.content, "location": track.location, "duration": a.duration,
                        "saved": saved_snapshot}
            state = "ready"
        except (OSError, ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile) as exc:
            state, error = "error", str(exc)
            sections = []
    after = original.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise OSError("The audio file changed while opening it.")
    return {"source": str(source.resolve()), "duration": duration, "peaks": peaks,
            "sections": sections, "form": state, "error": error, "snapshot": snapshot}


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Expected one audio file")
    system.lower_priority()
    with contextlib.redirect_stdout(sys.stderr):
        data = preview(sys.argv[1])
    json.dump(data, sys.stdout, ensure_ascii=False, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()

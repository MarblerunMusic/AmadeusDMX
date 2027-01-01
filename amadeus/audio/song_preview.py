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
from amadeus.audio import analysis, beatgrid_source, edits, halftime, special_moments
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
    a.path = str(source)
    if a.centroid is None or a.tempo_ramps is None:
        a = analysis.analyze(original, cache_dir, verbose=False, tempo=tempo, _refresh=True, cache_only=True)
    return analysis._finish(a, source, original, cache_dir, False, tempo, offline_preview=True,
                            saved_edits=saved, use_saved_edits=use_saved)


def section_rows(a, saved: edits.LoadedEdits | None = None) -> list[dict]:
    sections = []
    previous_section = None
    previous_edit = None
    for index, phrase in enumerate(a.phrases):
        if not math.isfinite(phrase.start) or not math.isfinite(phrase.end) or phrase.start >= phrase.end:
            raise ValueError("The cached form contains invalid times.")
        previous_section = phrase_section(a, index, previous_section)
        row = {"start": phrase.start, "end": phrase.end,
               "name": phrase.manual_section or phrase.part or previous_section,
               "manual": bool(phrase.manual_section)}
        edit_index = next((i for i, section in enumerate(saved.edits.sections)
                           if section.start <= phrase.start and phrase.end <= section.end), None) \
            if saved is not None and phrase.manual_section else None
        if edit_index is not None and edit_index == previous_edit and sections[-1]["end"] == phrase.start:
            sections[-1]["end"] = phrase.end
        else:
            sections.append(row)
        previous_edit = edit_index
    sections = [{**row, "start": max(0.0, row["start"]), "end": min(a.duration, row["end"])}
                for row in sections if row["end"] > 0 and row["start"] < a.duration]
    if sections:
        sections[0]["start"] = 0.0
        sections[-1]["end"] = a.duration
    labels = saved.edits.labels if saved is not None else ()
    result = []
    for row in sections:
        cuts = sorted({row["start"], row["end"],
                       *(t for label in labels for t in (label.start, label.end) if row["start"] < t < row["end"])})
        for start, end in zip(cuts, cuts[1:]):
            label = next((item.text for item in labels if item.start <= start and end <= item.end), None)
            result.append({**row, "start": start, "end": end, "label": label})
    return result


def beatgrid(a) -> tuple[list[float], list[int]]:
    beats = np.asarray(a.beats, dtype=float)
    if beats.ndim != 1 or not np.isfinite(beats).all() or np.any(np.diff(beats) <= 0):
        raise ValueError("The cached beatgrid contains invalid beat times.")
    downbeats = np.asarray(a.downbeats)
    if downbeats.dtype.kind == "f":
        if not np.isfinite(downbeats).all():
            raise ValueError("The cached beatgrid contains invalid bar times.")
        indices = np.searchsorted(beats, downbeats)
        if np.any(indices >= len(beats)) or np.any(np.abs(beats[indices] - downbeats) > 1e-6):
            raise ValueError("The cached bar times do not match its beats.")
    else:
        indices = downbeats
    if indices.ndim != 1 or (indices.dtype.kind not in "iu" and len(indices)):
        raise ValueError("The cached beatgrid contains invalid bar indices.")
    if np.any(indices < 0) or np.any(indices >= len(beats)) or np.any(np.diff(indices) <= 0):
        raise ValueError("The cached beatgrid contains invalid bar indices.")
    if len(indices):
        indices = np.arange(int(indices[0]) % 4, len(beats), 4, dtype=int)
    visible = (beats >= 0) & (beats <= a.duration)
    mapped = np.cumsum(visible) - 1
    return beats[visible].tolist(), mapped[indices[visible[indices]]].astype(int).tolist()


def preview(path: str | Path, cache_dir: Path = paths.CACHE) -> dict:
    original = Path(path)
    before = original.stat()
    source = analysis.readable_audio(original, cache_dir)
    duration, peaks = waveform(source)
    imported = beatgrid_source.find(original, duration)
    sections, automatic, beats, bars = [], [], [], []
    state, error, snapshot = "missing", None, None
    moments, moment_revision, moment_error = [], "", None
    track = None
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
            sections = section_rows(a, saved)
            beats, bars = beatgrid(a)
            if saved is not None and saved.edits.sections:
                plain = prepared_form(source, original, cache_dir, saved=None, use_saved=True)
                if plain is None:
                    raise ValueError("The analysis cache disappeared. Prepare the song again.")
                automatic = section_rows(plain)
            elif saved is not None and saved.edits.labels:
                automatic = section_rows(a)
            else:
                automatic = sections
            if edits.load(track) != saved:
                raise ValueError("Song sections changed while opening. Reopen the song and try again.")
            saved_snapshot = None if saved is None else {
                "scope": saved.scope,
                "edits": {"duration": saved.edits.duration, "sections": [asdict(s) for s in saved.edits.sections],
                          "labels": [asdict(label) for label in saved.edits.labels]},
            }
            snapshot = {"content": track.content, "location": track.location, "duration": a.duration,
                        "saved": saved_snapshot}
            state = "ready"
        except (OSError, ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile) as exc:
            state, error = "error", str(exc)
            sections, automatic, beats, bars = [], [], [], []
    if state == "ready" and track is not None:
        try:
            scope = "copy" if track.parent or saved is not None and saved.scope == "copy" else "shared"
            loaded, moment_revision = special_moments.load(track, duration, sections, scope=scope)
            moments = special_moments.as_data(loaded)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            moment_error = str(exc)
    if imported.grid is not None:
        grid_beats, grid_bars = imported.grid.times(duration)
        beats, bars = grid_beats.tolist(), grid_bars.tolist()
    after = original.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise OSError("The audio file changed while opening it.")
    return {"source": str(source.resolve()), "duration": duration, "peaks": peaks,
            "sections": sections, "automatic": automatic, "beats": beats, "bars": bars,
            "form": state, "error": error, "snapshot": snapshot, "grid_status": imported.status,
            "moments": moments, "moment_revision": moment_revision, "moment_error": moment_error}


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

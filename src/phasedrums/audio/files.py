"""Lecture des fichiers WAV (spec § 3.1) : un multipiste, ou plusieurs mono de même format."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf


class AudioFileError(Exception):
    """Fichier absent, illisible ou incohérent. Le message est destiné à l'utilisateur."""


@dataclass(frozen=True)
class Recording:
    fs: int
    tracks: np.ndarray  # (échantillons, canaux), float64
    names: list[str]  # un nom par canal : nom du fichier mono, ou « fichier:n »

    def channel(self, number: int) -> np.ndarray:
        """Canal numéroté à partir de 1."""
        if not 1 <= number <= self.tracks.shape[1]:
            raise AudioFileError(
                f"Canal {number} absent : l'enregistrement en compte {self.tracks.shape[1]}."
            )
        return self.tracks[:, number - 1]


def load_wavs(paths: list[Path | str]) -> Recording:
    paths = [Path(p) for p in paths]
    if not paths:
        raise AudioFileError("Aucun fichier audio indiqué.")
    loaded = [_read(p) for p in paths]

    if len(loaded) == 1:
        data, fs = loaded[0]
        stem = paths[0].stem
        return Recording(fs, data, [f"{stem}:{i}" for i in range(1, data.shape[1] + 1)])

    fs = loaded[0][1]
    length = loaded[0][0].shape[0]
    for path, (data, rate) in zip(paths, loaded, strict=True):
        if data.shape[1] != 1:
            raise AudioFileError(
                f"{path.name} : {data.shape[1]} canaux. Avec plusieurs "
                "fichiers, chacun doit être mono."
            )
        if rate != fs:
            raise AudioFileError(
                f"{path.name} : fréquence {rate} Hz, différente de {fs} Hz ({paths[0].name})."
            )
        if data.shape[0] != length:
            raise AudioFileError(
                f"{path.name} : durée de {data.shape[0]} échantillons, "
                f"différente de {length} ({paths[0].name})."
            )
    tracks = np.concatenate([data for data, _ in loaded], axis=1)
    return Recording(fs, tracks, [p.stem for p in paths])


def _read(path: Path) -> tuple[np.ndarray, int]:
    try:
        data, fs = sf.read(path, dtype="float64", always_2d=True)
    except (sf.LibsndfileError, OSError, RuntimeError) as exc:
        raise AudioFileError(f"Lecture impossible de {path.name} : {exc}") from None
    return data, int(fs)

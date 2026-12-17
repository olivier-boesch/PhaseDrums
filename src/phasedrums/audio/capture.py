"""Capture multicanal via sounddevice (PortAudio), ASIO compris sous Windows (spec § 3.2).

`sounddevice` n'est importé qu'au moment de capturer : la lecture de fichiers et les
tests n'exigent pas PortAudio. ASIO doit être activé AVANT cet import (doc sounddevice).
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

os.environ.setdefault("SD_ENABLE_ASIO", "1")

SUPPORTED_RATES = (48_000, 96_000)
MIN_DURATION_S = 1.0
MAX_DURATION_S = 60.0
BLOCKSIZE = 1024
STALL_MARGIN_S = 5.0  # au-delà de durée + marge sans données : périphérique muet


class AudioCaptureError(Exception):
    """Erreur de périphérique ou de paramètre. Le message est destiné à l'utilisateur."""


@dataclass(frozen=True)
class InputDevice:
    index: int
    name: str
    hostapi: str
    max_inputs: int

    @property
    def is_asio(self) -> bool:
        return "ASIO" in self.hostapi.upper()


@dataclass(frozen=True)
class CaptureResult:
    fs: int
    data: np.ndarray  # (échantillons, canaux demandés), float32
    channels: list[int]  # numéros des canaux capturés, à partir de 1
    overflows: int  # blocs perdus signalés par le pilote


def _sounddevice():
    try:
        import sounddevice as sd
    except OSError as exc:  # bibliothèque PortAudio absente
        raise AudioCaptureError(f"PortAudio introuvable : {exc}") from None
    except ImportError:
        raise AudioCaptureError("Le module sounddevice n'est pas installé.") from None
    except Exception as exc:  # PortAudioError : Pa_Initialize échoue dès l'import
        raise AudioCaptureError(
            f"PortAudio n'a pas pu démarrer (pilote ou serveur audio indisponible) : {exc}"
        ) from None
    return sd


def list_input_devices() -> list[InputDevice]:
    sd = _sounddevice()
    hostapis = sd.query_hostapis()
    return [
        InputDevice(i, d["name"], hostapis[d["hostapi"]]["name"], int(d["max_input_channels"]))
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0
    ]


def asio_available() -> bool:
    return any(d.is_asio for d in list_input_devices())


def record(
    device: int,
    channels: Sequence[int],
    fs: int = 48_000,
    duration_s: float = 8.0,
    progress: Callable[[int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> CaptureResult:
    """Capture `duration_s` secondes des canaux `channels` (numérotés à partir de 1).

    Le flux est ouvert sur max(channels) entrées et seuls les canaux demandés sont gardés :
    toutes les voies partagent le même flux, donc la même horloge.
    """
    channels = list(channels)
    _check_parameters(channels, fs, duration_s)
    sd = _sounddevice()
    devices = sd.query_devices()
    if not 0 <= device < len(devices):
        raise AudioCaptureError(f"Périphérique n° {device} inconnu.")
    available = int(devices[device]["max_input_channels"])
    if max(channels) > available:
        raise AudioCaptureError(
            f"Canal {max(channels)} demandé, le périphérique "
            f"« {devices[device]['name']} » n'a que {available} entrées."
        )

    total = int(round(fs * duration_s))
    buffer = np.zeros((total, len(channels)), dtype=np.float32)
    columns = [c - 1 for c in channels]
    state = {"pos": 0, "overflows": 0}
    full = threading.Event()

    def callback(indata, frames, _time, status):
        if status and status.input_overflow:
            state["overflows"] += 1
        pos = state["pos"]
        n = min(frames, total - pos)
        if n > 0:
            buffer[pos : pos + n] = indata[:n, columns]
            state["pos"] = pos + n
        if state["pos"] >= total:
            full.set()

    deadline = time.monotonic() + duration_s + STALL_MARGIN_S
    try:
        with sd.InputStream(
            device=device,
            channels=max(channels),
            samplerate=fs,
            dtype="float32",
            blocksize=BLOCKSIZE,
            callback=callback,
        ):
            while not full.is_set():
                if should_stop is not None and should_stop():
                    raise AudioCaptureError("Capture interrompue.")
                if time.monotonic() > deadline:
                    raise AudioCaptureError(
                        "Le périphérique ne fournit pas de données "
                        "(pilote occupé ou horloge absente ?)."
                    )
                if progress is not None:
                    progress(100 * state["pos"] // total)
                sd.sleep(50)
    except sd.PortAudioError as exc:
        raise AudioCaptureError(f"Erreur du pilote audio : {exc}") from None
    if progress is not None:
        progress(100)
    return CaptureResult(fs, buffer, channels, state["overflows"])


def _check_parameters(channels: list[int], fs: int, duration_s: float) -> None:
    if fs not in SUPPORTED_RATES:
        raise AudioCaptureError(
            f"Fréquence {fs} Hz non prise en charge "
            f"({' ou '.join(str(r) for r in SUPPORTED_RATES)} Hz)."
        )
    if not MIN_DURATION_S <= duration_s <= MAX_DURATION_S:
        raise AudioCaptureError(
            f"Durée de {duration_s:g} s hors de la plage {MIN_DURATION_S:g}–{MAX_DURATION_S:g} s."
        )
    if not channels:
        raise AudioCaptureError("Aucun canal à capturer.")
    if len(set(channels)) != len(channels) or min(channels) < 1:
        raise AudioCaptureError(f"Liste de canaux invalide : {channels}.")

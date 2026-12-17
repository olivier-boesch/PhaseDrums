"""Travail hors du fil de l'interface (spec § 6) : chargement ou capture, puis analyse.

L'interface ne gèle jamais : tout ce qui touche au disque, au pilote audio ou au calcul
tourne dans un QThread. Les erreurs remontent en texte clair, jamais en trace Python.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QObject, QThread, Signal, Slot

from ..analysis.align import AnalysisParams
from ..analysis.kit import KitError, KitResult, analyse_kit
from ..audio.capture import AudioCaptureError, record
from ..audio.files import AudioFileError, load_wavs
from ..roles import OVERHEAD_ROLES
from ..storage import Assignment, StorageError

log = logging.getLogger(__name__)
USER_ERRORS = (AudioFileError, AudioCaptureError, StorageError, KitError, ValueError)


@dataclass(frozen=True)
class MeasureRequest:
    assignment: Assignment
    params: AnalysisParams
    files: tuple[str, ...] = ()  # source fichiers si non vide
    device: int | None = None  # sinon, périphérique de capture
    fs: int = 48_000
    duration_s: float = 8.0


@dataclass(frozen=True)
class MeasureOutcome:
    fs: int
    tracks: dict[str, np.ndarray]  # rôle → piste, pour l'affichage
    kit: KitResult
    overflows: int


class MeasureWorker(QObject):
    progress = Signal(int)
    finished = Signal(object)  # MeasureOutcome
    failed = Signal(str)

    def __init__(self, request: MeasureRequest) -> None:
        super().__init__()
        self._request = request
        self._stop = threading.Event()

    def request_stop(self) -> None:
        self._stop.set()

    @Slot()
    def run(self) -> None:
        try:
            outcome = self._measure()
        except USER_ERRORS as exc:
            self.failed.emit(str(exc))
            return
        except Exception as exc:  # garde-fou : jamais de trace brute à l'écran
            log.exception("Erreur inattendue pendant la mesure")
            self.failed.emit(f"Erreur inattendue : {exc}. Détails dans le journal.")
            return
        self.finished.emit(outcome)

    def _measure(self) -> MeasureOutcome:
        req = self._request
        voices = [v for v in req.assignment.voices if v.enabled]
        if not voices:
            raise ValueError("Aucune voie active dans l'affectation.")
        overflows = 0
        if req.files:
            rec = load_wavs(list(req.files))
            fs = rec.fs
            tracks = {v.role: rec.channel(v.channel) for v in voices}
            self.progress.emit(50)
        else:
            if req.device is None:
                raise ValueError("Aucun périphérique audio choisi.")
            cap = record(
                req.device,
                [v.channel for v in voices],
                req.fs,
                req.duration_s,
                progress=self.progress.emit,
                should_stop=self._stop.is_set,
            )
            fs, overflows = cap.fs, cap.overflows
            tracks = {v.role: cap.data[:, i].astype(float) for i, v in enumerate(voices)}
        roles = [v.role for v in voices if v.role not in OVERHEAD_ROLES]
        kit = analyse_kit(
            tracks, fs, reference=req.assignment.reference, roles=roles, params=req.params
        )
        self.progress.emit(100)
        return MeasureOutcome(fs, tracks, kit, overflows)


def start_in_thread(worker: MeasureWorker, parent: QObject) -> QThread:
    """Lance `worker.run` dans un nouveau QThread, nettoyé automatiquement à la fin."""
    thread = QThread(parent)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    thread.start()
    return thread

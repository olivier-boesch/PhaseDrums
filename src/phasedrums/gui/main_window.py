"""Fenêtre principale (spec § 6) : source, affectation des voies, mesure, résultats.

Cette version couvre le diagnostic. La zone console est présente mais désactivée :
le pilotage des tables de mixage viendra dans une phase ultérieure.
"""

from __future__ import annotations

import logging
import math
import sys
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..analysis.align import (
    MAX_WINDOW_MS,
    REFERENCE_MODES,
    AnalysisParams,
    Status,
    TrackResult,
    simulate_alignment,
)
from ..audio.files import AudioFileError, load_wavs
from ..roles import ROLE_LABELS, role_label
from ..storage import (
    Assignment,
    StorageError,
    Voice,
    check_assignment,
    load_assignment,
    save_assignment,
    setup_logging,
)
from .workers import MeasureOutcome, MeasureRequest, MeasureWorker, start_in_thread

log = logging.getLogger(__name__)

COL_ROLE, COL_CHANNEL, COL_CONSOLE, COL_ENABLED = range(4)  # tableau d'affectation
DEFAULT_ROWS = [("oh_g", 1), ("oh_d", 2), ("sn", 3), ("kick", 4), ("tom1", 5)]
REFERENCE_TEXT = {"somme": "Somme OH G + OH D", "oh_g": "OH G seul", "oh_d": "OH D seul"}
RESULT_COLUMNS = [
    "Voie",
    "Retard (ms)",
    "Éch.",
    "cm",
    "Écart-type (ms)",
    "Polarité",
    "État",
    "Frappes",
    "Remarque",
]
STATUS_COLORS = {Status.STABLE: "#2e7d32", Status.UNSTABLE: "#ef6c00"}
STATUS_COLOR_OTHER = "#c62828"
VALIDITY_NOTE = (
    "Toutes les voies doivent passer par la même horloge et le même chemin de "
    "conversion, et être prélevées AVANT le retard de la console. "
    "L'outil ne peut pas le vérifier.\n"
    "Pendant la balance : une seule frappe à la fois, chaque fût frappé seul."
)
VIEW_BEFORE_MS = 5.0  # vue initiale des courbes autour de la première frappe
VIEW_AFTER_MS = 40.0
THREAD_STOP_WAIT_MS = 7_000


class MainWindow(QMainWindow):
    measure_done = Signal()  # émis après affichage d'un résultat ou d'une erreur

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PhaseDrums — recalage des micros de batterie")
        self._files: list[str] = []
        self._outcome: MeasureOutcome | None = None
        self._thread = None
        self._worker: MeasureWorker | None = None
        self._pending_error: str | None = None

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self._build_source_zone())
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_assignment_zone())
        splitter.addWidget(self._build_measure_zone())
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, stretch=3)
        layout.addWidget(self._build_results_zone(), stretch=2)
        self.setCentralWidget(central)
        self.set_assignment_rows(DEFAULT_ROWS)
        self.resize(1300, 900)

    # --- zone 1 : source et console -----------------------------------------

    def _build_source_zone(self) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)

        source = QGroupBox("Source audio")
        grid = QGridLayout(source)
        self.files_radio = QRadioButton("Fichiers")
        self.device_radio = QRadioButton("Périphérique (ASIO)")
        self.files_radio.setChecked(True)
        group = QButtonGroup(self)
        group.addButton(self.files_radio)
        group.addButton(self.device_radio)
        self.files_edit = QLineEdit()
        self.files_edit.setReadOnly(True)
        self.files_edit.setPlaceholderText("Un WAV multipiste ou plusieurs WAV mono")
        choose = QPushButton("Choisir…")
        choose.clicked.connect(self._choose_files)
        self.device_combo = QComboBox()
        refresh = QPushButton("Actualiser")
        refresh.clicked.connect(self._refresh_devices)
        self.fs_combo = QComboBox()
        self.fs_combo.addItem("48 000 Hz", 48_000)
        self.fs_combo.addItem("96 000 Hz", 96_000)
        self.duration_spin = QDoubleSpinBox()
        self.duration_spin.setRange(1.0, 60.0)
        self.duration_spin.setValue(8.0)
        self.duration_spin.setSuffix(" s")
        self.tracks_label = QLabel("")
        grid.addWidget(self.files_radio, 0, 0)
        grid.addWidget(self.files_edit, 0, 1, 1, 3)
        grid.addWidget(choose, 0, 4)
        grid.addWidget(self.device_radio, 1, 0)
        grid.addWidget(self.device_combo, 1, 1)
        grid.addWidget(refresh, 1, 2)
        grid.addWidget(self.fs_combo, 1, 3)
        grid.addWidget(self.duration_spin, 1, 4)
        grid.addWidget(self.tracks_label, 2, 0, 1, 5)
        row.addWidget(source, stretch=3)

        self.console_group = QGroupBox("Console")
        cl = QVBoxLayout(self.console_group)
        cl.addWidget(
            QLabel(
                "Pilotage des tables de mixage : phase suivante.\n"
                "Les retards mesurés sont à reporter à la main."
            )
        )
        self.console_group.setEnabled(False)
        row.addWidget(self.console_group, stretch=1)
        return box

    def _choose_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Fichiers WAV", "", "WAV (*.wav *.WAV)")
        if paths:
            self.set_files(paths)

    def set_files(self, paths: list[str]) -> None:
        """Choisit les fichiers source.

        Si ce sont des WAV mono nommés par rôle (sn.wav…), remplit l'affectation.
        """
        try:
            rec = load_wavs(paths)
        except AudioFileError as exc:
            self.show_error(str(exc))
            return
        self._files = list(paths)
        self.files_radio.setChecked(True)
        self.files_edit.setText("; ".join(Path(p).name for p in paths))
        self.tracks_label.setText(
            f"{rec.fs} Hz, {rec.tracks.shape[0] / rec.fs:.1f} s — canaux : "
            + ", ".join(f"{i} = {n}" for i, n in enumerate(rec.names, start=1))
        )
        if len(paths) > 1 and all(n in ROLE_LABELS for n in rec.names):
            self.set_assignment_rows([(n, i) for i, n in enumerate(rec.names, start=1)])

    def _refresh_devices(self) -> None:
        from ..audio.capture import AudioCaptureError, list_input_devices

        self.device_combo.clear()
        try:
            devices = list_input_devices()
        except AudioCaptureError as exc:
            self.show_error(str(exc))
            return
        for d in devices:
            self.device_combo.addItem(f"{d.name} [{d.hostapi}] — {d.max_inputs} entrées", d.index)
        if sys.platform == "win32" and not any(d.is_asio for d in devices):
            self.show_error(
                "Aucun périphérique ASIO détecté. Vérifier l'installation du pilote "
                "et la prise en charge d'ASIO par sounddevice."
            )

    # --- zone 2 : affectation des voies ---------------------------------------

    def _build_assignment_zone(self) -> QWidget:
        box = QGroupBox("Affectation des voies")
        v = QVBoxLayout(box)
        self.assign_table = QTableWidget(0, 4)
        self.assign_table.setHorizontalHeaderLabels(
            ["Rôle", "Canal audio", "Voie console", "Actif"]
        )
        self.assign_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.assign_table.verticalHeader().setVisible(False)
        v.addWidget(self.assign_table)

        buttons = QHBoxLayout()
        for text, slot in (
            ("Ajouter", self._add_row),
            ("Supprimer", self._remove_row),
            ("Charger…", self._load_assignment),
            ("Enregistrer…", self._save_assignment),
        ):
            b = QPushButton(text)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        v.addLayout(buttons)

        ref_row = QHBoxLayout()
        ref_row.addWidget(QLabel("Référence :"))
        self.reference_combo = QComboBox()
        for mode in REFERENCE_MODES:
            self.reference_combo.addItem(REFERENCE_TEXT[mode], mode)
        ref_row.addWidget(self.reference_combo)
        v.addLayout(ref_row)
        return box

    def set_assignment_rows(self, rows: list[tuple[str, int]] | list[Voice]) -> None:
        self.assign_table.setRowCount(0)
        for row in rows:
            voice = row if isinstance(row, Voice) else Voice(row[0], row[1])
            self._append_row(voice)

    def _append_row(self, voice: Voice) -> None:
        r = self.assign_table.rowCount()
        self.assign_table.insertRow(r)
        roles = QComboBox()
        for key, label in ROLE_LABELS.items():
            roles.addItem(label, key)
        if roles.findData(voice.role) < 0:  # rôle libre venu d'un fichier JSON
            roles.addItem(voice.role, voice.role)
        roles.setCurrentIndex(roles.findData(voice.role))
        channel = QSpinBox()
        channel.setRange(1, 128)
        channel.setValue(voice.channel)
        console = QSpinBox()  # 0 affiché « — » : pas de voie console associée
        console.setRange(0, 288)
        console.setSpecialValueText("—")
        console.setValue(voice.console or 0)
        enabled = QTableWidgetItem()
        enabled.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        enabled.setCheckState(Qt.Checked if voice.enabled else Qt.Unchecked)
        self.assign_table.setCellWidget(r, COL_ROLE, roles)
        self.assign_table.setCellWidget(r, COL_CHANNEL, channel)
        self.assign_table.setCellWidget(r, COL_CONSOLE, console)
        self.assign_table.setItem(r, COL_ENABLED, enabled)

    def _add_row(self) -> None:
        used = {
            self.assign_table.cellWidget(r, COL_CHANNEL).value()
            for r in range(self.assign_table.rowCount())
        }
        next_channel = next(c for c in range(1, 129) if c not in used)
        self._append_row(Voice("tom1", next_channel))

    def _remove_row(self) -> None:
        r = self.assign_table.currentRow()
        if r >= 0:
            self.assign_table.removeRow(r)

    def current_assignment(self) -> Assignment:
        """Affectation saisie, validée par les mêmes règles qu'un fichier (StorageError)."""
        voices = []
        table = self.assign_table
        for r in range(table.rowCount()):
            console = table.cellWidget(r, COL_CONSOLE).value()
            voices.append(
                Voice(
                    role=table.cellWidget(r, COL_ROLE).currentData(),
                    channel=table.cellWidget(r, COL_CHANNEL).value(),
                    console=console or None,
                    enabled=table.item(r, COL_ENABLED).checkState() == Qt.Checked,
                )
            )
        assignment = Assignment(self.reference_combo.currentData(), tuple(voices))
        check_assignment(assignment)
        return assignment

    def _load_assignment(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Charger l'affectation", "", "JSON (*.json)")
        if not path:
            return
        try:
            assignment = load_assignment(path)
        except StorageError as exc:
            self.show_error(str(exc))
            return
        self.set_assignment_rows(list(assignment.voices))
        self.reference_combo.setCurrentIndex(self.reference_combo.findData(assignment.reference))

    def _save_assignment(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer l'affectation", "", "JSON (*.json)"
        )
        if not path:
            return
        try:
            save_assignment(path, self.current_assignment())
        except StorageError as exc:
            self.show_error(str(exc))

    # --- zone 3 : mesure --------------------------------------------------------

    def _build_measure_zone(self) -> QWidget:
        box = QGroupBox("Mesure")
        v = QVBoxLayout(box)
        opts = QHBoxLayout()
        self.measure_button = QPushButton("Mesurer")
        self.measure_button.clicked.connect(self.start_measure)
        defaults = AnalysisParams()
        self.phat_check = QCheckBox("GCC-PHAT")
        self.phat_check.setChecked(defaults.phat)
        self.window_spin = QDoubleSpinBox()
        self.window_spin.setRange(defaults.min_window_ms, MAX_WINDOW_MS)
        self.window_spin.setValue(defaults.window_ms)
        self.window_spin.setSuffix(" ms")
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(-60.0, -1.0)
        self.threshold_spin.setValue(-20.0)
        self.threshold_spin.setSuffix(" dB")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        opts.addWidget(self.measure_button)
        opts.addWidget(self.phat_check)
        opts.addWidget(QLabel("Fenêtre"))
        opts.addWidget(self.window_spin)
        opts.addWidget(QLabel("Seuil"))
        opts.addWidget(self.threshold_spin)
        opts.addWidget(self.progress_bar, stretch=1)
        v.addLayout(opts)

        pg.setConfigOptions(antialias=False)
        self.before_plot = self._make_plot("Avant recalage")
        self.after_plot = self._make_plot("Après recalage simulé")
        self.after_plot.setXLink(self.before_plot)
        self.corr_plot = self._make_plot("Corrélation (une frappe)")
        self.corr_plot.setLabel("bottom", "décalage", units="ms")
        for plot in (self.before_plot, self.after_plot, self.corr_plot):
            v.addWidget(plot, stretch=1)
        return box

    @staticmethod
    def _make_plot(title: str) -> pg.PlotWidget:
        plot = pg.PlotWidget(title=title)
        plot.setLabel("bottom", "temps", units="ms")
        plot.addLegend(offset=(5, 5))
        plot.showGrid(x=True, y=True, alpha=0.2)
        return plot

    def start_measure(self) -> None:
        if self._thread is not None:
            return
        try:
            request = self._build_request()
        except (StorageError, ValueError) as exc:
            self.show_error(str(exc))
            return
        self.measure_button.setEnabled(False)
        self.progress_bar.setValue(0)
        self._worker = MeasureWorker(request)
        self._worker.progress.connect(self.progress_bar.setValue)
        self._worker.finished.connect(self._on_measured)
        self._worker.failed.connect(self._on_failed)
        self._pending_error = None
        self._thread = start_in_thread(self._worker, self)
        # La mesure n'est finie que lorsque le thread a fini : détruire un QThread
        # encore actif (fenêtre fermée juste après) provoque un arrêt fatal de Qt.
        self._thread.finished.connect(self._on_thread_finished)

    def _build_request(self) -> MeasureRequest:
        params = AnalysisParams(
            window_ms=self.window_spin.value(),
            threshold_db=self.threshold_spin.value(),
            phat=self.phat_check.isChecked(),
        )
        assignment = self.current_assignment()
        if self.files_radio.isChecked():
            if not self._files:
                raise ValueError("Choisir d'abord les fichiers audio.")
            return MeasureRequest(assignment, params, files=tuple(self._files))
        if self.device_combo.currentData() is None:
            raise ValueError("Choisir un périphérique (bouton Actualiser).")
        return MeasureRequest(
            assignment,
            params,
            device=self.device_combo.currentData(),
            fs=self.fs_combo.currentData(),
            duration_s=self.duration_spin.value(),
        )

    def _on_failed(self, message: str) -> None:
        # Affiché une fois le thread terminé : une boîte modale ouverte ici
        # retarderait la fin de la mesure.
        self._pending_error = message

    def _on_measured(self, outcome: MeasureOutcome) -> None:
        self._outcome = outcome
        self._fill_results(outcome)
        if self.results_table.rowCount():
            self.results_table.selectRow(0)

    def _on_thread_finished(self) -> None:
        self._thread = None
        self._worker = None
        self.measure_button.setEnabled(True)
        error, self._pending_error = self._pending_error, None
        if error is not None:
            self.show_error(error)
        self.measure_done.emit()

    # --- zone 4 : résultats -------------------------------------------------

    def _build_results_zone(self) -> QWidget:
        box = QGroupBox("Résultats")
        v = QVBoxLayout(box)
        self.results_table = QTableWidget(0, len(RESULT_COLUMNS))
        self.results_table.setHorizontalHeaderLabels(RESULT_COLUMNS)
        self.results_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.results_table.horizontalHeader().setStretchLastSection(True)
        self.results_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.results_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.results_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.results_table.itemSelectionChanged.connect(self._show_selected_track)
        v.addWidget(self.results_table)
        self.notes_label = QLabel(VALIDITY_NOTE)
        self.notes_label.setWordWrap(True)
        v.addWidget(self.notes_label)
        return box

    def _fill_results(self, outcome: MeasureOutcome) -> None:
        table = self.results_table
        table.setRowCount(0)
        for role, r in outcome.kit.results.items():
            row = table.rowCount()
            table.insertRow(row)
            for col, text in enumerate(_result_cells(role, r)):
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, role)
                if col > 0 and col < 5:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                table.setItem(row, col, item)
            color = STATUS_COLORS.get(r.status, STATUS_COLOR_OTHER)
            table.item(row, 6).setForeground(QColor(color))

        notes = [VALIDITY_NOTE]
        if outcome.kit.oh_warning:
            notes.append(f"Overheads : {outcome.kit.oh_warning}")
        elif not math.isnan(outcome.kit.oh_spread_ms):
            notes.append(f"Overheads : écart OH G / OH D {outcome.kit.oh_spread_ms:.3f} ms.")
        if outcome.overflows:
            notes.append(
                f"Attention : {outcome.overflows} bloc(s) audio perdu(s) pendant la capture."
            )
        self.notes_label.setText("\n".join(notes))

    def _show_selected_track(self) -> None:
        items = self.results_table.selectedItems()
        if not items or self._outcome is None:
            return
        role = items[0].data(Qt.UserRole)
        outcome = self._outcome
        result = outcome.kit.results[role]
        ref = outcome.kit.reference_signal
        close = outcome.tracks[role]
        t_ms = np.arange(len(ref)) / outcome.fs * 1e3
        label = role_label(role)

        for plot, track in (
            (self.before_plot, close),
            (self.after_plot, simulate_alignment(close, result)),
        ):
            plot.clear()
            _add_curve(plot, t_ms, _normalized(ref), "#1565c0", "Référence")
            _add_curve(plot, t_ms, _normalized(track), "#ef6c00", label)
        if result.strikes:
            first_ms = result.strikes[0].onset / outcome.fs * 1e3
            self.before_plot.setXRange(
                first_ms - VIEW_BEFORE_MS, first_ms + VIEW_AFTER_MS, padding=0
            )

        self.corr_plot.clear()
        if result.example_corr is not None:
            self.corr_plot.plot(
                result.example_lags_ms, result.example_corr, pen=pg.mkPen("#6a1b9a"), name=label
            )
            if not math.isnan(result.delay_samples):
                self.corr_plot.addItem(
                    pg.InfiniteLine(result.delay_ms, angle=90, pen=pg.mkPen("#c62828", width=2))
                )

    # --- divers -------------------------------------------------------------

    def show_error(self, message: str) -> None:
        log.warning("Message affiché : %s", message)
        QMessageBox.warning(self, "PhaseDrums", message)

    def closeEvent(self, event) -> None:  # noqa: N802 (nom imposé par Qt)
        if self._thread is not None:
            self._worker.request_stop()
            self._thread.quit()
            if not self._thread.wait(THREAD_STOP_WAIT_MS):
                # Jamais détruire un thread actif : on refuse la fermeture.
                event.ignore()
                self.show_error("Mesure en cours : fermeture impossible pour l'instant.")
                return
        super().closeEvent(event)


def _result_cells(role: str, r: TrackResult) -> list[str]:
    if math.isnan(r.delay_samples):
        numbers = ["—"] * 4
    else:
        numbers = [
            f"{r.delay_ms:.3f}",
            f"{r.delay_samples:.1f}",
            f"{r.distance_cm:.1f}",
            f"{r.std_ms:.3f}",
        ]
    polarity = {True: "inversée", False: "normale", None: "?"}[r.inverted]
    return [
        role_label(role),
        *numbers,
        polarity,
        r.status.value,
        f"{r.n_valid}/{len(r.strikes)}",
        r.message,
    ]


def _add_curve(plot: pg.PlotWidget, x: np.ndarray, y: np.ndarray, color: str, name: str) -> None:
    """Courbe longue, sous-échantillonnée à l'affichage et limitée à la zone visible.

    La courbe est ajoutée vide, puis reçoit options et données : avec pyqtgraph 0.14,
    passer `clipToView` et les données à la création échoue (la courbe cherche sa vue
    avant d'être rattachée à son ViewBox).
    """
    curve = plot.plot(pen=pg.mkPen(color), name=name)
    curve.setDownsampling(auto=True, method="peak")
    curve.setClipToView(True)
    curve.setData(x, y)


def _normalized(x: np.ndarray) -> np.ndarray:
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    return x / peak if peak > 0 else x


def run() -> int:
    setup_logging()
    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow()
    window.show()
    log.info("Interface démarrée (version %s)", __version__)
    return app.exec()

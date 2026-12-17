"""Test de fumée de l'interface, sans écran (QT_QPA_PLATFORM=offscreen), sans pytest-qt."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
import soundfile as sf

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QThread, QTimer
from PySide6.QtWidgets import QApplication

from phasedrums.gui.main_window import MainWindow
from synth import FS, make_session


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _kit_file(tmp_path):
    oh, sn = make_session("snare", delay_ms=3.0, seed=1)
    path = tmp_path / "kit.wav"
    sf.write(path, np.stack([oh, oh, sn], axis=1) / 4, FS, subtype="FLOAT")
    return path


def _wait(signal, timeout_ms=20_000):
    loop = QEventLoop()
    signal.connect(loop.quit)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()


def test_measure_from_file_fills_results_and_plots(app, tmp_path):
    win = MainWindow()
    win.set_files([str(_kit_file(tmp_path))])
    win.set_assignment_rows([("oh_g", 1), ("oh_d", 2), ("sn", 3)])
    win.start_measure()
    assert not win.measure_button.isEnabled()  # pas de double lancement
    _wait(win.measure_done)

    assert win.measure_button.isEnabled()
    assert win.results_table.rowCount() == 1
    assert win.results_table.item(0, 0).text() == "Caisse claire"
    assert win.results_table.item(0, 1).text() == "3.000"
    assert "stable" in win.results_table.item(0, 6).text()
    win.results_table.selectRow(0)
    assert len(win.before_plot.listDataItems()) == 2
    assert len(win.after_plot.listDataItems()) == 2
    assert len(win.corr_plot.listDataItems()) == 1
    win.close()


def test_invalid_assignment_shows_error_without_starting(app, tmp_path):
    win = MainWindow()
    win.set_files([str(_kit_file(tmp_path))])
    win.set_assignment_rows([("oh_g", 1), ("oh_d", 1), ("sn", 3)])
    errors = []
    win.show_error = errors.append
    win.start_measure()
    assert errors and "double" in errors[0]
    assert win.measure_button.isEnabled()
    win.close()


def test_console_zone_is_present_but_disabled(app):
    win = MainWindow()
    assert not win.console_group.isEnabled()
    win.close()


def test_console_channel_survives_the_assignment_table(app):
    from phasedrums.storage import Voice

    win = MainWindow()
    win.set_assignment_rows(
        [Voice("oh_g", 1), Voice("sn", 3, console=5), Voice("kick", 4, enabled=False)]
    )
    voices = win.current_assignment().voices
    assert voices[1].console == 5
    assert voices[0].console is None
    assert voices[2].enabled is False
    win.close()


def test_gui_defaults_follow_analysis_decisions(app):
    win = MainWindow()
    assert win.phat_check.isChecked()
    assert win.window_spin.minimum() == 20.0
    assert "une seule frappe à la fois" in win.notes_label.text()
    win.close()


def test_no_worker_thread_still_runs_when_measure_is_done(app, tmp_path):
    # Régression CI (Linux, Python 3.14) : measure_done était émis alors que le QThread
    # tournait encore ; la fenêtre détruite juste après le détruisait actif → arrêt
    # fatal de Qt. On relève l'état du thread au moment exact de l'émission.
    win = MainWindow()
    win.set_files([str(_kit_file(tmp_path))])
    win.set_assignment_rows([("oh_g", 1), ("oh_d", 2), ("sn", 3)])
    running_at_done = []
    win.measure_done.connect(
        lambda: running_at_done.append(any(t.isRunning() for t in win.findChildren(QThread)))
    )
    win.start_measure()
    _wait(win.measure_done)
    assert running_at_done == [False]
    win.close()


def test_startup_is_logged_once_the_window_is_shown(app):
    # Sert au test de fumée de l'exécutable en CI : sans console, la ligne de
    # journal est la seule preuve que l'interface a démarré.
    from phasedrums.gui.main_window import run
    from phasedrums.storage import app_dir

    QTimer.singleShot(0, app.quit)
    assert run() == 0
    log = (app_dir() / "phasedrums.log").read_text(encoding="utf-8")
    assert "Interface démarrée" in log

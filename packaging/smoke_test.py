"""Tests de fumée des exécutables construits par PyInstaller.

    python packaging/smoke_test.py DOSSIER_DIST [--tag vX.Y.Z]

Vérifie, sur les exécutables eux-mêmes (pas sur le code source) :
1. la version (et sa concordance avec le tag de release, si donné) ;
2. une analyse réelle d'un WAV synthétique (numpy, scipy, soundfile embarqués) ;
3. le chargement de PortAudio (DLL ASIO sous Windows, via SD_ENABLE_ASIO) ;
4. le démarrage de l'interface, prouvé par sa ligne de journal (pas de console).
Code de sortie 1 au premier échec.
"""

from __future__ import annotations

import argparse
import locale
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from phasedrums import __version__  # noqa: E402  (après l'ajout au chemin)

GUI_START_TIMEOUT_S = 90
COMMAND_TIMEOUT_S = 120
SUFFIX = ".exe" if sys.platform == "win32" else ""
# Vers un tuyau, l'exécutable écrit dans l'encodage local (cp1252 sous Windows), pas en UTF-8.
CHILD_ENCODING = locale.getencoding()


class SmokeFailure(Exception):
    """Échec d'un test de fumée ; le message est montré tel quel."""


def main() -> int:
    # UTF-8 pour le journal de la CI ; tampon par ligne pour garder l'ordre des messages.
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dist", type=Path)
    parser.add_argument("--tag", help="tag de release, ex. v0.1.0")
    args = parser.parse_args()

    cli = args.dist / f"phasedrums-cli{SUFFIX}"
    gui = args.dist / f"PhaseDrums{SUFFIX}"
    for exe in (cli, gui):
        if not exe.is_file():
            return fail(f"exécutable absent : {exe}")
        print(f"{exe.name} : {exe.stat().st_size / 1e6:.0f} Mo")

    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "PHASEDRUMS_HOME": str(Path(tmp) / "home")}
        checks = (
            lambda: check_version(cli, env, args.tag),
            lambda: check_analysis(cli, env, Path(tmp)),
            lambda: check_audio_backend(cli, env),
            lambda: check_gui_starts(gui, env, Path(env["PHASEDRUMS_HOME"])),
        )
        for check in checks:
            try:
                error = check()
            except SmokeFailure as exc:
                error = str(exc)
            if error:
                return fail(error)
    print("Tests de fumée : tout est vert.")
    return 0


def run(command: list[str], env: dict) -> subprocess.CompletedProcess:
    result = subprocess.run(
        command, env=env, capture_output=True, text=True, encoding=CHILD_ENCODING,
        errors="replace", timeout=COMMAND_TIMEOUT_S,
    )  # fmt: skip
    if "Traceback" in result.stderr:  # une erreur ne montre jamais de trace Python
        raise SmokeFailure(f"trace Python ({' '.join(command[1:])}) :\n{result.stderr}")
    return result


def check_version(cli: Path, env: dict, tag: str | None) -> str | None:
    out = run([str(cli), "--version"], env).stdout.strip()
    if out != f"phasedrums {__version__}":
        return f"--version : {out!r}, attendu 'phasedrums {__version__}'"
    if tag is not None and tag != f"v{__version__}":
        return f"le tag {tag} ne correspond pas à la version {__version__} du paquet"
    print(f"OK version : {out}")
    return None


def check_analysis(cli: Path, env: dict, tmp: Path) -> str | None:
    import numpy as np
    import soundfile as sf

    from synth import FS, make_session

    ref, close = make_session("snare", delay_ms=3.0, seed=1)
    wav = tmp / "kit.wav"
    sf.write(wav, np.stack([ref, ref, close], axis=1) / 4, FS, subtype="FLOAT")
    result = run([str(cli), "analyse", str(wav), "--canaux", "oh_g=1,oh_d=2,sn=3"], env)
    if result.returncode != 0 or "3.000" not in result.stdout or "stable" not in result.stdout:
        return f"analyse :\n{result.stdout}\n{result.stderr}"
    print("OK analyse : 3.000 ms, stable")
    return None


def check_audio_backend(cli: Path, env: dict) -> str | None:
    result = run([str(cli), "peripheriques"], {**env, "SD_ENABLE_ASIO": "1"})
    if result.returncode != 0:
        return f"peripheriques (PortAudio) :\n{result.stdout}\n{result.stderr}"
    print(f"OK PortAudio chargé ({len(result.stdout.splitlines())} entrée(s) listée(s))")
    return None


def check_gui_starts(gui: Path, env: dict, home: Path) -> str | None:
    log = home / "phasedrums.log"
    output = home.parent / "interface-sortie.txt"  # jamais un tuyau : un enfant orphelin
    with output.open("w", encoding="utf-8") as out:  # le garderait ouvert
        process = subprocess.Popen(
            [str(gui)], env={**env, "QT_QPA_PLATFORM": "offscreen"},
            stdout=out, stderr=subprocess.STDOUT,
        )  # fmt: skip
        try:
            error = wait_for_startup(process, log)
        finally:
            stop(process)
    if error:
        return f"{error}\n{output.read_text(encoding=CHILD_ENCODING, errors='replace')}"
    print("OK interface démarrée")
    return None


def wait_for_startup(process: subprocess.Popen, log: Path) -> str | None:
    deadline = time.monotonic() + GUI_START_TIMEOUT_S
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return f"l'interface s'est arrêtée au démarrage (code {process.returncode})"
        if log.is_file() and "Interface démarrée" in log.read_text(encoding="utf-8"):
            return None
        time.sleep(1)
    return f"l'interface n'a pas démarré en {GUI_START_TIMEOUT_S} s"


def stop(process: subprocess.Popen) -> None:
    """Arrête le lanceur PyInstaller (mode « un fichier ») ET l'application, son enfant.

    Sous Linux, le lanceur transmet SIGTERM à l'enfant ; SIGKILL le laisserait orphelin.
    Sous Windows, terminate() ne tue que le lanceur : on tue l'arbre entier.
    """
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
    else:
        process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def fail(message: str) -> int:
    print(f"ÉCHEC : {message}", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())

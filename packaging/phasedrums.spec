# Fichier de construction PyInstaller : deux exécutables autonomes (un fichier
# chacun) à partir du même code et des mêmes dépendances.
#   PhaseDrums      interface graphique, sans console
#   phasedrums-cli  ligne de commande (analyse, peripheriques, capture, --version)
# Lancement : pyinstaller --noconfirm --clean packaging/phasedrums.spec
# Les hooks de PyInstaller embarquent PortAudio (sounddevice, DLL ASIO comprise
# sous Windows), libsndfile (soundfile), Qt (PySide6), numpy et scipy.
import os

analysis = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    excludes=["tkinter", "matplotlib", "IPython", "PyQt5", "PyQt6", "PySide2"],
)
pyz = PYZ(analysis.pure)


def executable(name, console):
    return EXE(
        pyz,
        analysis.scripts,
        analysis.binaries,
        analysis.datas,
        [],
        name=name,
        console=console,
        upx=False,  # UPX déclenche des faux positifs d'antivirus sous Windows
    )


gui = executable("PhaseDrums", console=False)
cli = executable("phasedrums-cli", console=True)

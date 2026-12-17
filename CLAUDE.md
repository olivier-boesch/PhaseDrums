# PhaseDrums

Mesure du décalage et de la polarité des micros de batterie par rapport aux overheads ;
les retards seront ensuite envoyés à la console. Spec : [docs/spec-recalage-batterie.md](docs/spec-recalage-batterie.md).
État, décisions et constats : [README.md](README.md).

## Conventions

- Priorités du code : **fiabilité, puis lisibilité, puis performance**.
- Tests d'abord (TDD) : voir le test échouer avant d'écrire le code.
- Commits : auteur = l'utilisateur, **aucune mention de Claude** (ni Co-Authored-By, ni signature).
- Textes pour l'utilisateur (messages, interface, docs) en français ; identifiants du code en anglais.
- Aucune dépendance d'exécution hors de la spec (§ 2) sans justification écrite dans le README.
- La spec est le document de référence de l'utilisateur : ne pas la modifier sans demander.
- `analysis/` ne dépend ni de Qt ni du réseau.
- Erreurs montrées à l'utilisateur : texte clair, jamais de trace Python.

## Commandes

```sh
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pre-commit install                 # une fois par clone
.venv/bin/python -m pytest                   # tests (Qt sans écran : QT_QPA_PLATFORM=offscreen)
.venv/bin/pre-commit run --all-files         # lint et formatage
.venv/bin/python -m phasedrums               # interface graphique
.venv/bin/python -m phasedrums analyse kit.wav --canaux oh_g=1,oh_d=2,sn=3
gh run list --limit 3                        # état de la CI
.venv/bin/pyinstaller --noconfirm --clean packaging/phasedrums.spec   # exécutables (extra build)
.venv/bin/python packaging/smoke_test.py dist                         # leurs tests de fumée
```

## Pièges (une ligne chacun ; le détail est à l'endroit indiqué)

- Signe du retard : positif = la référence reçoit la frappe après le micro rapproché → README, « Convention de signe ».
- Corrélation simple biaisée sur la grosse caisse (faux « stable ») : GCC-PHAT par défaut → README, Constats 1.
- QThread : une mesure n'est finie qu'au signal `finished` du thread ; détruire un thread actif tue Qt → `gui/main_window.py`, `_on_thread_finished`.
- PySide : un slot remplacé après la création de la classe (monkeypatch, sous-classe en test) peut s'exécuter dans le thread principal → tester l'état réel, pas un remplaçant.
- pyqtgraph 0.14 : `clipToView` à la création d'une courbe plante ; ajouter la courbe vide puis `setData` → `gui/main_window.py`, `_add_curve`.
- `sounddevice` s'importe tard, après `SD_ENABLE_ASIO=1` ; les tests utilisent un faux module → `audio/capture.py`, `tests/test_capture.py`.
- Les tests n'écrivent jamais dans `~/.phasedrums` : `PHASEDRUMS_HOME` pointe vers un dossier temporaire → `tests/conftest.py`.
- ruff-format reformate les blocs Python des fichiers Markdown : la spec est exclue des hooks → `.pre-commit-config.yaml`.
- PyInstaller onefile : l'appli est un enfant du lanceur ; Linux : SIGKILL l'orpheline (terminate d'abord), Windows : terminate ne tue que le lanceur (taskkill /T) → `packaging/smoke_test.py`.
- Exécutable Windows : vers un tuyau, sa sortie est en cp1252, pas en UTF-8 ; et sans serveur audio, sounddevice échoue dès l'import → `packaging/smoke_test.py`, `audio/capture.py`.
- Version : seule source `phasedrums/__init__.py` ; un tag `vX.Y.Z` différent fait échouer la CI → README, « Exécutables ».
- Shell zsh : une variable non citée n'est pas découpée en mots ; passer des listes de fichiers par `xargs`.

# PhaseDrums — premier draft (partie diagnostic)

Mesure du décalage temporel et de la polarité des micros de batterie par rapport aux
overheads. Le logiciel ne traite pas le son. Spécification : [docs/spec-recalage-batterie.md](docs/spec-recalage-batterie.md).

Ce draft couvre **le diagnostic** : source audio (fichiers, capture), mesure, affichage.
L'écriture des retards sur une table de mixage (§ 5) viendra plus tard. Dans l'interface,
la zone Console est présente mais désactivée, et les valeurs se reportent à la main.

## Installation

```sh
python -m venv .venv
.venv/bin/pip install -e ".[dev]"        # Windows : .venv\Scripts\pip ...
```

Python ≥ 3.11. Les dépendances sont celles de la spec (§ 2), sans ajout.

**ASIO sous Windows.** `phasedrums.audio.capture` pose `SD_ENABLE_ASIO=1` avant d'importer
`sounddevice`. Pour vérifier que le XR18 ou DVS est bien vu en ASIO, lancer
`python -m phasedrums peripheriques`. Ce point n'a **pas** encore été testé : le
développement s'est fait sous Linux.

## Utilisation

```sh
python -m phasedrums                                    # interface graphique
python -m phasedrums analyse kit.wav --canaux oh_g=1,oh_d=2,sn=3,kick=4 --voies sn,kick
python -m phasedrums analyse oh_g.wav oh_d.wav sn.wav kick.wav --ref oh
python -m phasedrums analyse kit.wav --affectation affectation.json --direct
python -m phasedrums peripheriques
python -m phasedrums capture --peripherique 3 --canaux oh_g=1,oh_d=2,sn=3 --sortie prise.wav
```

- `--ref` : `oh` (somme mono des OH, par défaut), `oh_g` ou `oh_d`.
- Rôles : `oh_g`, `oh_d`, `sn`, `kick`, `hh`, `tom1` à `tom4`, ou tout identifiant en minuscules.
- Plusieurs WAV mono nommés par rôle (`sn.wav`…) n'ont pas besoin de `--canaux`.
- Options d'analyse : `--direct` (corrélation simple au lieu de GCC-PHAT), `--fenetre MS`
  (de 20 à 50 ms), `--seuil DB`.
- **Pendant la balance : une seule frappe à la fois**, chaque fût frappé seul (voir Décisions).

Fichier d'affectation (validé strictement : champs exacts, types, rôles et canaux uniques) :

```json
{"version": 1, "reference": "somme",
 "voies": [{"role": "oh_g", "canal": 1, "console": null, "actif": true},
           {"role": "sn",   "canal": 3, "console": 5,    "actif": true}]}
```

Le journal est écrit dans `~/.phasedrums/phasedrums.log`, avec rotation à 1 Mo.

## Structure

| Module | Rôle |
|---|---|
| `analysis/onsets.py` | Détection des frappes : seuil relatif à la crête, temps mort. |
| `analysis/xcorr.py` | Corrélation, GCC-PHAT, pic et interpolation parabolique. |
| `analysis/align.py` | Mesure par frappe, médiane, stabilité, quantification, f₁, aperçu « après ». |
| `analysis/kit.py` | Référence OH, toutes les voies, contrôle d'équidistance des OH. |
| `audio/files.py`, `audio/capture.py` | WAV ; capture PortAudio/ASIO (import paresseux). |
| `storage.py`, `roles.py` | Affectation JSON, journal ; rôles et libellés. |
| `gui/` | Fenêtre principale ; mesure dans un `QThread`. |

`analysis` ne dépend ni de Qt ni du réseau.

**Convention de signe.** Un retard positif signifie que la référence reçoit la frappe
*après* le micro rapproché. C'est le retard à appliquer au micro rapproché. Un retard
négatif est signalé comme non applicable (§ 4.4).

Écarts assumés par rapport à la spec :
- GCC-PHAT est la méthode par défaut, et la fenêtre va de 20 à 50 ms (voir Décisions).
- La détection exige 20 ms sous le seuil avant un nouveau dépassement. Sans cela, la queue
  d'une grosse caisse, qui oscille autour du seuil, redéclencherait après le temps mort.
- La fenêtre par défaut est un Tukey α = 0,1. L'attaque, placée à 2 ms, reste ainsi dans le
  plateau de la fenêtre. Avec Hann, elle serait atténuée d'environ 90 %.
- Une frappe est rejetée si le maximum global de corrélation sort de ±15 ms.

## Tests

```sh
.venv/bin/python -m pytest
```

Tous les tests doivent passer, sauf deux échecs attendus (`xfail`, voir ci-dessous).
- **Analyse** : critères du § 10 sur signaux synthétiques à graine fixe (caisse claire et
  grosse caisse avec clic de batte, retard fractionnaire par déphasage, RT60 0,8 s).
  Le bruit « −20 dB » est pris sous le RMS de toute la piste, silences compris. C'est la
  lecture la plus clémente du critère : environ −41 dB sous la crête et −29 dB sous le RMS
  d'une frappe.
- **Stockage, fichiers et ligne de commande** : comportement normal et erreurs claires,
  sans trace Python.
- **Capture** : faux module `sounddevice` (sélection des canaux, blocs perdus, paramètres).
- **Interface** : test de fumée sans écran (`offscreen`) : mesure complète, tableau, courbes.

**Non testé** : ASIO et matériel réel. L'interface n'est testée qu'en fumée ; les
exécutables, par les tests de fumée décrits dans « Exécutables ».

## Développement

```sh
.venv/bin/pip install -e ".[dev]"
.venv/bin/pre-commit install          # une fois par clone
```

- **pre-commit**, à chaque commit : lint et formatage avec ruff (lignes de 100 caractères,
  règles E, W, F, I, B, UP, cible Python 3.11), espaces en fin de ligne, fins de fichier,
  YAML et TOML valides, aucun fichier de plus de 1 Mo (pas de WAV dans le dépôt).
  Pour tout vérifier à la main : `.venv/bin/pre-commit run --all-files`.
- **CI GitHub Actions** ([.github/workflows/ci.yml](.github/workflows/ci.yml)), à chaque push
  et pull request : les mêmes hooks, puis les tests sous Linux et Windows, avec Python 3.11
  et 3.14, interface sans écran.

Dépendances de développement (extra `dev`, jamais embarquées dans l'exécutable) : `pytest`
pour les tests, `pre-commit` pour les hooks. Ruff n'est pas une dépendance du projet :
pre-commit l'installe dans son propre environnement, à la version figée dans
[.pre-commit-config.yaml](.pre-commit-config.yaml).

## Exécutables

La CI fabrique deux exécutables autonomes (PyInstaller, un seul fichier) pour Windows et
Linux, une fois le lint et les tests verts :
- `PhaseDrums` : l'interface, sans console (sous Windows) ;
- `phasedrums-cli` : la ligne de commande (`analyse`, `peripheriques`, `capture`).

Chaque exécutable passe ensuite des tests de fumée
([packaging/smoke_test.py](packaging/smoke_test.py)) : `--version`, analyse d'un WAV
synthétique (3,000 ms, stable), liste des périphériques avec ASIO activé, démarrage de
l'interface sans écran. Les fichiers sont publiés comme artefacts du run GitHub Actions
(30 jours), nommés `PhaseDrums-<version>-<windows|linux>`.

**Publier une version** : mettre `__version__` à jour dans
[src/phasedrums/\_\_init\_\_.py](src/phasedrums/__init__.py) (seule source de la version),
committer, puis pousser un tag de la même version :

```sh
git tag v0.1.0 && git push origin v0.1.0
```

La CI refuse un tag qui ne correspond pas à `__version__`, puis crée la release GitHub avec
les quatre exécutables.

Construire en local (dans `dist/`) :

```sh
.venv/bin/pip install -e ".[build]"
.venv/bin/pyinstaller --noconfirm --clean packaging/phasedrums.spec
.venv/bin/python packaging/smoke_test.py dist
```

Dépendance de fabrication (extra `build`, jamais embarquée) : `pyinstaller`, demandée par la
spec (§ 2), à version figée pour des builds reproductibles. Sous Linux, PyInstaller
embarque la bibliothèque PortAudio du système de build : la CI installe `libportaudio2`
avant la fabrication. Les exécutables ne sont pas signés : Windows SmartScreen peut avertir
au premier lancement.

## Décisions du 16/12/2026

1. **GCC-PHAT par défaut.** La corrélation simple reste disponible (`--direct`, ou la case à
   décocher dans l'interface), mais elle donne des mesures fausses sur la grosse caisse
   (constat 1 ci-dessous).
2. **Fenêtre minimale = retard maximal recherché + 5 ms**, soit 20 ms avec la borne de 15 ms.
   La plage passe de 5–50 ms à 20–50 ms ; une valeur hors plage est refusée.
3. **Une seule frappe à la fois pendant la balance.** C'est une consigne, rappelée dans le
   rapport et dans l'interface. Les frappes simultanées ne sont pas détectées par le
   logiciel (constat 2).

## Constats sur la spec

### Analyse

1. **Biais du fenêtrage « aux mêmes indices » en corrélation simple, sur la grosse caisse.**
   La fenêtre coupe la référence (retardée) plus tôt dans la frappe que la piste
   rapprochée. Sur un signal riche en graves, le pic est tiré vers 0 :

   | Grosse caisse, retard réel 3,000 ms | Mesure | État |
   |---|---|---|
   | Tukey 20 ms | 2,56 ms | instable (σ = 0,053, juste au-dessus de 0,05) |
   | **Hann 20 ms** | **2,35 ms** | **stable**, donc faux et présenté comme fiable |
   | GCC-PHAT, Tukey 20 ms | 3,000 ms | stable |

   L'écart-type ne détecte pas un biais. Les deux tests concernés sont marqués
   `xfail(strict=True)`.

   Fréquence du cas « stable mais faux » (erreur > 0,05 ms), sur 20 graines, avec Tukey 20 ms :

   | Grosse caisse | Corrélation simple | GCC-PHAT (défaut) |
   |---|---|---|
   | 3 ms, signal propre | **6 / 20** | 0 / 20 (20 stables) |
   | 6 ms, signal propre | **4 / 20** | 0 / 20 (20 stables) |
   | 3 ms, réverbération + bruit | 1 / 20 | 0 / 20 (12 stables, 8 instables) |
   | 6 ms, réverbération + bruit | 0 / 20 | 0 / 20 (12 stables, 8 instables) |

   Sur la caisse claire, aucun cas faux, quelle que soit la méthode. → Décision 1.

2. **Frappes simultanées.** Une caisse claire frappée à moins d'environ 12 ms d'une grosse
   caisse est présente dans les OH et fausse la mesure de la grosse caisse. En corrélation
   simple, on obtient 1,69 à 1,80 ms au lieu de 2,00 ms. Avec PHAT, l'erreur est plus forte
   (−0,6 ms ou 10 ms). La médiane et l'écart-type font alors passer la voie en
   « instable » : sans danger, mais sans résultat. → Décision 3 : une seule frappe à la
   fois.

3. **Fenêtre de 5 ms inutilisable dès 3 ms de retard**, même sur caisse claire : la frappe
   retardée sort de la fenêtre. La mesure est marquée « instable » (donc sans danger), mais
   la plage 5–50 ms de la spec était trompeuse. → Décision 2.

4. **Piste explorée, non retenue : variante « gabarit ».** On fenêtre seulement le micro
   rapproché et on le cherche dans une référence élargie de ±15 ms. Elle supprime le biais
   en corrélation simple. Mais, sur grosse caisse avec réverbération, elle accroche un lobe
   de la queue (12,9 ms, polarité inversée, et σ faible). Combinée à GCC-PHAT, elle est
   juste partout, fenêtre de 5 ms comprise. C'est une évolution possible de la spec.

### Consoles (pour la phase de pilotage)

| Console | Ce que disent les sources lues | Conséquence |
|---|---|---|
| Yamaha CL / QL / TF (RCP) | **Aucun paramètre de retard ni de phase d'entrée** dans les fichiers de paramètres du module Companion | L'adresse « probable » de la spec reste à relever en phase 0 |
| Yamaha Rivage (RCP) | `MIXER:Current/InCh/Delay/Time` : entier 0–1 000 000, échelle 1000 (µs) ; `.../Delay/On` ; `MIXER:Current/InCh/Phase` 0/1 | Piloter le Rivage en RCP plutôt qu'en OSC |
| Yamaha Rivage (OSC V1.0.2) | UDP 49900, `/yosc:req/set/MIXER:Current/InCh/Delay/Time/<ch>/1`, **uniquement des `set`** | Pas de relecture possible, ce qui est contraire au § 5.1 |
| Yamaha DM3 (OSC) | Spec introuvable (liens 404) | — |
| X32 / M32 | `/ch/NN/delay/time` en flottant 0–1, linéaire de 0,3 à 500 ms au pas de 0,1 ms ; `/ch/NN/delay/on` ; `/ch/NN/preamp/invert` ; requête sans argument = lecture | Pas de 0,1 ms (premier creux ≥ 10 kHz) ; minimum 0,3 ms, au-dessous il faut couper le retard |
| Wing | Doc officielle non lisible (connexion requise) | — |
| A&H Qu (V1.9) | Retard d'entrée de 0 à 85 ms sur 65 valeurs, soit **≈ 1,3 ms par pas** ; aucune lecture paramètre par paramètre (dump d'état complet uniquement) | Pas trop grossier (premier creux vers 750 Hz) et relecture difficile : relève du mode Manuel |

Sources : module Companion `bitfocus/companion-module-yamaha-rcp` (schémas CLQL, TF, DM3,
DM7, Rivage), *RIVAGE PM OSC Specifications V1.0.2*, *Unofficial X32/M32 OSC Remote
Protocol* (P.-G. Maillot), *Qu MIDI Protocol V1.9* et *Qu-5/6/7 MIDI Protocol Iss2*.

## Reste à faire

- **Phase 0 (matériel)** : ASIO avec le XR18 et DVS ; adresse et échelle RCP sur CL3.
- **Pilotes de console** (§ 5) : à faire. Ordre proposé : Manuel, puis RCP, puis le reste.
- `quantize`, `comb_f1` et `residual_color` sont écrits et testés, mais pas encore branchés.
  Aucun pilote de console n'est écrit. La colonne « Voie console » de l'affectation est saisie
  et enregistrée, sans aucun accès réseau.
- **Interface** : colonnes « valeur quantifiée », résidu et f₁ (elles dépendent du pilote) ;
  boutons Appliquer, Annuler, A/B ; mode simulation ; sauvegardes horodatées.
- **Exécutables** : à essayer sur le PC de régie (ASIO, XR18, DVS).

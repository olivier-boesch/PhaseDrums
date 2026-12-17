# Spécification — Outil de recalage temporel des micros de batterie

Nom de travail : **DrumAlign**
Version de la spec : 0.1 (16/12/2026)
Destinataire : Claude Code (implémentation)

---

## 1. Objet

Mesurer le décalage temporel et la polarité entre les micros d'une batterie (référence : overheads), puis **envoyer les retards calculés à la console** par son protocole de pilotage réseau.

Le logiciel **ne traite pas le son**. Il capture, mesure, calcule, et pilote. Le retard est appliqué par la console.

Usage visé : live, pendant la balance, où le temps est court.

### Hors périmètre
- Traitement audio en temps réel, retard appliqué par le logiciel.
- Recalage en studio (Reaper le fait déjà, plus précisément).
- Alignement de systèmes de diffusion (Smaart et équivalents).

---

## 2. Contraintes techniques

| Élément | Choix | Raison |
|---|---|---|
| OS cible | Windows 10/11 | Pilotes ASIO (XR18, Dante Virtual Soundcard) |
| Portabilité | Code portable Linux/macOS, non testé en v1 | Pas de dépendance Windows en dur hors audio |
| Langage | Python ≥ 3.11 | |
| Audio | `sounddevice` (PortAudio) avec ASIO, `soundfile` | Même code pour tous les pilotes |
| Calcul | `numpy`, `scipy.signal` | |
| Interface | `PySide6-Essentials` + `pyqtgraph` | Courbes superposées et zoom fluides |
| OSC | `python-osc` | `pyOSC` n'est plus maintenu |
| RCP Yamaha, MIDI TCP A&H | `socket` de la bibliothèque standard | Protocoles simples, pas de dépendance |
| Tests | `pytest` | |
| Distribution | PyInstaller (exécutable ~100 Mo accepté) | |

**À vérifier dès le départ** : activation d'ASIO dans `sounddevice` sous Windows (variable d'environnement `SD_ENABLE_ASIO=1` avant l'import, selon la doc de `sounddevice`). Si cela échoue, le signaler, ne pas contourner par une autre bibliothèque sans accord.

Aucune autre dépendance sans justification écrite dans le README.

---

## 3. Sources audio

1. **Fichiers** : un WAV multipiste ou plusieurs WAV mono de même durée et même fréquence d'échantillonnage. Mode de développement et de test. Obligatoire en v1.
2. **Capture ASIO** : n'importe quel périphérique ASIO. Cas prévus :
   - Behringer XR18 en USB (18 entrées) ;
   - Yamaha CL3 via Dante Virtual Soundcard (jusqu'à 64 canaux).

Paramètres de capture : 48 kHz par défaut (96 kHz accepté), durée réglable (défaut 8 s), choix des canaux.

**Condition de validité** : toutes les voies mesurées doivent passer par la même horloge et le même chemin de conversion. L'outil l'affiche en avertissement, il ne peut pas le vérifier.

**Point de prélèvement** : la mesure doit se faire sur des signaux **avant** le retard de la console (patch direct des préamplis, sortie directe pré-retard). Sinon un retard déjà réglé fausse la mesure. Avant chaque mesure, l'outil propose de remettre à 0 les retards des voies concernées (si le pilote console le permet).

---

## 4. Mesure

### 4.1 Principe
Corrélation croisée entre la piste de référence et chaque piste à recaler, sur des fenêtres courtes centrées sur les attaques.

### 4.2 Algorithme
1. **Détection des frappes** sur la piste du micro rapproché à recaler (caisse claire, grosse caisse, tom) : premier dépassement d'un seuil relatif au crête (défaut −20 dB sous le maximum de la piste), avec un temps mort de 150 ms entre deux détections.
2. **Fenêtrage** : pour chaque frappe, fenêtre de 20 ms (réglable 5–50 ms) commençant 2 ms avant l'attaque, prise **aux mêmes indices** dans la référence et dans la piste. Fenêtre de Hann ou Tukey. But : exclure la réverbération de la pièce.
3. **Corrélation** : `scipy.signal.correlate` en mode `full`, méthode `fft`. Option **GCC-PHAT** (pondération par la phase) activable, plus robuste en salle réverbérante.
4. **Pic** : indice du maximum de |corrélation|. Le **signe** de la corrélation au pic donne la polarité (négatif = inversée).
5. **Sous-échantillon** : interpolation parabolique sur les trois points autour du pic.
6. **Agrégation** : médiane sur toutes les frappes valides (minimum 4). Écart-type affiché. Si l'écart-type dépasse 0,05 ms ou si les polarités ne sont pas unanimes : résultat marqué **instable**, pas d'envoi automatique.
7. **Bornes** : recherche limitée à ±15 ms (≈ 5 m). Au-delà, résultat rejeté.

### 4.3 Conversion

$$

\tau = \frac{n + \delta}{f_e}

$$

- $n$ : décalage entier en échantillons, $\delta$ : correction parabolique ($|\delta| < 0,5$), $f_e$ : fréquence d'échantillonnage.
- Exemple : $n = 144$, $\delta = 0,3$, $f_e = 48\,000$ Hz → $\tau = 3,006$ ms.

### 4.4 Sens du retard
Le retard s'applique aux **micros rapprochés**, pour les aligner sur les overheads. Un retard calculé **négatif** (le micro rapproché arrive après la référence) ne peut pas être appliqué : l'outil l'indique et propose de changer de référence.

### 4.5 Référence overheads
- Choix : OH gauche, OH droit, ou somme mono des deux (défaut : somme).
- L'outil mesure aussi chaque OH séparément contre la caisse claire. Si l'écart entre OH G et OH D dépasse 0,1 ms, afficher : « Overheads non équidistants de la caisse claire, la somme est étalée ; corriger la position à la prise. »

### 4.6 Erreur résiduelle
Après quantification par le pilote console (§ 5), afficher le retard réellement appliqué, l'erreur résiduelle $\varepsilon$ et la fréquence du premier creux de filtre en peigne qu'elle produit :

$$

f_1 = \frac{1}{2\,|\varepsilon|}

$$

- Exemple : $\varepsilon = 0,1$ ms → $f_1 = 5$ kHz.
- Code couleur : vert si $f_1 > 10$ kHz, orange entre 2 et 10 kHz, rouge en dessous.

---

## 5. Pilotes de console

### 5.1 Interface commune (patron adaptateur)

```python
class ConsoleDriver(Protocol):
    name: str
    delay_step_ms: float | None      # pas de réglage, None si inconnu
    delay_max_ms: float

    def connect(self, host: str, timeout_s: float = 2.0) -> None: ...
    def close(self) -> None: ...
    def channel_count(self) -> int: ...
    def get_delay(self, ch: int) -> tuple[bool, float]: ...   # (activé, ms)
    def set_delay(self, ch: int, ms: float, on: bool = True) -> float: ...
        # renvoie la valeur relue après écriture
    def get_polarity(self, ch: int) -> bool | None: ...
    def set_polarity(self, ch: int, inverted: bool) -> bool | None: ...
```

Règles pour **tous** les pilotes :
- `set_delay` borne la valeur à `[0, delay_max_ms]`, la quantifie au pas connu, l'écrit, **relit** la valeur, et lève une exception si la relecture diffère.
- Délai d'attente réseau sur chaque requête, nombre de tentatives limité (2 en UDP).
- Aucun paramètre autre que retard, activation du retard et polarité n'est jamais écrit.
- Tout envoi est journalisé (horodatage, console, adresse, valeur avant, valeur après).

### 5.2 Pilotes prévus et état des informations

| Priorité | Console | Protocole | Paramètre retard | État de l'info |
|---|---|---|---|---|
| 1 | **Manuel** (toutes consoles) | aucun | affichage des valeurs à saisir à la main | — |
| 2 | **Yamaha CL / QL / TF** | RCP, TCP 49280, texte terminé par `\n`, commandes `get` / `set` | adresse probable `MIXER:Current/InCh/Delay/Time` et `.../Delay/On` | **Port vérifié, adresse et échelle NON vérifiées** |
| 3 | Yamaha Rivage PM | OSC officiel | `MIXER:Current/InCh/Delay/Time`, entier 0–1 000 000 = 0–1000 ms (pas 1 µs) ; `MIXER:Current/InCh/Delay/On` | Vérifié (spec OSC Rivage V1.0.2) |
| 4 | Yamaha DM3 | OSC officiel | probablement comme Rivage | Spec existante, adresse non vérifiée |
| 5 | Behringer X32 / Midas M32 | OSC, UDP 10023 | `/ch/NN/delay/on`, `/ch/NN/delay/time` | **De mémoire, non vérifié** (doc OSC non officielle de P.-G. Maillot) |
| 6 | Behringer Wing | OSC, UDP 2223 | retard d'alignement par voie, max 8 m (23,3 ms) | Port et plage vérifiés, adresse non vérifiée (« WING Remote Protocols ») |
| 7 | Behringer XR18 / XR16 / XR12 | OSC, UDP 10024 | **pas de retard natif** : temps d'un effet delay inséré dans un slot FX (4 max) | Contournement, paramètres non vérifiés |
| 8 | Allen & Heath Qu | MIDI sur TCP 51325 (NRPN) | retard d'entrée pilotable | Vérifié (liste des fonctions Qu MIDI V1.9) ; une seule connexion TCP à la fois |
| — | Allen & Heath SQ, dLive | MIDI sur TCP | retard non trouvé dans la doc MIDI | Considérer **non pilotable** → mode Manuel |

Règle d'implémentation : **tout paramètre marqué non vérifié reste désactivé derrière un drapeau `experimental=True`** tant qu'il n'a pas été validé sur la console réelle (voir § 9).

### 5.3 Spécificités
- **Yamaha RCP** : connexion TCP persistante, lecture ligne par ligne, gestion des notifications non sollicitées (`NOTIFY ...`) sans les confondre avec les réponses. Utiliser le module Companion `bitfocus/companion-module-yamaha-rcp` comme référence pour la liste des commandes et leur échelle.
- **Wing** : un seul client abonné à la fois. Ne pas s'abonner (`/xremote` ou équivalent) ; uniquement requêtes ponctuelles.
- **XR18** : le pilote ne crée ni ne change le type d'effet. Il vérifie par lecture que le slot choisi contient bien un effet delay, sinon refus. L'utilisateur indique quel slot correspond à quelle voie. Mix 100 % effet, réinjection 0 : vérifiés par lecture, sinon avertissement.
- **Qu** : refuser proprement si la connexion est déjà prise par une autre application.

---

## 6. Interface graphique

Une fenêtre principale, quatre zones.

1. **Source et console** (haut)
   - Source audio : Fichiers / périphérique ASIO, fréquence, durée.
   - Console : type de pilote, adresse IP, bouton Connecter, voyant d'état.
2. **Affectation des voies** (gauche)
   - Tableau : rôle (OH G, OH D, Caisse claire, Grosse caisse, Tom 1…), canal audio capturé, voie console correspondante.
   - Choix de la référence (§ 4.5).
   - Sauvegarde et chargement de cette affectation en JSON.
3. **Mesure** (centre)
   - Bouton **Mesurer** (capture puis calcul) ; barre de progression pendant la capture.
   - Graphique pyqtgraph : référence et piste sélectionnée superposées, **avant** et **après** recalage simulé, zoom à la souris.
   - Graphique secondaire : courbe de corrélation avec le pic marqué.
4. **Résultats** (bas)
   - Tableau par voie : retard mesuré (ms, échantillons, cm), écart-type, polarité, état (stable / instable), valeur quantifiée console, erreur résiduelle et $f_1$ (code couleur).
   - Boutons : **Appliquer** (voies cochées), **Annuler** (restaure les valeurs relues avant application), **Retards à 0**.
   - Bouton **A/B** : active / désactive le retard sur la console pour comparaison à l'oreille.

Comportements :
- **Appliquer** ouvre une confirmation listant chaque changement (voie, ancienne valeur, nouvelle valeur).
- Capture et réseau dans des threads séparés (`QThread`), l'interface ne gèle jamais.
- Toute erreur réseau ou audio s'affiche en clair, sans trace Python brute.

---

## 7. Sécurité et robustesse

- L'application **n'ouvre aucun port en écoute** vers l'extérieur, sauf le port local éphémère nécessaire aux réponses OSC/UDP, lié à l'interface choisie (pas `0.0.0.0` par défaut).
- Validation stricte de l'adresse IP saisie (`ipaddress`), refus des noms d'hôte en v1.
- Aucune écriture console sans confirmation explicite de l'utilisateur.
- Mode **simulation** (dry-run) : calcule et journalise les commandes sans les envoyer.
- Sauvegarde automatique des valeurs relues avant toute écriture, restauration possible même après redémarrage de l'application (fichier JSON local horodaté).
- Fichiers JSON chargés : validation du schéma, pas de `eval`, pas de `pickle`.
- Journal en fichier texte dans le dossier utilisateur, rotation à 1 Mo.

---

## 8. Structure du projet

```
drumalign/
├── pyproject.toml
├── README.md
├── src/drumalign/
│   ├── __main__.py
│   ├── audio/
│   │   ├── capture.py        # ASIO via sounddevice
│   │   └── files.py          # lecture WAV
│   ├── analysis/
│   │   ├── onsets.py
│   │   ├── xcorr.py          # corrélation, GCC-PHAT, interpolation
│   │   └── align.py          # agrégation, stabilité, quantification, f1
│   ├── consoles/
│   │   ├── base.py           # ConsoleDriver
│   │   ├── manual.py
│   │   ├── yamaha_rcp.py
│   │   ├── yamaha_osc.py
│   │   ├── behringer_x32.py
│   │   ├── behringer_wing.py
│   │   ├── behringer_xair.py
│   │   └── ah_qu.py
│   ├── gui/
│   │   ├── main_window.py
│   │   └── workers.py
│   └── storage.py            # affectations, sauvegardes, journal
└── tests/
    ├── test_xcorr.py
    ├── test_align.py
    ├── test_drivers_*.py
    └── fakes/                # faux serveurs OSC (UDP) et RCP (TCP)
```

Le module `analysis` ne dépend ni de Qt ni du réseau : il doit être testable seul.

---

## 9. Plan de développement

### Phase 0 — Vérifications sur le matériel (faites par l'utilisateur, pas par le code)
Bloquante pour le pilote concerné.
- **CL3** : relever avec Wireshark ou le module Companion l'adresse RCP exacte du retard d'entrée, son échelle, sa plage et son pas.
- **XR18** : pas de réglage du temps du delay en effet. Si le pas est de 1 ms ou plus, le pilote XR18 est abandonné (1 ms = 34 cm, premier creux à 500 Hz).
- **XR18** : retard propre d'un effet inséré, mesuré en boucle USB dans Reaper.
- **sounddevice + ASIO** sous Windows : ouverture du pilote XR18 et de DVS.

### Phase 1 — Analyse sur fichiers, en ligne de commande
`python -m drumalign analyse fichiers.wav --ref oh --voies sn,kick`
Sortie : tableau texte des retards et polarités.

### Phase 2 — Pilotes console + faux serveurs
Pilote Manuel, puis Yamaha RCP, puis les autres par ordre de priorité. Chaque pilote testé contre un faux serveur avant le matériel.

### Phase 3 — Capture ASIO
Capture multicanal, puis enchaînement capture → analyse en ligne de commande.

### Phase 4 — Interface graphique
Selon § 6.

### Phase 5 — Emballage
PyInstaller, exécutable unique Windows, README d'installation (pilotes ASIO, DVS).

---

## 10. Critères d'acceptation

### Analyse (signaux synthétiques, tests automatiques)
- Impulsion ou bruit filtré retardé de 3,000 ms à 48 kHz : erreur < 0,01 ms.
- Retard fractionnaire de 2,5 échantillons : erreur < 0,1 échantillon.
- Polarité inversée : détectée dans 100 % des cas.
- Ajout de bruit blanc à −20 dB et d'une réverbération synthétique (RT60 0,8 s) : erreur < 0,05 ms avec fenêtre de 20 ms.
- Frappes incohérentes (retards tirés au hasard) : résultat marqué instable.

### Pilotes (faux serveurs)
- Écriture puis relecture identique ; écart → exception.
- Valeur hors plage : bornée, et signalée.
- Timeout réseau : erreur claire en moins de 3 s, interface non gelée.
- Aucun message envoyé en mode simulation.

### Bout en bout (matériel réel, manuel)
- Sur la CL3 : mesure, application, nouvelle mesure sur un prélèvement post-retard → résidu < 0,05 ms.

---

## 11. Questions ouvertes

1. Adresse RCP et échelle du retard d'entrée sur CL3 (Phase 0).
2. Adresses OSC du retard sur X32 et Wing.
3. Paramètres OSC de l'effet delay de la XR18 et leur pas.
4. Prise en charge du retard en MIDI sur SQ (à confirmer dans la dernière doc MIDI A&H).
5. Faut-il gérer les consoles DiGiCo, Midas Pro, Soundcraft ? Non documentées à ce stade.

---

## Sources

- Behringer, fiche XR18 (latence E/S 0,8 ms) — behringer.com
- Yamaha, *RIVAGE PM OSC Specifications V1.0.2* — yamaha.com
- Yamaha, *MCP1/MCP2 Remote Control Protocol Specifications* (port TCP 49280) — yamaha.com
- BrenekH, *yamaha-rcp-docs* (RCP sur TF, QL, CL, Rivage, DM3) — github.com
- bitfocus, *companion-module-yamaha-rcp* — github.com
- Behringer World, notes de version Wing (OSC port 2223, retard max 8 m / 23,3 ms) — behringer.world
- Music Tribe, *WING Remote Protocols* — musictribe
- P.-G. Maillot, *Unofficial X32/M32 OSC Remote Protocol* — sites.google.com/site/patrickmaillot/x32
- `behringer-mixer` (ports 10023 X32 / 10024 XAir ; Wing un seul abonné) — pypi.org
- Allen & Heath, *Qu MIDI Protocol V1.9* et *Qu5/6/7 MIDI Protocol Iss2* (port 51325, retard pilotable) — allen-heath.com
- Allen & Heath, *dLive MIDI Over TCP Protocol V1.9* — allen-heath.com
- Allen & Heath, *SQ MIDI Protocol Issue 5* — allen-heath.com

"""Affectation des voies (JSON validé strictement) et journal (spec § 6.2, § 7).

Aucun `eval`, aucun `pickle` : le JSON est lu avec `json` puis chaque champ est vérifié.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .analysis.align import REFERENCE_MODES

FORMAT_VERSION = 1
MAX_JSON_BYTES = 1_000_000
MAX_AUDIO_CHANNEL = 128
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3

ROLE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,19}$")


class StorageError(Exception):
    """Fichier absent, illisible ou non conforme. Le message est destiné à l'utilisateur."""


@dataclass(frozen=True)
class Voice:
    role: str                    # identifiant : oh_g, oh_d, sn, kick, tom1…
    channel: int                 # canal audio capturé, à partir de 1
    console: int | None = None   # voie console correspondante (pilotage : phase ultérieure)
    enabled: bool = True


@dataclass(frozen=True)
class Assignment:
    reference: str
    voices: tuple[Voice, ...]

    def channel_of(self, role: str) -> int | None:
        for v in self.voices:
            if v.role == role:
                return v.channel
        return None


# --- chemins ---------------------------------------------------------------

def app_dir() -> Path:
    """Dossier utilisateur de l'application (variable PHASEDRUMS_HOME pour les tests)."""
    override = os.environ.get("PHASEDRUMS_HOME")
    path = Path(override) if override else Path.home() / ".phasedrums"
    path.mkdir(parents=True, exist_ok=True)
    return path


# --- affectation -----------------------------------------------------------

def check_assignment(assignment: Assignment) -> None:
    """Applique à une affectation construite en mémoire (ex. depuis l'interface) les mêmes
    règles qu'à un fichier chargé. Lève StorageError."""
    _validate_assignment(_to_json_data(assignment))


def save_assignment(path: Path | str, assignment: Assignment) -> None:
    data = _to_json_data(assignment)
    _validate_assignment(data)  # on n'écrit jamais un fichier qu'on refuserait de relire
    try:
        Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        raise StorageError(f"Écriture impossible de {path} : {exc}") from None


def _to_json_data(assignment: Assignment) -> dict:
    return {
        "version": FORMAT_VERSION,
        "reference": assignment.reference,
        "voies": [
            {"role": v.role, "canal": v.channel, "console": v.console, "actif": v.enabled}
            for v in assignment.voices
        ],
    }


def load_assignment(path: Path | str) -> Assignment:
    path = Path(path)
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        raise StorageError(f"Fichier introuvable : {path}") from None
    if size > MAX_JSON_BYTES:
        raise StorageError(f"Fichier trop volumineux ({size} octets) : {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StorageError(f"Fichier d'affectation illisible ({path.name}) : {exc}") from None
    return _validate_assignment(data)


def _validate_assignment(data: object) -> Assignment:
    _expect_keys(data, {"version", "reference", "voies"}, "racine")
    if data["version"] != FORMAT_VERSION:
        raise StorageError(f"Version de format non prise en charge : {data['version']!r}")
    if data["reference"] not in REFERENCE_MODES:
        raise StorageError(f"Référence inconnue : {data['reference']!r} "
                           f"(attendu : {', '.join(REFERENCE_MODES)})")
    if not isinstance(data["voies"], list):
        raise StorageError("« voies » doit être une liste.")

    voices = [_validate_voice(item, i) for i, item in enumerate(data["voies"], start=1)]
    _expect_unique([v.role for v in voices], "rôle")
    _expect_unique([v.channel for v in voices], "canal audio")
    return Assignment(reference=data["reference"], voices=tuple(voices))


def _validate_voice(item: object, index: int) -> Voice:
    where = f"voie n° {index}"
    _expect_keys(item, {"role", "canal", "console", "actif"}, where)
    role, channel, console, enabled = item["role"], item["canal"], item["console"], item["actif"]
    if not isinstance(role, str) or not ROLE_PATTERN.match(role):
        raise StorageError(f"{where} : rôle invalide {role!r} (minuscules, chiffres, _).")
    if not _is_int(channel) or not 1 <= channel <= MAX_AUDIO_CHANNEL:
        raise StorageError(f"{where} : canal audio invalide {channel!r} "
                           f"(entier de 1 à {MAX_AUDIO_CHANNEL}).")
    if console is not None and (not _is_int(console) or console < 1):
        raise StorageError(f"{where} : voie console invalide {console!r}.")
    if not isinstance(enabled, bool):
        raise StorageError(f"{where} : « actif » doit valoir true ou false.")
    return Voice(role, channel, console, enabled)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _expect_keys(obj: object, keys: set[str], where: str) -> None:
    if not isinstance(obj, dict):
        raise StorageError(f"{where} : objet JSON attendu.")
    if set(obj) != keys:
        missing = sorted(keys - set(obj))
        extra = sorted(set(obj) - keys)
        raise StorageError(f"{where} : champs manquants {missing}, champs inconnus {extra}.")


def _expect_unique(values: list, what: str) -> None:
    seen = set()
    for v in values:
        if v in seen:
            raise StorageError(f"{what.capitalize()} en double : {v!r}.")
        seen.add(v)


# --- journal ---------------------------------------------------------------

def setup_logging() -> logging.Logger:
    """Journal texte dans le dossier utilisateur, rotation à 1 Mo. Idempotent."""
    logger = logging.getLogger("phasedrums")
    log_path = app_dir() / "phasedrums.log"
    for h in list(logger.handlers):
        if isinstance(h, RotatingFileHandler) and Path(h.baseFilename) != log_path.resolve():
            logger.removeHandler(h)
            h.close()
    if not any(isinstance(h, RotatingFileHandler) for h in logger.handlers):
        handler = RotatingFileHandler(log_path, maxBytes=LOG_MAX_BYTES,
                                      backupCount=LOG_BACKUPS, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s : %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger

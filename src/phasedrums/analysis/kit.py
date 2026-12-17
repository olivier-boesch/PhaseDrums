"""Analyse d'une batterie : construit la référence OH et mesure chaque micro rapproché."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from ..roles import OVERHEAD_ROLES, SNARE_ROLE
from .align import REFERENCE_MODES, AnalysisParams, TrackResult, build_reference, \
    check_overheads, measure


class KitError(Exception):
    """Pistes manquantes ou demande incohérente. Le message est destiné à l'utilisateur."""


@dataclass
class KitResult:
    reference: str
    reference_signal: np.ndarray
    results: dict[str, TrackResult]   # par rôle, dans l'ordre demandé
    oh_spread_ms: float               # écart OH G / OH D sur la caisse claire, NaN si inconnu
    oh_warning: str | None


def analyse_kit(tracks: Mapping[str, np.ndarray], fs: int, *, reference: str = "somme",
                roles: Sequence[str] | None = None,
                params: AnalysisParams = AnalysisParams()) -> KitResult:
    """`tracks` : rôle → piste. `roles` : micros à recaler (défaut : tous sauf les OH)."""
    if reference not in REFERENCE_MODES:
        raise KitError(f"Référence inconnue : {reference!r} "
                       f"(attendu : {', '.join(REFERENCE_MODES)}).")
    needed = OVERHEAD_ROLES if reference == "somme" else (reference,)
    missing = [r for r in needed if r not in tracks]
    if missing:
        raise KitError(f"Piste de référence absente : {', '.join(missing)}.")

    if roles is None:
        roles = [r for r in tracks if r not in OVERHEAD_ROLES]
    for role in roles:
        if role in OVERHEAD_ROLES:
            raise KitError(f"{role} est un overhead : il sert de référence, pas de voie à recaler.")
        if role not in tracks:
            raise KitError(f"Piste absente pour la voie à recaler : {role}.")
    if not roles:
        raise KitError("Aucune voie à recaler : seules des voies d'overheads sont actives. "
                       "Ajouter ou cocher au moins un micro rapproché (caisse claire, "
                       "grosse caisse, tom…).")

    if reference == "somme":
        ref = build_reference(tracks["oh_g"], tracks["oh_d"], "somme")
    else:
        ref = np.asarray(tracks[reference], dtype=float)

    results = {role: measure(ref, tracks[role], fs, params, name=role) for role in roles}

    if all(r in tracks for r in (*OVERHEAD_ROLES, SNARE_ROLE)):
        spread, warning = check_overheads(tracks["oh_g"], tracks["oh_d"], tracks[SNARE_ROLE],
                                          fs, params)
    else:
        spread, warning = math.nan, ("Contrôle des overheads impossible : il faut OH G, OH D "
                                     "et la caisse claire.")
    return KitResult(reference, ref, results, spread, warning)

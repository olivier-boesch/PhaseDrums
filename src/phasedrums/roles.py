"""Rôles des micros : identifiants courts (fichiers, ligne de commande) et libellés affichés."""

from __future__ import annotations

OVERHEAD_ROLES = ("oh_g", "oh_d")
SNARE_ROLE = "sn"

ROLE_LABELS = {
    "oh_g": "OH G",
    "oh_d": "OH D",
    "sn": "Caisse claire",
    "kick": "Grosse caisse",
    "hh": "Charleston",
    "tom1": "Tom 1",
    "tom2": "Tom 2",
    "tom3": "Tom 3",
    "tom4": "Tom 4",
}


def role_label(role: str) -> str:
    return ROLE_LABELS.get(role, role)

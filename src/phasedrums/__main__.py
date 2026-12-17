"""Point d'entrée : interface graphique par défaut, ou ligne de commande.

python -m phasedrums                              interface graphique
python -m phasedrums analyse kit.wav --canaux oh_g=1,oh_d=2,sn=3 --voies sn
python -m phasedrums analyse oh_g.wav oh_d.wav sn.wav kick.wav --ref oh
python -m phasedrums peripheriques
python -m phasedrums capture --peripherique 3 --canaux oh_g=1,oh_d=2,sn=3,kick=4
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Sequence

import numpy as np

from . import __version__
from .analysis.align import AnalysisParams, TrackResult
from .analysis.kit import KitError, KitResult, analyse_kit
from .audio.capture import AudioCaptureError
from .audio.files import AudioFileError, Recording, load_wavs
from .roles import role_label
from .storage import ROLE_PATTERN, StorageError, load_assignment, setup_logging

USER_ERRORS = (AudioFileError, AudioCaptureError, StorageError, KitError, ValueError)
REF_CHOICES = {"oh": "somme", "oh_g": "oh_g", "oh_d": "oh_d"}
REF_LABELS = {"somme": "somme mono des overheads", "oh_g": "OH G", "oh_d": "OH D"}
VALIDITY_NOTE = (
    "Rappel : toutes les voies doivent partager la même horloge et le même chemin "
    "de conversion, et être prélevées AVANT le retard de la console.\n"
    "Pendant la balance : une seule frappe à la fois, chaque fût frappé seul."
)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    setup_logging()
    if args.command in (None, "gui"):
        from .gui.main_window import run  # Qt n'est chargé que pour l'interface

        return run()
    try:
        return args.handler(args)
    except USER_ERRORS as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 2


# --- sous-commandes --------------------------------------------------------


def _cmd_analyse(args: argparse.Namespace) -> int:
    rec = load_wavs(args.fichiers)
    reference, channel_map = _resolve_mapping(args, rec)
    tracks = {role: rec.channel(ch) for role, ch in channel_map.items()}
    result = analyse_kit(
        tracks, rec.fs, reference=reference, roles=_roles(args), params=_params(args)
    )
    print(format_report(result))
    return 0


def _cmd_devices(_args: argparse.Namespace) -> int:
    from .audio.capture import list_input_devices

    devices = list_input_devices()
    for d in devices:
        print(f"{d.index:3d}  {d.name}  [{d.hostapi}]  {d.max_inputs} entrées")
    if sys.platform == "win32" and not any(d.is_asio for d in devices):
        print(
            "Attention : aucun périphérique ASIO. Vérifier que sounddevice a été construit "
            "avec ASIO (SD_ENABLE_ASIO=1).",
            file=sys.stderr,
        )
    return 0


def _cmd_capture(args: argparse.Namespace) -> int:
    from .audio.capture import record

    channel_map = _parse_channel_map(args.canaux)
    roles_in_order = list(channel_map)
    print(f"Capture de {args.duree:g} s à {args.frequence} Hz…", file=sys.stderr)
    cap = record(args.peripherique, list(channel_map.values()), args.frequence, args.duree)
    if cap.overflows:
        print(f"Attention : {cap.overflows} bloc(s) perdu(s) pendant la capture.", file=sys.stderr)
    if args.sortie:
        import soundfile as sf

        sf.write(args.sortie, cap.data, cap.fs, subtype="FLOAT")
        print(f"Enregistré : {args.sortie}", file=sys.stderr)
    tracks = {role: cap.data[:, i] for i, role in enumerate(roles_in_order)}
    result = analyse_kit(
        tracks, cap.fs, reference=REF_CHOICES[args.ref], roles=_roles(args), params=_params(args)
    )
    print(format_report(result))
    return 0


# --- affectation des pistes ------------------------------------------------


def _resolve_mapping(args: argparse.Namespace, rec: Recording) -> tuple[str, dict[str, int]]:
    """Renvoie (référence, rôle → canal) depuis --affectation, --canaux ou les noms de fichiers."""
    if args.affectation:
        assignment = load_assignment(args.affectation)
        reference = REF_CHOICES[args.ref] if args.ref else assignment.reference
        return reference, {v.role: v.channel for v in assignment.voices if v.enabled}
    reference = REF_CHOICES[args.ref or "oh"]
    if args.canaux:
        return reference, _parse_channel_map(args.canaux)
    if len(args.fichiers) > 1:
        bad = [n for n in rec.names if not ROLE_PATTERN.match(n)]
        if bad:
            raise ValueError(
                f"Noms de fichiers inutilisables comme rôles : {', '.join(bad)}. "
                "Nommer les fichiers oh_g.wav, oh_d.wav, sn.wav… ou utiliser --canaux."
            )
        return reference, {name: i for i, name in enumerate(rec.names, start=1)}
    raise ValueError(
        "Fichier multipiste : préciser --canaux (ex. oh_g=1,oh_d=2,sn=3) ou --affectation."
    )


def _parse_channel_map(text: str) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for item in text.split(","):
        role, sep, number = item.strip().partition("=")
        if not sep or not ROLE_PATTERN.match(role) or not number.isdigit() or int(number) < 1:
            raise ValueError(f"--canaux : élément invalide {item!r} (forme attendue : sn=3).")
        if role in mapping or int(number) in mapping.values():
            raise ValueError(f"--canaux : rôle ou canal en double dans {item!r}.")
        mapping[role] = int(number)
    return mapping


def _roles(args: argparse.Namespace) -> list[str] | None:
    return [r.strip() for r in args.voies.split(",") if r.strip()] if args.voies else None


def _params(args: argparse.Namespace) -> AnalysisParams:
    return AnalysisParams(window_ms=args.fenetre, threshold_db=args.seuil, phat=not args.direct)


# --- rapport texte ---------------------------------------------------------


def format_report(kit: KitResult) -> str:
    lines = [f"Référence : {REF_LABELS[kit.reference]}", VALIDITY_NOTE, ""]
    header = (
        f"{'Voie':<15}{'Retard ms':>10}{'Éch.':>9}{'cm':>8}{'É.-type ms':>12}"
        f"  {'Polarité':<9}{'État':<12}{'Frappes':>8}"
    )
    lines += [header, "-" * len(header)]
    for role, r in kit.results.items():
        lines.append(_format_row(role, r))
    notes = [f"  {role_label(role)} : {r.message}" for role, r in kit.results.items() if r.message]
    if notes:
        lines += ["", *notes]
    lines.append("")
    if kit.oh_warning:
        lines.append(f"Overheads : {kit.oh_warning}")
    elif not math.isnan(kit.oh_spread_ms):
        lines.append(
            f"Overheads : écart OH G / OH D sur la caisse claire {kit.oh_spread_ms:.3f} ms."
        )
    return "\n".join(lines)


def _format_row(role: str, r: TrackResult) -> str:
    if np.isnan(r.delay_samples):
        numbers = f"{'—':>10}{'—':>9}{'—':>8}{'—':>12}"
    else:
        numbers = (
            f"{r.delay_ms:>10.3f}{r.delay_samples:>9.1f}{r.distance_cm:>8.1f}{r.std_ms:>12.3f}"
        )
    polarity = {True: "inversée", False: "normale", None: "?"}[r.inverted]
    strikes = f"{r.n_valid}/{len(r.strikes)}"
    return f"{role_label(role):<15}{numbers}  {polarity:<9}{r.status.value:<12}{strikes:>8}"


# --- arguments -------------------------------------------------------------


def _add_analysis_options(p: argparse.ArgumentParser, ref_default: str | None) -> None:
    p.add_argument(
        "--ref",
        choices=sorted(REF_CHOICES),
        default=ref_default,
        help="référence : oh (somme des OH, défaut), oh_g ou oh_d",
    )
    p.add_argument("--voies", help="voies à recaler, ex. sn,kick (défaut : toutes sauf les OH)")
    p.add_argument(
        "--direct",
        action="store_true",
        help="corrélation simple au lieu de GCC-PHAT (défaut : GCC-PHAT)",
    )
    p.add_argument(
        "--fenetre",
        type=float,
        default=20.0,
        help="fenêtre en ms (retard maximal + 5 ms à 50 ms, défaut 20)",
    )
    p.add_argument(
        "--seuil",
        type=float,
        default=-20.0,
        help="seuil de détection en dB sous la crête (défaut -20)",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="phasedrums", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--version", action="version", version=f"phasedrums {__version__}")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("gui", help="interface graphique")

    p = sub.add_parser("analyse", help="analyser des fichiers WAV")
    p.add_argument("fichiers", nargs="+", help="un WAV multipiste ou plusieurs WAV mono")
    p.add_argument("--canaux", help="rôle=canal, ex. oh_g=1,oh_d=2,sn=3,kick=4")
    p.add_argument("--affectation", help="fichier JSON d'affectation des voies")
    _add_analysis_options(p, ref_default=None)
    p.set_defaults(handler=_cmd_analyse)

    p = sub.add_parser("peripheriques", help="lister les périphériques d'entrée audio")
    p.set_defaults(handler=_cmd_devices)

    p = sub.add_parser("capture", help="capturer puis analyser")
    p.add_argument("--peripherique", type=int, required=True, help="n° (voir peripheriques)")
    p.add_argument("--canaux", required=True, help="rôle=canal, ex. oh_g=1,oh_d=2,sn=3")
    p.add_argument("--frequence", type=int, default=48_000, choices=(48_000, 96_000))
    p.add_argument("--duree", type=float, default=8.0, help="secondes (défaut 8)")
    p.add_argument("--sortie", help="enregistrer aussi la capture dans ce WAV")
    _add_analysis_options(p, ref_default="oh")
    p.set_defaults(handler=_cmd_capture)
    return parser


if __name__ == "__main__":
    sys.exit(main())

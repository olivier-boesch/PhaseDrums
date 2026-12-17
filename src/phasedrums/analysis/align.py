"""Mesure par frappe, agrégation, stabilité, quantification et erreur résiduelle (spec § 4).

Ce module ne dépend ni de Qt ni du réseau.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass, field

import numpy as np
from scipy.signal import get_window

from .onsets import detect_onsets
from .xcorr import Peak, cross_correlate, find_peak

SPEED_OF_SOUND = 343.0  # m/s, à 20 °C
OH_SPREAD_LIMIT_MS = 0.1
WINDOW_MARGIN_MS = 5.0  # fenêtre minimale = retard maximal recherché + cette marge
MAX_WINDOW_MS = 50.0


class Status(enum.Enum):
    STABLE = "stable"
    UNSTABLE = "instable"
    NEGATIVE = "négatif"
    REJECTED = "rejeté"
    INSUFFICIENT = "insuffisant"


@dataclass(frozen=True)
class AnalysisParams:
    threshold_db: float = -20.0
    dead_time_ms: float = 150.0
    window_ms: float = 20.0  # de min_window_ms à MAX_WINDOW_MS
    pre_ms: float = 2.0
    window_type: str = "tukey"  # "tukey" ou "hann"
    tukey_alpha: float = 0.1  # flancs courts : l'attaque (à 2 ms) reste dans le plateau
    # GCC-PHAT par défaut (décision du 16/12/2026) : en corrélation simple, la grosse
    # caisse donnait des mesures fausses marquées « stables » (voir README, Constats).
    phat: bool = True
    max_delay_ms: float = 15.0
    min_strikes: int = 4
    max_std_ms: float = 0.05

    @property
    def min_window_ms(self) -> float:
        """La fenêtre doit contenir la frappe retardée du retard maximal recherché."""
        return self.max_delay_ms + WINDOW_MARGIN_MS

    def __post_init__(self) -> None:
        if not self.min_window_ms <= self.window_ms <= MAX_WINDOW_MS:
            raise ValueError(
                f"La fenêtre doit être comprise entre {self.min_window_ms:g} et "
                f"{MAX_WINDOW_MS:g} ms (retard maximal recherché "
                f"{self.max_delay_ms:g} ms + {WINDOW_MARGIN_MS:g} ms)."
            )
        if self.window_type not in ("tukey", "hann"):
            raise ValueError("Fenêtre : 'tukey' ou 'hann'.")


DEFAULT_PARAMS = AnalysisParams()  # figé : partageable sans risque


@dataclass(frozen=True)
class StrikeMeasure:
    onset: int
    delay_samples: float
    inverted: bool
    rejected: bool


@dataclass
class TrackResult:
    name: str
    fs: int
    status: Status
    delay_samples: float = math.nan
    std_ms: float = math.nan
    inverted: bool | None = None
    strikes: list[StrikeMeasure] = field(default_factory=list)
    message: str = ""
    # Courbe de corrélation d'une frappe représentative, pour l'affichage.
    example_lags_ms: np.ndarray | None = None
    example_corr: np.ndarray | None = None

    @property
    def delay_ms(self) -> float:
        return self.delay_samples / self.fs * 1e3

    @property
    def distance_cm(self) -> float:
        return self.delay_ms * 1e-3 * SPEED_OF_SOUND * 100.0

    @property
    def applicable(self) -> bool:
        return self.status is Status.STABLE

    @property
    def n_valid(self) -> int:
        return sum(not s.rejected for s in self.strikes)


def _window(params: AnalysisParams, n: int) -> np.ndarray:
    if params.window_type == "hann":
        return get_window("hann", n, fftbins=False)
    return get_window(("tukey", params.tukey_alpha), n, fftbins=False)


def measure(
    ref: np.ndarray,
    close: np.ndarray,
    fs: int,
    params: AnalysisParams = DEFAULT_PARAMS,
    name: str = "",
) -> TrackResult:
    """Mesure le retard (référence par rapport au micro rapproché) et la polarité."""
    ref = np.asarray(ref, dtype=float)
    close = np.asarray(close, dtype=float)
    if ref.shape != close.shape:
        raise ValueError("Les pistes doivent avoir la même longueur.")

    win = int(round(params.window_ms * 1e-3 * fs))
    pre = int(round(params.pre_ms * 1e-3 * fs))
    max_lag = int(math.floor(params.max_delay_ms * 1e-3 * fs))
    w = _window(params, win)

    strikes: list[StrikeMeasure] = []
    example: tuple[np.ndarray, np.ndarray] | None = None
    for onset in detect_onsets(
        close, fs, threshold_db=params.threshold_db, dead_time_ms=params.dead_time_ms
    ):
        start = onset - pre
        stop = start + win
        if start < 0 or stop > len(close):
            continue
        lags, corr = cross_correlate(ref[start:stop] * w, close[start:stop] * w, phat=params.phat)
        peak: Peak = find_peak(lags, corr, max_lag)
        strikes.append(StrikeMeasure(int(onset), peak.lag, peak.inverted, peak.at_bound))
        if example is None and not peak.at_bound:
            norm = np.max(np.abs(corr)) or 1.0
            example = (lags / fs * 1e3, corr / norm)

    result = TrackResult(name=name, fs=fs, status=Status.INSUFFICIENT, strikes=strikes)
    if example is not None:
        result.example_lags_ms, result.example_corr = example

    valid = [s for s in strikes if not s.rejected]
    n_bound = len(strikes) - len(valid)
    if len(valid) < params.min_strikes:
        if n_bound >= params.min_strikes:
            result.status = Status.REJECTED
            result.message = (
                f"Retard hors de la plage ±{params.max_delay_ms:g} ms "
                f"(≈ {params.max_delay_ms * 0.0343:.1f} m)."
            )
        else:
            result.message = (
                f"{len(valid)} frappe(s) exploitable(s) sur {params.min_strikes} minimum."
            )
        return result

    delays = np.array([s.delay_samples for s in valid])
    polarities = {s.inverted for s in valid}
    result.delay_samples = float(np.median(delays))
    result.std_ms = float(np.std(delays, ddof=1) / fs * 1e3)
    result.inverted = polarities.pop() if len(polarities) == 1 else None

    if result.inverted is None:
        result.status = Status.UNSTABLE
        result.message = "Polarités non unanimes selon les frappes."
    elif result.std_ms > params.max_std_ms:
        result.status = Status.UNSTABLE
        result.message = (
            f"Écart-type {result.std_ms:.3f} ms > {params.max_std_ms:g} ms : frappes incohérentes."
        )
    elif result.delay_samples < 0:
        result.status = Status.NEGATIVE
        result.message = (
            "Le micro rapproché arrive après la référence : retard négatif "
            "non applicable. Changer de référence."
        )
    else:
        result.status = Status.STABLE
    if result.status is Status.UNSTABLE and not params.phat:
        result.message += " Essayer la pondération GCC-PHAT."
    return result


def fractional_shift(x: np.ndarray, delay_samples: float) -> np.ndarray:
    """Retarde x d'un nombre fractionnaire d'échantillons (déphasage en fréquence, zéro-padding)."""
    n = len(x)
    nfft = 1 << int(np.ceil(np.log2(2 * n)))
    spectrum = np.fft.rfft(x, nfft)
    spectrum *= np.exp(-2j * np.pi * np.fft.rfftfreq(nfft) * delay_samples)
    return np.fft.irfft(spectrum, nfft)[:n]


def simulate_alignment(close: np.ndarray, result: TrackResult) -> np.ndarray:
    """Piste du micro rapproché après le retard et la polarité mesurés (aperçu « après »).

    Le logiciel ne traite pas le son de la console : ceci ne sert qu'à l'affichage.
    Si la mesure n'est pas applicable, la piste est renvoyée telle quelle.
    """
    if not result.applicable:
        return close
    aligned = fractional_shift(np.asarray(close, dtype=float), result.delay_samples)
    return -aligned if result.inverted else aligned


# --- référence overheads (§ 4.5) -------------------------------------------

REFERENCE_MODES = ("somme", "oh_g", "oh_d")


def build_reference(oh_l: np.ndarray, oh_r: np.ndarray, mode: str = "somme") -> np.ndarray:
    if mode == "somme":
        return 0.5 * (np.asarray(oh_l, float) + np.asarray(oh_r, float))
    if mode == "oh_g":
        return np.asarray(oh_l, float)
    if mode == "oh_d":
        return np.asarray(oh_r, float)
    raise ValueError(f"Référence inconnue : {mode!r} (attendu : {', '.join(REFERENCE_MODES)}).")


def check_overheads(
    oh_l: np.ndarray,
    oh_r: np.ndarray,
    snare: np.ndarray,
    fs: int,
    params: AnalysisParams = DEFAULT_PARAMS,
) -> tuple[float, str | None]:
    """Mesure chaque OH contre la caisse claire ; avertit si l'écart dépasse 0,1 ms."""
    left = measure(oh_l, snare, fs, params, "OH G")
    right = measure(oh_r, snare, fs, params, "OH D")
    if not (left.applicable and right.applicable):
        return math.nan, (
            "Vérification des overheads impossible : "
            f"OH G {left.status.value}, OH D {right.status.value}."
        )
    diff = abs(left.delay_ms - right.delay_ms)
    if diff > OH_SPREAD_LIMIT_MS:
        return diff, (
            "Overheads non équidistants de la caisse claire, la somme est étalée ; "
            "corriger la position à la prise."
        )
    return diff, None


# --- quantification et erreur résiduelle (§ 4.6) --------------------------


def quantize(
    ms: float, step_ms: float | None, max_ms: float, min_ms: float = 0.0
) -> tuple[float, bool]:
    """Borne à [0, max_ms], arrondit au pas. Renvoie (valeur, bornée ?).

    `min_ms` > 0 : plus petite valeur non nulle réglable (0 = retard coupé).
    """
    if ms < 0:
        return 0.0, True
    clamped = ms > max_ms
    value = min(ms, max_ms)
    if step_ms:
        value = round(value / step_ms) * step_ms
        if value > max_ms + 1e-9:
            value -= step_ms
        value = round(value, 9)
    if min_ms > 0 and 0 < value < min_ms:
        value = min_ms if ms >= min_ms / 2 else 0.0
    return value, clamped


def comb_f1(residual_ms: float) -> float:
    """Premier creux du filtre en peigne (Hz) produit par une erreur résiduelle."""
    if residual_ms == 0:
        return math.inf
    return 1.0 / (2.0 * abs(residual_ms) * 1e-3)


def residual_color(f1_hz: float) -> str:
    if f1_hz > 10_000:
        return "vert"
    if f1_hz >= 2_000:
        return "orange"
    return "rouge"

"""Corrélation croisée, GCC-PHAT et interpolation sous-échantillon (spec § 4.2, étapes 3 à 5).

Convention de signe : `cross_correlate(ref, sig)` donne un pic au décalage +D quand
`ref` reçoit le signal D échantillons **après** `sig`. Un décalage positif est donc
le retard à appliquer au micro rapproché `sig` pour l'aligner sur la référence.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import fft as sfft
from scipy import signal

_PHAT_EPS = 1e-6


def cross_correlate(ref: np.ndarray, sig: np.ndarray, *, phat: bool = False
                    ) -> tuple[np.ndarray, np.ndarray]:
    """Renvoie (décalages en échantillons, corrélation), mode `full`."""
    ref = np.asarray(ref, dtype=float)
    sig = np.asarray(sig, dtype=float)
    lags = signal.correlation_lags(len(ref), len(sig), mode="full")
    if not phat:
        corr = signal.correlate(ref, sig, mode="full", method="fft")
        return lags, corr
    n = len(ref) + len(sig) - 1
    nfft = sfft.next_fast_len(n, real=True)
    cross = sfft.rfft(ref, nfft) * np.conj(sfft.rfft(sig, nfft))
    mag = np.abs(cross)
    cross /= mag + _PHAT_EPS * (mag.max() if mag.max() > 0 else 1.0)
    cc = sfft.irfft(cross, nfft)
    # cc[k] pour k >= 0 au début, décalages négatifs repliés en fin de tableau.
    corr = np.concatenate((cc[nfft - (len(sig) - 1):], cc[: len(ref)]))
    return lags, corr


def parabolic_offset(y_m1: float, y0: float, y_p1: float) -> float:
    """Position du sommet de la parabole passant par trois points, relative au point central."""
    denom = y_m1 - 2.0 * y0 + y_p1
    if denom == 0.0:
        return 0.0
    delta = 0.5 * (y_m1 - y_p1) / denom
    return float(np.clip(delta, -0.5, 0.5))


@dataclass(frozen=True)
class Peak:
    lag: float          # décalage fractionnaire, en échantillons
    value: float        # corrélation signée au pic
    at_bound: bool      # vrai pic hors de la plage de recherche : mesure à rejeter

    @property
    def inverted(self) -> bool:
        return self.value < 0


def find_peak(lags: np.ndarray, corr: np.ndarray, max_lag: int) -> Peak:
    """Pic de |corrélation| limité à ±max_lag, affiné par interpolation parabolique.

    `at_bound` est vrai si le maximum global se trouve hors de la plage autorisée,
    ou si le maximum restreint tombe sur le bord de la plage.
    """
    mag = np.abs(corr)
    global_out = abs(int(lags[int(np.argmax(mag))])) > max_lag
    inside = np.flatnonzero(np.abs(lags) <= max_lag)
    i = int(inside[np.argmax(mag[inside])])
    on_edge = i == inside[0] or i == inside[-1]
    sign = 1.0 if corr[i] >= 0 else -1.0
    delta = 0.0
    if not on_edge:
        delta = parabolic_offset(sign * corr[i - 1], sign * corr[i], sign * corr[i + 1])
    return Peak(lag=float(lags[i]) + delta, value=float(corr[i]),
                at_bound=bool(global_out or on_edge))

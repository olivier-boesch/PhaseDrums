"""Générateur de signaux synthétiques pour les tests (graine fixe).

Une « session » = une piste de micro rapproché et une piste de référence (overhead)
qui reçoit les mêmes frappes avec un retard, éventuellement une polarité inversée,
du bruit et une réverbération.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

FS = 48_000


def fractional_shift(x: np.ndarray, delay_samples: float) -> np.ndarray:
    """Retarde x d'un nombre fractionnaire d'échantillons (déphasage en fréquence)."""
    n = len(x)
    nfft = 1 << int(np.ceil(np.log2(2 * n)))
    spectrum = np.fft.rfft(x, nfft)
    freqs = np.fft.rfftfreq(nfft)  # cycles / échantillon
    spectrum *= np.exp(-2j * np.pi * freqs * delay_samples)
    return np.fft.irfft(spectrum, nfft)[:n]


def _bandpass(x: np.ndarray, lo: float, hi: float, fs: int) -> np.ndarray:
    sos = signal.butter(4, [lo, hi], btype="bandpass", fs=fs, output="sos")
    return signal.sosfilt(sos, x)


def snare_hit(rng: np.random.Generator, fs: int = FS) -> np.ndarray:
    """Frappe de caisse claire : bruit à bande limitée + corps à 200 Hz, décroissance rapide."""
    n = int(0.12 * fs)
    t = np.arange(n) / fs
    noise = _bandpass(rng.standard_normal(n), 150.0, 12_000.0, fs)
    body = np.sin(2 * np.pi * 200.0 * t)
    hit = (noise * np.exp(-t / 0.025) + 0.8 * body * np.exp(-t / 0.04))
    return hit / np.max(np.abs(hit))


def kick_hit(rng: np.random.Generator, fs: int = FS) -> np.ndarray:
    """Frappe de grosse caisse : sinusoïde grave décroissante + clic de batte."""
    n = int(0.25 * fs)
    t = np.arange(n) / fs
    body = np.sin(2 * np.pi * 55.0 * t) * np.exp(-t / 0.12)
    click = _bandpass(rng.standard_normal(n), 1_000.0, 8_000.0, fs) * np.exp(-t / 0.003)
    hit = body + 0.3 * click / np.max(np.abs(click))
    return hit / np.max(np.abs(hit))


def synthetic_ir(rng: np.random.Generator, rt60: float, fs: int = FS,
                 predelay_ms: float = 5.0, tail_gain: float = 0.5) -> np.ndarray:
    """Réponse impulsionnelle : son direct + queue de bruit exponentielle (RT60 donné)."""
    n = int(rt60 * 1.2 * fs)
    t = np.arange(n) / fs
    tail = rng.standard_normal(n) * np.exp(-6.91 * t / rt60)
    start = int(predelay_ms * 1e-3 * fs)
    tail[:start] = 0.0
    tail *= tail_gain / np.sqrt(np.sum(tail ** 2))
    ir = tail
    ir[0] += 1.0
    return ir


def make_session(kind: str = "snare", *, n_hits: int = 8, delay_ms: float = 3.0,
                 delay_samples: float | None = None, invert: bool = False,
                 noise_db: float | None = None, rt60: float | None = None,
                 random_delays: bool = False, seed: int = 0,
                 fs: int = FS) -> tuple[np.ndarray, np.ndarray]:
    """Renvoie (référence, micro rapproché).

    La référence reçoit chaque frappe `delay` plus tard que le micro rapproché.
    """
    rng = np.random.default_rng(seed)
    duration = 0.3 + 0.5 * n_hits + 0.5
    n = int(duration * fs)
    close = np.zeros(n)
    ref = np.zeros(n)
    make_hit = snare_hit if kind == "snare" else kick_hit
    base_delay = delay_samples if delay_samples is not None else delay_ms * 1e-3 * fs
    for i in range(n_hits):
        start = int((0.3 + 0.5 * i + rng.uniform(0.0, 0.05)) * fs)
        hit = make_hit(rng, fs) * rng.uniform(0.6, 1.0)
        seg = np.zeros(n)
        seg[start:start + len(hit)] = hit[: n - start]
        close += seg
        d = rng.uniform(0.0, 5e-3 * fs) if random_delays else base_delay
        ref += fractional_shift(seg, d)
    if invert:
        ref = -ref
    if rt60 is not None:
        ref = signal.fftconvolve(ref, synthetic_ir(rng, rt60, fs, tail_gain=1.0))[:n]
        close = signal.fftconvolve(close, synthetic_ir(rng, rt60, fs, tail_gain=0.2))[:n]
    if noise_db is not None:
        g = 10 ** (noise_db / 20)
        ref = ref + rng.standard_normal(n) * g * np.sqrt(np.mean(ref ** 2))
        close = close + rng.standard_normal(n) * g * np.sqrt(np.mean(close ** 2))
    return ref, close

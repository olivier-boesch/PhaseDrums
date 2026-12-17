"""Détection des frappes sur la piste du micro rapproché (spec § 4.2, étape 1)."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter1d

QUIET_MS = 20.0  # silence (sous le seuil) exigé avant un nouveau dépassement


def detect_onsets(x: np.ndarray, fs: int, *, threshold_db: float = -20.0,
                  dead_time_ms: float = 150.0) -> np.ndarray:
    """Indices des frappes : premier dépassement du seuil (relatif à la crête de la piste).

    Un dépassement ne compte que si le signal est resté sous le seuil pendant
    QUIET_MS juste avant (sinon la queue d'une grosse caisse, qui oscille autour du
    seuil, redéclencherait), puis un temps mort `dead_time_ms` s'applique.
    """
    env = np.abs(np.asarray(x, dtype=float))
    peak = env.max(initial=0.0)
    if peak == 0.0:
        return np.zeros(0, dtype=int)
    thr = peak * 10.0 ** (threshold_db / 20.0)
    quiet = max(1, int(QUIET_MS * 1e-3 * fs))
    # trailing[i] = max(env[i-quiet+1 .. i])
    trailing = maximum_filter1d(env, size=quiet, origin=(quiet - 1) // 2, mode="constant")
    above = env >= thr
    prev_quiet = np.concatenate(([True], trailing[:-1] < thr))
    candidates = np.flatnonzero(above & prev_quiet)
    dead = int(dead_time_ms * 1e-3 * fs)
    onsets: list[int] = []
    next_ok = -1
    for i in candidates:
        if i >= next_ok:
            onsets.append(int(i))
            next_ok = i + dead
    return np.asarray(onsets, dtype=int)

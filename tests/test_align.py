"""Critères d'acceptation de l'analyse (spec § 10) et calculs dérivés (§ 4.3 à 4.6)."""

import math

import numpy as np
import pytest

from phasedrums.analysis.align import (
    AnalysisParams,
    Status,
    build_reference,
    check_overheads,
    comb_f1,
    measure,
    quantize,
    residual_color,
)
from phasedrums.analysis.onsets import detect_onsets
from synth import FS, make_session

TOL_3MS = 0.01  # ms

# Constat sur la spec (voir README, « Constats ») : en corrélation simple, la fenêtre
# prise aux mêmes indices dans les deux pistes tire la grosse caisse vers 0
# (3,000 ms mesuré 2,56 ms en Tukey 20 ms, 2,35 ms « stable » en Hann 20 ms).
# GCC-PHAT n'a pas ce biais. Ces cas restent marqués xfail strict : s'ils passent
# un jour, le test le signalera.
KICK_DIRECT_BIAS = pytest.mark.xfail(
    strict=True,
    reason="Biais de fenêtrage aux mêmes indices sur grosse caisse en corrélation simple "
    "(3,000 ms → 2,56 ms en Tukey 20 ms)",
)


def _cases(kinds=("snare", "kick")):
    for kind in kinds:
        for phat in (False, True):
            marks = [KICK_DIRECT_BIAS] if (kind == "kick" and not phat) else []
            yield pytest.param(kind, phat, marks=marks, id=f"{kind}-{'phat' if phat else 'direct'}")


@pytest.mark.parametrize(("kind", "phat"), list(_cases()))
def test_delay_of_3ms_is_measured_within_10us(kind, phat):
    ref, close = make_session(kind, delay_ms=3.0)
    r = measure(ref, close, FS, AnalysisParams(phat=phat))
    assert r.status is Status.STABLE
    assert abs(r.delay_ms - 3.0) < TOL_3MS
    assert r.inverted is False


@pytest.mark.parametrize("phat", [False, True])
def test_fractional_delay_of_2_5_samples(phat):
    ref, close = make_session("snare", delay_samples=2.5)
    r = measure(ref, close, FS, AnalysisParams(phat=phat))
    assert abs(r.delay_samples - 2.5) < 0.1


@pytest.mark.parametrize("phat", [False, True])
@pytest.mark.parametrize("seed", range(10))
@pytest.mark.parametrize("kind", ["snare", "kick"])
def test_inverted_polarity_always_detected(kind, seed, phat):
    ref, close = make_session(kind, delay_ms=2.2, invert=True, seed=seed)
    r = measure(ref, close, FS, AnalysisParams(phat=phat))
    assert r.inverted is True


@pytest.mark.parametrize("seed", range(10))
def test_normal_polarity_never_reported_inverted(seed):
    ref, close = make_session("kick", delay_ms=2.2, seed=seed)
    assert measure(ref, close, FS, AnalysisParams()).inverted is False


@pytest.mark.parametrize(("kind", "phat"), list(_cases()))
def test_noise_and_reverb_keep_error_below_50us(kind, phat):
    ref, close = make_session(kind, delay_ms=3.0, noise_db=-20.0, rt60=0.8, seed=3)
    r = measure(ref, close, FS, AnalysisParams(window_ms=20.0, phat=phat))
    assert r.status is Status.STABLE
    assert abs(r.delay_ms - 3.0) < 0.05


def test_incoherent_strikes_are_marked_unstable():
    ref, close = make_session("snare", random_delays=True, seed=5)
    r = measure(ref, close, FS, AnalysisParams())
    assert r.status is Status.UNSTABLE


def test_unstable_message_suggests_phat_when_disabled():
    ref, close = make_session("snare", random_delays=True, seed=5)
    assert "PHAT" in measure(ref, close, FS, AnalysisParams(phat=False)).message


# --- décisions du 16/12/2026 -----------------------------------------------


def test_gcc_phat_is_the_default():
    assert AnalysisParams().phat is True


@pytest.mark.parametrize("window_ms", [5.0, 10.0, 19.9, 50.1])
def test_window_shorter_than_max_delay_plus_margin_is_refused(window_ms):
    # Fenêtre minimale = retard maximal recherché (15 ms) + 5 ms.
    with pytest.raises(ValueError, match="20"):
        AnalysisParams(window_ms=window_ms)


def test_minimum_window_follows_max_delay():
    AnalysisParams(window_ms=20.0)
    AnalysisParams(window_ms=15.0, max_delay_ms=10.0)


@pytest.mark.parametrize("kind", ["snare", "kick"])
def test_delay_near_search_limit_is_measured_with_minimum_window(kind):
    ref, close = make_session(kind, delay_ms=14.0, seed=2)
    r = measure(ref, close, FS, AnalysisParams(window_ms=20.0))
    assert r.status is Status.STABLE
    assert abs(r.delay_ms - 14.0) < 0.05


def test_negative_delay_is_reported_not_applicable():
    # Le micro rapproché arrive après la référence : on échange les rôles.
    ref, close = make_session("snare", delay_ms=1.5)
    r = measure(close, ref, FS, AnalysisParams())
    assert r.status is Status.NEGATIVE
    assert r.delay_ms == pytest.approx(-1.5, abs=0.01)


def test_delay_beyond_15ms_is_rejected():
    ref, close = make_session("snare", delay_ms=17.0)
    r = measure(ref, close, FS, AnalysisParams(window_ms=50.0))
    assert r.status is Status.REJECTED


def test_fewer_than_four_strikes_is_insufficient():
    ref, close = make_session("snare", n_hits=3)
    r = measure(ref, close, FS, AnalysisParams())
    assert r.status is Status.INSUFFICIENT


def test_distance_in_cm():
    ref, close = make_session("snare", delay_ms=3.0)
    r = measure(ref, close, FS, AnalysisParams())
    assert r.distance_cm == pytest.approx(3.0 * 34.3, abs=0.5)


# --- détection des frappes -------------------------------------------------


def test_onsets_one_per_strike_with_dead_time():
    _, close = make_session("snare", n_hits=8)
    onsets = detect_onsets(close, FS, threshold_db=-20.0, dead_time_ms=150.0)
    assert len(onsets) == 8
    assert np.all(np.diff(onsets) > 0.15 * FS)


# --- référence overheads (§ 4.5) -------------------------------------------


def test_reference_modes():
    a, b = np.ones(4), np.zeros(4)
    assert np.allclose(build_reference(a, b, "somme"), 0.5)
    assert np.allclose(build_reference(a, b, "oh_g"), 1.0)
    assert np.allclose(build_reference(a, b, "oh_d"), 0.0)


def test_overheads_not_equidistant_warns():
    oh_l, sn = make_session("snare", delay_ms=3.0, seed=1)
    oh_r, _ = make_session("snare", delay_ms=3.3, seed=1)
    diff_ms, warning = check_overheads(oh_l, oh_r, sn, FS, AnalysisParams())
    assert diff_ms == pytest.approx(0.3, abs=0.02)
    assert warning is not None and "non équidistants" in warning


def test_overheads_equidistant_no_warning():
    oh_l, sn = make_session("snare", delay_ms=3.0, seed=1)
    diff_ms, warning = check_overheads(oh_l, oh_l.copy(), sn, FS, AnalysisParams())
    assert warning is None


# --- quantification et erreur résiduelle (§ 4.6) --------------------------


def test_quantize_rounds_to_step_and_clamps():
    assert quantize(3.006, step_ms=0.02, max_ms=1000) == (pytest.approx(3.0), False)
    assert quantize(30.0, step_ms=0.1, max_ms=23.3) == (pytest.approx(23.3), True)
    assert quantize(-1.0, step_ms=0.1, max_ms=10) == (0.0, True)
    assert quantize(3.006, step_ms=None, max_ms=10) == (pytest.approx(3.006), False)


def test_quantize_below_console_minimum_chooses_off_or_minimum():
    # X32 : 0 (retard coupé) ou 0,3 ms minimum.
    assert quantize(0.1, step_ms=0.1, max_ms=500, min_ms=0.3)[0] == 0.0
    assert quantize(0.2, step_ms=0.1, max_ms=500, min_ms=0.3)[0] == pytest.approx(0.3)


def test_comb_first_notch():
    assert comb_f1(0.1) == pytest.approx(5000.0)
    assert comb_f1(-0.1) == pytest.approx(5000.0)
    assert math.isinf(comb_f1(0.0))


def test_residual_color_code():
    assert residual_color(math.inf) == "vert"
    assert residual_color(12_000) == "vert"
    assert residual_color(5_000) == "orange"
    assert residual_color(1_000) == "rouge"

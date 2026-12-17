import numpy as np
import pytest

from phasedrums.analysis.xcorr import cross_correlate, find_peak, parabolic_offset
from synth import FS, fractional_shift, snare_hit


def _pair(delay_samples, invert=False, seed=0):
    rng = np.random.default_rng(seed)
    close = np.zeros(2048)
    close[200 : 200 + 1000] = snare_hit(rng)[:1000]
    ref = fractional_shift(close, delay_samples)
    return (-ref if invert else ref), close


@pytest.mark.parametrize("phat", [False, True])
def test_lag_is_positive_when_reference_arrives_later(phat):
    ref, close = _pair(144)
    lags, corr = cross_correlate(ref, close, phat=phat)
    peak = find_peak(lags, corr, max_lag=720)
    assert peak.lag == pytest.approx(144, abs=0.01 * FS / 1000)
    assert not peak.inverted


@pytest.mark.parametrize("phat", [False, True])
def test_fractional_delay_is_resolved_below_a_tenth_of_sample(phat):
    ref, close = _pair(2.5)
    peak = find_peak(*cross_correlate(ref, close, phat=phat), max_lag=720)
    assert abs(peak.lag - 2.5) < 0.1


@pytest.mark.parametrize("phat", [False, True])
def test_inverted_polarity_gives_negative_peak(phat):
    ref, close = _pair(37.3, invert=True)
    peak = find_peak(*cross_correlate(ref, close, phat=phat), max_lag=720)
    assert peak.inverted
    assert abs(peak.lag - 37.3) < 0.1


def test_peak_outside_search_range_is_flagged_at_bound():
    ref, close = _pair(400)
    peak = find_peak(*cross_correlate(ref, close), max_lag=200)
    assert peak.at_bound


def test_parabolic_offset_on_symmetric_points_is_half():
    assert parabolic_offset(1.0, 2.0, 2.0) == pytest.approx(0.5)
    assert parabolic_offset(1.0, 2.0, 1.0) == pytest.approx(0.0)

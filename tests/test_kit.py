"""Analyse d'une batterie complète : référence OH, voies à recaler, contrôle des OH."""

import numpy as np
import pytest

from phasedrums.analysis.align import AnalysisParams, Status, measure, simulate_alignment
from phasedrums.analysis.kit import KitError, analyse_kit
from synth import FS, fractional_shift, make_session


def _kit(oh_r_extra_ms=0.0):
    """OH G et OH D reçoivent la caisse claire 3 ms (+ écart) après le micro rapproché."""
    oh_g, sn = make_session("snare", delay_ms=3.0, seed=1)
    oh_d = fractional_shift(sn, (3.0 + oh_r_extra_ms) * 1e-3 * FS)
    tom = fractional_shift(sn, -1.0 * 1e-3 * FS)  # piste factice qui arrive après
    return {"oh_g": oh_g, "oh_d": oh_d, "sn": sn, "tom1": tom}


def test_aligns_every_close_mic_against_oh_sum():
    res = analyse_kit(_kit(), FS)
    assert set(res.results) == {"sn", "tom1"}
    assert res.results["sn"].status is Status.STABLE
    assert res.results["sn"].delay_ms == pytest.approx(3.0, abs=0.01)
    assert res.oh_warning is None


def test_selected_roles_only():
    res = analyse_kit(_kit(), FS, roles=["sn"])
    assert list(res.results) == ["sn"]


def test_single_overhead_reference():
    res = analyse_kit(_kit(oh_r_extra_ms=0.5), FS, reference="oh_d", roles=["sn"])
    assert res.results["sn"].delay_ms == pytest.approx(3.5, abs=0.01)


def test_overheads_spread_is_reported():
    res = analyse_kit(_kit(oh_r_extra_ms=0.3), FS, roles=["sn"])
    assert res.oh_spread_ms == pytest.approx(0.3, abs=0.02)
    assert "non équidistants" in res.oh_warning


def test_missing_overhead_is_an_error():
    tracks = _kit()
    del tracks["oh_d"]
    with pytest.raises(KitError, match="oh_d"):
        analyse_kit(tracks, FS)


def test_single_overhead_is_enough_when_chosen_as_reference():
    tracks = _kit()
    del tracks["oh_d"]
    res = analyse_kit(tracks, FS, reference="oh_g", roles=["sn"])
    assert res.results["sn"].applicable
    assert res.oh_warning is not None  # contrôle des OH impossible


def test_unknown_role_is_an_error():
    with pytest.raises(KitError, match="tom9"):
        analyse_kit(_kit(), FS, roles=["tom9"])


def test_simulated_alignment_brings_close_mic_onto_reference():
    ref, close = make_session("snare", delay_ms=3.0, invert=True)
    r = measure(ref, close, FS, AnalysisParams())
    aligned = simulate_alignment(close, r)
    after = measure(ref, aligned, FS, AnalysisParams())
    assert abs(after.delay_ms) < 0.01
    assert after.inverted is False


def test_simulated_alignment_leaves_track_untouched_when_not_applicable():
    ref, close = make_session("snare", random_delays=True, seed=5)
    r = measure(ref, close, FS, AnalysisParams())
    assert np.array_equal(simulate_alignment(close, r), close)


def test_overheads_only_tells_what_to_do():
    tracks = _kit()
    with pytest.raises(KitError, match="caisse claire"):
        analyse_kit({"oh_g": tracks["oh_g"], "oh_d": tracks["oh_d"]}, FS)

"""Ligne de commande (spec § 9, phase 1) : python -m phasedrums analyse ..."""

import numpy as np
import pytest
import soundfile as sf

from phasedrums.__main__ import main
from synth import FS, fractional_shift, make_session


def _write_kit(tmp_path, mono=True):
    oh, sn = make_session("snare", delay_ms=3.0, seed=1)
    _, kick = make_session("kick", delay_ms=2.0, seed=2)
    oh = oh + fractional_shift(kick, 2.0e-3 * FS)
    tracks = {"oh_g": oh, "oh_d": oh, "sn": sn, "kick": kick}
    if mono:
        paths = []
        for name, x in tracks.items():
            p = tmp_path / f"{name}.wav"
            sf.write(p, x / 4, FS, subtype="FLOAT")
            paths.append(str(p))
        return paths
    p = tmp_path / "kit.wav"
    sf.write(p, np.stack(list(tracks.values()), axis=1) / 4, FS, subtype="FLOAT")
    return [str(p)]


def test_analyse_mono_files_named_by_role(tmp_path, capsys):
    code = main(["analyse", *_write_kit(tmp_path), "--ref", "oh", "--voies", "sn"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Caisse claire" in out and "3.000" in out and "stable" in out


def test_analyse_multitrack_with_channel_map(tmp_path, capsys):
    code = main(
        [
            "analyse",
            *_write_kit(tmp_path, mono=False),
            "--ref",
            "oh",
            "--voies",
            "sn,kick",
            "--canaux",
            "oh_g=1,oh_d=2,sn=3,kick=4",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "Grosse caisse" in out and "2.000" in out


def test_multitrack_without_map_is_a_clear_error(tmp_path, capsys):
    code = main(["analyse", *_write_kit(tmp_path, mono=False), "--voies", "sn"])
    err = capsys.readouterr().err
    assert code == 2
    assert "--canaux" in err
    assert "Traceback" not in err


def test_missing_file_is_a_clear_error(tmp_path, capsys):
    code = main(["analyse", str(tmp_path / "absent.wav")])
    assert code == 2
    assert "Traceback" not in capsys.readouterr().err


def test_direct_flag_selects_plain_correlation(tmp_path, capsys):
    from phasedrums.__main__ import _params, _parser

    args = _parser().parse_args(["analyse", "x.wav", "--direct"])
    assert _params(args).phat is False
    assert _params(_parser().parse_args(["analyse", "x.wav"])).phat is True


def test_report_reminds_one_strike_at_a_time(tmp_path, capsys):
    main(["analyse", *_write_kit(tmp_path), "--voies", "sn"])
    assert "une seule frappe à la fois" in capsys.readouterr().out


def test_version_flag_prints_package_version(capsys):
    from phasedrums import __version__

    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"phasedrums {__version__}"

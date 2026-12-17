"""Lecture des fichiers WAV (spec § 3.1)."""

import numpy as np
import pytest
import soundfile as sf

from phasedrums.audio.files import AudioFileError, load_wavs


def _write(path, data, fs=48_000):
    sf.write(path, data, fs, subtype="PCM_24")
    return path


def test_multitrack_wav(tmp_path):
    data = np.random.default_rng(0).uniform(-0.5, 0.5, (4800, 3))
    rec = load_wavs([_write(tmp_path / "kit.wav", data)])
    assert rec.fs == 48_000
    assert rec.tracks.shape == (4800, 3)
    assert rec.names == ["kit:1", "kit:2", "kit:3"]
    assert np.allclose(rec.tracks, data, atol=1e-6)


def test_several_mono_wavs_named_by_file(tmp_path):
    a = _write(tmp_path / "oh_g.wav", np.zeros(1000))
    b = _write(tmp_path / "sn.wav", np.ones(1000) * 0.1)
    rec = load_wavs([a, b])
    assert rec.names == ["oh_g", "sn"]
    assert rec.tracks.shape == (1000, 2)


def test_track_lookup_is_one_based(tmp_path):
    data = np.stack([np.zeros(10), np.ones(10) * 0.25], axis=1)
    rec = load_wavs([_write(tmp_path / "kit.wav", data)])
    assert np.allclose(rec.channel(2), 0.25, atol=1e-6)
    with pytest.raises(AudioFileError):
        rec.channel(3)


def test_different_sample_rates_are_refused(tmp_path):
    a = _write(tmp_path / "a.wav", np.zeros(1000), 48_000)
    b = _write(tmp_path / "b.wav", np.zeros(2000), 96_000)
    with pytest.raises(AudioFileError, match="fréquence"):
        load_wavs([a, b])


def test_different_lengths_are_refused(tmp_path):
    a = _write(tmp_path / "a.wav", np.zeros(1000))
    b = _write(tmp_path / "b.wav", np.zeros(1001))
    with pytest.raises(AudioFileError, match="durée"):
        load_wavs([a, b])


def test_several_files_must_be_mono(tmp_path):
    a = _write(tmp_path / "a.wav", np.zeros((1000, 2)))
    b = _write(tmp_path / "b.wav", np.zeros(1000))
    with pytest.raises(AudioFileError, match="mono"):
        load_wavs([a, b])


def test_unreadable_file_gives_clear_error(tmp_path):
    bad = tmp_path / "x.wav"
    bad.write_bytes(b"not a wav")
    with pytest.raises(AudioFileError, match="x.wav"):
        load_wavs([bad])

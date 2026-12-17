"""Capture multicanal, testée avec un faux module sounddevice (pas de matériel ici)."""

import sys
import types

import numpy as np
import pytest

from phasedrums.audio import capture


class _FakeStatus:
    def __init__(self, overflow=False):
        self.input_overflow = overflow

    def __bool__(self):
        return self.input_overflow


def _fake_sd(n_inputs=4, overflow_block=None, hostapi="ASIO"):
    sd = types.ModuleType("sounddevice")
    sd.opened = {}

    class InputStream:
        def __init__(self, *, device, channels, samplerate, dtype, blocksize, callback):
            sd.opened = dict(device=device, channels=channels, samplerate=samplerate)
            self.channels = channels
            self.callback = callback
            self.blocksize = blocksize

        def __enter__(self):
            # Bloc k : chaque canal c vaut (c + 1) * 0.1, pour vérifier la sélection.
            frames_total = int(sd.opened["samplerate"] * capture_duration[0])
            done, k = 0, 0
            while done < frames_total:
                n = min(self.blocksize, frames_total - done)
                block = np.tile((np.arange(self.channels) + 1) * 0.1, (n, 1)).astype("float32")
                self.callback(block, n, None, _FakeStatus(overflow_block == k))
                done += n
                k += 1
            return self

        def __exit__(self, *exc):
            return False

    sd.InputStream = InputStream
    sd.PortAudioError = type("PortAudioError", (Exception,), {})
    sd.sleep = lambda ms: None
    sd.query_devices = lambda: [
        {
            "name": "Micro",
            "max_input_channels": n_inputs,
            "hostapi": 0,
            "default_samplerate": 48000.0,
        },
        {"name": "Sortie", "max_input_channels": 0, "hostapi": 0, "default_samplerate": 48000.0},
    ]
    sd.query_hostapis = lambda: [{"name": hostapi}]
    return sd


capture_duration = [0.1]


@pytest.fixture
def fake_sd(monkeypatch):
    # Captures de 0,1 s pour des tests rapides : on abaisse la durée minimale.
    monkeypatch.setattr(capture, "MIN_DURATION_S", 0.1)

    def install(**kw):
        sd = _fake_sd(**kw)
        monkeypatch.setitem(sys.modules, "sounddevice", sd)
        return sd

    return install


def test_selected_channels_only_are_returned(fake_sd):
    sd = fake_sd()
    res = capture.record(device=0, channels=[2, 4], fs=48_000, duration_s=0.1)
    assert res.data.shape == (4800, 2)
    assert np.allclose(res.data[:, 0], 0.2) and np.allclose(res.data[:, 1], 0.4)
    assert sd.opened["channels"] == 4
    assert res.overflows == 0


def test_overflow_is_counted(fake_sd):
    fake_sd(overflow_block=0)
    res = capture.record(device=0, channels=[1], fs=48_000, duration_s=0.1)
    assert res.overflows == 1


def test_channel_beyond_device_inputs_is_refused(fake_sd):
    fake_sd(n_inputs=2)
    with pytest.raises(capture.AudioCaptureError, match="3"):
        capture.record(device=0, channels=[3], fs=48_000, duration_s=0.1)


@pytest.mark.parametrize("fs", [44_100, 192_000])
def test_unsupported_sample_rate_is_refused(fake_sd, fs):
    fake_sd()
    with pytest.raises(capture.AudioCaptureError, match="Fréquence"):
        capture.record(device=0, channels=[1], fs=fs, duration_s=0.1)


def test_input_devices_listing_and_asio_detection(fake_sd):
    fake_sd(hostapi="ASIO")
    devices = capture.list_input_devices()
    assert [d.name for d in devices] == ["Micro"]
    assert devices[0].is_asio


def test_progress_callback_reaches_100(fake_sd):
    fake_sd()
    seen = []
    capture.record(device=0, channels=[1], fs=48_000, duration_s=0.1, progress=seen.append)
    assert seen[-1] == 100


def test_portaudio_that_fails_to_start_gives_a_clear_error(monkeypatch, tmp_path):
    # Comme sounddevice sans serveur audio : Pa_Initialize échoue dès l'import.
    (tmp_path / "sounddevice.py").write_text(
        "class PortAudioError(Exception):\n"
        "    pass\n"
        "raise PortAudioError(\"Error initializing PortAudio: 'Can't connect to server'\")\n",
        encoding="utf-8",
    )
    monkeypatch.delitem(sys.modules, "sounddevice", raising=False)
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(capture.AudioCaptureError, match="PortAudio n'a pas pu démarrer"):
        capture.list_input_devices()

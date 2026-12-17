"""Affectation des voies en JSON (spec § 6.2, § 7) et journal (§ 7)."""
import logging

import pytest

from phasedrums import storage
from phasedrums.storage import Assignment, StorageError, Voice


@pytest.fixture(autouse=True)
def app_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PHASEDRUMS_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def _kit() -> Assignment:
    return Assignment(reference="somme", voices=(
        Voice("oh_g", 1), Voice("oh_d", 2), Voice("sn", 3, console=5),
        Voice("kick", 4, console=6, enabled=False)))


def test_assignment_roundtrip(tmp_path):
    path = tmp_path / "aff.json"
    storage.save_assignment(path, _kit())
    assert storage.load_assignment(path) == _kit()


def test_channel_lookup_by_role():
    kit = _kit()
    assert kit.channel_of("sn") == 3
    assert kit.channel_of("tom1") is None


@pytest.mark.parametrize("payload", [
    "pas du json",
    "[]",
    '{"version": 2, "reference": "somme", "voies": []}',
    '{"version": 1, "reference": "autre", "voies": []}',
    '{"version": 1, "reference": "somme", "voies": [], "extra": 1}',
    '{"version": 1, "reference": "somme", "voies": [{"role": "sn"}]}',
    '{"version": 1, "reference": "somme", "voies": [{"role": "sn", "canal": "3", "console": null, "actif": true}]}',
    '{"version": 1, "reference": "somme", "voies": [{"role": "sn", "canal": true, "console": null, "actif": true}]}',
    '{"version": 1, "reference": "somme", "voies": [{"role": "sn", "canal": 0, "console": null, "actif": true}]}',
    '{"version": 1, "reference": "somme", "voies": [{"role": "S N", "canal": 3, "console": null, "actif": true}]}',
    '{"version": 1, "reference": "somme", "voies": [{"role": "sn", "canal": 3, "console": null, "actif": 1}]}',
    ('{"version": 1, "reference": "somme", "voies": ['
     '{"role": "sn", "canal": 3, "console": null, "actif": true},'
     '{"role": "sn", "canal": 4, "console": null, "actif": true}]}'),
    ('{"version": 1, "reference": "somme", "voies": ['
     '{"role": "sn", "canal": 3, "console": null, "actif": true},'
     '{"role": "kick", "canal": 3, "console": null, "actif": true}]}'),
])
def test_invalid_assignment_is_rejected(tmp_path, payload):
    path = tmp_path / "bad.json"
    path.write_text(payload, encoding="utf-8")
    with pytest.raises(StorageError):
        storage.load_assignment(path)


def test_oversized_file_is_rejected(tmp_path):
    path = tmp_path / "big.json"
    path.write_bytes(b" " * (storage.MAX_JSON_BYTES + 1))
    with pytest.raises(StorageError, match="volumineux"):
        storage.load_assignment(path)


def test_missing_file_gives_clear_error(tmp_path):
    with pytest.raises(StorageError, match="introuvable"):
        storage.load_assignment(tmp_path / "absent.json")


def test_log_file_in_user_dir_with_rotation(app_home):
    logger = storage.setup_logging()
    logging.getLogger("phasedrums.test").info("bonjour")
    for h in logger.handlers:
        h.flush()
    assert "bonjour" in (app_home / "phasedrums.log").read_text(encoding="utf-8")
    handler = next(h for h in logger.handlers if hasattr(h, "maxBytes"))
    assert handler.maxBytes == 1_000_000


def test_check_assignment_applies_file_rules_to_memory_objects():
    dup = Assignment(reference="somme", voices=(Voice("sn", 3), Voice("kick", 3)))
    with pytest.raises(StorageError, match="double"):
        storage.check_assignment(dup)
    storage.check_assignment(_kit())

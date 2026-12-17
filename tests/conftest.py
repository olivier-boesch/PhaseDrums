import pytest


@pytest.fixture(autouse=True)
def _isolated_app_home(tmp_path, monkeypatch):
    """Aucun test n'écrit dans le vrai dossier utilisateur (~/.phasedrums)."""
    monkeypatch.setenv("PHASEDRUMS_HOME", str(tmp_path / "phasedrums-home"))

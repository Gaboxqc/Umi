import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def _no_real_data(tmp_path, monkeypatch):
    """Her memory and conversation (data/) are personal: relative data paths in tests land in a temp
    folder, never in the repo's data/."""
    import umi.history
    import umi.memory
    monkeypatch.setattr(umi.history, "REPO_DIR", tmp_path)
    monkeypatch.setattr(umi.memory, "REPO_DIR", tmp_path)

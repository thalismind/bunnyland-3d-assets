from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN_SRC = ROOT / "server" / "src"

if PLUGIN_SRC.exists():
    sys.path.insert(0, str(PLUGIN_SRC))


@pytest.fixture(autouse=True)
def isolated_media_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("BUNNYLAND_MEDIA_DIR", str(tmp_path / "media"))

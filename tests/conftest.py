"""Shared pytest fixtures: keep ambient anime-jp env vars out of tests."""
from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("ANIME_JP_", "NYAA_", "JIMAKU_API_")):
            monkeypatch.delenv(name, raising=False)

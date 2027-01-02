"""Shared fixtures."""

import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import yaml


@pytest.fixture(autouse=True)
def _restore_root_logger() -> Iterator[None]:
    """setup_logging() replaces the root logger's level and handlers."""
    root = logging.getLogger()
    level, handlers = root.level, root.handlers[:]
    yield
    root.setLevel(level)
    root.handlers[:] = handlers


@pytest.fixture
def make_chart() -> Callable[..., Path]:
    """Create charts_dir/<name>/Chart.yaml; extra arguments override its fields."""

    def _make(charts_dir: Path, name: str, /, **fields: object) -> Path:
        chart_dir = charts_dir / name
        chart_dir.mkdir(parents=True)
        metadata = {
            "apiVersion": "v2",
            "name": name,
            "version": "1.0.0",
            "appVersion": "1.0.0",
            **fields,
        }
        (chart_dir / "Chart.yaml").write_text(yaml.dump(metadata))
        return chart_dir

    return _make

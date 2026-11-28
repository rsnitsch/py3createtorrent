#!/usr/bin/env python3
"""
Copyright (C) 2010-2026 Robert Nitsch
Licensed according to LGPL v3.
"""

import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


def _get_version() -> str:
    try:
        # Installed as a package (uv tool, pipx, pip, editable install)
        return version("py3createtorrent")
    except PackageNotFoundError:  # pragma: no cover
        # Executed directly from source tree
        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        if pyproject.is_file():
            with pyproject.open("rb") as f:
                data = tomllib.load(f)
            return str(data["project"]["version"])
        return "unknown"


__version__ = _get_version()

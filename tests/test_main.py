#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path

import pytest

from py3createtorrent import main


def test_main_magnet_option(sample_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main([str(sample_file), "--output", str(tmp_path), "--magnet", ""])
    captured = capsys.readouterr()

    magnet_line = next(line for line in captured.out.splitlines() if "Magnet URI:" in line)
    magnet_uri = magnet_line.split("Magnet URI:", 1)[1].strip()
    assert magnet_uri.startswith("magnet:?xt=urn:btih:")
    assert "&dn=" not in magnet_uri
    assert "&xl=" not in magnet_uri
    assert "&tr=" not in magnet_uri


def test_main_invalid_magnet_spec_exits(sample_file: Path, tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main([str(sample_file), "--output", str(tmp_path), "--magnet", "invalid_token"])
    assert exc_info.value.code == 1


def test_main_summary_output(sample_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main([str(sample_file), "--output", str(tmp_path)])
    captured = capsys.readouterr()

    expected_outputs = [
        "Successfully created torrent:",
        "Output:",
        "Protocol:",
        "Size:",
        "Pieces:",
        "Comment:",
        "Private:",
        "Creation date:",
        "DHT bootstrap nodes:",
        "Webseeds:",
        "Primary tracker:",
        "Backup trackers:",
        "Magnet URI:",
    ]
    for expected in expected_outputs:
        assert expected in captured.out, f"CLI stdout is missing '{expected}'"


def test_main_exits_on_missing_target(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.dat"
    with pytest.raises(SystemExit) as exc_info:
        main([str(missing), "--output", str(tmp_path)])
    assert exc_info.value.code == 1

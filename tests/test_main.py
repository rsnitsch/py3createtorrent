#!/usr/bin/env python3
from __future__ import annotations

import logging
from pathlib import Path

import pytest

from py3createtorrent import main


@pytest.mark.parametrize("flag", ["-f", "--force"])
def test_main_deprecated_force_overwrites_and_warns(
    sample_file: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    flag: str,
) -> None:
    output_path = tmp_path / "existing.torrent"
    output_path.write_bytes(b"original content")

    with caplog.at_level(logging.WARNING):
        main([str(sample_file), "--output", str(output_path), flag])

    assert output_path.read_bytes() != b"original content"
    assert "deprecated" in caplog.text
    assert "--overwrite" in caplog.text


def test_main_help_hides_deprecated_force(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0

    help_output = capsys.readouterr().out
    assert "--force" not in help_output
    assert " -f" not in help_output


def test_main_deprecated_date_disabled(
    sample_file: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        main([str(sample_file), "--output", str(tmp_path), "-d", "-2"])

    captured = capsys.readouterr()
    assert "Creation date:       (none)" in captured.out
    assert "deprecated" in caplog.text


def test_main_invalid_date_exits(sample_file: Path, tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main([str(sample_file), "--output", str(tmp_path), "--date", "not-a-date"])
    assert exc_info.value.code == 1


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
        "Trackers:",
        "Magnet URI:",
    ]
    for expected in expected_outputs:
        assert expected in captured.out, f"CLI stdout is missing '{expected}'"


def test_main_exits_on_missing_target(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.dat"
    with pytest.raises(SystemExit) as exc_info:
        main([str(missing), "--output", str(tmp_path)])
    assert exc_info.value.code == 1

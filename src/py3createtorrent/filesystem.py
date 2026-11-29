#!/usr/bin/env python3
"""
Copyright (C) 2010-2026 Robert Nitsch
Licensed according to LGPL v3.
"""

import logging
import os
import re
from pathlib import Path

from .models import FileEntry

logger = logging.getLogger(__name__)


def _normalize_path_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def compile_exclude_rules(
    target: Path,
    exclude: list[Path],
    exclude_pattern: list[str],
    exclude_pattern_ci: list[str],
) -> tuple[set[str], list[re.Pattern[str]]]:
    """
    Validate and compile explicit path exclusions and regular expression exclusions.
    """
    if target.is_file() and (exclude or exclude_pattern or exclude_pattern_ci):
        logger.warning("Excluding paths is not possible when creating a torrent for a single file.")
        return set(), []

    excluded_paths: set[str] = set()
    for path in exclude:
        if not path.exists():
            logger.warning("You're excluding a path that does not exist: '%s'", path)
        excluded_paths.add(_normalize_path_key(path))

    compiled_patterns: list[re.Pattern[str]] = []
    for raw_pattern in exclude_pattern:
        try:
            compiled_patterns.append(re.compile(raw_pattern))
        except re.error as exc:
            raise ValueError(f"Invalid regular expression '{raw_pattern}': {exc}") from exc

    for raw_pattern in exclude_pattern_ci:
        try:
            compiled_patterns.append(re.compile(raw_pattern, re.IGNORECASE))
        except re.error as exc:
            raise ValueError(f"Invalid case-insensitive regular expression '{raw_pattern}': {exc}") from exc

    return excluded_paths, compiled_patterns


def scan_target(
    target: Path,
    excluded_paths: set[str] | None = None,
    excluded_patterns: list[re.Pattern[str]] | None = None,
) -> list[FileEntry]:
    """
    Scan target file or directory and return FileEntry items sorted by raw UTF-8
    path component bytes, matching BEP 52's bencoded 'file tree' traversal order.
    """
    if target.is_file():
        return [FileEntry(abs_path=target, rel_parts=[target.name], size=target.stat().st_size)]

    if not target.is_dir():
        raise FileNotFoundError(f"Target '{target}' is neither a file nor a directory.")

    excluded_paths = excluded_paths or set()
    excluded_patterns = excluded_patterns or []

    root_resolved = target.resolve()
    if _normalize_path_key(root_resolved) in excluded_paths:
        raise ValueError(f"Cannot exclude the target directory itself: '{target}'")

    entries: list[FileEntry] = []
    visited_dirs: set[Path] = set()

    def _walk(current_dir: Path) -> None:
        resolved_dir = current_dir.resolve()
        if resolved_dir in visited_dirs:
            logger.warning("Skipping symlink '%s', because its target has already been processed.", current_dir)
            return
        visited_dirs.add(resolved_dir)

        children = sorted(current_dir.iterdir(), key=lambda p: p.name.encode("utf-8"))
        for child in children:
            norm_key = _normalize_path_key(child)
            rel_posix = child.relative_to(target).as_posix()

            if norm_key in excluded_paths:
                logger.debug("Skipping '%s' due to explicit exclusion.", rel_posix)
                continue

            if any(rx.search(rel_posix) for rx in excluded_patterns):
                logger.debug("Skipping '%s' due to pattern exclusion.", rel_posix)
                continue

            if child.is_dir():
                _walk(child)
            elif child.is_file():
                rel_parts = list(child.relative_to(target).parts)
                entries.append(FileEntry(abs_path=child, rel_parts=rel_parts, size=child.stat().st_size))

    _walk(target)
    return entries


def resolve_output_path(output: Path | None, torrent_name: str) -> Path:
    default_filename = f"{torrent_name}.torrent"
    if output is None:
        return Path.cwd() / default_filename

    resolved = output.resolve()
    if resolved.is_dir():
        return resolved / default_filename

    if not resolved.parent.is_dir():
        raise FileNotFoundError(f"Output directory does not exist: {resolved.parent}")

    return resolved

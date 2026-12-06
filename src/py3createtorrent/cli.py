#!/usr/bin/env python3
"""
Copyright (C) 2010-2026 Robert Nitsch
Licensed according to LGPL v3.
"""

import argparse
import datetime
import logging
import math
import sys
import urllib.error
from pathlib import Path
from typing import Any

from ._version import __version__
from .magnet import build_magnet_uri, parse_magnet_uri_spec
from .models import DEFAULT_BEST_TRACKERS_URL, DEFAULT_MAGNET_SPEC, KIB, MIB, ProtocolVersion, TorrentSpec
from .torrent import create_torrent

logger = logging.getLogger(__name__)


def parse_date(value: str) -> datetime.datetime | None:
    """
    Parse a CLI date specification into a datetime object, or None if disabled.
    """
    normalized = value.strip().lower()

    if normalized == "-1":
        logger.warning(
            "Passing '-1' to '-d' / '--date' is deprecated and will be removed in a future release. "
            "Use 'now' (or omit the option) instead."
        )
        return datetime.datetime.now(datetime.UTC)

    if normalized == "-2":
        logger.warning(
            "Passing '-2' to '-d' / '--date' is deprecated and will be removed in a future release. "
            "Use 'disabled' instead."
        )
        return None

    if normalized == "now":
        return datetime.datetime.now(datetime.UTC)
    if normalized == "disabled":
        return None

    if normalized.isdigit():
        return datetime.datetime.fromtimestamp(int(normalized), tz=datetime.UTC)

    try:
        dt = datetime.datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(
            f"Invalid date '{value}'. Expected 'now', 'disabled', a Unix timestamp, "
            "or an ISO 8601 date (e.g. '2026-11-28 14:30')."
        ) from exc

    if dt.timestamp() < 0:
        raise ValueError(f"Invalid date '{value}': Dates before 1970-01-01 UTC are not supported.")
    return dt


def print_summary(
    output_path: Path,
    metainfo: dict[str, Any],
    total_size: int,
    protocol: ProtocolVersion,
    magnet_uri: str | None = None,
) -> None:
    """
    Print the py3createtorrent summary to stdout.
    """
    print("Successfully created torrent:")

    if "announce-list" in metainfo:
        trackers = [t for tier in metainfo["announce-list"] for t in tier]
    elif "announce" in metainfo:
        trackers = [metainfo["announce"]]
    else:
        trackers = None

    if not trackers:
        trackers_section = "  Trackers:            (none)"
    elif len(trackers) == 1:
        trackers_section = f"  Trackers:            {trackers[0]}"
    else:
        trackers_block = "\n".join(f"    {t}" for t in trackers)
        trackers_section = f"  Trackers:\n{trackers_block}"

    piece_length = metainfo["info"]["piece length"]
    piece_count = math.ceil(total_size / piece_length)

    if total_size > 10 * MIB:
        size_str = f"{total_size / MIB:.2f} MiB"
    else:
        size_str = f"{total_size // KIB} KiB"

    if "creation date" in metainfo:
        creation_date = datetime.datetime.fromtimestamp(metainfo["creation date"]).isoformat(" ")
    else:
        creation_date = "(none)"

    is_private = "yes" if metainfo["info"].get("private") == 1 else "no"

    summary = (
        f"  Output:              {output_path}\n"
        f"  Protocol:            {protocol.value}\n"
        f"  Size:                {size_str}\n"
        f"  Pieces:              {piece_count} x {piece_length // KIB} KiB\n"
        f"  Comment:             {metainfo.get('comment', '(none)')}\n"
        f"  Private:             {is_private}\n"
        f"  Creation date:       {creation_date}\n"
        f"  DHT bootstrap nodes: {metainfo.get('nodes', '(none)')}\n"
        f"  Webseeds:            {metainfo.get('url-list', '(none)')}\n"
        f"{trackers_section}"
    )
    if magnet_uri is not None:
        summary += f"\n  Magnet URI:          {magnet_uri}"
    print(summary)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="py3createtorrent",
        description="Create classic v1, modern v2 or hybrid torrents (BEP 52).",
        usage="%(prog)s <target> [-t tracker_url] [options ...]",
        epilog=f"You are using py3createtorrent v{__version__}",
    )

    parser.add_argument(
        "target",
        type=Path,
        help="File or folder for which to create a torrent",
    )

    # 1. Output & Protocol
    core_group = parser.add_argument_group("output & protocol options")
    core_group.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        metavar="PATH",
        help="Set the filename and/or output directory of the created file. [default: <name>.torrent]",
    )
    core_group.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help="Overwrite existing .torrent files instead of aborting.",
    )
    core_group.add_argument(
        "-f",
        "--force",
        action="store_true",
        default=False,
        help=argparse.SUPPRESS,
    )
    core_group.add_argument(
        "--protocol",
        type=ProtocolVersion,
        choices=list(ProtocolVersion),
        default=ProtocolVersion.HYBRID,
        help="BitTorrent protocol version to generate. [default: hybrid]",
    )
    core_group.add_argument(
        "-p",
        "--piece-length",
        type=int,
        default=0,
        help="Set piece size in KiB (must be a power of two). [default: 0 = automatic]",
    )
    core_group.add_argument(
        "-P",
        "--private",
        action="store_true",
        default=False,
        help="Set the private flag to disable DHT and PEX.",
    )
    core_group.add_argument(
        "--magnet",
        type=str,
        default=DEFAULT_MAGNET_SPEC,
        metavar="SPEC",
        help=(
            "Configure the magnet URI printed in the summary using a comma-separated list of "
            f"'dn', 'xl', 'tN', 'wsN' (or '' for xt only). [default: {DEFAULT_MAGNET_SPEC}]"
        ),
    )

    # 2. Trackers, Nodes & Webseeds
    network_group = parser.add_argument_group("tracker & peer discovery options")
    network_group.add_argument(
        "-t",
        "--tracker",
        metavar="TRACKER_URL",
        action="append",
        dest="trackers",
        default=[],
        help="Add one or multiple tracker (announce) URLs (supports 'bestN').",
    )
    network_group.add_argument(
        "--best-trackers-url",
        metavar="URL",
        type=str,
        default=DEFAULT_BEST_TRACKERS_URL,
        help=f"URL used to fetch trackers when using 'bestN'. [default: {DEFAULT_BEST_TRACKERS_URL}]",
    )
    network_group.add_argument(
        "--node",
        metavar="HOST,PORT",
        action="append",
        dest="nodes",
        default=[],
        help="Add one or multiple DHT bootstrap nodes.",
    )
    network_group.add_argument(
        "--webseed",
        metavar="WEBSEED_URL",
        action="append",
        dest="webseeds",
        default=[],
        help="Add one or multiple HTTP/FTP URLs as seeds (GetRight-style).",
    )

    # 3. Torrent Metainfo
    meta_group = parser.add_argument_group("metainfo options")
    meta_group.add_argument(
        "-n",
        "--name",
        type=str,
        default=None,
        help="Set the name of the torrent. [default: <basename of target>]",
    )
    meta_group.add_argument(
        "-c",
        "--comment",
        type=str,
        default=None,
        help="Add a comment.",
    )
    meta_group.add_argument(
        "-s",
        "--source",
        type=str,
        default=None,
        help="Add a source tag.",
    )
    meta_group.add_argument(
        "-d",
        "--date",
        type=str,
        default="now",
        metavar="DATE",
        help="'now', 'disabled', a date like '2026-11-28 14:30' or a UNIX timestamp. [default: now]",
    )
    meta_group.add_argument(
        "--no-created-by",
        action="store_true",
        default=False,
        help="Omit the 'created by' field from the torrent metainfo.",
    )

    # 4. File Filtering
    filter_group = parser.add_argument_group("file exclusion options")
    filter_group.add_argument(
        "-e",
        "--exclude",
        type=Path,
        action="append",
        dest="exclude",
        default=[],
        metavar="PATH",
        help="Exclude a specific path (can be repeated to exclude multiple paths).",
    )
    filter_group.add_argument(
        "--exclude-pattern",
        type=str,
        action="append",
        dest="exclude_pattern",
        default=[],
        metavar="REGEXP",
        help="Exclude paths matching a regular expression (can be repeated to use multiple patterns).",
    )
    filter_group.add_argument(
        "--exclude-pattern-ci",
        type=str,
        action="append",
        dest="exclude_pattern_ci",
        default=[],
        metavar="REGEXP",
        help="Same as --exclude-pattern but case-insensitive.",
    )

    # 5. Execution & Info
    misc_group = parser.add_argument_group("execution & general options")
    misc_group.add_argument(
        "--threads",
        type=int,
        default=None,
        metavar="N",
        help="Number of worker threads used for hashing. [default: automatic]",
    )
    verbosity_group = misc_group.add_mutually_exclusive_group()
    verbosity_group.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        default=False,
        help="Only print errors.",
    )
    verbosity_group.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=False,
        help="Enable debug logging output.",
    )
    misc_group.add_argument(
        "--version",
        action="version",
        version=f"py3createtorrent v{__version__}",
    )

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    try:
        _run(argv)
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        sys.exit(130)


def _run(argv: list[str] | None = None) -> None:
    args = parse_args(argv)

    if args.verbose:
        log_level = logging.DEBUG
    elif args.quiet:
        log_level = logging.ERROR
    else:
        log_level = logging.INFO

    logging.basicConfig(
        level=log_level,
        format="%(levelname)s: %(message)s",
    )

    logger.debug("py3createtorrent version: %s", __version__)

    if args.force:
        logger.warning(
            "The '-f' / '--force' option is deprecated and will be removed in a future release. "
            "Use '--overwrite' instead."
        )

    try:
        spec = TorrentSpec(
            target=args.target,
            trackers=args.trackers,
            best_trackers_url=args.best_trackers_url,
            nodes=args.nodes,
            webseeds=args.webseeds,
            exclude=args.exclude,
            exclude_pattern=args.exclude_pattern,
            exclude_pattern_ci=args.exclude_pattern_ci,
            piece_length=args.piece_length,
            private=args.private,
            protocol=args.protocol,
            threads=args.threads,
            output=args.output,
            overwrite=args.overwrite or args.force,
            name=args.name,
            comment=args.comment,
            source=args.source,
            date=parse_date(args.date),
            created_by=not args.no_created_by,
        )
        magnet_spec = parse_magnet_uri_spec(args.magnet)
        output_path, metainfo, total_size = create_torrent(spec)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        logger.error("%s", exc)
        sys.exit(1)

    if not args.quiet:
        magnet_uri = build_magnet_uri(metainfo, magnet_spec)
        print_summary(output_path, metainfo, total_size, spec.protocol, magnet_uri=magnet_uri)

#!/usr/bin/env python3
"""
Cross-platform benchmark runner for py3createtorrent and other popular torrent creation tools.

Copyright (C) 2010-2026 Robert Nitsch
Licensed according to LGPL v3.
"""

from __future__ import annotations

import argparse
import json
import logging
import platform
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_FILE = REPO_ROOT / "benchmark.torrent"
DEFAULT_JSON_OUT = REPO_ROOT / "benchmark.json"
DEFAULT_PLOT_OUT = REPO_ROOT / "docs" / "benchmark.png"
DEFAULT_README = REPO_ROOT / "README.rst"

README_TABLE_START = ".. benchmark-table-start"
README_TABLE_END = ".. benchmark-table-end"

VERSION_PATTERN = re.compile(r"v?\d+\.\d+(?:\.\d+)?(?:[a-zA-Z0-9.-]*)?")


@dataclass(frozen=True, slots=True)
class ToolSpec:
    key: str
    display_name: str
    executables: tuple[str, ...]
    version_args: tuple[str, ...]
    highlight: bool = False


@dataclass(frozen=True, slots=True)
class ResolvedTool:
    spec: ToolSpec
    executable: str
    version: str
    label: str
    command: str


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    label: str
    mean: float
    stddev: float
    min_time: float
    max_time: float
    highlight: bool


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        key="buildtorrent",
        display_name="buildtorrent",
        executables=("buildtorrent",),
        version_args=("--version",),
    ),
    ToolSpec(
        key="mktorrent",
        display_name="mktorrent",
        executables=("mktorrent",),
        version_args=("-h",),
    ),
    ToolSpec(
        key="py3createtorrent",
        display_name="py3createtorrent",
        executables=("py3createtorrent",),
        version_args=("--version",),
        highlight=True,
    ),
    ToolSpec(
        key="mkbrr",
        display_name="mkbrr",
        executables=(
            str(REPO_ROOT / "mkbrr.exe"),
            str(REPO_ROOT / "mkbrr"),
            "mkbrr",
        ),
        version_args=("version",),
    ),
    ToolSpec(
        key="torf",
        display_name="torf-cli",
        executables=("torf",),
        version_args=("--version",),
    ),
    ToolSpec(
        key="torrenttools",
        display_name="torrenttools",
        executables=("torrenttools",),
        version_args=("--version",),
    ),
    ToolSpec(
        key="transmission-create",
        display_name="transmission-create",
        executables=("transmission-create",),
        version_args=("--version",),
    ),
)


def find_executable(candidates: tuple[str, ...]) -> str | None:
    """Resolve the first available executable as an absolute path."""
    for candidate in candidates:
        candidate_path = Path(candidate)
        if candidate_path.is_file():
            return str(candidate_path.resolve())
        found = shutil.which(candidate)
        if found is not None:
            return str(Path(found).resolve())
    return None


def query_tool_version(cmd: list[str]) -> str:
    """Query a tool's version string via subprocess."""
    logger.debug("query_tool_version: cmd = %s", cmd)
    try:
        proc = subprocess.run(  # noqa: S603
            cmd,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Failed to query version for %s: %s", cmd[0], exc)
        return "unknown"

    output = f"{proc.stdout}\n{proc.stderr}".strip()
    match = VERSION_PATTERN.search(output)
    if match:
        return match.group(0)

    logger.debug("Could not parse version from output of %s: %r", cmd, output)
    return "unknown"


def quote_arg(value: str) -> str:
    """Quote a command-line argument appropriately for the current OS."""
    if platform.system() == "Windows":
        return subprocess.list2cmdline([value])
    return shlex.quote(value)


def build_tool_command(
    key: str,
    executable_prefix: str,
    target: Path,
    out_file: Path,
    piece_exp: int,
    threads: int,
) -> str:
    """Construct the benchmark command string for hyperfine."""
    piece_bytes = 2**piece_exp
    piece_kib = piece_bytes // 1024
    piece_mib = piece_kib // 1024

    target_quoted = quote_arg(str(target))
    out = quote_arg(str(out_file))

    if key == "py3createtorrent":
        return f"{executable_prefix} --protocol v1 -p {piece_kib} -o {out} --threads {threads} {target_quoted}"
    if key == "mkbrr":
        return f"{executable_prefix} create -l {piece_exp} -o {out} --workers {threads} {target_quoted}"
    if key == "torf":
        return f"{executable_prefix} {target_quoted} --threads {threads} --max-piece-size {piece_mib} -o {out}"
    if key == "torrenttools":
        return f"{executable_prefix} create {target_quoted} -l {piece_exp} -o {out} --threads {threads}"
    if key == "mktorrent":
        return f"{executable_prefix} -l {piece_exp} -t {threads} -o {out} {target_quoted}"
    if key == "buildtorrent":
        # buildtorrent is single-threaded, expects piece size in bytes, and requires a non-empty -a
        return f"{executable_prefix} -a http://example.com -l {piece_bytes} {target_quoted} {out}"
    if key == "transmission-create":
        # transmission-create is single-threaded and expects piece size in KiB (-s)
        return f"{executable_prefix} -s {piece_kib} -o {out} {target_quoted}"

    raise ValueError(f"Unsupported tool key: {key}")


def discover_tools(
    target: Path,
    out_file: Path,
    piece_exp: int,
    threads: int,
) -> list[ResolvedTool]:
    """Detect installed torrent tools, query their versions, and build hyperfine commands."""
    resolved: list[ResolvedTool] = []

    for spec in TOOL_SPECS:
        executable = find_executable(spec.executables)
        if executable is None:
            logger.warning("Tool '%s' not found in PATH — skipping.", spec.display_name)
            continue

        version = query_tool_version([executable, *spec.version_args])
        label = f"{spec.display_name} {version}" if version != "unknown" else spec.display_name
        command = build_tool_command(
            key=spec.key,
            executable_prefix=quote_arg(executable),
            target=target,
            out_file=out_file,
            piece_exp=piece_exp,
            threads=threads,
        )
        logger.info("Found %s (%s)", label, executable)
        logger.debug("Command for %s: %s", label, command)
        resolved.append(
            ResolvedTool(
                spec=spec,
                executable=executable,
                version=version,
                label=label,
                command=command,
            )
        )

    return resolved


def build_prepare_command(out_file: Path, cooldown_seconds: int, drop_caches: bool) -> str:
    """Build a cross-platform hyperfine --prepare command."""
    system = platform.system()
    steps: list[str] = []

    if drop_caches:
        if system == "Windows":
            rammap = find_executable(("rammap", "rammap64"))
            if rammap is not None:
                steps.append(f"{quote_arg(rammap)} -Et")
            else:
                logger.warning("rammap not found in PATH — OS file cache will not be cleared.")
        elif system == "Linux":
            steps.append("sync && sudo sh -c 'echo 3 > /proc/sys/vm/drop_caches'")
        else:
            logger.warning("Cache dropping is not implemented for %s.", system)

    py_exe = quote_arg(str(Path(sys.executable).resolve()))
    out_str = repr(str(out_file))
    cleanup_and_sleep = (
        f"import pathlib, time; pathlib.Path({out_str}).unlink(missing_ok=True); time.sleep({cooldown_seconds})"
    )
    steps.append(f"{py_exe} -c {quote_arg(cleanup_and_sleep)}")

    separator = " & " if system == "Windows" else " && "
    return separator.join(steps)


def run_hyperfine(
    tools: list[ResolvedTool],
    json_out: Path,
    out_file: Path,
    warmup: int,
    runs: int,
    cooldown: int,
    drop_caches: bool,
    extra_args: list[str],
) -> None:
    """Execute hyperfine and export results to JSON."""
    hyperfine_exe = find_executable(("hyperfine",))
    if hyperfine_exe is None:
        raise FileNotFoundError("hyperfine is not installed or not found in PATH.")

    prepare_cmd = build_prepare_command(out_file, cooldown, drop_caches)
    cmd: list[str] = [
        hyperfine_exe,
        "--warmup",
        str(warmup),
        "--runs",
        str(runs),
        "--prepare",
        prepare_cmd,
        "--export-json",
        str(json_out),
    ]

    for tool in tools:
        cmd.extend(["-n", tool.label, tool.command])

    cmd.extend(extra_args)

    logger.info("Running hyperfine benchmark (%d warmup, %d runs)...", warmup, runs)
    logger.debug("hyperfine command: %s", cmd)
    subprocess.run(cmd, check=True)  # noqa: S603


def load_results(json_path: Path) -> list[BenchmarkResult]:
    """Load and parse hyperfine JSON results (schema v1 and v2) sorted by mean runtime (ascending)."""
    raw: dict[str, Any] = json.loads(json_path.read_text(encoding="utf-8"))
    results: list[BenchmarkResult] = []
    schema_version = raw.get("schema_version", 1)

    for entry in raw["results"]:
        if schema_version >= 2:
            label = str(entry.get("name") or entry["command"])
            stats = entry["summary"]["time_wall_clock"]
        else:
            label = str(entry["command"])
            stats = entry

        results.append(
            BenchmarkResult(
                label=label,
                mean=float(stats["mean"]),
                stddev=float(stats.get("stddev") or 0.0),
                min_time=float(stats["min"]),
                max_time=float(stats["max"]),
                highlight=label.lower().startswith("py3createtorrent"),
            )
        )

    return sorted(results, key=lambda r: r.mean)


def generate_plot(results: list[BenchmarkResult], plot_out: Path, title: str) -> None:
    """Render a horizontal bar chart sorted by mean runtime with py3createtorrent highlighted."""
    labels = [r.label for r in results]
    means = [r.mean for r in results]
    stddevs = [r.stddev for r in results]
    colors = ["#2563EB" if r.highlight else "#9CA3AF" for r in results]

    fig_height = max(3.2, 0.85 * len(results) + 1.4)
    fig, ax = plt.subplots(figsize=(9, fig_height), dpi=150)

    y_pos = list(range(len(results)))
    bars = ax.barh(
        y_pos,
        means,
        xerr=stddevs,
        height=0.58,
        color=colors,
        edgecolor="none",
        ecolor="#374151",
        capsize=4,
        error_kw={"linewidth": 1.2},
        zorder=3,
    )

    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels, fontsize=10.5)
    for tick_label, result in zip(ax.get_yticklabels(), results, strict=True):
        if result.highlight:
            tick_label.set_fontweight("bold")
            tick_label.set_color("#1E3A8A")

    # Fastest tool at the top
    ax.invert_yaxis()

    max_extent = max(r.mean + r.stddev for r in results)
    ax.set_xlim(0, max_extent * 1.28)
    ax.set_xlabel("Mean Wall Time [s] (lower is better)", fontsize=10, labelpad=8)
    ax.set_title(title, fontsize=12, fontweight="bold", pad=12, loc="left")

    ax.xaxis.grid(True, linestyle="--", alpha=0.5, color="#D1D5DB", zorder=0)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#D1D5DB")
    ax.spines["bottom"].set_color("#D1D5DB")

    # Annotate bars with mean ± stddev
    text_offset = max_extent * 0.02
    for bar, result in zip(bars, results, strict=True):
        x_pos = result.mean + result.stddev + text_offset
        y_center = bar.get_y() + bar.get_height() / 2
        text = f"{result.mean:.3f} ± {result.stddev:.3f} s"
        ax.text(
            x_pos,
            y_center,
            text,
            va="center",
            ha="left",
            fontsize=9.5,
            fontweight="bold" if result.highlight else "normal",
            color="#1E3A8A" if result.highlight else "#374151",
        )

    fig.tight_layout()
    plot_out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(plot_out, bbox_inches="tight")
    plt.close(fig)
    logger.info("Saved benchmark plot to %s", plot_out)


def build_rst_table(results: list[BenchmarkResult]) -> str:
    """Format benchmark results as an aligned reStructuredText simple table."""
    baseline = next((r for r in results if r.highlight), results[0])

    headers = ("Command", "Mean Wall Time [s]", "Change", "Factor")
    rows: list[tuple[str, str, str, str]] = []

    for r in results:
        cmd_col = f"``{r.label}``"
        time_col = f"{r.mean:.3f} ± {r.stddev:.3f}"
        if r is baseline:
            change_col = ""
            factor_col = "1"
        else:
            pct = ((r.mean - baseline.mean) / baseline.mean) * 100.0
            change_col = f"{pct:+.1f}%"
            factor_col = f"{r.mean / baseline.mean:.2f}"
        rows.append((cmd_col, time_col, change_col, factor_col))

    col_widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) for i in range(len(headers))]
    border = " ".join("=" * w for w in col_widths)

    def _fmt_row(values: tuple[str, ...]) -> str:
        return " ".join(val.ljust(col_widths[i]) for i, val in enumerate(values)).rstrip()

    lines = [border, _fmt_row(headers), border]
    lines.extend(_fmt_row(row) for row in rows)
    lines.append(border)
    return "\n".join(lines)


def update_readme_table(readme_path: Path, table_rst: str) -> None:
    """Replace the benchmark table between marker comments in README.rst."""
    content = readme_path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"({re.escape(README_TABLE_START)}\r?\n).*?(\r?\n{re.escape(README_TABLE_END)})",
        re.DOTALL,
    )
    if not pattern.search(content):
        raise ValueError(f"Could not find markers '{README_TABLE_START}' and '{README_TABLE_END}' in {readme_path}.")

    updated = pattern.sub(rf"\1\n{table_rst}\n\2", content, count=1)
    readme_path.write_text(updated, encoding="utf-8")
    logger.info("Updated benchmark table in %s", readme_path)


def parse_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(
        description="Run cross-platform torrent creation benchmarks, plot results, and update README.rst.",
    )
    parser.add_argument(
        "--target",
        type=Path,
        required=True,
        help="Directory or file containing benchmark test data.",
    )
    parser.add_argument(
        "--out-file",
        type=Path,
        default=DEFAULT_OUT_FILE,
        help="Temporary output .torrent file path.",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=16,
        help="Number of hashing threads/workers. [default: 16]",
    )
    parser.add_argument(
        "--piece-exp",
        type=int,
        default=23,
        help="Piece size exponent (2^N bytes, e.g. 23 = 8 MiB). [default: 23]",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=1,
        help="Number of hyperfine warmup runs. [default: 1]",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=5,
        help="Number of hyperfine benchmark runs. [default: 5]",
    )
    parser.add_argument(
        "--cooldown",
        type=int,
        default=10,
        help="Cooldown in seconds before each run. [default: 10]",
    )
    parser.add_argument(
        "--no-drop-caches",
        action="store_true",
        help="Skip OS file cache clearing before each run.",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=DEFAULT_JSON_OUT,
        help="Path to hyperfine JSON output.",
    )
    parser.add_argument(
        "--plot-out",
        type=Path,
        default=DEFAULT_PLOT_OUT,
        help="Path to the generated PNG plot.",
    )
    parser.add_argument(
        "--plot-title",
        type=str,
        default="Torrent Creation Benchmark (8 MiB pieces, 16 threads)",
        help="Title displayed on the generated plot.",
    )
    parser.add_argument(
        "--readme",
        type=Path,
        default=DEFAULT_README,
        help="Path to README.rst to update.",
    )
    parser.add_argument(
        "--plot-only",
        action="store_true",
        help="Skip running hyperfine and regenerate plot/README from existing --json-out.",
    )
    parser.add_argument(
        "--skip-readme",
        action="store_true",
        help="Do not modify README.rst.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable debug logging output.",
    )
    return parser.parse_known_args(argv)


def main(argv: list[str] | None = None) -> None:
    args, extra_hyperfine_args = parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    try:
        if not args.plot_only:
            if not args.target.exists():
                raise FileNotFoundError(f"Benchmark target does not exist: {args.target}")

            tools = discover_tools(
                target=args.target,
                out_file=args.out_file,
                piece_exp=args.piece_exp,
                threads=args.threads,
            )
            if not tools:
                raise RuntimeError("No torrent creation tools were found.")

            run_hyperfine(
                tools=tools,
                json_out=args.json_out,
                out_file=args.out_file,
                warmup=args.warmup,
                runs=args.runs,
                cooldown=args.cooldown,
                drop_caches=not args.no_drop_caches,
                extra_args=extra_hyperfine_args,
            )

        results = load_results(args.json_out)
        if not results:
            raise RuntimeError(f"No benchmark results found in {args.json_out}")

        generate_plot(results, args.plot_out, args.plot_title)

        if not args.skip_readme:
            table_rst = build_rst_table(results)
            update_readme_table(args.readme, table_rst)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        logger.error("%s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()

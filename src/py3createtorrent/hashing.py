#!/usr/bin/env python3
"""
Copyright (C) 2010-2026 Robert Nitsch
Licensed according to LGPL v3.
"""

import functools
import hashlib
import logging
import os
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import BLOCK_SIZE, KIB, MIB, READ_CHUNK_SIZE, FileEntry

logger = logging.getLogger(__name__)


def is_power_of_two(n: int) -> bool:
    return n > 0 and (n & (n - 1)) == 0


def calculate_piece_length(size: int) -> int:
    """
    Calculate a power-of-two piece length between 16 KiB and 64 MiB.
    """
    if size <= 0:
        raise ValueError(f"Size must be greater than 0 (got {size})")

    if size < 16 * KIB:
        return 16 * KIB

    piece_length = 256 * KIB

    while size / piece_length > 2000:
        piece_length *= 2

    while size / piece_length < 8:
        piece_length //= 2

    return max(min(piece_length, 64 * MIB), 16 * KIB)


@functools.lru_cache(maxsize=32)
def _zero_subtree_hash(depth: int) -> bytes:
    """
    Compute the BEP 52 zero hash at a given tree depth:
    depth 0 (16 KiB leaf) = 32 zero bytes,
    depth d = SHA256(zero(d-1) || zero(d-1)).
    """
    h = b"\x00" * 32
    for _ in range(depth):
        h = hashlib.sha256(h + h, usedforsecurity=False).digest()
    return h


def merkle_root(hashes: list[bytes], pad_to: int | None = None, leaf_depth: int = 0) -> bytes:
    """
    Compute the SHA-256 Merkle tree root according to BEP 52.
    Pads the layer with the appropriate zero-subtree hashes for `leaf_depth`
    up to `pad_to` (if given) or up to the next power of two.
    """
    if not hashes:
        return _zero_subtree_hash(leaf_depth)

    layer = list(hashes)
    target_len = pad_to if pad_to is not None else (1 << (len(layer) - 1).bit_length())

    if len(layer) < target_len:
        pad_hash = _zero_subtree_hash(leaf_depth)
        layer.extend([pad_hash] * (target_len - len(layer)))

    while len(layer) > 1:
        next_layer: list[bytes] = []
        for i in range(0, len(layer), 2):
            next_layer.append(hashlib.sha256(layer[i] + layer[i + 1], usedforsecurity=False).digest())
        layer = next_layer

    return layer[0]


@dataclass(slots=True)
class _ChunkResult:
    v1_hashes: bytes
    v2_piece_hashes: list[bytes]


@dataclass(slots=True)
class _FileSegment:
    abs_path: Path
    file_offset: int
    length: int


def _hash_file_slice(
    file_path: Path,
    start_offset: int,
    length: int,
    piece_length: int,
    include_v1: bool,
    include_v2: bool,
    pad_last_piece_v1: bool,
) -> _ChunkResult:
    """
    Worker function executed in a thread pool to hash a piece-aligned byte range
    [start_offset, start_offset + length) of a single file for v1 and/or v2.
    """
    read_size = min(piece_length, READ_CHUNK_SIZE)
    blocks_per_piece = piece_length // BLOCK_SIZE

    v1_pieces = bytearray()
    v1_hasher = hashlib.sha1(usedforsecurity=False) if include_v1 else None
    v1_bytes_in_piece = 0

    v2_piece_hashes: list[bytes] = []
    v2_current_piece_blocks: list[bytes] = []
    v2_block_hasher = hashlib.sha256(usedforsecurity=False) if include_v2 else None
    v2_bytes_in_block = 0

    remaining = length
    with file_path.open("rb") as fh:
        if start_offset > 0:
            fh.seek(start_offset)

        while remaining > 0:
            chunk = fh.read(min(read_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            mv = memoryview(chunk)

            # 1. v1 SHA-1 piece hashing
            if v1_hasher is not None:
                offset = 0
                while offset < len(mv):
                    needed = piece_length - v1_bytes_in_piece
                    take = min(needed, len(mv) - offset)
                    v1_hasher.update(mv[offset : offset + take])
                    v1_bytes_in_piece += take
                    offset += take

                    if v1_bytes_in_piece == piece_length:
                        v1_pieces.extend(v1_hasher.digest())
                        v1_hasher = hashlib.sha1(usedforsecurity=False)
                        v1_bytes_in_piece = 0

            # 2. v2 SHA-256 16 KiB Merkle leaf hashing
            if include_v2 and v2_block_hasher is not None:
                offset = 0
                while offset < len(mv):
                    if v2_bytes_in_block == 0 and (len(mv) - offset) >= BLOCK_SIZE:
                        v2_current_piece_blocks.append(
                            hashlib.sha256(mv[offset : offset + BLOCK_SIZE], usedforsecurity=False).digest()
                        )
                        offset += BLOCK_SIZE
                    else:
                        needed = BLOCK_SIZE - v2_bytes_in_block
                        take = min(needed, len(mv) - offset)
                        v2_block_hasher.update(mv[offset : offset + take])
                        v2_bytes_in_block += take
                        offset += take

                        # Defensive code against exotic file systems where a read NOT at EOF
                        # does not return the requested number of bytes.
                        if v2_bytes_in_block == BLOCK_SIZE:  # pragma: no cover
                            v2_current_piece_blocks.append(v2_block_hasher.digest())
                            v2_block_hasher = hashlib.sha256(usedforsecurity=False)
                            v2_bytes_in_block = 0

                    if len(v2_current_piece_blocks) == blocks_per_piece:
                        v2_piece_hashes.append(
                            merkle_root(v2_current_piece_blocks, pad_to=blocks_per_piece, leaf_depth=0)
                        )
                        v2_current_piece_blocks.clear()

    # Finalize trailing partial piece at EOF
    if include_v2 and v2_block_hasher is not None:
        if v2_bytes_in_block > 0:
            v2_current_piece_blocks.append(v2_block_hasher.digest())
        if v2_current_piece_blocks:
            # For files < piece_length, compute root directly from unpadded blocks;
            # otherwise pad to blocks_per_piece.
            if start_offset == 0 and length < piece_length:
                v2_piece_hashes.append(merkle_root(v2_current_piece_blocks, leaf_depth=0))
            else:
                v2_piece_hashes.append(merkle_root(v2_current_piece_blocks, pad_to=blocks_per_piece, leaf_depth=0))

    if v1_hasher is not None and v1_bytes_in_piece > 0:
        if pad_last_piece_v1:
            pad_len = piece_length - v1_bytes_in_piece
            zero_mv = memoryview(b"\x00" * min(pad_len, read_size))
            rem_pad = pad_len
            while rem_pad > 0:
                step = min(rem_pad, len(zero_mv))
                v1_hasher.update(zero_mv[:step])
                rem_pad -= step
        v1_pieces.extend(v1_hasher.digest())

    return _ChunkResult(v1_hashes=bytes(v1_pieces), v2_piece_hashes=v2_piece_hashes)


def _hash_v1_stream_slice(segments: list[_FileSegment], piece_length: int) -> bytes:
    """
    Hash a contiguous range of pieces spanning one or more files without padding.
    """
    v1_pieces = bytearray()
    hasher = hashlib.sha1(usedforsecurity=False)
    bytes_in_piece = 0
    read_size = min(piece_length, READ_CHUNK_SIZE)

    for seg in segments:
        remaining = seg.length
        with seg.abs_path.open("rb") as fh:
            if seg.file_offset > 0:
                fh.seek(seg.file_offset)
            while remaining > 0:
                chunk = fh.read(min(read_size, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                mv = memoryview(chunk)
                offset = 0
                while offset < len(mv):
                    needed = piece_length - bytes_in_piece
                    take = min(needed, len(mv) - offset)
                    hasher.update(mv[offset : offset + take])
                    bytes_in_piece += take
                    offset += take

                    if bytes_in_piece == piece_length:
                        v1_pieces.extend(hasher.digest())
                        hasher = hashlib.sha1(usedforsecurity=False)
                        bytes_in_piece = 0

    if bytes_in_piece > 0:
        v1_pieces.extend(hasher.digest())

    return bytes(v1_pieces)


def hash_files(
    entries: list[FileEntry],
    piece_length: int,
    is_single_file: bool,
    include_v1: bool,
    include_v2: bool,
    align_to_piece_boundaries: bool,
    max_workers: int | None = None,
) -> tuple[bytes | None, list[dict[str, Any]] | None, dict[bytes, bytes]]:
    """
    Hash all files in a single pass over disk I/O using a ThreadPoolExecutor,
    computing v1 SHA-1 pieces/files and/or v2 SHA-256 Merkle roots and piece layers.
    """
    cpu_count = os.cpu_count()
    if cpu_count is None and max_workers is None:
        logger.warning("Cannot determine the number of logical CPUs. Using 4 threads as fallback...")
    workers = max_workers or min(32, (cpu_count or 4))

    # Target ~16 MiB per parallel slice, always aligned to piece_length
    pieces_per_slice = max(1, (16 * MIB) // piece_length)
    slice_bytes = pieces_per_slice * piece_length

    with ThreadPoolExecutor(max_workers=workers) as executor:
        # Pure v1 multi-file torrents concatenate files without piece-boundary padding
        if include_v1 and not include_v2 and not align_to_piece_boundaries and not is_single_file:
            v1_files_stream: list[dict[str, Any]] = []
            slice_futures: list[Future[bytes]] = []
            current_segments: list[_FileSegment] = []
            bytes_in_slice = 0

            for entry in entries:
                logger.debug("Scheduling v1 stream: %s", "/".join(entry.rel_parts))
                v1_files_stream.append({"length": entry.size, "path": entry.rel_parts})
                file_offset = 0
                rem_file = entry.size
                while rem_file > 0:
                    take = min(slice_bytes - bytes_in_slice, rem_file)
                    current_segments.append(_FileSegment(entry.abs_path, file_offset, take))
                    file_offset += take
                    rem_file -= take
                    bytes_in_slice += take

                    if bytes_in_slice == slice_bytes:
                        slice_futures.append(executor.submit(_hash_v1_stream_slice, current_segments, piece_length))
                        current_segments = []
                        bytes_in_slice = 0

            if current_segments:
                slice_futures.append(executor.submit(_hash_v1_stream_slice, current_segments, piece_length))

            return b"".join(f.result() for f in slice_futures), v1_files_stream, {}

        blocks_per_piece = piece_length // BLOCK_SIZE
        piece_depth = blocks_per_piece.bit_length() - 1
        last_non_empty_idx = max((i for i, e in enumerate(entries) if e.size > 0), default=-1)

        # Submit all slice tasks across all files
        file_tasks: list[tuple[int, FileEntry, list[Future[_ChunkResult]], bool]] = []
        for idx, entry in enumerate(entries):
            logger.debug("Scheduling hash tasks: %s", "/".join(entry.rel_parts))
            if entry.size == 0:
                file_tasks.append((idx, entry, [], False))
                continue

            needs_v1_pad = (
                include_v1
                and align_to_piece_boundaries
                and not is_single_file
                and idx < last_non_empty_idx
                and (entry.size % piece_length != 0)
            )

            futures: list[Future[_ChunkResult]] = []
            offset = 0
            while offset < entry.size:
                chunk_len = min(slice_bytes, entry.size - offset)
                is_last_slice = (offset + chunk_len) == entry.size
                futures.append(
                    executor.submit(
                        _hash_file_slice,
                        entry.abs_path,
                        offset,
                        chunk_len,
                        piece_length,
                        include_v1,
                        include_v2,
                        needs_v1_pad and is_last_slice,
                    )
                )
                offset += chunk_len

            file_tasks.append((idx, entry, futures, needs_v1_pad))

        # Collect results in deterministic file/offset order
        v1_pieces = bytearray()
        v1_files: list[dict[str, Any]] = []
        piece_layers: dict[bytes, bytes] = {}

        for idx, entry, futures, needs_v1_pad in file_tasks:
            if include_v1 and not is_single_file:
                v1_files.append({"length": entry.size, "path": entry.rel_parts})

            if entry.size == 0:
                continue

            all_v2_piece_hashes: list[bytes] = []
            for fut in futures:
                res: _ChunkResult = fut.result()
                if include_v1:
                    v1_pieces.extend(res.v1_hashes)
                if include_v2:
                    all_v2_piece_hashes.extend(res.v2_piece_hashes)

            if include_v1 and needs_v1_pad:
                pad_len = piece_length - (entry.size % piece_length)
                v1_files.append(
                    {
                        "attr": "p",
                        "length": pad_len,
                        "path": [".pad", str(pad_len)],
                    }
                )

            if include_v2:
                if entry.size <= piece_length:
                    # Single-piece (or sub-piece) file: all_v2_piece_hashes[0] is already the root
                    entry.v2_pieces_root = all_v2_piece_hashes[0]
                else:
                    root = merkle_root(all_v2_piece_hashes, leaf_depth=piece_depth)
                    entry.v2_pieces_root = root
                    if len(all_v2_piece_hashes) > 1:
                        piece_layers[root] = b"".join(all_v2_piece_hashes)

    return (
        bytes(v1_pieces) if include_v1 else None,
        (None if (not include_v1 or is_single_file) else v1_files),
        piece_layers,
    )

#!/bin/sh
fallocate -l 10G ~/benchmark.dat
uv run --with=matplotlib --isolated scripts/benchmark.py --cooldown 10 --warmup 1 --runs 5 --target ~/benchmark.dat --out-file ~/benchmark.dat.torrent

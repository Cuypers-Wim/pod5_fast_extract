#!/usr/bin/env python3
"""
Minimal POD5 CLI: build read->file map and extract via `pod5 filter`.

Examples
--------
# 1) Build an index (read_id -> file) from a run directory and save JSON
python pod5_fast_extract.py build run_dir/ --out-map read_to_file.json

# 2) Filter using a prebuilt map
python pod5_fast_extract.py filter --map read_to_file.json --ids ids.txt \
  --out-dir subsets --chunk-size 4000 --threads 4 --dry-run

# 3) Filter by building the map on the fly (no separate map file)
python pod5_fast_extract.py filter run_dir/ --ids ids.txt --out-dir subsets
"""

from __future__ import annotations

import argparse
import json
import sys
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

from pod5 import Reader  # pip install pod5

# ---------- file discovery ----------

def iter_pod5_files(paths) -> List[Path]:
    """Return list of .pod5 files from a path or list of paths (dirs or files)."""
    if isinstance(paths, (str, Path)):
        paths = [paths]
    out: List[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            out.extend(p.rglob("*.pod5"))
        elif p.suffix.lower() == ".pod5" and p.is_file():
            out.append(p)
    return out

# ---------- index build / IO ----------

def build_read_map(paths) -> Dict[str, str]:
    """Return dict: read_id (str) -> file path (str). Keeps first occurrence."""
    read_to_file: Dict[str, str] = {}
    for f in iter_pod5_files(paths):
        try:
            with Reader(str(f)) as r:
                for rec in r.reads():
                    rid = str(rec.read_id)
                    read_to_file.setdefault(rid, str(f))  # keep first file
        except Exception as e:
            print(f"[warn] skipping {f}: {e}", file=sys.stderr)
    return read_to_file

def save_map_json(mapping: Dict[str, str], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mapping), encoding="utf-8")

def load_map_json(path: Path) -> Dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8"))

def load_ids_file(path: Path) -> List[str]:
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]

# ---------- internal plan (not exposed as a subcommand) ----------

def group_reads_by_file(read_to_file: Dict[str, str], target_ids: List[str]) -> Dict[str, List[str]]:
    """Return {file_path: [read_id,...]} using only reads present in the map."""
    plan = defaultdict(list)
    missing = 0
    for rid in target_ids:
        f = read_to_file.get(rid)
        if f is None:
            missing += 1
            continue
        plan[f].append(rid)
    if missing:
        print(f"[plan] {missing} target IDs were not found in the index.", file=sys.stderr)
    return dict(plan)

# ---------- extraction via `pod5 filter` ----------

def run_pod5_filter(
    plan: Dict[str, List[str]],
    out_dir: Path,
    chunk_size: int = 4000,
    threads: Optional[int] = None,
    dry_run: bool = True,
    keep_ids_files: bool = False,
) -> None:
    """
    For each source file in `plan` ({file_path: [read_id,...]}), write the read IDs
    to a temporary .txt and call `pod5 filter --ids <that_file> --output <out.pod5>`.
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    # Treat non-positive as "no chunking"
    if chunk_size is None or chunk_size <= 0:
        chunk_size = 10**9

    for src_file, ids in plan.items():
        src = Path(src_file)
        if not ids:
            continue

        total = len(ids)
        for idx in range(0, total, chunk_size):
            chunk = ids[idx: idx + chunk_size]
            part = "" if total <= chunk_size else f".part{(idx // chunk_size) + 1}"

            out_path = out_dir / f"{src.stem}.filtered{part}.pod5"
            ids_path = out_dir / f".{src.stem}.ids{part}.txt"  # one ID per line
            ids_path.write_text("\n".join(chunk) + "\n", encoding="utf-8")

            cmd = [
                "pod5", "filter", str(src),
                "--ids", str(ids_path),
                "--missing-ok",
                "--output", str(out_path),
            ]
            if threads and threads > 0:
                cmd += ["--threads", str(threads)]

            if dry_run:
                print("DRY-RUN:", " ".join(cmd))
            else:
                print("EXEC   :", " ".join(cmd))
                subprocess.run(cmd, check=True)
                if not keep_ids_files:
                    try:
                        ids_path.unlink()
                    except OSError:
                        pass

    print("Dry-run complete." if dry_run else "Done.")

# ---------- CLI ----------

def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    # build
    p_build = sub.add_parser("build", help="Scan POD5 files and write read->file JSON map")
    p_build.add_argument("inputs", nargs="+", help="Run directory(s) and/or .pod5 files")
    p_build.add_argument("--out-map", required=True, help="Output path (JSON) for read->file map")

    # filter (map required OR inputs to build on the fly)
    p_filter = sub.add_parser("filter", help="Filter reads by IDs using a map (or build one on the fly)")
    p_filter.add_argument("inputs", nargs="*", help="Run dir(s)/.pod5 files (used if --map not given)")
    p_filter.add_argument("--map", help="Path to read->file JSON map from 'build'")
    p_filter.add_argument("--ids", required=True, help="Text file with one read_id per line")
    p_filter.add_argument("--out-dir", default="subsets", help="Directory for filtered outputs")
    p_filter.add_argument("--chunk-size", type=int, default=4000, help="IDs per command (per file)")
    p_filter.add_argument("--threads", type=int, default=None, help="Threads for the `pod5 filter` command")
    p_filter.add_argument("--dry-run", action="store_true", help="Print commands without running")
    p_filter.add_argument("--keep-ids-files", action="store_true", help="Keep temp *.ids.txt files")

    return p.parse_args(argv)

def main(argv=None) -> int:
    args = parse_args(argv)

    if args.cmd == "build":
        mapping = build_read_map(args.inputs)
        print(f"Indexed {len(mapping):,} reads.", file=sys.stderr)
        save_map_json(mapping, Path(args.out_map))
        print(f"Wrote {args.out_map}", file=sys.stderr)
        return 0

    if args.cmd == "filter":
        if args.map:
            mapping = load_map_json(Path(args.map))
        else:
            if not args.inputs:
                print("error: provide either --map or one/more input paths", file=sys.stderr)
                return 2
            mapping = build_read_map(args.inputs)
            print(f"[filter] Built map on the fly: {len(mapping):,} reads.", file=sys.stderr)

        ids = load_ids_file(Path(args.ids))
        if not ids:
            print("error: --ids file is empty", file=sys.stderr)
            return 2

        plan = group_reads_by_file(mapping, ids)
        run_pod5_filter(
            plan=plan,
            out_dir=Path(args.out_dir),
            chunk_size=args.chunk_size,   # <— used here
            threads=args.threads,
            dry_run=args.dry_run,
            keep_ids_files=args.keep_ids_files,
        )
        return 0

    raise AssertionError("unreachable")

if __name__ == "__main__":
    sys.exit(main())

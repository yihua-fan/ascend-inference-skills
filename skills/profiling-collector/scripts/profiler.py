#!/usr/bin/env python3
"""Parse the configured, flushed profiling directory with the local torch_npu."""
import argparse
from pathlib import Path


def original_directory(raw):
    path = Path(raw)
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("path must be an existing absolute profiling directory")
    if path.resolve() != path:
        raise ValueError("use the original absolute directory, without symlink or .. components")
    if not any(path.iterdir()):
        raise ValueError("profiling directory is empty")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", required=True, help="exact effective torch_profiler_dir in the service filesystem")
    args = parser.parse_args()
    try:
        path = original_directory(args.path)
    except ValueError as exc:
        parser.error(str(exc))
    from torch_npu.profiler.profiler import analyse
    print(f"Analysing configured directory: {path}", flush=True)
    analyse(str(path))
    print("analyse returned; verify this run's parsed files and non-empty events before reporting success.", flush=True)


if __name__ == "__main__":
    main()

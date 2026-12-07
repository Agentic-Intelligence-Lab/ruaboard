"""Command-line entry point for RUABoard.

Usage:
  # Start RUABoard server (supports all standard TensorBoard flags):
  python -m ruaboard --logdir runs/ruaboard_demo --port 6006

  # Import existing CleanRUA trajectory folders via RUAWriter.add_xxx():
  python -m ruaboard import --src runs/depth_isolated_v1 --dst runs/ruaboard_demo --only-success
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _ensure_local_tensorboard_first() -> None:
    repo_root = str(Path(__file__).resolve().parent.parent)
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)


def _run_import(argv: list[str]) -> int:
    _ensure_local_tensorboard_first()
    from ruaboard.importer import import_cleanrua_directory, import_cleanrua_run

    parser = argparse.ArgumentParser(
        prog="ruaboard import",
        description="Convert CleanRUA run folder(s) into RUABoard tfevents logs.",
    )
    parser.add_argument("--src", required=True, help="Source run dir or root dir.")
    parser.add_argument("--dst", required=True, help="Destination logdir.")
    parser.add_argument(
        "--only-success",
        action="store_true",
        help="Import only successful episodes when scanning a directory.",
    )
    parser.add_argument(
        "--task", default=None, help="Optional substring filter on task name."
    )
    parser.add_argument(
        "--limit", type=int, default=20, help="Max episodes to import."
    )
    parser.add_argument(
        "--copy-media",
        action="store_true",
        help="Copy images/videos instead of zero-copy linking.",
    )
    args = parser.parse_args(argv)

    src = Path(args.src)
    if (src / "trajectory.jsonl").is_file():
        res = [
            import_cleanrua_run(
                src, Path(args.dst) / src.name, copy_media=args.copy_media
            )
        ]
    else:
        res = import_cleanrua_directory(
            src,
            args.dst,
            only_success=args.only_success,
            task_filter=args.task,
            limit=args.limit,
            copy_media=args.copy_media,
        )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    _ensure_local_tensorboard_first()
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "import":
        return _run_import(args[1:])

    # Default window title to RUABoard if user did not pass --window_title
    if not any(a == "--window_title" or a.startswith("--window_title=") for a in args):
        args = ["--window_title=RUABoard", *args]

    # Default reload_interval to 1s for responsive real-time streaming
    if not any(a == "--reload_interval" or a.startswith("--reload_interval=") for a in args):
        args = ["--reload_interval=1", *args]

    sys.argv = [sys.argv[0], *args]
    from tensorboard import main as tb_main

    tb_main.run_main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

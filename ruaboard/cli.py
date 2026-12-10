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


def _quiet_global_init(main_lib) -> None:
    """Run TensorBoard's global init while dropping the TensorFlow-not-found notice."""
    import contextlib
    import io

    buf = io.StringIO()
    try:
        with contextlib.redirect_stderr(buf):
            main_lib.global_init()
    finally:
        for line in buf.getvalue().splitlines(keepends=True):
            if "TensorFlow installation not found" not in line:
                sys.stderr.write(line)


def _install_ruaboard_branding(program) -> None:
    """Replace TensorBoard's startup chatter with the RUABoard banner."""
    from ruaboard.banner import print_banner

    program._DATA_SERVER_ADVISORY_MESSAGE = ""

    def _print_serving_message(server) -> None:
        flags = server._flags
        print_banner(
            server.get_url(),
            localhost_only=flags.host is None and not flags.bind_all,
        )

    program.WerkzeugServer.print_serving_message = _print_serving_message


def _serve() -> None:
    import importlib

    from absl import app

    # Import real submodules (not `tensorboard`'s lazy attribute proxies) so patches stick.
    default = importlib.import_module("tensorboard.default")
    main_lib = importlib.import_module("tensorboard.main_lib")
    program = importlib.import_module("tensorboard.program")
    base_plugin = importlib.import_module("tensorboard.plugins.base_plugin")

    _quiet_global_init(main_lib)
    _install_ruaboard_branding(program)
    tb = program.TensorBoard(plugins=default.get_plugins())
    try:
        app.run(tb.main, flags_parser=tb.configure)
    except base_plugin.FlagsError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def main(argv: list[str] | None = None) -> int:
    _ensure_local_tensorboard_first()
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--version"]:
        from ruaboard import __version__

        print(f"RUABoard {__version__}")
        return 0
    if args and args[0] == "import":
        return _run_import(args[1:])

    # Default window title to RUABoard if user did not pass --window_title
    if not any(a == "--window_title" or a.startswith("--window_title=") for a in args):
        args = ["--window_title=RUABoard", *args]

    # Default reload_interval to 1s for responsive real-time streaming
    if not any(a == "--reload_interval" or a.startswith("--reload_interval=") for a in args):
        args = ["--reload_interval=1", *args]

    sys.argv = [sys.argv[0], *args]
    _serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

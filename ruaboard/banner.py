"""Startup banner for RUABoard ("RUA" in the FIGlet `ANSI Shadow` font)."""

from __future__ import annotations

import os
import sys

# "RUA" in the FIGlet "ANSI Shadow" font (textkool.com / patorjk TAAG), keeping rows
# 1, 2, 3 and 5 of the original 6 so the letters stay hollow but span only four lines.
_LOGO = (
    "██████╗ ██╗   ██╗ █████╗ ",
    "██╔══██╗██║   ██║██╔══██╗",
    "██████╔╝██║   ██║███████║",
    "██║  ██║╚██████╔╝██║  ██║",
)
_LOGO_WIDTH = max(len(line) for line in _LOGO)


def _use_color(stream) -> bool:
    return bool(getattr(stream, "isatty", lambda: False)()) and "NO_COLOR" not in os.environ


def _colorize(line: str) -> str:
    """Apply a left-to-right cyan -> violet 24-bit gradient."""
    start, end = (56, 189, 248), (167, 139, 250)
    out = []
    for i, ch in enumerate(line):
        if ch == " ":
            out.append(ch)
            continue
        t = i / max(1, _LOGO_WIDTH - 1)
        r, g, b = (round(s + (e - s) * t) for s, e in zip(start, end))
        out.append(f"\033[38;2;{r};{g};{b}m{ch}")
    return "".join(out) + "\033[0m"


def print_banner(url: str, *, localhost_only: bool = False, stream=None) -> None:
    """Print the RUA logo with the dashboard title and serving URL beside it."""
    stream = stream or sys.stderr
    from ruaboard import __version__

    color = _use_color(stream)
    bold = (lambda s: f"\033[1m{s}\033[0m") if color else (lambda s: s)
    dim = (lambda s: f"\033[2m{s}\033[0m") if color else (lambda s: s)

    side = {
        0: bold("Robot-Use Agent Dashboard") + dim(f"  v{__version__}"),
        1: f"Running at {bold(url)}",
        2: dim("Press CTRL+C to quit"),
    }
    if localhost_only:
        side[3] = dim("Localhost only; pass --bind_all to expose to the network")

    stream.write("\n")
    for i, line in enumerate(_LOGO):
        logo = _colorize(line) if color else line
        extra = side.get(i)
        stream.write(f"  {logo}   {extra}\n" if extra else f"  {logo}\n".rstrip() + "\n")
    stream.write("\n")
    stream.flush()

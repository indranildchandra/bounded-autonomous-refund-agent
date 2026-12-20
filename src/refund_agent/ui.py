"""Terminal output helpers. ANSI colour when writing to a terminal, plain text otherwise."""

from __future__ import annotations

import os
import sys
from decimal import Decimal

# NO_COLOR and FORCE_COLOR follow the no-color.org and force-color.org conventions.
_COLOR = bool(os.getenv("FORCE_COLOR")) or (sys.stdout.isatty() and not os.getenv("NO_COLOR"))
_CODES = {"red": 31, "green": 32, "yellow": 33, "blue": 34, "magenta": 35, "cyan": 36, "grey": 90, "bold": 1}


def c(text: object, *styles: str) -> str:
    if not _COLOR or not styles:
        return str(text)
    codes = ";".join(str(_CODES[s]) for s in styles)
    return f"\033[{codes}m{text}\033[0m"


def rule(title: str = "") -> str:
    width = 96
    if not title:
        return c("-" * width, "grey")
    return c(f"-- {title} " + "-" * max(0, width - len(title) - 4), "grey")


def money(value: Decimal | float | int | str | None) -> str:
    if value is None or value == "":
        return "-"
    return f"Rs {Decimal(str(value)):,.2f}"

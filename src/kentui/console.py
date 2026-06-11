"""Shared Rich Console instance for kentui CLI.

All CLI modules and the RichHandler in __main__.py import from here.
A single Console ensures Rich's internal renderer can coordinate
progress bars and log messages on the same output stream.
"""
import sys
from rich.console import Console

console = Console(stderr=True, highlight=False)

"""Local book conversion."""

from importlib.metadata import version

from .convert import convert

__version__ = version("scanbook-ocr")

__all__ = ["convert"]

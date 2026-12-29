"""Merges the exposure brackets and panoramas that Facet found into new photos."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("facet-merge")
except PackageNotFoundError:  # run from a copy that was never installed
    __version__ = "0"

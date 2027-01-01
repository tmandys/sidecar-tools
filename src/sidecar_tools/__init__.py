"""Profile-driven sidecar creation and independent dop/xmp format modules."""
from importlib import import_module

from ._version import __version__

__all__ = ["Sidecar", "create_sidecar", "serialize_sidecar", "sidecar_path"]


def __getattr__(name):
    if name in __all__:
        value = getattr(import_module(".sidecars", __name__), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

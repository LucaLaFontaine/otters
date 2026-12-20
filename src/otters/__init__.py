try:
    from importlib.metadata import version as _pkg_version
    __version__ = _pkg_version("otters")
except Exception:
    __version__ = "unknown"

from .wrangle.time_tools import str2dt


def __getattr__(name):
    if name in {"import_config", "formatData"}:
        from .wrangle.file_loader import import_config, formatData

        globals()["import_config"] = import_config
        globals()["formatData"] = formatData
        return globals()[name]

    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "drive",
    "model",
    "vis",
    "wrangle",
    "import_config",
    "str2dt",
    "formatData",
]

__pdoc__ = {}

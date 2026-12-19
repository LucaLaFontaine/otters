try:
    from importlib.metadata import version as _pkg_version
    __version__ = _pkg_version("otters")
except Exception:  # running from source without install
    __version__ = "unknown"

# Ok so if you import a module into __init__.py you can then use "import *"
#   so we'll import all the like basic commodities in here even though PEP something doesn't like this
from .wrangle.file_loader import import_config, formatData
from .wrangle.time_tools import str2dt
__all__ = ["drive", "model", "vis", 'wrangle', "import_config", 'str2dt', 'formatData']

__pdoc__ = {}

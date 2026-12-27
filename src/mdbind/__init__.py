"""MdBind - shared project memory for people and AI agents, in plain Markdown and Git.

``pyproject.toml`` is the single source of the version (B-075): it is read from
the installed distribution metadata, never hard-coded here.
"""

from importlib.metadata import PackageNotFoundError, version as _dist_version

try:
    __version__ = _dist_version("mdbind")
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0+unknown"

USER_AGENT = f"MdBind-CLI/{__version__}"

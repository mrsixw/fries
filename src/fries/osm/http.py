"""One shared HTTP session for the OpenStreetMap services.

Both the Nominatim and Overpass usage policies ask for an identifying
User-Agent. It names the app, its version and its home page, and carries no
personal details.
"""

from __future__ import annotations

from importlib import metadata
from typing import Final

import requests

__all__ = [
    "PROJECT_URL",
    "REQUEST_TIMEOUT_SECONDS",
    "new_session",
    "user_agent",
]

_PACKAGE_NAME: Final = "fries"
PROJECT_URL: Final = "https://github.com/mrsixw/fries"
# Reported when fries is not installed as a package (for example run from a
# source checkout that was never installed).
_UNKNOWN_VERSION: Final = "0+unknown"
# Seconds to wait for a service to answer before giving up.
REQUEST_TIMEOUT_SECONDS: Final = 30


def user_agent() -> str:
    """``fries/<version> (+https://github.com/mrsixw/fries)``."""
    try:
        version = metadata.version(_PACKAGE_NAME)
    except metadata.PackageNotFoundError:
        version = _UNKNOWN_VERSION
    return f"{_PACKAGE_NAME}/{version} (+{PROJECT_URL})"


def new_session() -> requests.Session:
    """A session that identifies fries on every request."""
    session = requests.Session()
    session.headers["User-Agent"] = user_agent()
    return session

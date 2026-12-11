import logging
from collections.abc import ItemsView, KeysView, ValuesView
from types import TracebackType
from typing import Any

from semver import VersionInfo

APPID: str
PKGNAME: str
PKGDIR: str
USERHOMEDIR: str

__version__: str
__version_info__: VersionInfo

class __storage:
    def get(self, name: str, default: Any = None) -> Any: ...
    def items(self) -> ItemsView[str, Any]: ...
    def keys(self) -> KeysView[str]: ...
    def values(self) -> ValuesView[Any]: ...
    def clear(self) -> None: ...
    def __contains__(self, name: str) -> bool: ...

g: __storage
exc_logger: logging.Logger

def excepthook(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_traceback: TracebackType | None,
) -> None: ...

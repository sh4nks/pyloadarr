import queue
import sqlite3
from collections.abc import Callable
from threading import Event, Thread
from types import FrameType
from typing import Any

from .. import Core

__version__: int

class DatabaseJob:
    done: Event
    f: Callable[..., Any]
    args: tuple[Any, ...]
    kwargs: dict[str, Any]
    result: Any
    exception: BaseException | bool
    frame: FrameType | None
    def __init__(self, f: Callable[..., Any], *args: Any, **kwargs: Any) -> None: ...
    def process_job(self) -> None: ...
    def wait(self) -> None: ...

class DatabaseThread(Thread):
    subs: list[type]
    DB_FILENAME: str
    VERSION_FILENAME: str
    pyload: Core
    _: Callable[[str], str]
    db_path: str
    version_path: str
    conn: sqlite3.Connection | None
    c: sqlite3.Cursor | None
    jobs: queue.Queue[DatabaseJob | str]
    setuplock: Event
    running: bool
    def __init__(self, core: Core) -> None: ...
    def setup(self) -> None: ...
    def run(self) -> None: ...
    @staticmethod
    def shutdown(*args: Any, **kwargs: Any) -> Any: ...
    def create_cursor(self) -> sqlite3.Cursor: ...
    @staticmethod
    def commit(*args: Any, **kwargs: Any) -> None: ...
    @staticmethod
    def sync_save(*args: Any, **kwargs: Any) -> Any: ...
    @staticmethod
    def rollback(*args: Any, **kwargs: Any) -> None: ...
    def async_(self, f: Callable[..., Any], *args: Any, **kwargs: Any) -> None: ...
    def queue(self, f: Callable[..., Any], *args: Any, **kwargs: Any) -> Any: ...
    @classmethod
    def register_sub(cls, klass: type) -> None: ...
    @classmethod
    def unregister_sub(cls, klass: type) -> None: ...
    # The query methods of the classes in ``subs``, such as ``get_user_login``
    def __getattr__(self, attr: str) -> Any: ...

import logging
from collections.abc import Callable
from types import FrameType

from semver import VersionInfo

from pyload.webui.webserver_thread import WebServerThread

from .api import Api
from .config.parser import ConfigParser
from .log_factory import LogFactory
from .managers.account_manager import AccountManager
from .managers.addon_manager import AddonManager
from .managers.captcha_manager import CaptchaManager
from .managers.event_manager import EventManager
from .managers.file_manager import FileManager
from .managers.plugin_manager import PluginManager
from .managers.thread_manager import ThreadManager
from .network.request_factory import RequestFactory
from .scheduler import Scheduler
from .threads.database_thread import DatabaseThread

class Restart(Exception): ...
class Exit(Exception): ...

class Core:
    LOCALE_DOMAIN: str
    DEFAULT_USERNAME: str
    DEFAULT_PASSWORD: str
    DEFAULT_DATADIR: str
    DEFAULT_TMPDIR: str
    DEFAULT_STORAGEDIR: str
    DEBUG_LEVEL_MAP: dict[str, int]

    _: Callable[[str], str]
    userdir: str
    tempdir: str
    config: ConfigParser
    logfactory: LogFactory
    log: logging.Logger
    db: DatabaseThread
    req: RequestFactory
    request_factory: RequestFactory
    api: Api
    files: FileManager
    file_manager: FileManager
    scheduler: Scheduler
    pgm: PluginManager
    plugin_manager: PluginManager
    evm: EventManager
    event_manager: EventManager
    acm: AccountManager
    account_manager: AccountManager
    thm: ThreadManager
    thread_manager: ThreadManager
    cpm: CaptchaManager
    captcha_manager: CaptchaManager
    adm: AddonManager
    addon_manager: AddonManager
    webserver: WebServerThread
    last_client_connected: float

    @property
    def version(self) -> str: ...
    @property
    def version_info(self) -> VersionInfo: ...
    @property
    def running(self) -> bool: ...
    @property
    def exiting(self) -> bool: ...
    @property
    def debug(self) -> int: ...
    def __init__(
        self,
        userdir: str,
        tempdir: str,
        storagedir: str | None,
        debug: int | None = None,
        reset: bool = False,
        dry: bool = False,
        api_spec: bool = False,
    ) -> None: ...
    def set_language(self, lang: str) -> None: ...
    def start(self) -> None: ...
    def is_client_connected(self) -> bool: ...
    def restart(self) -> None: ...
    def sigquit(self, a: int, b: FrameType | None) -> None: ...
    def sigterm(self, a: int, b: FrameType | None) -> None: ...
    def terminate(self) -> None: ...
    def stop(self) -> None: ...

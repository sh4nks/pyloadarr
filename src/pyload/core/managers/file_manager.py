import os
import re
import time
from itertools import chain
from threading import RLock
from typing import Any, Callable, Optional, Union

from ..datatypes.enums import Destination
from ..datatypes.pyfile import PyFile
from ..datatypes.pypackage import PyPackage
from ..utils import fs
from ..utils.struct.lock import lock
from .event_manager import InsertEvent, RemoveEvent, UpdateEvent

def change(func: Callable[..., Any]) -> Callable[..., Any]:
    def new(self: "FileManager", *args: Any) -> Any:
        self.unchanged = False
        self.filecount = -1
        self.queuecount = -1
        self.job_cache = {}
        return func(self, *args)

    return new


class FileManager:
    """
    Handles all request made to obtain information, modify status or other request for
    links or packages.
    """

    def __init__(self, core: Any) -> None:
        """
        Constructor.
        """
        self.pyload = core
        self._ = core._

        # translations
        self.status_msg = [
            self._("finished"),
            self._("offline"),
            self._("online"),
            self._("queued"),
            self._("skipped"),
            self._("waiting"),
            self._("temp. offline"),
            self._("starting"),
            self._("failed"),
            self._("stopped"),
            self._("decrypting"),
            self._("custom"),
            self._("downloading"),
            self._("processing"),
            self._("unknown"),
        ]

        # TODO: purge the cache
        self.cache = {}  #: holds instances for files
        self.package_cache = {}  #: same for packages

        self.job_cache = {}

        self.lock = RLock()  # TODO: should be a Lock w/o R
        # self.lock._Verbose__verbose = True

        self.filecount = -1  #: if an invalid value is set get current value from db
        self.queuecount = -1  #: number of package to be loaded
        self.unchanged = False  #: determines if any changes was made since last call

    # ----------------------------------------------------------------------
    def save(self) -> None:
        """
        saves all data to backend.
        """
        self.pyload.db.commit()

    # ----------------------------------------------------------------------
    def sync_save(self) -> None:
        """
        saves all data to backend and waits until all the data is written.
        """
        pyfiles = self.cache.values()
        for pyfile in pyfiles:
            pyfile.sync()

        pypacks = self.package_cache.values()
        for pypack in pypacks:
            pypack.sync()

        self.pyload.db.sync_save()

    @lock
    def get_complete_data(
        self, queue: Destination = Destination.QUEUE
    ) -> dict[int, dict[str, Any]]:
        """
        gets a complete data representation.
        """
        queue = queue.value
        data = self.pyload.db.get_all_links(queue)
        packs = self.pyload.db.get_all_packages(queue)

        data.update((x.id, x.to_db_dict()[x.id]) for x in self.cache.values())

        for x in self.package_cache.values():
            if x.queue != queue or x.id not in packs:
                continue
            packs[x.id].update(x.to_dict()[x.id])

        for key, value in data.items():
            if value["package"] in packs:
                packs[value["package"]]["links"][key] = value

        return packs

    @lock
    def get_info_data(
        self, queue: Destination = Destination.QUEUE
    ) -> dict[int, dict[str, Any]]:
        """
        gets a data representation without links.
        """
        queue = queue.value
        packs = self.pyload.db.get_all_packages(queue)
        for x in self.package_cache.values():
            if x.queue != queue or x.id not in packs:
                continue
            packs[x.id].update(x.to_dict()[x.id])

        return packs

    def known_links(
        self, links: list[tuple[str, str]]
    ) -> dict[str, tuple[str, Optional[int], Optional[int]]]:
        """
        maps the keys of the links that are in a list already or were loaded before
        to (package name, queue, time it was finished), as far as these (url, plugin)
        links can be among them. A link that is in a list has no time, one that was
        loaded before has no queue. A container is not looked up: its file is saved
        under the name it came with, which says nothing about what is in it.
        """
        plugins = self.pyload.plugin_manager
        key_of = plugins.link_key
        links = [link for link in links if link[1] not in plugins.container_plugins]
        known = {
            key: (package, None, finished)
            for key, package, finished in self.pyload.db.get_finished_links(
                [key_of(url, plugin) for url, plugin in links]
            )
        }
        listed = self.pyload.db.get_links_of_plugins(
            list({plugin for url, plugin in links})
        )
        for url, plugin, package, queue in listed:
            known[key_of(url, plugin)] = (package, queue, None)

        return known

    def remember_finished(self, pyfile: PyFile) -> None:
        """
        keeps in mind that this link was loaded, for when it is added again after
        it has left the lists.
        """
        self.pyload.db.add_finished_link(
            self.pyload.plugin_manager.link_key(pyfile.url, pyfile.pluginname),
            pyfile.package().name,
            int(time.time()),
        )

    def _duplicate_reason(self, package: str, finished: Optional[int]) -> str:
        if finished is None:
            return self._("Already in package {}").format(package)
        return self._("Already loaded on {date} in package {name}").format(
            date=time.strftime("%Y-%m-%d", time.localtime(finished)), name=package
        )

    def _queue_duplicates(self, links: list[tuple[str, str]], package: str) -> None:
        """
        these (url, plugin) links of a package were deleted before they were loaded.
        Of the links that were skipped for each of them the oldest is queued, and the
        others say where the link is now.
        """
        key_of = self.pyload.plugin_manager.link_key
        deleted = {key_of(url, plugin) for url, plugin in links}
        known = self.known_links(links)
        reason = self._duplicate_reason(package, None)
        for fid, url, plugin in self.pyload.db.get_skipped_links(reason):
            key = key_of(url, plugin)
            if key not in deleted:
                continue
            pyfile = self.get_file(fid)
            if key in known:
                name, queue, finished = known[key]
                pyfile.error = self._duplicate_reason(name, finished)
                pyfile.sync()
            else:
                heir = pyfile.package()
                known[key] = (heir.name, heir.queue, None)
                heir.set_finished = False
                pyfile.error = ""
                pyfile.set_status("queued")
            pyfile.release()

    @lock
    @change
    def add_links(
        self, urls: list[str], package: int, skip_duplicates: bool = True
    ) -> None:
        """
        adds links. A link that is in a list already, was loaded before or is a
        second time among these is added as skipped, with where it is as the reason,
        unless the setting for it is off.
        """
        self.pyload.addon_manager.dispatch_event("links_added", urls, package)

        data = self.pyload.plugin_manager.parse_urls(urls)
        p = self.get_package(package)

        skipped = {}
        if skip_duplicates and self.pyload.config.get("download", "skip_duplicates"):
            plugins = self.pyload.plugin_manager
            known = self.known_links(data)
            for position, (url, plugin) in enumerate(data):
                key = plugins.link_key(url, plugin)
                if key in known:
                    name, queue, finished = known[key]
                    skipped[position] = self._duplicate_reason(name, finished)
                elif plugin not in plugins.container_plugins:
                    known[key] = (p.name, p.queue, None)
        if skipped:
            self.pyload.log.info(
                self._(
                    "Skipped {count:d} links of package {name}, they are in a list or were loaded before"
                ).format(count=len(skipped), name=p.name)
            )

        self.pyload.db.add_links(data, package, skipped)
        self.pyload.thread_manager.create_info_thread(data, package)

        self.pyload.event_manager.add_event(
            UpdateEvent("pack", package, "collector" if not p.queue else "queue")
        )

    # ----------------------------------------------------------------------
    @lock
    @change
    def add_package(
        self, name: str, folder: str, queue: Destination = Destination.QUEUE
    ) -> int:
        """
        adds a package, default to link collector.
        """
        last_id = self.pyload.db.add_package(name, folder, queue.value)
        p = self.pyload.db.get_package(last_id)
        e = InsertEvent(
            "pack",
            last_id,
            p.order,
            "collector" if queue is Destination.COLLECTOR else "queue",
        )
        self.pyload.event_manager.add_event(e)
        return last_id

    # ----------------------------------------------------------------------
    @lock
    @change
    def delete_package(self, id: int) -> None:
        """
        delete package and all contained links.
        """
        p = self.get_package(id)
        if not p:
            if id in self.package_cache:
                del self.package_cache[id]
            return

        oldorder = p.order
        queue = p.queue

        e = RemoveEvent("pack", id, "collector" if not p.queue else "queue")
        not_loaded = [
            (link["url"], link["plugin"])
            for link in p.get_children().values()
            if link["status"] not in (0, 4)
        ]

        pyfiles = list(self.cache.values())
        for pyfile in pyfiles:
            if pyfile.packageid == id:
                pyfile.abort_download()
                pyfile.release()

        unfinished = self.pyload.db.get_unfinished_names(id)
        self.pyload.db.delete_package(p)
        self._remove_chunks(p.folder, unfinished)
        self._queue_duplicates(not_loaded, p.name)
        self.pyload.event_manager.add_event(e)
        self.pyload.addon_manager.dispatch_event("package_deleted", id)

        if id in self.package_cache:
            del self.package_cache[id]

        packs = self.package_cache.values()
        for pack in packs:
            if pack.queue == queue and pack.order > oldorder:
                pack.order -= 1
                pack.notify_change()

    def _remove_chunks(self, folder: str, names: list[str]) -> None:
        storage_folder = self.pyload.config.get("general", "storage_folder")
        dl_folder = fs.safejoin(storage_folder, folder)
        if not names or not os.path.isdir(dl_folder):
            return

        dl_names = {fs.safename(name) for name in names}
        errors = []
        try:
            entries = os.listdir(dl_folder)
        except OSError as exc:
            entries = []
            errors.append(exc)

        for entry in entries:
            #: MegaCoNz downloads each of its chunks in chunks and keeps a record of them
            partial = re.fullmatch(
                r"(.+?)(\.chunk\d+)*\.(chunk\d+|chunks|mega_chunks)", entry
            )
            if partial and partial[1] in dl_names:
                try:
                    os.remove(os.path.join(dl_folder, entry))
                except OSError as exc:
                    errors.append(exc)

        if errors:
            #: the link or package is deleted all the same
            self.pyload.log.warning(
                self._("Partial files in {folder} were not removed: {error}").format(
                    folder=dl_folder, error=errors[0]
                )
            )

    # ----------------------------------------------------------------------
    @lock
    @change
    def delete_link(self, id: int) -> None:
        """
        deletes links.
        """
        f = self.get_file(id)
        if not f:
            return None

        pid = f.packageid
        e = RemoveEvent("file", id, "collector" if not f.package().queue else "queue")

        oldorder = f.order

        if id in self.pyload.thread_manager.processing_ids():
            self.cache[id].abort_download()

        if id in self.cache:
            del self.cache[id]

        unfinished = self.pyload.db.get_unfinished_names(pid)
        self.pyload.db.delete_link(f)
        #: another link of the package may save under the same name
        remaining = self.pyload.db.get_unfinished_names(pid)
        self._remove_chunks(
            f.package().folder, [name for name in unfinished if name not in remaining]
        )
        if f.status not in (0, 4):
            self._queue_duplicates([(f.url, f.pluginname)], f.package().name)

        self.pyload.event_manager.add_event(e)

        p = self.get_package(pid)
        if not len(p.get_children()):
            p.delete()

        pyfiles = self.cache.values()
        for pyfile in pyfiles:
            if pyfile.packageid == pid and pyfile.order > oldorder:
                pyfile.order -= 1
                pyfile.notify_change()

    # ----------------------------------------------------------------------
    def release_link(self, id: int) -> None:
        """
        removes pyfile from cache.
        """
        if id in self.cache:
            del self.cache[id]

    # ----------------------------------------------------------------------
    def release_package(self, id: int) -> None:
        """
        removes package from cache.
        """
        if id in self.package_cache:
            del self.package_cache[id]

    # ----------------------------------------------------------------------
    def update_link(self, pyfile: PyFile) -> None:
        """
        updates link.
        """
        self.pyload.db.update_link(pyfile)

        e = UpdateEvent(
            "file", pyfile.id, "collector" if not pyfile.package().queue else "queue"
        )
        self.pyload.event_manager.add_event(e)

    # ----------------------------------------------------------------------
    def update_package(self, pypack: PyPackage) -> None:
        """
        updates a package.
        """
        self.pyload.db.update_package(pypack)

        e = UpdateEvent("pack", pypack.id, "collector" if not pypack.queue else "queue")
        self.pyload.event_manager.add_event(e)

    # ----------------------------------------------------------------------
    def get_packages(self, ids: Union[int, list[int]]) -> dict[int, PyPackage]:
        """
        return dict of package instances mapping id -> package.
        """
        if isinstance(ids, int):
            ids = [ids]
        if not ids:
            return {}

        result = {}
        missing = []
        for pid in ids:
            if pid in self.package_cache:
                result[pid] = self.package_cache[pid]
            else:
                missing.append(pid)

        if missing:
            db_packs = self.pyload.db.get_packages(missing)
            result.update(db_packs)

        return result

    def get_package(self, id: int) -> Optional[PyPackage]:
        """
        return package instance.
        """
        return self.get_packages(id).get(id)

    # ----------------------------------------------------------------------
    def get_packages_data(
        self, ids: Union[int, list[int]]
    ) -> dict[int, dict[str, Any]]:
        """
        returns dict with package information including links for multiple packages.
        """
        if isinstance(ids, int):
            ids = [ids]
        if not ids:
            return {}

        packs = self.get_packages(ids)
        if not packs:
            return {}

        result = {}
        for pid, pack in packs.items():
            result[pid] = pack.to_dict()[pid]

        links_by_package = self.pyload.db.get_packages_data(list(result.keys()))

        cache = list(self.cache.values())
        for pid, pack in result.items():
            data = links_by_package.get(pid, {})
            tmplist = []
            for x in cache:
                db_dict = x.to_db_dict()[x.id]
                if db_dict["package"] == pid:
                    tmplist.append((x.id, db_dict))
            data.update(tmplist)
            pack["links"] = data

        return result

    def get_package_data(self, id: int) -> Optional[dict[str, Any]]:
        """
        returns dict with package information.
        """
        data = self.get_packages_data(id)
        return data.get(id)

    # ----------------------------------------------------------------------
    def get_files_data(self, ids: Union[int, list[int]]) -> dict[int, dict[int, Any]]:
        """
        returns dict mapping fid -> dict of file information for multiple files.
        """
        if isinstance(ids, int):
            ids = [ids]
        if not ids:
            return {}

        result = {}
        missing = []
        for fid in ids:
            if fid in self.cache:
                result[fid] = self.cache[fid].to_db_dict()
            else:
                missing.append(fid)

        if missing:
            db_links = self.pyload.db.get_links_data(missing)
            for fid, data in db_links.items():
                result[fid] = {fid: data}

        return result

    def get_file_data(self, id: int) -> Optional[dict[int, Any]]:
        """
        returns dict with file information.
        """
        data = self.get_files_data(id)
        return data.get(id)

    # ----------------------------------------------------------------------
    def get_file(self, id: int) -> Optional[PyFile]:
        """
        return pyfile instance.
        """
        if id in self.cache:
            return self.cache[id]
        else:
            return self.pyload.db.get_file(id)

    # ----------------------------------------------------------------------
    @lock
    def get_job(self, occupied: tuple[str, ...]) -> Optional[PyFile]:
        """
        get suitable job.
        """
        # TODO: clean mess
        # TODO: improve selection of valid jobs

        if occupied in self.job_cache:
            if self.job_cache[occupied]:
                id = self.job_cache[occupied].pop()
                if id == "empty":
                    pyfile = None
                    self.job_cache[occupied].append("empty")
                else:
                    pyfile = self.get_file(id)
                    # Handle case where file was deleted but still in cache
                    if pyfile is None and self.job_cache[occupied]:
                        # Try next file in cache
                        return self.get_job(occupied)
            else:
                jobs = self.pyload.db.get_job(occupied)
                jobs.reverse()
                if not jobs:
                    self.job_cache[occupied].append("empty")
                    pyfile = None
                else:
                    self.job_cache[occupied].extend(jobs)
                    pyfile = self.get_file(self.job_cache[occupied].pop())
                    # Handle case where file was deleted
                    if pyfile is None and self.job_cache[occupied]:
                        return self.get_job(occupied)

        else:
            self.job_cache = {}  #: better not caching too much
            jobs = self.pyload.db.get_job(occupied)
            jobs.reverse()
            self.job_cache[occupied] = jobs

            if not jobs:
                self.job_cache[occupied].append("empty")
                pyfile = None
            else:
                pyfile = self.get_file(self.job_cache[occupied].pop())
                # Handle case where file was deleted
                if pyfile is None and self.job_cache[occupied]:
                    return self.get_job(occupied)

            # TODO: maybe the new job has to be approved...

        # pyfile = self.get_file(self.job_cache[occ].pop())
        return pyfile

    @lock
    def get_decrypt_job(self) -> Optional[PyFile]:
        """
        return job for decrypting.
        """
        if "decrypt" in self.job_cache and self.job_cache["decrypt"] == "empty":
            return None

        plugins = tuple(
            chain(
                self.pyload.plugin_manager.decrypter_plugins.keys(),
                self.pyload.plugin_manager.container_plugins.keys(),
            )
        )

        jobs = self.pyload.db.get_plugin_job(plugins)
        if jobs:
            return self.get_file(jobs[0])
        else:
            self.job_cache["decrypt"] = "empty"
            return None

    def get_file_count(self) -> int:
        """
        returns number of files.
        """
        if self.filecount == -1:
            self.filecount = self.pyload.db.filecount(1)

        return self.filecount

    def get_queue_count(self, force: bool = False) -> int:
        """
        number of files that have to be processed.
        """
        if self.queuecount == -1 or force:
            self.queuecount = self.pyload.db.queuecount(1)

        return self.queuecount

    def check_all_links_finished(self) -> bool:
        """
        checks if all files are finished and dispatch event.
        """
        if not self.get_queue_count(True):
            self.pyload.addon_manager.dispatch_event("all_downloads_finished")
            self.pyload.log.debug("All downloads finished")
            return True

        return False

    def check_all_links_processed(self, fid: int) -> bool:
        """
        checks if all files was processed and pyload would idle now, needs fid which
        will be ignored when counting.
        """
        # reset count so statistic will update (this is called when dl was processed)
        self.reset_count()

        if not self.pyload.db.processcount(1, fid):
            self.pyload.addon_manager.dispatch_event("all_downloads_processed")
            self.pyload.log.debug("All downloads processed")
            return True

        return False

    def reset_count(self) -> None:
        self.queuecount = -1

    @lock
    @change
    def restart_packages(self, pids: Union[int, list[int]]) -> None:
        """
        restart multiple packages.
        """
        if isinstance(pids, int):
            pids = [pids]
        if not pids:
            return

        packages = self.get_packages_data(pids)
        events = []
        for pid in pids:
            package = packages.get(pid)
            if not package:
                continue

            destination = "queue" if package["queue"] else "collector"
            for fid in package["links"]:
                pyfile = self.cache.get(fid)
                if pyfile:
                    pyfile.status = 3
                    pyfile.error = ""
                    pyfile.abort_download(sync=False)
                events.append(UpdateEvent("file", fid, destination))

            events.append(UpdateEvent("pack", pid, destination))

        self.pyload.db.restart_packages(pids)
        for pid in packages:
            if pid in self.package_cache:
                self.package_cache[pid].set_finished = False

        for event in events:
            self.pyload.event_manager.add_event(event)

    def restart_package(self, id: int) -> None:
        """
        restart package.
        """
        self.restart_packages(id)

    @lock
    @change
    def restart_files(self, fids: Union[int, list[int]]) -> None:
        """
        restart multiple files.
        """
        if isinstance(fids, int):
            fids = [fids]
        if not fids:
            return

        for fid in fids:
            pyfile = self.get_file(fid)
            if pyfile:
                package = pyfile.package()
                pyfile.status = 3
                pyfile.error = ""
                pyfile.abort_download(sync=False)
                if package:
                    package.set_finished = False
                    e = UpdateEvent(
                        "file",
                        pyfile.id,
                        "collector" if not package.queue else "queue",
                    )
                    self.pyload.event_manager.add_event(e)

        self.pyload.db.restart_files(fids)

    def restart_file(self, id: int) -> None:
        """
        restart file.
        """
        self.restart_files(id)

    @lock
    @change
    def set_packages_location(
        self, package_ids: Union[int, list[int]], queue: Union[Destination, int]
    ) -> None:
        """
        move packages to queue / collector.
        """
        if isinstance(package_ids, int):
            package_ids = [package_ids]
        if not package_ids:
            return

        queue = queue.value if hasattr(queue, "value") else queue
        for package_id in package_ids:
            p = self.pyload.db.get_package(package_id)
            if not p:
                continue

            old_queue = p.queue
            oldorder = p.order

            e = RemoveEvent("pack", package_id, "collector" if not old_queue else "queue")
            self.pyload.event_manager.add_event(e)

            # Clear package order in old queue and adjust other packages
            self.pyload.db.clear_package_order(p)

            # Update package location
            p = self.pyload.db.get_package(package_id)
            p.queue = queue
            self.pyload.db.update_package(p)

            # Reorder package to end of new queue
            self.pyload.db.reorder_package(p, -1, True)

            # Update cached packages in old queue (database already updated by clear_package_order)
            packs = list(self.package_cache.values())
            for pack in packs:
                if pack.queue == old_queue and pack.order > oldorder and pack.id != package_id:
                    pack.order -= 1
                    pack.notify_change()

            self.release_package(package_id)
            p = self.get_package(package_id)
            if p:
                e = InsertEvent("pack", package_id, p.order, "collector" if not p.queue else "queue")
                self.pyload.event_manager.add_event(e)

        self.pyload.db.commit()

    def set_package_location(
        self, package_id: int, queue: Union[Destination, int]
    ) -> None:
        """
        move package to queue / collector.
        """
        self.set_packages_location(package_id, queue)

    @lock
    @change
    def reorder_package(self, id: int, position: int) -> None:
        p = self.get_package(id)
        if not p:
            return

        old_position = p.order
        if old_position == position:
            return

        e = RemoveEvent("pack", id, "collector" if not p.queue else "queue")
        self.pyload.event_manager.add_event(e)
        self.pyload.db.reorder_package(p, position)

        packs = list(self.package_cache.values())
        for pack in packs:
            if pack.queue != p.queue or pack.order < 0 or pack.id == id:
                continue

            if old_position > position:
                if position <= pack.order < old_position:
                    pack.order += 1
                    pack.notify_change()
            elif old_position < position:
                if old_position < pack.order <= position:
                    pack.order -= 1
                    pack.notify_change()

        p.order = position
        self.pyload.db.commit()

        e = InsertEvent("pack", id, position, "collector" if not p.queue else "queue")
        self.pyload.event_manager.add_event(e)

    @lock
    @change
    def reorder_file(self, id: int, position: int) -> None:
        f = self.get_file_data(id)
        if not f:
            return
        f = f[id]

        p = self.get_package(f["package"])
        if not p:
            return

        old_position = f["order"]

        e = RemoveEvent(
            "file",
            id,
            "collector" if not p.queue else "queue",
        )
        self.pyload.event_manager.add_event(e)

        self.pyload.db.reorder_link(f, position)

        pyfiles = list(self.cache.values())
        for pyfile in pyfiles:
            if pyfile.packageid != f["package"] or pyfile.order < 0 or pyfile.id == id:
                continue
            if old_position > position:
                if pyfile.order >= position and pyfile.order < old_position:
                    pyfile.order += 1
                    pyfile.notify_change()
            elif old_position < position:
                if pyfile.order <= position and pyfile.order > old_position:
                    pyfile.order -= 1
                    pyfile.notify_change()

        if id in self.cache:
            self.cache[id].order = position

        self.pyload.db.commit()

        e = InsertEvent(
            "file",
            id,
            position,
            "collector" if not p.queue else "queue",
        )
        self.pyload.event_manager.add_event(e)

    @change
    def update_file_info(self, data: Any, pid: int) -> None:
        """
        updates file info (name, size, status, url)
        """
        self.pyload.db.update_link_info(data)
        e = UpdateEvent(
            "pack", pid, "collector" if not self.get_package(pid).queue else "queue"
        )
        self.pyload.event_manager.add_event(e)

    def check_package_finished(self, pyfile: PyFile) -> None:
        """
        checks if package is finished and calls addon_manager.
        """
        ids = self.pyload.db.get_unfinished(pyfile.packageid)
        if not ids or (pyfile.id in ids and len(ids) == 1):
            if not pyfile.package().set_finished:
                self.pyload.log.info(
                    self._("Package finished: {}").format(pyfile.package().name)
                )
                self.pyload.addon_manager.package_finished(pyfile.package())
                pyfile.package().set_finished = True

    def recheck_packages(self, pids: Union[int, list[int]]) -> None:
        """
        recheck links in multiple packages.
        """
        if isinstance(pids, int):
            pids = [pids]
        if not pids:
            return

        packages_data = self.pyload.db.get_packages_data(pids)
        for pid in pids:
            data = packages_data.get(pid, {})
            urls = []
            for pyfile in data.values():
                if pyfile["status"] not in (0, 12, 13):
                    urls.append((pyfile["url"], pyfile["plugin"]))
            if urls:
                self.pyload.thread_manager.create_info_thread(urls, pid)

    def recheck_package(self, pid: int) -> None:
        """
        recheck links in package.
        """
        self.recheck_packages(pid)

    @lock
    @change
    def delete_finished_links(self) -> list[int]:
        """
        deletes finished links and packages, return deleted packages.
        """
        old_packs = self.get_info_data(Destination.QUEUE)
        old_packs.update(self.get_info_data(Destination.COLLECTOR))

        self.pyload.db.delete_finished()

        new_packs = self.pyload.db.get_all_packages(0)
        new_packs.update(self.pyload.db.get_all_packages(1))
        # get new packages only from db

        deleted = []
        for id in old_packs.keys():
            if id not in new_packs:
                deleted.append(id)
                self.delete_package(id)

        return deleted

    @lock
    @change
    def skip_files(self, fids: list[int]) -> tuple[list[PyFile], list[int]]:
        """
        mark links as skipped, unless they are finished, and remove what they loaded.
        A link that is in work is left out, the caller has to stop it first: its
        worker may need this lock to end. Returns the skipped links and the ids
        of the links in work.
        """
        skipped = []
        in_work = []
        for fid in fids:
            pyfile = self.get_file(int(fid))
            if not pyfile or pyfile.has_status("finished"):
                continue
            if pyfile.id in self.pyload.thread_manager.processing_ids():
                in_work.append(pyfile.id)
            else:
                skipped.append(pyfile)

        folders = {pyfile.packageid: pyfile.package().folder for pyfile in skipped}
        unfinished = {
            pid: self.pyload.db.get_unfinished_names(pid) for pid in folders
        }
        for pyfile in skipped:
            pyfile.error = ""
            pyfile.set_status("skipped")
        for pid, folder in folders.items():
            #: another link of the package may save under the same name
            remaining = self.pyload.db.get_unfinished_names(pid)
            self._remove_chunks(
                folder, [name for name in unfinished[pid] if name not in remaining]
            )
        for pyfile in skipped:
            pyfile.release()

        return skipped, in_work

    @lock
    @change
    def unskip_files(self, fids: list[int]) -> None:
        """
        queue skipped links again, with the name they have.
        """
        for fid in fids:
            pyfile = self.get_file(int(fid))
            if pyfile and pyfile.has_status("skipped"):
                pyfile.package().set_finished = False
                pyfile.error = ""
                pyfile.set_status("queued")
                pyfile.release()

    @lock
    @change
    def stop_files(self, fids: list[int]) -> list[int]:
        """
        mark unfinished links as aborted: they are not started and keep what they
        loaded. Offline, skipped and failed links stay what they are, and so does
        a link whose download is done and being processed. A link that is in work
        is left out, the caller has to stop it: its worker may need this lock to
        end. Returns the ids of the links in work.
        """
        in_work = []
        for fid in fids:
            pyfile = self.get_file(int(fid))
            if not pyfile or pyfile.status in (0, 1, 4, 6, 8, 9, 13):
                continue
            if pyfile.id in self.pyload.thread_manager.processing_ids():
                in_work.append(pyfile.id)
            else:
                pyfile.set_status("aborted")
                pyfile.release()

        return in_work

    @lock
    @change
    def requeue_aborted(self, pyfiles: list[PyFile]) -> None:
        """
        queue aborted links again, with the name and progress they have.
        """
        for pyfile in pyfiles:
            if pyfile.has_status("aborted"):
                pyfile.set_status("queued")

    @lock
    @change
    def restart_failed(self) -> None:
        """
        restart all failed links.
        """
        self.pyload.db.restart_failed()

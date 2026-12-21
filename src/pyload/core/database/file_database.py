import hashlib
import itertools

from ..datatypes.pyfile import PyFile
from ..datatypes.pypackage import PyPackage
from ..utils import format
from ..utils.struct.style import style
from ..utils.web import parse


class FileDatabaseMethods:
    @style.queue
    def filecount(self, queue):
        """
        returns number of files in queue.
        """
        self.c.execute(
            "SELECT COUNT(*) FROM links as l INNER JOIN packages as p ON l.package=p.id WHERE p.queue=?",
            (queue,),
        )
        return self.c.fetchone()[0]

    @style.queue
    def queuecount(self, queue):
        """
        number of files in queue not finished yet.
        """
        self.c.execute(
            "SELECT COUNT(*) FROM links as l INNER JOIN packages as p ON l.package=p.id WHERE p.queue=? AND l.status NOT IN (0,4)",
            (queue,),
        )
        return self.c.fetchone()[0]

    @style.queue
    def processcount(self, queue, fid):
        """
        number of files which have to be processed.
        """
        self.c.execute(
            "SELECT COUNT(*) FROM links as l INNER JOIN packages as p ON l.package=p.id WHERE p.queue=? AND l.status IN (2,3,5,7,12) AND l.id != ?",
            (queue, str(fid)),
        )
        return self.c.fetchone()[0]

    @style.inner
    def _next_package_order(self, queue=0):
        self.c.execute("SELECT MAX(packageorder) FROM packages WHERE queue=?", (queue,))
        max_order = self.c.fetchone()[0]
        if max_order is not None:
            return max_order + 1
        else:
            return 0

    @style.inner
    def _next_file_order(self, package):
        self.c.execute("SELECT MAX(linkorder) FROM links WHERE package=?", (package,))
        max_order = self.c.fetchone()[0]
        if max_order is not None:
            return max_order + 1
        else:
            return 0

    @style.inner
    def _placeholders(self, seq):
        return ("?," * len(seq))[:-1]

    @style.queue
    def add_link(self, url, name, plugin, package):
        order = self._next_file_order(package)
        self.c.execute(
            "INSERT INTO links(url, name, plugin, package, linkorder) VALUES(?,?,?,?,?)",
            (url, name, plugin, package, order),
        )
        return self.c.lastrowid

    @style.queue
    def add_links(self, links, package, skipped):
        """
        links is a list of tuples (url,plugin), skipped maps the position of a link
        that is added as skipped to the reason
        """
        order = self._next_file_order(package)
        links = [
            (
                url,
                parse.name(url),
                plugin,
                package,
                order + position,
                4 if position in skipped else 3,
                skipped.get(position, ""),
            )
            for position, (url, plugin) in enumerate(links)
        ]
        self.c.executemany(
            "INSERT INTO links(url, name, plugin, package, linkorder, status, error) VALUES(?,?,?,?,?,?,?)",
            links,
        )

    @style.queue
    def add_package(self, name, folder, queue):
        order = self._next_package_order(queue)
        self.c.execute(
            "INSERT INTO packages(name, folder, queue, packageorder) VALUES(?,?,?,?)",
            (name, folder, queue, order),
        )
        return self.c.lastrowid

    @style.queue
    def delete_package(self, p):
        self.c.execute("DELETE FROM links WHERE package=?", (str(p.id),))
        self.c.execute("DELETE FROM packages WHERE id=?", (str(p.id),))
        self.c.execute(
            "UPDATE packages SET packageorder=packageorder-1 WHERE packageorder > ? AND queue=?",
            (p.order, p.queue),
        )

    @style.queue
    def delete_link(self, f):
        self.c.execute("DELETE FROM links WHERE id=?", (str(f.id),))
        self.c.execute(
            "UPDATE links SET linkorder=linkorder-1 WHERE linkorder > ? AND package=?",
            (f.order, str(f.packageid)),
        )

    @style.queue
    def get_all_links(self, q):
        """
        return information about all links in queue q.

        q0 queue
        q1 collector

        format:

        {
            id: {'name': name, ... 'package': id }, ...
        }
        """
        self.c.execute(
            "SELECT l.id,l.url,l.name,l.size,l.status,l.error,l.plugin,l.package,l.linkorder FROM links as l INNER JOIN packages as p ON l.package=p.id WHERE p.queue=? ORDER BY l.linkorder",
            (q,),
        )
        return {r[0]: self._format_link(r) for r in self.c}

    @style.queue
    def get_all_packages(self, q):
        """
        return information about packages in queue q (only useful in get all data)

        q:
          0: queue
          1: packages

        format:

        {
            id: {'name': name ... 'links': {} }, ...
        }
        """
        self.c.execute(
            "SELECT p.id, p.name, p.folder, p.site, p.password, p.queue, p.packageorder, s.sizetotal, s.sizedone, s.linksdone, s.linkstotal \
            FROM packages p JOIN pstats s ON p.id = s.id \
            WHERE p.queue=? ORDER BY p.packageorder",
            str(q),
        )

        data = {}
        for r in self.c:
            data[r[0]] = {
                "id": r[0],
                "name": r[1],
                "folder": r[2],
                "site": r[3],
                "password": r[4],
                "queue": r[5],
                "order": r[6],
                "sizetotal": int(r[7]),
                "sizedone": r[8] if r[8] else 0,  #: these can be None
                "linksdone": r[9] if r[9] else 0,
                "linkstotal": r[10],
                "links": {},
            }

        return data

    @style.inner
    def _format_link(self, r):
        return {
            "id": r[0],
            "url": r[1],
            "name": r[2],
            "size": r[3],
            "format_size": format.size(r[3]),
            "status": r[4],
            "statusmsg": self.pyload.files.status_msg[r[4]],
            "error": r[5],
            "plugin": r[6],
            "package": r[7],
            "order": r[8],
        }

    @style.inner
    def _format_package(self, r):
        return PyPackage(self.pyload.files, r[0], *r[1:])

    @style.queue
    def get_links_data(self, ids):
        """
        get links information as dict for multiple ids.
        """
        if not ids:
            return {}
        placeholders = self._placeholders(ids)
        self.c.execute(
            f"SELECT id,url,name,size,status,error,plugin,package,linkorder FROM links WHERE id IN ({placeholders})",
            [str(x) for x in ids],
        )
        return {r[0]: self._format_link(r) for r in self.c}

    @style.queue
    def get_link_data(self, id):
        """
        get link information as dict.
        """
        self.c.execute(
            "SELECT id,url,name,size,status,error,plugin,package,linkorder FROM links WHERE id=?",
            (str(id),),
        )
        r = self.c.fetchone()
        if not r:
            return None
        return {r[0]: self._format_link(r)}

    @style.queue
    def get_packages_data(self, ids):
        """
        get data about links for multiple packages.
        """
        if not ids:
            return {}
        placeholders = self._placeholders(ids)
        self.c.execute(
            f"SELECT id,url,name,size,status,error,plugin,package,linkorder FROM links WHERE package IN ({placeholders}) ORDER BY linkorder",
            [str(x) for x in ids],
        )
        data = {int(x): {} for x in ids}
        for r in self.c:
            pkg_id = int(r[7])
            if pkg_id in data:
                data[pkg_id][r[0]] = self._format_link(r)
        return data

    @style.queue
    def get_package_data(self, id):
        """
        get data about links for a package.
        """
        self.c.execute(
            "SELECT id,url,name,size,status,error,plugin,package,linkorder FROM links WHERE package=? ORDER BY linkorder",
            (str(id),),
        )
        return {r[0]: self._format_link(r) for r in self.c}

    @style.async_
    def update_link(self, f):
        self.c.execute(
            "UPDATE links SET url=?,name=?,size=?,status=?,error=?,package=? WHERE id=?",
            (f.url, f.name, f.size, f.status, f.error, str(f.packageid), str(f.id)),
        )

    @style.queue
    def update_package(self, p):
        self.c.execute(
            "UPDATE packages SET name=?,folder=?,site=?,password=?,queue=? WHERE id=?",
            (p.name, p.folder, p.site, p.password, p.queue, str(p.id)),
        )

    @style.queue
    def update_link_info(self, data):
        """
        data is list of tuples (name, size, status, url)
        """
        self.c.executemany(
            "UPDATE links SET name=?, size=?, status=? WHERE url=? AND status IN (1,2,3,14)",
            data,
        )
        #: A skipped, temporarily offline, failed or aborted link stays what it is,
        #: an answer that found its file still gives it the name and the size
        self.c.executemany(
            "UPDATE links SET name=?, size=? WHERE url=? AND status IN (4,6,8,9)",
            [(name, size, url) for name, size, status, url in data if status == 2],
        )
        urls = [x[3] for x in data]
        placeholders = self._placeholders(urls)
        self.c.execute(f"SELECT id FROM links WHERE url IN ({placeholders})", urls)

        ids = [int(row[0]) for row in self.c.fetchall()]
        return ids

    @style.queue
    def reorder_package(self, p, position, no_move=False):
        """
        Reorder a package within its queue.
        """
        if position == -1:
            position = self._next_package_order(p.queue)

        if position == p.order:
            return  # nothing to do

        with self.conn:  # ensure atomic operation
            if not no_move:
                if p.order > position:
                    # moving up → make room by pushing others down
                    self.c.execute(
                        """UPDATE packages
                           SET packageorder = packageorder + 1
                           WHERE packageorder >= ? AND packageorder < ?
                             AND queue = ? AND packageorder >= 0""",
                        (position, p.order, p.queue),
                    )
                else:
                    # moving down → close the gap by pulling others up
                    self.c.execute(
                        """UPDATE packages
                           SET packageorder = packageorder - 1
                           WHERE packageorder <= ? AND packageorder > ?
                             AND queue = ? AND packageorder >= 0""",
                        (position, p.order, p.queue),
                    )

            # put the package in its final position
            self.c.execute(
                "UPDATE packages SET packageorder=? WHERE id=?",
                (position, p.id),
            )

    @style.queue
    def reorder_link(self, f, position):
        """
        reorder link with f as dict for pyfile.
        """
        with self.conn:  # ensure atomic operation
            if f["order"] > position:
                # moving up → make room by pushing others down
                self.c.execute(
                    """UPDATE links
                       SET linkorder = linkorder + 1
                       WHERE linkorder >= ? AND linkorder < ?
                         AND package=?""",
                    (position, f["order"], f["package"]),
                )
            elif f["order"] < position:
                # moving down → close the gap by pulling others up
                self.c.execute(
                    """UPDATE links
                       SET linkorder = linkorder - 1
                       WHERE linkorder <= ? AND linkorder > ?
                         AND package=?""",
                    (position, f["order"], f["package"]),
                )

            # put the link in its final position
            self.c.execute(
                "UPDATE links SET linkorder=? WHERE id=?",
                (position, f["id"])
            )

    @style.queue
    def clear_package_order(self, p):
        with self.conn:  # ensure atomic operation
            self.c.execute(
                "UPDATE packages SET packageorder=? WHERE id=?",
                (-1, str(p.id))
            )
            self.c.execute(
                """UPDATE packages
                   SET packageorder = packageorder - 1
                   WHERE packageorder > ? AND queue=? AND id != ?""",
                (p.order, p.queue, str(p.id)),
            )

    @style.async_
    def restart_files(self, ids):
        if not ids:
            return
        placeholders = self._placeholders(ids)
        self._restart_links(
            f"SELECT id,url FROM links WHERE id IN ({placeholders})",
            [str(x) for x in ids],
        )

    @style.async_
    def restart_file(self, id):
        self._restart_links("SELECT id,url FROM links WHERE id=?", (str(id),))

    @style.async_
    def restart_packages(self, ids):
        if not ids:
            return
        placeholders = self._placeholders(ids)
        self._restart_links(
            f"SELECT id,url FROM links WHERE package IN ({placeholders})",
            [str(x) for x in ids],
        )

    @style.async_
    def restart_package(self, id):
        self._restart_links(
            "SELECT id,url FROM links WHERE package=?",
            (str(id),),
        )

    @style.inner
    def _restart_links(self, query, params):
        with self.conn:
            self.c.execute(query, params)
            updates = [(str(id),) for id, url in self.c.fetchall()]
            self.c.executemany(
                'UPDATE links SET status=3,error="" WHERE id=?',
                updates,
            )

    @style.queue
    def get_packages(self, ids):
        """
        return dict of package instances from ids.
        """
        if not ids:
            return {}
        placeholders = self._placeholders(ids)
        self.c.execute(
            f"SELECT id,name,folder,site,password,queue,packageorder FROM packages WHERE id IN ({placeholders})",
            [str(x) for x in ids],
        )
        return {r[0]: self._format_package(r) for r in self.c}

    @style.queue
    def get_package(self, id):
        """
        return package instance from id.
        """
        self.c.execute(
            "SELECT id,name,folder,site,password,queue,packageorder FROM packages WHERE id=?",
            (str(id),),
        )
        r = self.c.fetchone()
        if not r:
            return None
        return self._format_package(r)

    # ----------------------------------------------------------------------
    @style.queue
    def get_file(self, id):
        """
        return link instance from id.
        """
        self.c.execute(
            "SELECT url, name, size, status, error, plugin, package, linkorder FROM links WHERE id=?",
            (str(id),),
        )
        r = self.c.fetchone()
        if not r:
            return None
        return PyFile(self.pyload.files, id, *r)

    @style.queue
    def get_job(self, occupied):
        """
        return pyfile ids, which are suitable for download and don't use an occupied
        plugin.
        """
        # TODO: improve this hardcoded method
        # plugins which are processed in collector
        pre = ("DLC", "TXT", "CCF", "RSDF")

        placeholders_occupied = self._placeholders(occupied)
        placeholders_pre = self._placeholders(pre)
        self.c.execute(
            f"""
            SELECT l.id FROM links as l
            INNER JOIN packages as p ON l.package=p.id
            WHERE ((p.queue=1 AND l.plugin NOT IN ({placeholders_occupied})) OR l.plugin IN ({placeholders_pre})) AND l.status IN (2,3,14)
            ORDER BY p.packageorder ASC, l.linkorder ASC
            LIMIT 5
            """,
            occupied + pre,
        )

        return [x[0] for x in self.c]

    @style.queue
    def get_plugin_job(self, plugins):
        """
        returns pyfile ids with suited plugins.
        """
        placeholders = self._placeholders(plugins)
        self.c.execute(
            f"""
            SELECT l.id FROM links as l
            INNER JOIN packages as p ON l.package=p.id
            WHERE l.plugin IN ({placeholders}) AND l.status IN (2,3,14)
            ORDER BY p.packageorder ASC, l.linkorder ASC LIMIT 5
            """,
            plugins,
        )

        return [x[0] for x in self.c]

    @style.queue
    def get_unfinished(self, pid):
        """
        return list of max length 3 ids with pyfiles in package not finished or
        processed.
        """
        self.c.execute(
            "SELECT id FROM links WHERE package=? AND status NOT IN (0, 4, 13) LIMIT 3",
            (str(pid),),
        )
        return [r[0] for r in self.c]

    @style.queue
    def get_unfinished_names(self, pid):
        """
        return names of unfinished links in a package, without the names a link of
        another package saves into the same folder.
        """
        self.c.execute(
            """
            SELECT l.name FROM links as l
            INNER JOIN packages as p ON l.package=p.id
            WHERE p.id=? AND l.status NOT IN (0, 4)
            AND NOT EXISTS(
                SELECT 1 FROM links as o
                INNER JOIN packages as op ON o.package=op.id
                WHERE op.id!=p.id AND op.folder=p.folder AND o.name=l.name
            )
            """,
            (str(pid),),
        )
        return [r[0] for r in self.c]

    @style.queue
    def get_unsized_links(self):
        """
        return (package id, link id) of the links that are not finished or
        processed and have no size yet.
        """
        self.c.execute(
            "SELECT package, id FROM links WHERE size=0 AND status NOT IN (0, 4, 13)"
        )
        return self.c.fetchall()

    @style.queue
    def get_waiting_sizes(self):
        """
        return (bytes, number of links without a size) of the links in the queue
        that wait for their download.
        """
        self.c.execute(
            "SELECT COALESCE(SUM(l.size), 0), COUNT(CASE WHEN l.size=0 THEN 1 END) "
            "FROM links AS l INNER JOIN packages AS p ON l.package=p.id "
            "WHERE p.queue=1 AND l.status IN (2,3,14)"
        )
        return self.c.fetchone()

    @style.queue
    def get_link_status_counts(self):
        """
        return (package id, status, number of links) for every status the links
        of a package have.
        """
        self.c.execute(
            "SELECT package, status, COUNT(*) FROM links GROUP BY package, status"
        )
        return self.c.fetchall()

    @style.queue
    def get_links_of_plugins(self, plugins):
        """
        return (url, plugin, package name, queue) for every link of these plugins.
        A skipped link is not loaded, and a link that is decrypted makes way for
        the links it stands for, so neither is among them.
        """
        self.c.execute(
            "SELECT l.url, l.plugin, p.name, p.queue FROM links AS l "
            "INNER JOIN packages AS p ON l.package=p.id "
            f"WHERE l.plugin IN ({self._placeholders(plugins)}) AND l.status NOT IN (4,10)",
            plugins,
        )
        return self.c.fetchall()

    @style.queue
    def add_finished_link(self, key, package, finished):
        """
        a key can hold what loads the link (a decryption key, a password), so its
        digest is stored.
        """
        self.c.execute(
            "INSERT OR REPLACE INTO finished_links(key, package, finished) VALUES(?,?,?)",
            (hashlib.sha256(key.encode()).hexdigest(), package, finished),
        )

    @style.queue
    def get_finished_links(self, keys):
        """
        return (key, package name, time) for every link with one of these keys that
        was finished.
        """
        digests = {hashlib.sha256(key.encode()).hexdigest(): key for key in keys}
        rows = []
        #: SQLite takes a limited number of values in one statement
        for some in itertools.batched(digests, 500):
            self.c.execute(
                "SELECT key, package, finished FROM finished_links "
                f"WHERE key IN ({self._placeholders(some)})",
                some,
            )
            rows += [
                (digests[digest], package, finished)
                for digest, package, finished in self.c
            ]
        return rows

    @style.queue
    def get_skipped_links(self, reason):
        """
        return (id, url, plugin) for every link that was skipped for this reason,
        the oldest first.
        """
        self.c.execute(
            "SELECT id, url, plugin FROM links WHERE status=4 AND error=? ORDER BY id",
            (reason,),
        )
        return self.c.fetchall()

    @style.queue
    def count_finished_links(self):
        self.c.execute("SELECT COUNT(*) FROM finished_links")
        return self.c.fetchone()[0]

    @style.queue
    def forget_finished_links(self):
        with self.conn:
            self.c.execute("DELETE FROM finished_links")

    @style.queue
    def delete_finished(self):
        with self.conn:  # ensure atomic operation
            self.c.execute("DELETE FROM links WHERE status IN (0,4)")
            self.c.execute(
                "DELETE FROM packages WHERE NOT EXISTS(SELECT 1 FROM links WHERE packages.id=links.package)"
            )

    @style.queue
    def restart_failed(self):
        #: An aborted link was stopped and waits to be resumed, it did not fail
        self.c.execute("UPDATE links SET status=3,error='' WHERE status IN (6, 8)")

    @style.queue
    def find_duplicates(self, id, folder, filename):
        """
        checks if filename exists with different id and same package.
        """
        self.c.execute(
            "SELECT l.plugin FROM links as l INNER JOIN packages as p ON l.package=p.id AND p.folder=? WHERE l.id!=? AND l.status=0 AND l.name=?",
            (folder, id, filename),
        )
        return self.c.fetchone()

    @style.queue
    def purge_links(self):
        self.c.execute("DELETE FROM links;")
        self.c.execute("DELETE FROM packages;")

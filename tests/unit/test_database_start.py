import sqlite3
from types import SimpleNamespace

from pyload.core.threads.database_thread import DatabaseThread

FINISHED = 0
ONLINE = 2
QUEUED = 3
FAILED = 8
ABORTED = 9
DECRYPTING = 10
DOWNLOADING = 12
UNKNOWN = 14


def test_start_aborts_the_unfinished_links_of_the_queue_and_keeps_collected_ones(
    tmp_path,
):
    states_after_start = {
        "queue": {
            FINISHED: FINISHED,
            ONLINE: ABORTED,
            QUEUED: ABORTED,
            FAILED: FAILED,
            ABORTED: ABORTED,
            DECRYPTING: ABORTED,
            DOWNLOADING: ABORTED,
            UNKNOWN: ABORTED,
        },
        "collector": {
            FINISHED: FINISHED,
            ONLINE: ONLINE,
            QUEUED: QUEUED,
            FAILED: FAILED,
            ABORTED: ABORTED,
            DECRYPTING: QUEUED,
            DOWNLOADING: QUEUED,
            UNKNOWN: UNKNOWN,
        },
    }
    connection = sqlite3.connect(tmp_path / "pyload.db", isolation_level=None)
    database = SimpleNamespace(c=connection.cursor())
    DatabaseThread._create_tables(database)
    for package_id, (name, states) in enumerate(states_after_start.items(), start=1):
        database.c.execute(
            "INSERT INTO packages(id, name, queue) VALUES (?, ?, ?)",
            (package_id, name, name == "queue"),
        )
        database.c.executemany(
            "INSERT INTO links(url, status, linkorder, package) VALUES (?, ?, ?, ?)",
            [("http://files.test/quux.bin", state, state, package_id) for state in states],
        )

    DatabaseThread._create_tables(database)

    database.c.execute(
        "SELECT p.name, l.linkorder, l.status FROM links AS l "
        "INNER JOIN packages AS p ON l.package=p.id"
    )
    found = {"queue": {}, "collector": {}}
    for name, state_before, state in database.c.fetchall():
        found[name][state_before] = state
    connection.close()
    assert found == states_after_start

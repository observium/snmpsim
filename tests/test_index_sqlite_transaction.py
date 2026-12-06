"""Without gdbm, an index is built in one SQLite transaction.

Since Python 3.13 `dbm.open()` builds with `dbm.sqlite3`, which commits every
write on its own, and each commit waits for the disk: an interpreter without
gdbm - Windows, the builds uv installs - took seconds over a recording of a
few ten thousand records, and minutes over a large one. The index is now
written in the format of `dbm.sqlite3`, and read back with it, in a single
transaction.

Most CI runners have gdbm, which is preferred over it; the tests take it away
so that the path is run wherever there is a `dbm.sqlite3`.
"""
import dbm
import os
import sqlite3

import pytest

from snmpsim import confdir
from snmpsim.error import SnmpsimError
from snmpsim.record.search import database
from snmpsim.record.search.database import RecordIndex
from snmpsim.record.snmprec import SnmprecRecord

pytestmark = pytest.mark.skipif(
    database.DBM_SQLITE3 is None, reason="no dbm.sqlite3 before Python 3.13"
)

RECORDS = 500

BASE = "1.3.6.1.4.1.99999.60"


@pytest.fixture
def statements(monkeypatch):
    """What the index build says to SQLite, statement by statement."""
    said = []
    connect = sqlite3.connect

    def traced(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(said.append)
        return connection

    monkeypatch.setattr(sqlite3, "connect", traced)

    return said


@pytest.fixture
def recording(tmp_path, monkeypatch):
    """A recording, its index to be built without gdbm."""
    monkeypatch.setattr(database, "DBM_BACKEND", dbm)

    cache = tmp_path / "cache"
    os.makedirs(cache)
    monkeypatch.setattr(confdir, "cache", str(cache))

    path = tmp_path / "device.snmprec"
    # as bytes: in text mode Windows would end the lines in \r\n
    path.write_bytes(
        "".join(f"{BASE}.{n}.0|2|{n}\n" for n in range(1, RECORDS + 1)).encode()
    )

    return str(path)


def test_the_index_is_committed_once(recording, statements):
    RecordIndex(recording, SnmprecRecord()).create()

    commits = [s for s in statements if s.strip().upper().startswith("COMMIT")]
    writes = [s for s in statements if "INTO Dict" in s]

    # every record and the reference to the last one, in one transaction
    assert len(writes) == RECORDS + 1
    assert len(commits) == 1


def test_the_index_is_one_dbm_sqlite3_reads(recording):
    index = RecordIndex(recording, SnmprecRecord()).create()

    assert dbm.whichdb(index.db_file) == "dbm.sqlite3"

    index.open()

    try:
        _, db = index.get_handles()

        with open(recording, "rb") as text:
            for n in (1, 250, RECORDS):
                offset, subtree, _ = db[f"{BASE}.{n}.0"].split(b",")

                text.seek(int(offset))
                assert text.readline() == f"{BASE}.{n}.0|2|{n}\n".encode()
                assert subtree == b"0"

        assert b"last" in db.keys()

    finally:
        index.close()


def test_an_index_left_from_a_cut_build_is_not_taken(recording, monkeypatch):
    """A build that fails half way leaves no index to be served from."""
    index = RecordIndex(recording, SnmprecRecord())

    store = database.SqliteIndexWriter.__setitem__
    written = []

    def failing(self, key, value):
        if len(written) == RECORDS // 2:
            raise OSError("disk full")

        written.append(key)
        store(self, key, value)

    monkeypatch.setattr(database.SqliteIndexWriter, "__setitem__", failing)

    with pytest.raises(OSError):
        index.create()

    leftovers = [
        name
        for name in os.listdir(confdir.cache)
        if name.startswith(os.path.basename(index.db_file))
    ]

    assert leftovers == []
    assert index.needs_build()


def test_a_cut_build_commits_nothing(recording, statements, monkeypatch):
    store = database.SqliteIndexWriter.__setitem__

    def failing(self, key, value):
        if key.endswith(".7.0"):
            raise OSError("disk full")

        store(self, key, value)

    monkeypatch.setattr(database.SqliteIndexWriter, "__setitem__", failing)

    with pytest.raises(OSError):
        RecordIndex(recording, SnmprecRecord()).create()

    assert not [s for s in statements if s.strip().upper().startswith("COMMIT")]


def test_an_index_that_could_not_be_committed_is_not_taken(recording, monkeypatch):
    """The disk filling up shows at the commit, the one write that counts."""
    index = RecordIndex(recording, SnmprecRecord())

    def failing(self):
        self.discard()
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(database.SqliteIndexWriter, "close", failing)

    with pytest.raises(SnmpsimError, match="disk is full"):
        index.create()

    leftovers = [
        name
        for name in os.listdir(confdir.cache)
        if name.startswith(os.path.basename(index.db_file))
    ]

    assert leftovers == []
    assert index.needs_build()

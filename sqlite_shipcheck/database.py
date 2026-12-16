"""Inspect a finished, standalone artifact without creating SQLite sidecars."""

import os
import shutil
import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .content import fingerprint
from .manifest import Issue


class CheckFailed(Exception):
    """A file check failed before row counts could be collected."""

    def __init__(self, code: str, message: str):
        self.issue = Issue(code, message)
        super().__init__(message)


@dataclass(frozen=True)
class Selection:
    """None selects every ordinary table. An empty set selects none."""

    count: set[str] | None
    hash_rows: set[str] | None


@dataclass(frozen=True)
class Measurements:
    user_version: int
    table_count: int
    counts: dict[str, int]
    digests: dict[str, str]


def _file_state(path: Path) -> os.stat_result:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise OSError("Expected a regular file with no links")
    for suffix in ("-wal", "-journal", "-shm"):
        try:
            path.with_name(path.name + suffix).lstat()
        except FileNotFoundError:
            continue
        raise CheckFailed(
            "sidecar",
            f"Found a {suffix} file. Export a standalone backup. Keep the original files together.",
        )
    return info


def _fingerprint(info: os.stat_result) -> tuple[int, ...]:
    # Reading the header can update the access time.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _page_size(path: Path, size: int) -> int:
    with path.open("rb") as stream:
        header = stream.read(100)
    if len(header) < 100 or not header.startswith(b"SQLite format 3\x00"):
        raise CheckFailed("header", "Expected a SQLite 3 header. Check the file and export format.")
    encoded = int.from_bytes(header[16:18], "big")
    page = 65536 if encoded == 1 else encoded
    if not 512 <= page <= 65536 or page & (page - 1) or size % page:
        raise CheckFailed("page_size", "File size or page size is invalid. Export a fresh copy.")
    return page


def _measure(db: sqlite3.Connection, selection: Selection) -> Measurements:
    integrity = db.execute("PRAGMA main.integrity_check(1)").fetchone()
    if integrity is None:
        raise sqlite3.NotSupportedError("This SQLite build lacks integrity checks")
    if integrity != ("ok",):
        raise CheckFailed("integrity", "SQLite found an integrity error. Rebuild the artifact.")
    # We stop after the first violation. Finalize any unread rows before Windows
    # tries to remove the temporary database, even while a traceback is alive.
    with closing(db.execute("PRAGMA main.foreign_key_check")) as keys:
        if keys.description is None:
            raise sqlite3.NotSupportedError("This SQLite build lacks foreign key checks")
        if keys.fetchone() is not None:
            raise CheckFailed(
                "foreign_key",
                "A foreign key has no matching parent. Check the source data.",
            )
    tables = {
        row[1]
        for row in db.execute("PRAGMA main.table_list")
        if row[2] == "table" and not row[1].lower().startswith("sqlite_")
    }
    if not tables:
        raise CheckFailed("no_tables", "No ordinary user tables found. Check the export.")
    version = db.execute("PRAGMA main.user_version").fetchone()
    if version is None:
        raise sqlite3.NotSupportedError("This SQLite build lacks user_version")
    counts = {}
    digests = {}
    if selection.count is not None:
        tables_to_count = tables & selection.count
    else:
        tables_to_count = tables
    for name in sorted(tables_to_count):
        # Identifiers cannot be bound as parameters. Quote only names read from main.table_list.
        quoted = '"' + name.replace('"', '""') + '"'
        if selection.hash_rows is None or name in selection.hash_rows:
            with closing(db.execute(f"SELECT * FROM main.{quoted}")) as rows:
                counts[name], digests[name] = fingerprint(rows)
        else:
            counts[name] = db.execute(f"SELECT count(*) FROM main.{quoted}").fetchone()[0]
    return Measurements(version[0], len(tables), counts, digests)


def _check_copy(path: Path, size: int, page: int, selection: Selection) -> Measurements:
    # Some SQLite builds omit CHECK constraint evaluation on read-only connections.
    # Open only our private copy read/write, then restrict SQL to queries.
    uri = path.as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("PRAGMA query_only = ON")
        db.execute("PRAGMA ignore_check_constraints = OFF")
        if db.execute("PRAGMA trusted_schema").fetchone() != (0,):
            raise sqlite3.NotSupportedError("SQLite trusted_schema control is required")
        if db.execute("PRAGMA ignore_check_constraints").fetchone() != (0,):
            raise sqlite3.NotSupportedError("SQLite CHECK constraint support is required")
        if db.execute("PRAGMA query_only").fetchone() != (1,):
            raise sqlite3.NotSupportedError("SQLite query_only control is required")
        pages = db.execute("PRAGMA main.page_count").fetchone()
        if pages is None:
            raise sqlite3.NotSupportedError("This SQLite build lacks page_count")
        if pages[0] * page != size:
            raise CheckFailed("page_count", "Page count differs from file size. Rebuild the file.")
        return _measure(db, selection)


def inspect(path: Path, selection: Selection) -> Measurements:
    """Validate the file and measure the selected tables on a private copy."""
    if sqlite3.sqlite_version_info < (3, 37, 0):
        raise sqlite3.NotSupportedError("SQLite 3.37 or newer is required")
    path = path.absolute()
    before = _file_state(path)
    page = _page_size(path, before.st_size)
    with TemporaryDirectory(prefix="sqlite-shipcheck-") as directory:
        copy = Path(directory) / "artifact.sqlite"
        shutil.copyfile(path, copy)
        result = _check_copy(copy, before.st_size, page, selection)
    if _fingerprint(_file_state(path)) != _fingerprint(before):
        raise CheckFailed("changed", "The file changed during inspection. Retry on a closed copy.")
    return result

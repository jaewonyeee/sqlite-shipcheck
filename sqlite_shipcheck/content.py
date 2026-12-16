"""Version 1 of the order-independent table fingerprint, documented in docs/content.md."""

import sqlite3
import struct
from contextlib import closing
from hashlib import sha256


def _row_digest(row: tuple[object, ...]) -> bytes:
    h = sha256()
    for value in row:
        if value is None:
            h.update(b"N")
        elif isinstance(value, int):
            h.update(b"I" + struct.pack(">q", value))
        elif isinstance(value, float):
            h.update(b"R" + struct.pack(">d", value))
        elif isinstance(value, (str, bytes)):
            data = value.encode("utf-8") if isinstance(value, str) else value
            h.update(b"T" if isinstance(value, str) else b"B")
            h.update(struct.pack(">Q", len(data)))
            h.update(data)
        else:
            raise sqlite3.NotSupportedError("Unsupported SQLite value type")
    return h.digest()


def fingerprint(rows: sqlite3.Cursor) -> tuple[int, str]:
    """Hash the visible columns and the multiset of rows, including duplicates."""
    table = sha256(b"sqlite-shipcheck/table/v1\x00")
    table.update(_row_digest(tuple(column[0] for column in rows.description)))
    # Let SQLite spill to temporary storage instead of retaining every row in Python.
    # Only fixed-size digests enter the sorter. There is no UNIQUE constraint.
    with closing(sqlite3.connect("")) as sorter:
        sorter.execute("CREATE TABLE digests (value BLOB NOT NULL)")
        sorter.executemany("INSERT INTO digests VALUES (?)", ((_row_digest(row),) for row in rows))
        count = 0
        for (digest,) in sorter.execute("SELECT value FROM digests ORDER BY value"):
            table.update(digest)
            count += 1
    return count, table.hexdigest()

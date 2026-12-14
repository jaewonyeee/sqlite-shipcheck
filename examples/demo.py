"""Show how a valid SQLite export can still be missing a record."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


def run(*args: str, expected: int = 0) -> str:
    process = subprocess.run(
        [sys.executable, "-m", "sqlite_shipcheck", *args],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        timeout=30,
    )
    if process.returncode != expected:
        raise SystemExit(
            f"Unexpected result ({process.returncode}) {process.stdout}{process.stderr}"
        )
    return process.stdout or process.stderr


def main() -> None:
    with TemporaryDirectory() as folder:
        path = Path(folder) / "transit.db"
        manifest = Path(folder) / "expected.json"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                PRAGMA user_version = 7;
                CREATE TABLE stops(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
                INSERT INTO stops VALUES (1, 'Park'), (2, 'Lake'), (3, 'Museum');
            """)
        manifest.write_text(run(str(path), "--snapshot"), encoding="utf-8")
        print("1. Record the expected counts from a reference export.")
        print(manifest.read_text(encoding="utf-8"))

        with closing(sqlite3.connect(path)) as db:
            db.execute("DELETE FROM stops WHERE id = 3")
            db.commit()
        print("2. Remove one stop and check the file without the manifest.")
        print(run(str(path)))
        print("3. Check the same file with the manifest.")
        result = run(str(path), "--expect", str(manifest), expected=1)
        if "[row_count]" not in result:
            raise SystemExit(result)
        print(result)
        print("Demo complete. The manifest caught the missing stop.")


if __name__ == "__main__":
    main()

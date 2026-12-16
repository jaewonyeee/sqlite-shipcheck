"""Reproduce the content check against a pinned copy of PROJ's SQLite database."""

import argparse
import io
import json
import sqlite3
import subprocess
import sys
import urllib.request
import zipfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

WHEEL_URL = (
    "https://files.pythonhosted.org/packages/53/78/"
    "4c64199146eed7184eb0e85bedec60a4aa8853b6ffe1ab1f3a8b962e70a0/"
    "pyproj-3.7.2-cp312-cp312-macosx_14_0_arm64.whl"
)
WHEEL_SHA256 = "567caa03021178861fad27fabde87500ec6d2ee173dd32f3e2d9871e40eebd68"
DB_SHA256 = "ec8cea0a5490a6f9247d9063645049e0f93fb83307067ebfc859187f0539e67e"


def database_bytes(wheel_path: Path | None) -> bytes:
    if wheel_path is None:
        with urllib.request.urlopen(WHEEL_URL, timeout=30) as response:
            archive = response.read(4_620_650 + 1)
    else:
        archive = wheel_path.read_bytes()
    if sha256(archive).hexdigest() != WHEEL_SHA256:
        raise SystemExit("Unexpected pyproj archive. See docs/content.md for the pinned file.")
    # Only read this data file. No pyproj code is installed or imported.
    with zipfile.ZipFile(io.BytesIO(archive)) as wheel:
        data = wheel.read("pyproj/proj_dir/share/proj/proj.db")
    if sha256(data).hexdigest() != DB_SHA256:
        raise SystemExit("Database checksum mismatch. Stopping before SQLite opens the file.")
    return data


def run(db: Path, *flags: str, expected: int = 0) -> str:
    process = subprocess.run(
        [sys.executable, "-m", "sqlite_shipcheck", str(db), *flags],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        timeout=120,
    )
    if process.returncode != expected:
        raise SystemExit(f"Unexpected exit {process.returncode}. {process.stdout}{process.stderr}")
    return process.stdout


def exercise(folder: Path, data: bytes) -> None:
    source = folder / "proj.db"
    source.write_bytes(data)
    content = folder / "content.json"
    counts = folder / "counts.json"
    content.write_text(run(source, "--snapshot", "--content"), encoding="utf-8")
    counts.write_text(run(source, "--snapshot"), encoding="utf-8")
    tables = json.loads(counts.read_text(encoding="utf-8"))["tables"]
    print(f"PROJ 9.5.1, {len(tables)} tables, {sum(t['rows'] for t in tables.values())} rows")

    reordered = folder / "reordered.db"
    reordered.write_bytes(data)
    with closing(sqlite3.connect(reordered)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        moved = db.execute("UPDATE alias_name SET rowid = -rowid").rowcount
        db.commit()
    if moved != tables["alias_name"]["rows"] or moved == 0:
        raise SystemExit("The reorder experiment did not touch every alias.")

    changed = folder / "changed.db"
    changed.write_bytes(data)
    with closing(sqlite3.connect(changed)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        edits = db.execute(
            "UPDATE unit_of_measure SET conv_factor = conv_factor + 0.0001 "
            "WHERE auth_name = 'EPSG' AND code = 9002"
        ).rowcount
        db.commit()
    if edits != 1:
        raise SystemExit("Expected to change exactly one conversion factor.")

    for candidate in (source, reordered, changed):
        run(candidate, "--expect", str(counts), "--json")
        expected = int(candidate == changed)
        result = json.loads(run(candidate, "--expect", str(content), "--json", expected=expected))
        if result["tables_hashed"] != len(tables):
            raise SystemExit("The content check missed a table.")
        if expected:
            issues = result["issues"]
            if (
                len(issues) != 1
                or issues[0]["code"] != "content"
                or '"unit_of_measure"' not in issues[0]["message"]
            ):
                raise SystemExit("The content check did not isolate the changed table.")
        print(f"{candidate.name}  counts=ok  content={result['status']}")
    if source.read_bytes() != data:
        raise SystemExit("The reference database changed.")
    print(f"Verified {moved} reordered aliases and one changed conversion factor.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--download", action="store_true", help="fetch the pinned wheel from PyPI")
    source.add_argument("--wheel", type=Path, help="use an existing copy of the pinned wheel")
    args = parser.parse_args()
    with TemporaryDirectory() as root:
        exercise(Path(root), database_bytes(args.wheel))


if __name__ == "__main__":
    main()

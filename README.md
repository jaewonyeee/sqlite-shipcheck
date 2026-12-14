# sqlite-shipcheck

[한국어 사용법](README.ko.md) · [Checks](https://github.com/jaewonyeee/sqlite-shipcheck/actions/workflows/checks.yml) · [MIT license](LICENSE)

Check a SQLite file before bundling it with an app, offline map or dataset.
A transit database with a missing stop can still pass SQLite's integrity check.
Compare it with a known-good export to catch a drop in row counts.

```text
FAIL [row_count] Expected exactly 3 rows in "stops", found 2. Check the export.
```

## Try it with synthetic data

Use Python 3.11+ with SQLite 3.37+ and the standard `sqlite3` module.
The CLI runs locally with no third-party runtime packages or network calls.

```sh
git clone https://github.com/jaewonyeee/sqlite-shipcheck.git
cd sqlite-shipcheck
python3 examples/demo.py
```

The demo creates a temporary database, records three stops, removes one and runs both checks.
The final `FAIL [row_count]` is the expected result. The demo exits successfully when it catches the omission.

Run directly from this directory with `python3 -m sqlite_shipcheck`. For an installed
`sqlite-shipcheck` command, run `python3 -m pip install .` inside a virtual environment.

## Check your release

Use a **trusted, closed, standalone export**. Allow temporary disk space for a full copy.
Keep the reference and the candidate separate.

```sh
# Check the structure and foreign keys of a finished export.
python3 -m sqlite_shipcheck candidate.db

# Record a reviewed reference in a new file. Shell redirection overwrites existing files.
python3 -m sqlite_shipcheck reference.db --snapshot > reference.snapshot.json

# Check the release candidate against that reference.
python3 -m sqlite_shipcheck candidate.db --expect reference.snapshot.json --json
```

Review the snapshot before using it as a baseline. Regenerating it from a broken
candidate would make the same omissions pass. A run without an expectations file
reports `row_counts_checked=0`.

### Set the counts you expect

A snapshot uses exact counts. For a growing table, replace `rows` with `min_rows`.
For example, this manifest requires two regions and at least three stops.

```json
{
  "user_version": 7,
  "tables": {
    "regions": {"rows": 2},
    "stops": {"min_rows": 3}
  }
}
```

- Supply `user_version`, `tables` or both. The version is a signed 32-bit integer set by your application.
- Use one nonnegative integer rule per listed table. A minimum of zero checks that the table exists.
- Names must match exactly. Extra tables are allowed. Snapshots include ordinary user tables only.
- A count cannot detect replaced values, missing records offset by duplicates or extra columns.

### Interpret the result

| Exit | JSON status | Meaning |
| --- | --- | --- |
| 0 | `ok` | All requested checks passed. |
| 1 | `failed` | A file check or a manifest rule failed. Inspect the issue code before shipping. |
| 2 | `error` | The check could not finish. Check arguments, permissions, disk space or the SQLite build. |

Use `--json` for a report on stdout. Each issue has a `code` and a `message`.
`table_count` counts ordinary tables and `tables_counted` counts tables with a row measurement.
Argument syntax errors go to stderr. A failed `--snapshot` leaves stdout empty.
In CI, stop packaging on **any nonzero exit**.

## What happens to the file

1. The tool rejects links, nonregular files and adjacent `-wal`, `-shm` or `-journal` files, even empty ones.
   A [WAL](https://sqlite.org/wal.html#the_wal_file) can contain committed data. Keep the files together.
   Use a [SQLite backup](https://sqlite.org/backup.html) to create a new standalone export.
   A detached log that disappeared before the check cannot be detected reliably.
2. It reads the header and copies the bytes to a private temporary directory.
   SQLite opens only the copy. Queries run with `trusted_schema=OFF` and `query_only=ON`.
3. It checks page layout, [integrity](https://sqlite.org/pragma.html#pragma_integrity_check)
   and [foreign keys](https://sqlite.org/pragma.html#pragma_foreign_key_check).
   The file must contain at least one ordinary user table. Views, virtual tables, shadow
   tables and internal tables are excluded from row counts.
4. It removes the copy on normal exit and checks the original file's metadata again.
   These checks cannot make a live database safe to copy. See [security and limitations](SECURITY.md).

## Development

```sh
python3 -W error -m unittest discover -s tests -v
```

See [how to contribute](CONTRIBUTING.md). The project uses the SQLite library provided
by Python. SQLite's authors [dedicate it to the public domain](https://sqlite.org/copyright.html).

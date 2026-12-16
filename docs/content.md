# Detect changed values in a SQLite export

A row count can stay constant while an export changes a coordinate, a unit or a name.
Create the manifest once from a trusted reference file. Keep the manifest separate from the candidate.

```sh
python3 -m sqlite_shipcheck reference.db --snapshot --content > reference.snapshot.json
python3 -m sqlite_shipcheck candidate.db --expect reference.snapshot.json --json
```

A `content` issue identifies a table whose count matched and whose fingerprint changed.
When its count differs, the tool reports `row_count` once for that table. Inspect the
affected table locally. Reports omit the actual values and the fingerprints.

## Reproduce the PROJ experiment

[PROJ](https://proj.org/en/stable/resource_files.html#proj-db) ships a SQLite database for
coordinate transformations. The [example](../examples/verify_proj.py) checks a specific
PROJ 9.5.1 database, then changes two disposable copies to exercise the checker.
Run from the repository root with Python 3.11+ and SQLite 3.37+.

```sh
python3 examples/verify_proj.py --download
```

The example downloads a 4,620,650-byte [pyproj 3.7.2 archive from PyPI](https://pypi.org/project/pyproj/3.7.2/#files).
It checks the SHA-256 of the archive and reads only `pyproj/proj_dir/share/proj/proj.db`.
It checks the database digest before opening any copies. The archive is for macOS ARM64,
but the example reads it as a ZIP on all platforms without installing or importing pyproj.

For an offline run, download the [pinned archive](https://files.pythonhosted.org/packages/53/78/4c64199146eed7184eb0e85bedec60a4aa8853b6ffe1ab1f3a8b962e70a0/pyproj-3.7.2-cp312-cp312-macosx_14_0_arm64.whl)
as `pyproj.whl` and use `python3 examples/verify_proj.py --wheel pyproj.whl`.

| Input | SHA-256 |
| --- | --- |
| pyproj archive | `567caa03021178861fad27fabde87500ec6d2ee173dd32f3e2d9871e40eebd68` |
| Original proj.db | `ec8cea0a5490a6f9247d9063645049e0f93fb83307067ebfc859187f0539e67e` |

The reference contains 37 ordinary tables and 74,568 rows. The example runs both modes
on all three inputs and verifies that the reference remains byte-for-byte unchanged.

| Input | Change in the temporary copy | Count exit | Content exit |
| --- | --- | --- | --- |
| Reference | None | 0 | 0 |
| Reordered | Negate the implicit row IDs of all 17,551 rows in `alias_name` | 0 | 0 |
| Changed | Add 0.0001 to the conversion factor for EPSG unit 9002 in `unit_of_measure` | 0 | 1 |

The last failure is intentional. The example exits successfully only when the check
identifies `unit_of_measure` as the sole changed table. The edit exists only in the
experiment. It makes no claim about the accuracy of the upstream data or PROJ's use of this tool.

## Scope and cost

Use `--snapshot` alone for an inexpensive count baseline. Add `--content` to read
the visible columns of every ordinary table. Keep `sha256` only on the exact-count
rules where values must match. Extra tables are allowed in both modes.

- The fingerprint covers visible column names in order, values, their SQLite storage
  classes and the number of occurrences of each row. An explicit primary key is included.
- Physical layout, implicit row IDs and row order are ignored. The checker does not
  compare index definitions, triggers, declared column types or other schema SQL.
- Each row is read into Python in turn. SQLite sorts 32-byte digests for one table
  at a time. Allow additional temporary space for the digests and the sort.
  Very large individual values can still take substantial memory.
- Keep manifests private when table names, counts or predictable values could reveal
  sensitive information. See [Security](../SECURITY.md).

## Fingerprint format v1

The input is the result of `SELECT *` from one ordinary table. Encode each value
as a one-byte ASCII tag followed by the payload below. Integers and lengths use big-endian order.

| SQLite value | Tag | Payload |
| --- | --- | --- |
| NULL | N | Empty |
| INTEGER | I | Signed 64-bit integer |
| REAL | R | IEEE 754 binary64 in big-endian order |
| TEXT | T | Unsigned 64-bit byte count followed by UTF-8 bytes |
| BLOB | B | Unsigned 64-bit byte count followed by the bytes |

1. Concatenate the encoded fields of each row and compute its SHA-256 digest.
2. Encode the ordered column names as one row of text and compute its digest.
3. Start a new SHA-256 with ASCII `sqlite-shipcheck/table/v1` and one zero byte.
4. Append the raw column digest. Append all raw row digests in ascending byte order,
   keeping every duplicate. Store the final digest as lowercase hexadecimal.

The [cross-version test](../tests/test_content.py) fixes the expected digest of
columns `i,r,t,b,n` and the single row `(-1, 1.5, '한', X'00ff', NULL)` at
`a322de23a18152e8fb0bfc2ecaf429c298615a914e13605d37a45474d7af743b`.

"""Command line interface for sqlite-shipcheck."""

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .database import CheckFailed, Measurements, inspect
from .manifest import Issue, Manifest, load_manifest


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="sqlite-shipcheck",
        description="Check one closed, standalone SQLite file before release.",
        epilog="Exit codes are 0 for pass, 1 for failed checks and 2 for incomplete checks.",
        allow_abbrev=False,
    )
    parser.add_argument("database", type=Path, help="path to a trusted offline SQLite file")
    parser.add_argument("--expect", type=Path, metavar="FILE", help="check a JSON manifest")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="print the check report as JSON")
    output.add_argument(
        "--snapshot",
        action="store_true",
        help="print a manifest with exact row counts after checks pass",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    if args.snapshot and args.expect:
        parser.error("Use --snapshot on the reference file, then --expect on the candidate.")
    return args


def _report(
    status: int,
    issues: list[Issue],
    as_json: bool,
    result: Measurements | None = None,
) -> int:
    if as_json:
        payload = {
            "status": ("ok", "failed", "error")[status],
            "issues": [asdict(issue) for issue in issues],
            "table_count": result.table_count if result else None,
            "tables_counted": len(result.counts) if result else None,
            "user_version": result.user_version if result else None,
        }
        print(json.dumps(payload, sort_keys=True))
    elif issues:
        label = "FAIL" if status == 1 else "ERROR"
        for issue in issues:
            print(f"{label} [{issue.code}] {issue.message}", file=sys.stderr)
    elif result:
        print(
            f"PASS  tables={result.table_count}  user_version={result.user_version}"
            f"  row_counts_checked={len(result.counts)}"
        )
    return status


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    try:
        manifest = load_manifest(args.expect) if args.expect else Manifest()
    except ValueError as error:
        return _report(2, [Issue("manifest", str(error))], args.json)
    try:
        result = inspect(args.database, None if args.snapshot else set(manifest.tables))
    except CheckFailed as error:
        return _report(1, [error.issue], args.json)
    except OSError:
        message = (
            "Check file access and free temporary space. "
            "Supply a regular database file without symbolic or hard links."
        )
        return _report(2, [Issue("input", message)], args.json)
    except sqlite3.NotSupportedError:
        message = "Use a standard SQLite 3.37+ build with constraint and integrity checks."
        return _report(2, [Issue("runtime", message)], args.json)
    except (sqlite3.Error, UnicodeError) as error:
        # Native diagnostics can contain private schema or row details.
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF
        if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            message = "SQLite could not read a valid database. Rebuild the artifact."
            return _report(1, [Issue("integrity", message)], args.json)
        message = "SQLite could not finish. Check the export, schema and SQLite build."
        return _report(2, [Issue("sqlite", message)], args.json)

    if args.snapshot:
        tables = {name: {"rows": count} for name, count in result.counts.items()}
        print(
            json.dumps(
                {"user_version": result.user_version, "tables": tables}, indent=2, sort_keys=True
            )
        )
        return 0
    issues = manifest.compare(result.user_version, result.counts)
    return _report(int(bool(issues)), issues, args.json, result)


if __name__ == "__main__":
    raise SystemExit(main())

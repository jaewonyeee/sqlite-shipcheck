import io
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sqlite_shipcheck import database
from sqlite_shipcheck.__main__ import main


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "도시 100% #1.sqlite"
        self.manifest = self.root / "expected.json"
        self.sql("""
            PRAGMA user_version = 7;
            CREATE TABLE regions(id INTEGER PRIMARY KEY);
            CREATE TABLE stops(id INTEGER PRIMARY KEY, region REFERENCES regions, label TEXT);
            INSERT INTO regions VALUES(1);
            INSERT INTO stops VALUES(1, 1, 'private row'),(2, 1, 'second row');
            CREATE VIEW route AS SELECT * FROM stops;
        """)

    def sql(self, script):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(script)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main([str(self.db), *map(str, args)])
        self.assertNotIn("private row", out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def report(self, expected_code, *args):
        code, out, err = self.run_cli("--json", *args)
        self.assertEqual(code, expected_code, (out, err))
        self.assertEqual(err, "")
        return json.loads(out)

    def expect(self, data, status=1):
        self.manifest.write_text(json.dumps(data), encoding="utf-8")
        return self.report(status, "--expect", self.manifest)

    def test_module_entrypoint_and_read_only_file(self):
        before = self.db.read_bytes()
        stamp = self.db.stat().st_mtime_ns
        self.db.chmod(0o444)
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "sqlite_shipcheck", str(self.db)],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
            self.assertIn("PASS", proc.stdout)
            self.assertEqual(proc.stderr, "")
            self.assertEqual(self.db.read_bytes(), before)
            self.assertEqual(self.db.stat().st_mtime_ns, stamp)
            self.assertEqual(list(self.root.iterdir()), [self.db])
        finally:
            self.db.chmod(0o600)

    def test_snapshot_round_trip_detects_missing_data_that_integrity_check_misses(self):
        status, out, err = self.run_cli("--snapshot")
        self.assertEqual((status, err), (0, ""))
        baseline = json.loads(out)
        self.assertEqual(
            baseline,
            {
                "user_version": 7,
                "tables": {"regions": {"rows": 1}, "stops": {"rows": 2}},
            },
        )
        self.assertEqual(self.expect(baseline, 0)["status"], "ok")
        self.sql("DELETE FROM stops WHERE id = 2;")
        self.assertEqual(self.report(0)["status"], "ok")
        failure = self.expect(baseline)
        self.assertEqual(failure["issues"][0]["code"], "row_count")
        self.assertIn("stops", failure["issues"][0]["message"])

    def test_multiple_mismatches_and_minimum_rows(self):
        self.expect({"tables": {"stops": {"min_rows": 1}}}, 0)
        result = self.expect(
            {
                "user_version": 8,
                "tables": {
                    "route": {"rows": 2},
                    "absent": {"min_rows": 0},
                    "stops": {"min_rows": 3},
                },
            }
        )
        self.assertCountEqual(
            [i["code"] for i in result["issues"]],
            ["user_version", "missing_table", "missing_table", "row_count"],
        )

    def test_difficult_identifiers_are_literal_and_output_is_escaped(self):
        name = 'stop "01"\n역'
        self.sql('CREATE TABLE "stop ""01""\n역"(id INTEGER PRIMARY KEY) WITHOUT ROWID;')
        self.expect({"tables": {name: {"rows": 0}}}, 0)
        self.assertIn(name, json.loads(self.run_cli("--snapshot")[1])["tables"])
        self.manifest.write_text(json.dumps({"tables": {name: {"rows": 1}}}), encoding="utf-8")
        code, out, err = self.run_cli("--expect", self.manifest)
        self.assertEqual(code, 1)
        self.assertIn(r"\n", out + err)

    def test_unresolved_reference_blocks_snapshot(self):
        self.sql("PRAGMA foreign_keys = OFF; DELETE FROM regions;")
        self.assertEqual(self.report(1)["issues"][0]["code"], "foreign_key")
        code, out, err = self.run_cli("--snapshot")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("foreign_key", err)

    def test_active_wal_is_left_alone(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("INSERT INTO regions VALUES(3)")
            db.commit()
            wal = Path(str(self.db) + "-wal")
            before = wal.read_bytes()
            self.assertGreater(len(before), 32)
            self.assertEqual(self.report(1)["issues"][0]["code"], "sidecar")
            self.assertEqual(wal.read_bytes(), before)
        self.assertEqual(self.report(0)["status"], "ok")
        self.assertFalse(wal.exists())

    def test_even_empty_sidecars_are_flagged_and_preserved(self):
        for suffix in ("-journal", "-wal", "-shm"):
            with self.subTest(suffix=suffix):
                path = Path(str(self.db) + suffix)
                path.touch()
                self.assertEqual(self.report(1)["issues"][0]["code"], "sidecar")
                self.assertEqual(path.read_bytes(), b"")
                path.unlink()

    def test_missing_input_is_never_created(self):
        self.db.unlink()
        self.assertEqual(self.report(2)["status"], "error")
        self.assertFalse(self.db.exists())

    def test_empty_or_non_sqlite_file(self):
        for content in (b"", b"this is a plain text file" * 30):
            self.db.write_bytes(content)
            self.assertEqual(self.report(1)["issues"][0]["code"], "header")

    def test_truncated_page(self):
        self.db.write_bytes(self.db.read_bytes()[:-1])
        self.assertEqual(self.report(1)["issues"][0]["code"], "page_size")

    def test_trailing_whole_page(self):
        page_size = int.from_bytes(self.db.read_bytes()[16:18], "big")
        with self.db.open("ab") as stream:
            stream.write(bytes(page_size if page_size != 1 else 65536))
        self.assertEqual(self.report(1)["issues"][0]["code"], "page_count")

    def test_maximum_page_size(self):
        self.sql("PRAGMA page_size=65536; VACUUM;")
        self.assertEqual(self.db.read_bytes()[16:18], b"\x00\x01")
        self.assertEqual(self.report(0)["table_count"], 2)

    def test_check_constraint_violation_keeps_data_out_of_report(self):
        self.sql("""
            CREATE TABLE grades(mark INTEGER CHECK(mark >= 0));
            PRAGMA ignore_check_constraints=ON;
            INSERT INTO grades VALUES(-5);
        """)
        self.assertEqual(self.report(1)["issues"][0]["code"], "integrity")

    def test_change_during_inspection_fails_the_check(self):
        original = database._measure

        def touch_after_measuring(*args):
            result = original(*args)
            stamp = self.db.stat().st_mtime_ns + 5_000_000_000
            os.utime(self.db, ns=(stamp, stamp))
            return result

        with patch.object(database, "_measure", touch_after_measuring):
            self.assertEqual(self.report(1)["issues"][0]["code"], "changed")

    def test_hard_links_could_hide_a_journal_under_another_name(self):
        (self.root / "alias.db").hardlink_to(self.db)
        self.assertEqual(self.report(2)["issues"][0]["code"], "input")

    def test_conflicting_flags(self):
        for args in (("--snapshot", "--json"), ("--snapshot", "--expect", self.manifest)):
            with self.subTest(args=args), self.assertRaises(SystemExit) as exit_info:
                self.run_cli(*args)
            self.assertEqual(exit_info.exception.code, 2)

    def test_sqlite_error_is_redacted(self):
        with patch.object(
            database, "_measure", side_effect=sqlite3.OperationalError("private row")
        ):
            self.assertEqual(self.report(2)["issues"][0]["code"], "sqlite")

    def test_sqlite_opens_a_private_copy_removed_after_success_and_failure(self):
        original = sqlite3.connect
        opened = []

        def observe_open(database_path, **kwargs):
            opened.append(database_path)
            return original(database_path, **kwargs)

        scratch = self.root / "scratch"
        scratch.mkdir()
        for code in (0, 1):
            if code == 1:
                self.sql("PRAGMA foreign_keys=OFF; DELETE FROM regions;")
            with (
                patch("tempfile.tempdir", str(scratch)),
                patch.object(sqlite3, "connect", observe_open),
            ):
                self.report(code)
            self.assertTrue(opened[-1].startswith(scratch.as_uri() + "/"))
            self.assertEqual(list(scratch.iterdir()), [])
        self.assertEqual(len(opened), 2)

    def test_incomplete_copy_cannot_pass(self):
        with patch.object(database.shutil, "copyfile", side_effect=OSError("disk full")):
            self.assertEqual(self.report(2)["issues"][0]["code"], "input")

    def test_report_shows_whether_row_counts_were_checked(self):
        self.assertEqual(self.report(0)["tables_counted"], 0)
        result = self.expect({"tables": {"stops": {"min_rows": 2}}}, 0)
        self.assertEqual(result["table_count"], 2)
        self.assertEqual(result["tables_counted"], 1)

    def test_directory_is_not_a_database(self):
        self.db = self.root
        self.assertEqual(self.report(2)["status"], "error")

    def test_no_ordinary_table(self):
        self.sql("DROP VIEW route; DROP TABLE stops; DROP TABLE regions;")
        self.assertEqual(self.report(1)["issues"][0]["code"], "no_tables")

    def test_invalid_expectations_cannot_silently_pass(self):
        for bad in (
            None,
            [],
            {},
            {"user_version": True},
            {"tables": {}},
            {"tables": {"a": {"min_rows": -1}}},
            {"tables": {"a": {"rows": True}}},
            {"tables": {"a": {"rows": 1.5}}},
            {"table": {}, "user_version": 7},
            {"tables": {"a": {"rows": 2, "min_rows": 1}}},
            {"tables": {"a": {}}},
            {"tables": {"stops": {"row": 2}}},
            {"user_version": 2**31},
        ):
            with self.subTest(bad=bad):
                self.assertEqual(self.expect(bad, 2)["issues"][0]["code"], "manifest")

    def test_unreadable_or_ambiguous_expectations(self):
        self.report(2, "--expect", self.manifest)
        for data in [
            b"{",
            b"\xff",
            b'{"user_version":8,"user_version":7}',
            b'{"tables":{"stops":{"rows":0,"rows":2}}}',
        ]:
            self.manifest.write_bytes(data)
            self.assertEqual(self.report(2, "--expect", self.manifest)["status"], "error")

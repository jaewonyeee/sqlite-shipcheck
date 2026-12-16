import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sqlite_shipcheck.__main__ import main


class ContentChecks(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "export.db"
        self.reference = self.path.with_suffix(".json")
        self.sql("""
            CREATE TABLE stops(id INTEGER PRIMARY KEY, label TEXT);
            INSERT INTO stops VALUES (4, 'private label'), (8, '서울');
            CREATE TABLE pairs(a, b);
            INSERT INTO pairs VALUES ('a', 'bc'), ('ab', 'c'), ('ab', 'c');
        """)

    def sql(self, script):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(script)

    def run_tool(self, *flags, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main([str(self.path), *flags])
        self.assertEqual(code, expected, (stdout.getvalue(), stderr.getvalue()))
        self.assertNotIn("private label", stdout.getvalue() + stderr.getvalue())
        self.assertEqual(stderr.getvalue(), "")
        return json.loads(stdout.getvalue())

    def snapshot(self):
        return self.run_tool("--snapshot", "--content")

    def verify(self, baseline, expected=0):
        self.reference.write_text(json.dumps(baseline), encoding="utf-8")
        return self.run_tool("--json", "--expect", str(self.reference), expected=expected)

    def test_counts_still_pass_but_changed_value_fails(self):
        counts = self.run_tool("--snapshot")
        baseline = self.snapshot()
        self.assertNotIn("sha256", counts["tables"]["stops"])
        self.assertRegex(baseline["tables"]["stops"]["sha256"], r"^[0-9a-f]{64}$")
        self.sql("UPDATE stops SET label = 'new label' WHERE id = 4;")
        self.assertEqual(self.verify(counts)["tables_hashed"], 0)
        result = self.verify(baseline, 1)
        self.assertEqual([i["code"] for i in result["issues"]], ["content"])
        self.assertIn("stops", result["issues"][0]["message"])
        self.assertNotIn(baseline["tables"]["stops"]["sha256"], json.dumps(result))

    def test_v1_known_answer_for_all_storage_classes(self):
        self.sql("""
            CREATE TABLE sample(i,r,t,b,n);
            INSERT INTO sample VALUES(-1,1.5,'한',X'00ff',NULL);
        """)
        digest = self.snapshot()["tables"]["sample"]["sha256"]
        self.assertEqual(digest, "a322de23a18152e8fb0bfc2ecaf429c298615a914e13605d37a45474d7af743b")

    def test_count_only_never_scans_values_for_fingerprints(self):
        with patch("sqlite_shipcheck.database.fingerprint") as fingerprint:
            baseline = self.run_tool("--snapshot")
            self.verify(baseline)
            fingerprint.assert_not_called()

    def test_named_key_is_part_of_the_data(self):
        baseline = self.snapshot()
        self.sql("UPDATE stops SET id = 12 WHERE id = 4;")
        self.assertEqual(self.verify(baseline, 1)["issues"][0]["code"], "content")

    def test_order_storage_and_indexes_do_not_change_content(self):
        before = self.snapshot()
        self.sql("""
            UPDATE pairs SET rowid = -rowid;
            CREATE INDEX by_label ON stops(label DESC);
            VACUUM;
        """)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.verify(before)["tables_hashed"], 2)

    def test_duplicate_multiplicity_and_column_boundaries(self):
        baseline = self.snapshot()
        self.sql("UPDATE pairs SET a = 'a', b = 'bc' WHERE rowid = 2;")
        self.assertEqual(self.verify(baseline, 1)["issues"][0]["code"], "content")

    def test_storage_classes_and_embedded_nuls(self):
        self.sql("DELETE FROM pairs;")
        digests = set()
        for value in (None, "", b"", "1", 1, 1.0, b"1", "a\x00b", b"a\x00b", "a", -(2**63)):
            with closing(sqlite3.connect(self.path)) as db:
                db.execute("DELETE FROM pairs")
                db.execute("INSERT INTO pairs VALUES (?, NULL)", (value,))
                db.commit()
            digests.add(self.snapshot()["tables"]["pairs"]["sha256"])
        self.assertEqual(len(digests), 11)

    def test_column_names_matter_even_if_empty(self):
        self.sql("DELETE FROM pairs;")
        baseline = self.snapshot()
        self.sql("ALTER TABLE pairs RENAME COLUMN b TO renamed;")
        self.assertEqual(self.verify(baseline, 1)["issues"][0]["code"], "content")

    def test_quoted_identifiers_generated_column_and_without_rowid(self):
        self.sql("""
            CREATE TABLE "a""b"("key" TEXT PRIMARY KEY, v AS (length("key"))) WITHOUT ROWID;
            INSERT INTO "a""b" VALUES('테스트');
        """)
        before = self.snapshot()
        self.assertIn('a"b', before["tables"])
        self.assertEqual(self.verify(before)["tables_hashed"], 3)

    def test_hash_only_requested_tables(self):
        baseline = self.snapshot()
        baseline["tables"]["stops"] = {"min_rows": 1}
        self.sql("UPDATE stops SET label = 'updated';")
        self.assertEqual(self.verify(baseline)["tables_hashed"], 1)

    def test_row_count_mismatch_is_reported_once(self):
        baseline = self.snapshot()
        self.sql("DELETE FROM stops;")
        issues = self.verify(baseline, 1)["issues"]
        self.assertEqual([i["code"] for i in issues], ["row_count"])

    def test_content_needs_snapshot(self):
        with self.assertRaises(SystemExit) as exit_info:
            self.run_tool("--content")
        self.assertEqual(exit_info.exception.code, 2)

    def test_invalid_digests_fail_before_opening_the_database(self):
        digest = "1" * 64
        bad_rules = [
            {"sha256": digest},
            {"min_rows": 2, "sha256": digest},
            {"rows": 2, "sha256": None},
            {"rows": 2, "sha256": 1},
            {"rows": 2, "sha256": "z" * 64},
            {"rows": 2, "sha256": "0" * 63},
            {"rows": 2, "sha256": digest + "0"},
            {"rows": 2, "sha256": "A" * 64},
        ]
        with patch("sqlite_shipcheck.__main__.inspect") as inspect:
            for rule in bad_rules:
                with self.subTest(rule=rule):
                    result = self.verify({"tables": {"stops": rule}}, 2)
                    self.assertEqual(result["issues"][0]["code"], "manifest")
            inspect.assert_not_called()

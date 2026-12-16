"""Validate a release manifest and compare it with measured counts."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Issue:
    code: str
    message: str


@dataclass(frozen=True)
class TableRule:
    count: int
    minimum: bool
    sha256: str | None = None


@dataclass(frozen=True)
class Manifest:
    user_version: int | None = None
    tables: dict[str, TableRule] = field(default_factory=dict)

    def compare(self, version: int, counts: dict[str, int], digests: dict[str, str]) -> list[Issue]:
        issues = []
        if self.user_version is not None and version != self.user_version:
            issues.append(
                Issue(
                    "user_version",
                    f"Expected user_version {self.user_version}, found {version}. "
                    "Check migrations.",
                )
            )
        for name, rule in sorted(self.tables.items()):
            label = json.dumps(name)
            if name not in counts:
                issues.append(
                    Issue(
                        "missing_table",
                        f"Missing table {label}. Check its spelling and the export.",
                    )
                )
                continue
            actual = counts[name]
            target = rule.count
            if actual < target or (not rule.minimum and actual != target):
                bound = "at least" if rule.minimum else "exactly"
                issues.append(
                    Issue(
                        "row_count",
                        f"Expected {bound} {target} rows in {label}, found {actual}. "
                        "Check the export.",
                    )
                )
            elif rule.sha256 is not None and digests.get(name) != rule.sha256:
                issues.append(
                    Issue(
                        "content",
                        f"Content differs in {label}. Compare column names and values "
                        "with the reference export.",
                    )
                )
        return issues


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Remove duplicate keys from the manifest.")
        result[key] = value
    return result


def load_manifest(path: Path) -> Manifest:
    try:
        if not path.is_file():
            raise OSError
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ValueError("Supply a readable UTF-8 manifest file.") from error
    try:
        data = json.loads(text, object_pairs_hook=_unique_keys)
    except (json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Check the JSON syntax in the manifest.") from error

    if not isinstance(data, dict) or not data or data.keys() - {"user_version", "tables"}:
        raise ValueError("Use only user_version or tables, or both, in the manifest.")
    version = data.get("user_version")
    if "user_version" in data and (type(version) is not int or not -(2**31) <= version < 2**31):
        raise ValueError("Set user_version to a signed 32-bit integer.")
    tables = data.get("tables", {})
    if "tables" in data and (not isinstance(tables, dict) or not tables):
        raise ValueError("Specify at least one table in the tables object.")
    rules = {}
    for name, rule in tables.items():
        if (
            "\x00" in name
            or not isinstance(rule, dict)
            or set(rule) not in ({"rows"}, {"min_rows"}, {"rows", "sha256"})
        ):
            raise ValueError("Use rows or min_rows per table. Only exact rows can include sha256.")
        minimum = "min_rows" in rule
        value = rule["min_rows" if minimum else "rows"]
        if type(value) is not int or value < 0:
            raise ValueError("Set each row count to a nonnegative integer.")
        digest = rule.get("sha256")
        if "sha256" in rule and (
            not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
        ):
            raise ValueError("Use a sha256 value of 64 lowercase hexadecimal characters.")
        rules[name] = TableRule(value, minimum, digest)
    return Manifest(version, rules)

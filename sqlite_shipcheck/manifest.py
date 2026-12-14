"""Validate a release manifest and compare it with measured counts."""

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Issue:
    code: str
    message: str


@dataclass(frozen=True)
class Manifest:
    user_version: int | None = None
    tables: dict[str, dict[str, int]] = field(default_factory=dict)

    def compare(self, version: int, counts: dict[str, int]) -> list[Issue]:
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
            minimum = "min_rows" in rule
            target = rule["min_rows" if minimum else "rows"]
            if actual < target or (not minimum and actual != target):
                bound = "at least" if minimum else "exactly"
                issues.append(
                    Issue(
                        "row_count",
                        f"Expected {bound} {target} rows in {label}, found {actual}. "
                        "Check the export.",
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
    for name, rule in tables.items():
        if (
            "\x00" in name
            or not isinstance(rule, dict)
            or set(rule) not in ({"rows"}, {"min_rows"})
        ):
            raise ValueError("Give each table exactly one rule, either rows or min_rows.")
        value = next(iter(rule.values()))
        if type(value) is not int or value < 0:
            raise ValueError("Set each row count to a nonnegative integer.")
    return Manifest(version, tables)

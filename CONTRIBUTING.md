# Contributing

Reproduce the behavior on a small, synthetic database. Describe the expected exit code,
actual output, Python version and SQLite version in the issue or pull request.
Use [private reporting](SECURITY.md) for security concerns.

Run these commands from the repository root with Python 3.11+ and SQLite 3.37+.

```sh
python3 -c "import sys, sqlite3; print(sys.version, sqlite3.sqlite_version)"
python3 -W error -m unittest discover -s tests -v
python3 examples/demo.py
```

The demo should finish with a message confirming that it caught one missing stop.
When changing comparisons, run [the PROJ example](docs/content.md) too.
Keep the v1 digest test vector stable so existing manifests remain usable.
For optional formatting and type checks, run `ruff format --check .`, `ruff check .`
and `mypy sqlite_shipcheck examples` with the tools installed in a development environment.

Keep each change focused. Add a regression test for the behavior being changed.
Create test databases in a temporary directory from synthetic SQL. Leave out binary
databases, raw SQLite diagnostics, credentials and local paths.
Update both README files for changes to the command line or exit codes.

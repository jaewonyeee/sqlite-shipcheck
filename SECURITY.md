# Security

## Report a problem privately

Use [GitHub private vulnerability reporting](https://github.com/jaewonyeee/sqlite-shipcheck/security/advisories/new).
Include the tool version, Python and SQLite versions, operating system and a minimal
synthetic example. Keep customer data, credentials, production databases and private
table names out of reports and public issues.

## Trust boundaries

- Check files you control on a trusted filesystem. The tool is designed for offline
  build outputs. It provides no isolation for hostile files or concurrent writers.
  Keep Python and its linked SQLite library up to date.
- SQLite opens a private byte copy. This lets SQLite evaluate constraints that can be
  skipped on a read-only connection. SQL runs with `query_only=ON` and `trusted_schema=OFF`.
  The tool loads no extensions and accepts no SQL from a manifest.
- The temporary directory must be suitable for the sensitivity and size of the input.
  A killed process can leave files behind. Normal cleanup does not securely erase data.
- Sibling journals are a reason to stop and produce a fresh backup. Never delete them
  just to clear a check. Metadata checks can miss changes during a copy.
- Snapshots expose table names, counts and the application version. With `--content`,
  they also include deterministic SHA-256 fingerprints. An observer can compare guesses
  against small tables. Treat manifests as sensitive. Keep a trusted reference separately
  from the export under test. A fingerprint cannot authenticate the reference itself.
- Content checks read all visible values. The temporary sorter stores row digests.
  Reports can include expected table names and counts. Review logs before sharing.
- Encrypted databases and schemas requiring custom functions, collations or extensions
  can fail inspection. Treat any incomplete check as a reason to stop packaging.

See [SQLite's security guidance](https://sqlite.org/security.html) and
[the WAL documentation](https://sqlite.org/wal.html).

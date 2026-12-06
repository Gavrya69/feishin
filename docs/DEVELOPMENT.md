# Developer notes

## Bridge tests

From the repository root on Windows:

```powershell
.\tools\bridge\.venv\Scripts\python.exe -W error::ResourceWarning -m pytest .\tools\bridge\tests -q
```

For local development without the project environment, activate the Python environment that has `tools/bridge/requirements.txt` installed and run `python -m pytest tools/bridge/tests -q`.

## Database migrations

All persistent SQLite schema changes belong in `tools/bridge/bridge/database_migrations.py`. Each migration is an ordered, additive upgrade:

1. Give the migration the next integer version and a descriptive name in `MIGRATIONS`.
2. Implement it as an idempotent `sqlite3.Connection` operation. Do not delete/recreate user tables or rewrite existing rows unless the migration explicitly requires and tests a data transformation.
3. Keep the migration inside `apply_migration`, which acquires `BEGIN IMMEDIATE`, performs the change transactionally, and records the committed version in `PRAGMA user_version`.
4. Add a test for a new database and, when columns/tables change, a test with a representative older schema that asserts existing rows and settings survive.
5. Never lower `PRAGMA user_version`. A newer version must stop an older Bridge rather than run destructive downgrades.

`bridge_meta.schema_version` remains synchronized for compatibility with versions that read that key, but `PRAGMA user_version` is authoritative. Service constructors may call `Database.initialize()` as an idempotent safeguard; they must not contain their own `CREATE TABLE`/`ALTER TABLE` schema logic.

The YouTube cache settings store the Bridge logger preferences too: `log_level`, `log_max_mb`, and `log_retention_days`. `bridge.logging_config.configure_bridge_logging` applies them at startup and after settings changes. Logging configuration changes should retain a single file handler for `data/logs/bridge.log`; add regression tests for rotation, retention, and reconfiguration.

## Documentation rules

- `README.md`: short repository entry point.
- `tools/bridge/README.md`: current operational instructions and API surface.
- `docs/development.md`: tests, migration procedure, development conventions.
- `docs/changelog/`: historical patch notes only.

Use current-tense documentation for current behavior. Move patch-by-patch notes to `docs/changelog` instead of appending another long section to the operational guide.

## Frontend cleanup

Before deleting a component, search imports and symbol references from the whole `src` tree. Account for dynamic imports and route registration. A component that is not referenced by filename but is exported and used by a route must be retained. The removed `youtube-category-modals.tsx` had no references to either the module or its exported functions; category creation/deletion now lives in the grouping settings panel.

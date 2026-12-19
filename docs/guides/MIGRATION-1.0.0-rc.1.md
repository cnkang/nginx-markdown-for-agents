# Migration to 1.0.0-rc.1

> **Historical:** This page records an earlier migration path and is not current. For the current prerelease, use [MIGRATION-1.0.0-rc.3.md](MIGRATION-1.0.0-rc.3.md). For current stable migration, see [MIGRATION-0.9.5.md](MIGRATION-0.9.5.md). An upgrade from before 0.9.2 that crosses 0.9.2 must also complete [MIGRATION-0.9.2.md](MIGRATION-0.9.2.md).

The candidate needs no configuration migration.

The 1.0.0-rc.1 candidate keeps every directive, default, HTTP behavior,
metric, diagnostic field, reason code, and FFI entry point from v0.9.4. A
configuration that runs on v0.9.4 runs on the candidate without an edit.

The candidate changes the package version and includes four runtime
correctness fixes: no-Accept skip counting, streaming trailer cleanup, exact
decompression-budget handling, and inert ETag allocation failure. The candidate needs no
configuration migration. Debian and RPM package metadata uses the
mapped prerelease version, so the package sorts below the final `1.0.0`
release.

The project publishes the candidate as a prerelease. v0.9.4 remains the latest public stable
release.

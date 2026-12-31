# Upgrade to 1.0.0-rc.4

The 1.0.0-rc.4 artifacts will become available after publication.

In staging, save the configuration and matching previous NGINX and module
packages. Verify the candidate checksum and provenance for the installed
NGINX source, version and architecture. Follow the
[package upgrade procedure](PACKAGE_INSTALLATION.md#upgrade), accounting
for automatic package restarts. Run `nginx -t` before a manual restart.
On failure, [roll back](VERSION_ROLLBACK-1.0.0-rc.4.md).
If Ubuntu cannot load the module, use the
[offline recovery steps](VERSION_ROLLBACK-1.0.0-rc.4.md#if-the-candidate-module-cannot-load-on-ubuntu).

After replacing binaries, restart NGINX and verify the loaded module matches
the candidate. Follow the [isolated Brotli replay](../development/1.0.0-rc.4-qualification.md)
with no other traffic. Confirm that the same request increments the streaming
attempt, streaming delivery and Brotli success counters by one each.
Full cache validation prevents streaming. Compare the complete Markdown length and SHA-256 with
the streaming-off control on the same input.

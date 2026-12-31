# Upgrade to 1.0.0-rc.4

The 1.0.0-rc.4 artifacts will become available after publication.

In staging, save the configuration and matching previous NGINX and module
packages. Verify the candidate checksum and provenance for the installed
NGINX source, version and architecture. Follow the
[package upgrade procedure](PACKAGE_INSTALLATION.md#upgrade), accounting
for automatic package restarts. Run `nginx -t` before a manual restart.
On failure, [roll back](VERSION_ROLLBACK-1.0.0-rc.4.md).

After replacing binaries, restart NGINX and verify the loaded module matches
the candidate. In an isolated location, replay the same Brotli input with
`markdown_streaming auto;` and `markdown_cache_validation ims_only;`.
Full cache validation prevents streaming. Confirm that
`nginx_markdown_conversion_attempts_total{engine="streaming"}` increases
for the replay and that the Markdown transfer completes. Compare the body
length and SHA-256 with a complete `markdown_streaming off;` conversion
of the same input. See the [qualification procedure](../development/1.0.0-rc.4-qualification.md).

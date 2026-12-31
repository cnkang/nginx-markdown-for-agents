# Upgrade to 1.0.0-rc.4

The 1.0.0-rc.4 artifacts will become available after publication.

In staging, save the configuration and matching previous NGINX and module
packages. Verify the candidate checksum and provenance for the installed
NGINX source, version and architecture.

1. Drain traffic. Use the host's service policy to block automatic starts
   and restarts before installation. Keep that policy until validation succeeds.
2. For Ubuntu archive NGINX with an active Markdown loader, follow the
   [Ubuntu migration steps](UBUNTU-LTS-NGINX-COMPATIBILITY.md#3-install-the-ubuntu-native-package).
   Temporarily disable the loader and dependent directives on disk. Test
   the configuration without reloading. Only if the test passes, run the
   signed install block with `SOURCE=ubuntu` and `VERSION=1.0.0-rc.4`.
   Verify exactly one loader and restore the dependent directives.
3. For other installations, use the [package guide](PACKAGE_INSTALLATION.md#upgrade)
   to verify and install the candidate. Stop before the restart step.
4. Run `nginx -t` with the service executable and its effective options.
   On success, restore the previous service policy.

On failure, [roll back](VERSION_ROLLBACK-1.0.0-rc.4.md).
If Ubuntu cannot load the module, use the
[offline recovery steps](VERSION_ROLLBACK-1.0.0-rc.4.md#if-the-candidate-module-cannot-load-on-ubuntu).

After successful validation, start or restart NGINX. Verify that the loaded
module matches the candidate. Follow the [isolated Brotli replay](../development/1.0.0-rc.4-qualification.md)
with no other traffic. Confirm that the same request increments the streaming
attempt, streaming delivery and Brotli success counters by one each.
Full cache validation prevents streaming. Compare the complete Markdown
length and SHA-256 of the isolated replay with its streaming-off control.

For the live route, use a stable public page with its own streaming-off
reference. Follow the [cache verification steps](PACKAGE_INSTALLATION.md#verify-cached-markdown-before-restoring-traffic)
to check the origin, purge affected entries and verify each shared cache
and CDN before restoring traffic.

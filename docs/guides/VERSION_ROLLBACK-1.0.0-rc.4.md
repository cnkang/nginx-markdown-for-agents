# Rollback from 1.0.0-rc.4

The 1.0.0-rc.4 artifacts will become available after publication.

## If the candidate module cannot load

If the module prevents `nginx -T` or `nginx -t` from running, use this
recovery path instead of the normal rollback below.

1. Drain traffic. Block automatic service starts and restarts with the
   host's service policy. Stop NGINX and confirm it stays stopped.
2. Restore the verified previous NGINX build and matching module for the
   original package source, revision and architecture. Keep the service
   stopped throughout recovery. If you lack a verified pair, stop here.

   - For DEB and RPM, restore the saved packages together with the host's
     package manager. Review the transaction before accepting it.
   - For musl, restore the matching runtime and extract the previously
     verified module archive using the [extraction steps](PACKAGE_INSTALLATION.md#download-and-install).

   Restore the saved configuration with exactly one Markdown loader.
   For Ubuntu-native packages, check the
   [package link](UBUNTU-LTS-NGINX-COMPATIBILITY.md#3-install-the-ubuntu-native-package).
   For other installations, verify the [loader for the restored build](PACKAGE_INSTALLATION.md#enable-module).
   On nginx.org RPM hosts, keep either the direct `load_module` directive
   or the enabled snippet included at the top level. Never enable both.
   Set `markdown_streaming off;` on affected routes before starting the service.
3. Run `nginx -t` with the restored service executable and effective options.
   Keep the service stopped if validation fails. On success, restore the
   previous service policy and start NGINX. Verify the loaded version and
   the [response through each cache](#before-restoring-traffic).

## Normal rollback

Before any downgrade to v0.9.5 or RC.3, set `markdown_streaming off;` on
affected routes in both the active and rollback configurations. Run
`nginx -t` using the service executable and its effective options (including
`-c` and `-p` when configured). Reload only on success. Do this before APT because
its hooks can restart NGINX during installation.

Drain traffic before replacing binaries.

- For DEB and RPM, block automatic service starts and restarts with the
  host's service policy before any package transaction. If NGINX changed,
  restore the verified previous NGINX packages and matching module together
  from the saved packages. Check the original package source, revision and
  architecture. If only the module changed, use the
  [package rollback procedure](PACKAGE_INSTALLATION.md#rollback) to select
  and install the previous module. Stop before any linked restart step.
  Keep automatic starts and restarts blocked until validation succeeds.
- For Alpine and other musl hosts, first use
  [SOP 5](INSTALLATION.md#sop-5-network-download-failure) with the previous
  release tag and `OS_TYPE=musl` to verify the signed manifest and archive
  for the target NGINX version and architecture. Stop NGINX and confirm it
  has stopped. Restore the matching NGINX build if it changed. Only then
  [extract the verified archive](PACKAGE_INSTALLATION.md#download-and-install)
  into the module directory.

Restore the matching configuration with exactly one loader. Keep streaming
off on affected routes. Repeat the configuration test with the restored
service executable and its effective options. If it fails, correct the
pairing or configuration before starting or restarting NGINX. On success,
restore the previous service policy, start or restart NGINX and verify the
loaded version.

## Before restoring traffic

For either rollback path, compare the complete Markdown length and SHA-256
at the origin with a known good reference. Purge affected entries from all
shared caches and CDNs. Verify the same response through each cache before
restoring traffic.

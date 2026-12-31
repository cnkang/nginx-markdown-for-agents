# Rollback from 1.0.0-rc.4

The 1.0.0-rc.4 artifacts will become available after publication.

## If the candidate module cannot load on Ubuntu

If the module prevents `nginx -T` or `nginx -t` from running, use this
recovery path instead of the normal rollback below.

1. Drain traffic. Block automatic service starts and restarts during APT
   with the host's service policy. Stop NGINX and confirm it stays stopped.
2. Restore the verified previous module and matching NGINX packages.
   Restore the saved configuration and module loader. Set
   `markdown_streaming off;` on affected routes before starting the service.
3. Run `nginx -t` with the restored service executable and effective options.
   Keep the service stopped if validation fails. On success, restore the
   previous service policy and start NGINX. Verify the loaded version and
   the complete Markdown length and SHA-256 before restoring traffic.

## Normal rollback

Before any downgrade to v0.9.5 or RC.3, set `markdown_streaming off;` on
affected routes in both the active and rollback configurations. Run
`nginx -t` using the service executable and its effective options (including
`-c` and `-p` when configured). Reload only on success. Do this before APT because
its hooks can restart NGINX during installation.

Follow the [package rollback procedure](PACKAGE_INSTALLATION.md#rollback)
to restore the verified previous module, matching NGINX and configuration.
Repeat the same configuration test before restarting. If validation fails, correct the pairing
or configuration first. Verify the loaded version and compare complete
Markdown length and SHA-256 after restart.

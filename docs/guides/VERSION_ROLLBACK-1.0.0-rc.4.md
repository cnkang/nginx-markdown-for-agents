# Rollback from 1.0.0-rc.4

The 1.0.0-rc.4 artifacts will become available after publication.

Before any downgrade to v0.9.5 or RC.3, set `markdown_streaming off;` on
affected routes in both the active and rollback configurations. Run
`nginx -t` and reload only on success. Do this before invoking APT because
its hooks can restart NGINX during installation.

Follow the [package rollback procedure](PACKAGE_INSTALLATION.md#rollback)
to restore the verified previous module, matching NGINX and configuration.
Run `nginx -t` before restarting. If validation fails, correct the pairing
or configuration first. Verify the loaded version and compare complete
Markdown length and SHA-256 after restart.

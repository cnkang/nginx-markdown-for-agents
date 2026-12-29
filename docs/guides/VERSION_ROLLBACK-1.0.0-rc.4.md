# Rollback from 1.0.0-rc.4

The 1.0.0-rc.4 artifacts will become available after publication.

Follow the [package rollback procedure](PACKAGE_INSTALLATION.md#rollback)
to restore the verified previous module, matching NGINX and configuration.
For v0.9.5 and RC.3, keep `markdown_streaming off;` on affected routes.
Run `nginx -t` before restarting. If validation fails, correct the pairing
or configuration first. Verify the loaded version and compare complete
Markdown length and SHA-256 after restart.

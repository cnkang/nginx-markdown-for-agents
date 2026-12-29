# Rollback from 0.9.6

v0.9.6 is not yet published.

Restore the previous matched module and configuration. Keep
`markdown_streaming off;` on affected routes because v0.9.5 also truncates
some Brotli responses. Run `nginx -t` before restarting NGINX and [check
the body](../releases/0.9.6-release-notes.md) before restoring traffic.

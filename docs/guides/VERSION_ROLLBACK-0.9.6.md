# Rollback from 0.9.6

v0.9.6 is not yet published.

Before invoking APT, set `markdown_streaming off;` on affected routes in
both the active and rollback configurations. v0.9.5 also truncates some
Brotli responses. APT hooks can restart NGINX during installation.
Test with `nginx -t` using the service executable and its effective options
(including `-c` and `-p` when configured). Reload only after success.

Restore the matched module and configuration. Repeat the same configuration
test before restarting NGINX and [check the body](../releases/0.9.6-release-notes.md)
before restoring traffic.

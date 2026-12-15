# Upgrade to 1.0.0-rc.3

The 1.0.0-rc.3 artifacts will become available after publication.

1. Before any change to NGINX, record its version, package origin and exact
   package revision. Save the matching NGINX packages and the current module
   package outside the package cache. On musl-based Linux, save the current
   dynamic-module tarball. Back up the NGINX configuration and module
   enablement.
2. Select the artifact that matches the NGINX origin, exact ABI, and
   architecture. Verify its digest against the signed release checksums.
3. Use the supported package replacement procedure in the
   [installation guide](INSTALLATION.md). Check configuration with
   `nginx -t` and restart NGINX to map the installed module.
4. Verify the active module and send a test request for each representation.
   Keep the previous package until these checks pass.

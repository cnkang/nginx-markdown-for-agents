# Roll Back from 1.0.0-rc.3

The project published the 1.0.0-rc.3 artifacts as a prerelease on 2026-12-15.

1. Select the saved module package or tarball for the previous NGINX ABI.
2. To downgrade from 1.0.0-rc.3 to 0.9.4, first check the NGINX package
   revision and ABI. If either changed, stop and restore the matching NGINX
   binary before you downgrade the module. For DEB and RPM, follow the
   [NGINX restoration steps](VERSION_ROLLBACK-1.0.0-rc.1.md#rollback-steps).

   For DEB and RPM, set `MODULE_DEB` or `MODULE_RPM` to the absolute path of
   the saved 0.9.4 module package. Start with the first command for your format.
   Run the second command only if the test succeeds and the transaction
   leaves the NGINX revision unchanged.

   DEB:

   ```bash
   sudo apt-get -s install --allow-downgrades "$MODULE_DEB"
   sudo apt-get install --allow-downgrades "$MODULE_DEB"
   ```

   RPM:

   ```bash
   sudo rpm -U --test --oldpackage "$MODULE_RPM"
   sudo rpm -U --oldpackage "$MODULE_RPM"
   ```

   On musl-based Linux, skip the package commands. Use an ABI-compatible
   NGINX binary. Stop NGINX and make sure the master and workers have exited
   before you replace the module file, even if the ABI has not changed.
   Restore `ngx_http_markdown_filter_module.so` from the saved dynamic-module
   tarball to the path in the previous `load_module` directive.

   For all formats, restore the saved configuration and module enablement.
3. Run `nginx -t` and restart NGINX. Check that the master process maps the
   restored module, then request both HTML and Markdown.
4. Check for residues from the candidate package before returning traffic.

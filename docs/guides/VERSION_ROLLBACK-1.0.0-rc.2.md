# Roll Back from 1.0.0-rc.2

> **Historical:** This page records 1.0.0-rc.2 guidance and is not current. For the current prerelease, use [UPGRADE-TO-1.0.0-rc.3.md](UPGRADE-TO-1.0.0-rc.3.md) and [VERSION_ROLLBACK-1.0.0-rc.3.md](VERSION_ROLLBACK-1.0.0-rc.3.md).

The project published 1.0.0-rc.2 as a prerelease on 2026-12-14.

1. Select the saved package for the previous module and matching NGINX ABI.
2. To downgrade from 1.0.0-rc.2 to 0.9.4, first check the NGINX package
   revision and ABI. If either changed, stop and follow the
   [NGINX restoration steps](VERSION_ROLLBACK-1.0.0-rc.1.md#rollback-steps)
   before you downgrade the module.

   Set `MODULE_DEB` or `MODULE_RPM` to the absolute path of the saved 0.9.4
   module package. Start with the first command for your package format.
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

   Restore the saved configuration and module enablement.
3. Run `nginx -t` and restart NGINX. Check that the master process maps the
   restored module, then request both HTML and Markdown.
4. Check for residues from the candidate package before returning traffic.

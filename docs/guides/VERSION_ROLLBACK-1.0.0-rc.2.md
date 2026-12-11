# Roll Back from 1.0.0-rc.2

The 1.0.0-rc.2 artifacts will become available after publication.

1. Select the saved package for the previous module and matching NGINX ABI.
2. Use the supported package replacement procedure. Restore the saved
   configuration and module enablement.
3. Run `nginx -t` and restart NGINX. Check that the master process maps the
   restored module, then request both HTML and Markdown.
4. Check for residues from the candidate package before returning traffic.

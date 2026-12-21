# Upgrade to 0.9.5

v0.9.5 is the published compatibility maintenance release. Download its
signed assets and checksums from the [v0.9.5 GitHub release](https://github.com/cnkang/nginx-markdown-for-agents/releases/tag/v0.9.5).

The release is non-breaking: it keeps all 20 active directives and their
defaults, the HTTP representation, metrics and diagnostics, reason codes, and
FFI ABI version 3.

## Choose the matching artifact

| Your NGINX | Use | Do not use |
|---|---|---|
| nginx.org package or source build | The DEB, RPM, or module tarball whose name contains `nginx-<version>` | The Ubuntu-native package |
| Ubuntu 24.04 or 26.04 archive package | `nginx-module-markdown-for-agents-ubuntu` with `ubuntu-<suite>` in the name | The nginx.org DEB or module tarball |
| Another source build | A module built for your exact NGINX version | Any prebuilt binary |

Do not substitute an nginx.org package for an Ubuntu-native package. A
matching version string or ABI provide alone does not prove that a module can
load. Use only rows marked `verified` in the published matrix.

## Install the release

1. Record the NGINX version, package origin, package revision, architecture,
   and Ubuntu ABI provide when applicable.
2. Download the artifact, `SHA256SUMS`, and `SHA256SUMS.asc` from the approved
   v0.9.5 release. Verify the signature and checksum as
   documented in [PACKAGE_INSTALLATION.md](PACKAGE_INSTALLATION.md).
3. Install the package that matches the NGINX origin and exact version. Keep
   the previous module package for rollback.
4. Test and restart NGINX. A reload keeps the previously loaded module, so
   restart after replacing the module package:

   ```bash
   # Use the executable configured by the systemd unit; /usr/sbin/nginx is an example.
   NGINX_CMD=("/usr/sbin/nginx")  # Add the unit's effective -c, -g, and -p options.
   sudo "${NGINX_CMD[@]}" -t && sudo systemctl restart nginx
   ```

   If a non-systemd supervisor such as runit, s6, OpenRC, or supervisord
   manages the instance, test the replacement configuration with the service's
   NGINX executable, its effective options, and `-t`. Use the supervisor's stop
   and start commands only if the test succeeds. If the test fails, do not stop
   or restart NGINX. Do not run the direct `nginx -s stop` flow below for a
   supervised instance.

   For a standalone master without systemd or another supervisor, run
   `nginx -T` with the same nondefault `-c`, `-g`, and `-p` options that the
   running master uses. Read the effective `pid` path
   from that output. Resolve a relative path against the effective `-p` prefix
   when you supply one. Otherwise use the compiled prefix from `nginx -V`.
   When no `pid` directive exists, use the compiled default. A `pid` supplied
   through `-g` may not appear in the dump, so use the PID file of the master
   you are stopping. A `pid` path alone does not prove ownership. Before you
   send a stop signal, read the PID and check `/proc/<pid>/cmdline` to confirm
   that it names the intended NGINX master with the same effective options.
   These preflight checks run `sudo` for `cat`, `test`, `sh`, `ps`, and the
   installed NGINX executable. If your policy does not already allow those
   operations, do not add broad sudoers rules for `sh`, `cat`, or the NGINX
   executable. Use a root-owned helper limited to reading the resolved PID
   file, checking this master, and stopping or starting the service, or ask
   an administrator to run the sequence. The procedure then waits for an
   explicit `yes` confirmation before it tests the configuration and
   stops NGINX. Wait up to ten seconds for the PID file to disappear and the
   confirmed old master to exit. Confirm both before starting NGINX:

   ```bash
   NGINX_CMD=("/usr/sbin/nginx")  # Use the master's executable; add its effective -c, -g, and -p options.
   PID_FILE="<resolved-pid-file>"
   if sudo sh -c 'if [ -e "$1" ]; then exit 10; else exit 11; fi' sh "$PID_FILE"; then
       pid_preflight=0
   else
       pid_preflight=$?
   fi
   if [ "$pid_preflight" -ne 10 ]; then
       echo "PID file is missing or cannot be checked. NGINX was not stopped." >&2
       exit 1
   fi
   PID="$(sudo cat "$PID_FILE")" || exit 1
   case "$PID" in
       ''|*[!0-9]*) echo "PID file does not contain a numeric PID. NGINX was not stopped." >&2; exit 1 ;;
   esac
   if sudo test -r "/proc/$PID/cmdline"; then
       MASTER_CMD="$(sudo cat "/proc/$PID/cmdline" | tr '\0' ' ')"
   else
       MASTER_CMD="$(sudo ps -p "$PID" -o args=)" || exit 1
   fi
   printf '%s\n' "$MASTER_CMD"
   case "$MASTER_CMD" in
       *"nginx: master process"*) ;;
       *) echo "PID file does not name an NGINX master. NGINX was not stopped." >&2; exit 1 ;;
   esac
   PS_ERR_FILE="$(mktemp)" || { echo "Cannot allocate process-check diagnostics. NGINX was not stopped." >&2; exit 1; }
   if MASTER_STATE="$(sudo ps -p "$PID" -o stat= 2>|"$PS_ERR_FILE")"; then
       master_state_rc=0
   else
       master_state_rc=$?
   fi
   if ! MASTER_ERROR="$(cat "$PS_ERR_FILE")"; then
       rm -f "$PS_ERR_FILE"
       echo "Cannot read process-check diagnostics. NGINX was not stopped." >&2
       exit 1
   fi
   rm -f "$PS_ERR_FILE"
   MASTER_STATE="${MASTER_STATE//[[:space:]]/}"
   MASTER_ERROR="${MASTER_ERROR//[[:space:]]/}"
   if [ "$master_state_rc" -ne 0 ] || [ -z "$MASTER_STATE" ] || [ -n "$MASTER_ERROR" ] || [[ "$MASTER_STATE" == Z* ]]; then
       echo "Cannot confirm a running master process${MASTER_ERROR:+: $MASTER_ERROR}. NGINX was not stopped." >&2
       exit 1
   fi
   # Confirm MASTER_CMD shows the intended binary and the same effective options.
   read -r -p "Does PID $PID match the intended NGINX master with the same options? [yes/no] " CONFIRM
   ```

   Answer the prompt with `yes` or `no`. Paste the next block only after the
   prompt returns. The configuration test and stop run only after you confirm:

   ```bash
   if [ "$CONFIRM" != "yes" ]; then
       echo "PID not confirmed. NGINX was not stopped." >&2
       exit 1
   fi
   if ! sudo "${NGINX_CMD[@]}" -t; then
       echo "Configuration test failed. NGINX was not stopped." >&2
   elif sudo "${NGINX_CMD[@]}" -s stop; then
       attempt=0
       while :; do
           if sudo sh -c 'if [ -e "$1" ]; then exit 10; else exit 11; fi' sh "$PID_FILE"; then
               file_check=0
           else
               file_check=$?
           fi
           PS_ERR_FILE="$(mktemp)" || { echo "Cannot allocate process-check diagnostics. Do not start NGINX." >&2; exit 1; }
           if PROCESS_STATE="$(sudo ps -p "$PID" -o stat= 2>|"$PS_ERR_FILE")"; then
               process_check=0
           else
               process_check=$?
           fi
           if ! PROCESS_ERROR="$(cat "$PS_ERR_FILE")"; then
               rm -f "$PS_ERR_FILE"
               echo "Cannot read process-check diagnostics. Do not start NGINX." >&2
               exit 1
           fi
           rm -f "$PS_ERR_FILE"
           PROCESS_STATE="${PROCESS_STATE//[[:space:]]/}"
           PROCESS_ERROR="${PROCESS_ERROR//[[:space:]]/}"
           process_gone=0
           if [ "$process_check" -eq 0 ] && [ -n "$PROCESS_STATE" ] && [ -z "$PROCESS_ERROR" ]; then
               if [[ "$PROCESS_STATE" == Z* ]]; then
                   process_gone=1
               fi
           elif [ "$process_check" -eq 1 ] && [ -z "$PROCESS_STATE" ] && [ -z "$PROCESS_ERROR" ]; then
               process_gone=1
           else
               echo "Process check failed with exit $process_check${PROCESS_ERROR:+: $PROCESS_ERROR}. Do not start NGINX." >&2
               exit 1
           fi
           if [ "$file_check" -eq 11 ] && [ "$process_gone" -eq 1 ]; then
               sudo "${NGINX_CMD[@]}" || exit 1
               break
           fi
           if [ "$file_check" -ne 10 ] && [ "$file_check" -ne 11 ]; then
               echo "PID file check failed with exit $file_check. Do not start NGINX." >&2
               exit 1
           fi
           if [ "$attempt" -ge 50 ]; then
               echo "NGINX master did not stop. Do not start a second master." >&2
               exit 1
           fi
           sleep 0.2
           attempt=$((attempt + 1))
       done
   else
       echo "NGINX stop failed. Do not start a second master." >&2
   fi
   ```

   A `Z` process state counts as exited. The loop starts NGINX only after
   the PID file is absent and `ps` confirms the old master is absent or a
   zombie. A failed `ps` check stops the procedure.

5. Send a request with `Accept: text/markdown` and confirm the response has
   `Content-Type: text/markdown`. Send a normal browser request and confirm it
   still receives HTML.
6. Run `nginx-markdown-doctor --json` and review any failed or skipped check.

The v0.9.5 release notes and compatibility matrix list package revisions and
architectures with recorded evidence. Do not treat a skipped check or missing
evidence as a pass.

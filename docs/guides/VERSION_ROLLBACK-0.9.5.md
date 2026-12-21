# Version Rollback: 0.9.5

v0.9.5 is the published compatibility maintenance release. Keep the previous
module package before upgrading so you can restore the matching module if
validation fails.

## Check the NGINX package and ABI

Record the installed NGINX revision and, on Ubuntu, its ABI provide:

```bash
dpkg-query -W -f='${Version}\n' nginx
dpkg-query -W -f='${Provides}\n' nginx | tr ',' '\n' | grep nginx-abi
```

On RPM systems, record the installed NGINX package:

```bash
rpm -q --qf '%{VERSION}-%{RELEASE}.%{ARCH}\n' nginx
```

Use the previous module only with the exact NGINX package revision and
architecture for which it has verified evidence. A matching ABI provide does
not prove module loadability across package revisions. If the old module does
not match the installed NGINX, rebuild and verify it before restoring service.

## Restore a DEB package

1. Simulate the transaction and confirm APT will retain the intended NGINX
   package:

   ```bash
   apt-get -s install --allow-downgrades ./<previous-module-package>.deb
   ```

2. Review the transaction, then install the saved module package:

   ```bash
   sudo apt-get install --allow-downgrades ./<previous-module-package>.deb
   ```

3. Test the configuration, then restart NGINX so a fresh master loads the
   restored module:

   ```bash
   # Use the executable configured by the systemd unit; /usr/sbin/nginx is an example.
   NGINX_CMD=("/usr/sbin/nginx")  # Add the unit's effective -c, -g, and -p options.
   sudo "${NGINX_CMD[@]}" -t && sudo systemctl restart nginx
   ```

## Restore an RPM package

1. Simulate the transaction and confirm RPM will retain the intended NGINX
   package:

   ```bash
   sudo rpm -U --test --oldpackage ./<previous-module-package>.rpm
   ```

2. Review the transaction, then install the saved module package:

   ```bash
   sudo rpm -U --oldpackage ./<previous-module-package>.rpm
   ```

3. Verify the installed module version and the NGINX package, then test the
   configuration and restart NGINX so a fresh master loads the restored
   module:

   ```bash
   rpm -q --qf '%{VERSION}-%{RELEASE}\n' nginx-module-markdown-for-agents
   rpm -q --qf '%{VERSION}-%{RELEASE}.%{ARCH}\n' nginx
   # Use the executable configured by the systemd unit; /usr/sbin/nginx is an example.
   NGINX_CMD=("/usr/sbin/nginx")  # Add the unit's effective -c, -g, and -p options.
   sudo "${NGINX_CMD[@]}" -t && sudo systemctl restart nginx
   ```

## Restore a source installation

Install the previous module built for the exact installed NGINX version, then
test the configuration and restart NGINX so a fresh master loads the restored
module:

```bash
# Use the executable configured by the systemd unit; /usr/sbin/nginx is an example.
NGINX_CMD=("/usr/sbin/nginx")  # Add the unit's effective -c, -g, and -p options.
sudo "${NGINX_CMD[@]}" -t && sudo systemctl restart nginx
```

If a non-systemd supervisor such as runit, s6, OpenRC, or supervisord manages
the instance, test the configuration with the restored module. Run the
service's NGINX executable with its effective options and `-t`. Use the
supervisor's stop and start commands only if the test succeeds. If the test
fails, do not stop or restart NGINX. Do not run the direct `nginx -s stop`
flow below for a supervised instance.

For a standalone master without systemd or another supervisor, run `nginx -T`
with the same nondefault `-c`, `-g`, and `-p` options that the running master
uses. Read the effective `pid` path from that
output. Resolve a relative path against the effective `-p` prefix when you
supply one. Otherwise use the compiled prefix from `nginx -V`. When no `pid`
directive exists, use the compiled default. A `pid` supplied through `-g` may
not appear in the dump, so use the PID file of the master you are stopping. A
`pid` path alone does not prove ownership. Before you send a stop signal,
read the PID and check `/proc/<pid>/cmdline` to confirm that it names the
intended NGINX master with the same effective options. These preflight checks
run `sudo` for `cat`, `test`, `sh`, `ps`, and the installed NGINX executable.
If your policy does not already allow those operations, do not add broad
sudoers rules for `sh`, `cat`, or the NGINX executable. Use a root-owned
helper limited to reading the resolved PID file, checking this master, and
stopping or starting the service, or ask an administrator to run the
sequence. The procedure then waits for an explicit `yes` confirmation
before it tests the configuration and stops NGINX. Wait up to ten seconds for
the PID file to disappear and the confirmed old master to exit. Confirm both
before starting NGINX:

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

A `Z` process state counts as exited. The loop starts NGINX only after the PID
file is absent and `ps` confirms the old master is absent or a zombie. A failed
`ps` check stops the procedure.

If the previous module cannot load, remove the module load directive and every
`markdown_*` directive before starting NGINX without the module. Keep the
original configuration file so you can restore it after installing a verified
module.

# RC.2 ten-target operator lifecycle evidence

Subject: `v1.0.0-rc.2`, tag object `63840e30`, commit
`fe484b4a1ad3bf44f1c64828dc419a43a74efafd`. Baseline: `v0.9.4`.

Every row installs the signed baseline, upgrades to the signed RC.2 artifact,
performs a full NGINX stop/start, checks that the running master maps the
installed module inode, checks both representations, then rolls back to the
signed baseline with another full stop/start. The run records the operator
configuration identity before the upgrade and compares it after upgrade and
rollback.

## Results

| # | Target | Source | NGINX | Arch | Execution | Assertions | Result |
|---|--------|--------|-------|------|-----------|------------|--------|
| 1 | Debian 12 | nginx.org DEB | 1.30.7 | amd64 | emulated | 21 | PASS |
| 2 | Debian 12 | nginx.org DEB | 1.30.7 | arm64 | native | 21 | PASS |
| 3 | AlmaLinux 9 | nginx.org RPM | 1.30.7 | amd64 | emulated | 91 | PASS |
| 4 | AlmaLinux 9 | nginx.org RPM | 1.30.7 | arm64 | native | 91 | PASS |
| 5 | Ubuntu 24.04 | native DEB | 1.24.0-2ubuntu7.21 | amd64 | emulated | 61 | PASS |
| 6 | Ubuntu 24.04 | native DEB | 1.24.0-2ubuntu7.21 | arm64 | native | 61 | PASS |
| 7 | Ubuntu 26.04 | native DEB | 1.28.3-2ubuntu1.14 | amd64 | emulated | 61 | PASS |
| 8 | Alpine 3.20 | official musl tarball | 1.26.3 | arm64 | native | 78 | PASS |
| 9 | Official NGINX image | official Docker | 1.26.3 | amd64 | emulated | 75 | PASS |
| 10 | Ubuntu 26.04 | native DEB | 1.28.3-2ubuntu1.14 | arm64 | native | 61 | PASS |

Native and emulated rows are separate evidence. The emulated rows ran under
Docker `linux/amd64` on an Apple-silicon host. They are not native x86_64
evidence.

Per-target assertion records are in this directory. The two Debian sampler logs
cited by their assertions are in `logs/`. The machine-readable summary is
`../lifecycle-ledger.jsonl`.

## Target definitions that needed correction

Two failures were target-selection or reporting defects, not product defects.
Both remain in the history.

- **AlmaLinux repository path.** `https://nginx.org/packages/almalinux/9/` and
  `.../almalinux/9/aarch64/` return 404. nginx.org routes AlmaLinux through the
  RHEL-derivative tree, so the runs used
  `https://nginx.org/packages/rhel/9/{x86_64,aarch64}/`. The repodata response
  was 200 and the installed package was `nginx-1.30.7-1.el9.ngx`.
- **Alpine runtime.** The first Alpine attempt used `apk add nginx` inside
  `alpine:3.20`. That distro build is not the build the published musl tarball
  targets, and `nginx -t` rejected the module as not binary compatible. The
  corrected run uses the official `nginx:1.26.3-alpine3.20` image, which reports
  `--with-compat` and musl. The historical FAIL is kept in
  `B-alpine-distro-nginx-historical-target-selection-error/` in the working
  evidence set and is not counted as a target result.

## Record corrections

The per-target assertion records are the authority. Two generated summary
fields were wrong and were not used:

- The Ubuntu result summary mapped the baseline and candidate filenames to the
  wrong release directory (24.04 versus 26.04). The install transcripts,
  `dpkg` versions, SHA-256 checks, and payload digests in the assertion records
  are correct for each target.
- One Debian sampler label named the wrong final version. The assertion record
  now transcribes the final sampler row from the retained log, and the
  independent post-run probe agrees with that row.

## Reproduction outline

All artifacts come from the published releases. Each run checks the artifact
against its release's `SHA256SUMS`. Verify the detached signature of each sums
file with the pinned release key before invoking the driver.

The Debian driver requires root inside a disposable container. It installs
packages, edits `/etc/nginx`, writes `/var/www/html/index.html`, and restarts
NGINX. Do not run it directly on a host you want to keep.

```bash
gpg --import nginx-markdown-for-agents-release.asc
gpg --status-fd 1 --verify SHA256SUMS-0.9.4.asc SHA256SUMS-0.9.4 2>/dev/null \
  | grep -q 'VALIDSIG 15C792438EAA762B421E60D21E8D41E7D19A8A75'
gpg --status-fd 1 --verify SHA256SUMS-1.0.0-rc.2.asc SHA256SUMS-1.0.0-rc.2 2>/dev/null \
  | grep -q 'VALIDSIG 15C792438EAA762B421E60D21E8D41E7D19A8A75'

# Debian 12 (existing repository driver, inside a disposable container)
bash tools/release/lifecycle/run_nginx_org_deb_lifecycle.sh \
  --baseline-deb nginx-module-markdown-for-agents_0.9.4_nginx-1.30.7_arm64.deb \
  --baseline-sums SHA256SUMS-0.9.4 \
  --candidate-deb nginx-module-markdown-for-agents_1.0.0-rc.2_nginx-1.30.7_arm64.deb \
  --candidate-sums SHA256SUMS-1.0.0-rc.2 \
  --nginx-version 1.30.7 --nginx-repo-distro debian
```

For RPM, Ubuntu-native, Alpine, and official Docker, the run installs the
distribution NGINX first, confirms `nginx -V`, installs the module artifact,
records the on-disk module inode, starts NGINX, asserts both media types and
bodies, records the operator configuration identity, replaces the module,
performs a full stop/start, repeats the assertions, then restores the baseline
module and repeats once more. The assertion lists in this directory name every
check that ran.

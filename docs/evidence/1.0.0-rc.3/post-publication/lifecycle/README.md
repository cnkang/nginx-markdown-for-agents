# Published RC.3 operator lifecycle qualification

**Status on 2026-12-24:** PASS. All ten native targets passed 495 assertions.

[Run 51567595033, attempt 1](https://github.com/cnkang/nginx-markdown-for-agents/actions/runs/51567595033/attempts/1)
tested the signed v0.9.4 and v1.0.0-rc.3 assets with PR head
`f9e5573bcc238e52b50aa4893fd89a0349f68e33`. The driver now starts NGINX
outside command substitution. This prevents container log descriptors from
holding the capture pipe open. The Ubuntu driver keeps the old module open
during replacement to prevent premature inode reuse after a full stop.

| Native host | Summary | GitHub artifact | Archive SHA-256 |
|---|---|---|---|
| amd64 | [5 passed](native-20261224/amd64-summary.json) | `rc3-lifecycle-amd64` | `85ddfe282abd8ca708ffb3405b3aa6458f8403efe6c50e2db73fe4da029b8c9d` |
| arm64 | [5 passed](native-20261224/arm64-summary.json) | `rc3-lifecycle-arm64` | `bba3011f30f0438248095d853bc5f1fc56d8255580d931ac024b325d7c9e66d4` |

Each summary lists the five targets on the other host as `NOT_RUN`.
The selected sets cover the catalogue exactly once. The adjacent target
files record every assertion. Absolute paths refer to the original runners.
These results cover module replacement with a fixed NGINX runtime.

## Original run on 2026-12-15

**Historical status:** PARTIAL. Four native amd64 targets passed. The remaining native amd64
target and the five arm64 targets did not complete in this cycle.

The run used the published `v1.0.0-rc.3` signed artifacts as the candidate and
`v0.9.4` as the baseline on a native x86_64 Linux host with Docker 29.10.1 and
qemu arm64 binfmt support.

| Target | Execution | Result |
|--------|-----------|--------|
| `debian12-nginx-org-deb-amd64` | native | PASS (45 assertions) |
| `almalinux9-nginx-org-rpm-amd64` | native | PASS (51 assertions) |
| `ubuntu2404-native-deb-amd64` | native | PASS (50 assertions; `1.24.0-2ubuntu7.23`) |
| `ubuntu2604-native-deb-amd64` | native | PASS (50 assertions; `1.28.3-2ubuntu1.16`) |
| `nginx-docker-1.26.3-amd64` | native | NOT_RUN in the final run. An earlier attempt stalled in the official-nginx driver restart and was killed |
| `debian12-nginx-org-deb-arm64` | emulated | NOT_RUN. The registry mirror refused arm64 image pulls |
| `almalinux9-nginx-org-rpm-arm64` | emulated | NOT_RUN. Same registry limit |
| `ubuntu2404-native-deb-arm64` | emulated | NOT_RUN. Same registry limit |
| `alpine320-official-musl-arm64` | emulated | NOT_RUN. Same registry limit |
| `ubuntu2604-native-deb-arm64` | emulated | NOT_RUN. Same registry limit |

The four passing runs cover baseline installation, candidate upgrade, full
NGINX restart, loaded-module inode and payload digest, operator configuration
preservation, HTML and Markdown responses, rollback to `v0.9.4`, and cleanup.

## Runner defects found and fixed

The durable lifecycle runner introduced in PR #393 had never run end to end.
The qualification reproduced these defects:

1. `docker` was missing from the shared `_APPROVED_EXECUTABLES` allowlist, so
   the runner failed before planning any target.
2. The four drivers self-referenced unset `PHASE_*` variables under `set -u`.
3. The Ubuntu driver deleted the site configuration before replacement and did
   not recreate it for the candidate and rollback phases.
4. Where `install_and_verify` already recorded the rollback payload digest,
   the driver recorded the same assertion twice.
5. The official-nginx driver verified the tarball payload digest without
   recording the required assertion.
6. DEB cleanup treated residual `config-files` as still installed.
7. The RPM payload helper assumed a `./` member prefix. Packages with
   `/usr/...` member names hashed empty input.

PR #401 fixes all seven with regression tests. The December 24 rerun also resolves the restart stall and avoids the registry mirror.

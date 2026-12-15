# Published RC.3 operator lifecycle qualification

**Status:** PARTIAL. Four native amd64 targets passed. The remaining native amd64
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

PR #401 fixes all seven with regression tests. The official-nginx restart stall
remains undiagnosed. The arm64 image pull failure is a registry-mirror
environment limitation.

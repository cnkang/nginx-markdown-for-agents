# Compatibility Support Policy

This document defines the support contracts that the release matrix records.
It keeps four ideas separate: source compatibility, upstream binaries,
distribution compatibility, and published assets.

## 1. The four contracts

| Contract | Question | Owner | Recorded in |
|---|---|---|---|
| Source compatibility floor | Can I build the module for this NGINX version? | Maintainer | `policy_exclusions` and the source rows |
| Upstream official binaries | Does the project publish an nginx.org artifact for this exact build? | Release workflow | `dynamic-module`, `deb-package`, and `rpm-package` rows with `source: nginx.org` |
| Distribution compatibility | Does the module load on the NGINX package that a distribution ships? | Release workflow | Rows with `source: ubuntu-default-repo` |
| Published assets | Does a given tag contain a downloadable file? | Release history | The GitHub Release assets for that tag |

A row in the matrix states an intention for the next release. It does not
prove that an old tag contains the file. Read the tag before you download.

## 2. Support tiers

| Tier | Meaning | Release blocking |
|---|---|---|
| `supported` | Build, load, and request checks pass on a recorded environment. | Yes |
| `best-effort` | The project may build an artifact. The row does not block a release. | No |
| `experimental` | The project publishes the artifact without a compatibility promise. | No |
| `unsupported` | No artifact and no commitment. | No |

The `release_blocking` flag is the machine-readable form of the third column.
A supported row must be release-blocking. The matrix validator enforces that
rule.

## 3. How a version becomes supported

1. The weekly discovery workflow reads the nginx.org download page. It adds a
   new version as `best-effort`, `pending`, and not release-blocking.
2. A maintainer runs the release workflow on a branch. The workflow builds the
   module, loads it, and serves a real request.
3. The workflow writes one evidence record per target.
4. A maintainer runs the promotion tool with those records:

   ```bash
   python3 tools/release/matrix/promote_matrix.py \
     --evidence "docs/evidence/<release>/compat/<target>.json"
   ```

   On the 1.0 line, keep older blocking rows such as 1.30.7 and 1.31.9.
   Do not use `--demote-superseded` on frozen targets.
   The [contract gate](../architecture/PUBLIC_SURFACE_INVENTORY.md) rejects a
   downgrade even when a newer patch passes.
5. The maintainer regenerates the projections and runs the matrix gate:

   ```bash
   python3 tools/release/matrix/generate_release_contract_matrix.py --write
   python3 tools/render_release_matrix_docs.py --write
   make release-matrix-check
   ```

6. The evidence gate must pass:

   ```bash
   make compatibility-evidence-check
   make compatibility-contract-check
   ```

Discovery never promotes a version. Promotion always needs evidence.

## 4. Current targets

**nginx.org**: the latest stable and the latest mainline release, glibc and
musl, amd64 and arm64. The compatibility floor is 1.24.0. The 1.24.0, 1.26.3,
and 1.28.3 baseline rows keep their prebuilt artifacts because nginx.org still
serves those releases.

**Ubuntu LTS**: 24.04 and 26.04, amd64 and arm64. Each Ubuntu row binds to one
package revision and one ABI provide. The release workflow refuses to build
when the archive revision differs from the recorded revision. This rule makes
the maintainer review the new revision before a release can use it.

The maintainer decision of 2026-11-30 keeps Ubuntu 24.04 LTS with Canonical's
native NGINX 1.24.0 as a first-class supported and release-blocking target on
amd64 and arm64. The global NGINX compatibility floor remains 1.24.0. The
nginx.org channel does not publish 1.24.0 for noble. That is a channel
availability fact, not a reduction of Ubuntu-native support. Installation
verification therefore tests two separate contracts:

- Ubuntu-native 1.24.0 from the Ubuntu Archive on 24.04, amd64 and arm64.
- The lowest nginx.org version that the release matrix supports for noble,
  currently 1.26.3, on 24.04 amd64.

The two contracts use different package names and different binary
compatibility signatures. A module built for one channel does not load on the
other. Users must select the artifact that matches their NGINX distribution.
The project does not imply cross-channel binary compatibility.

The v0.9.5 release and 1.0.0-rc.3 prerelease cover nginx.org stable 1.30.9 and
mainline 1.31.11. Ubuntu published `1.24.0-2ubuntu7.23` for 24.04 and
`1.28.3-2ubuntu1.16` for 26.04 in
[USN-9796-1](https://ubuntu.com/security/notices/USN-9796-1).
Ubuntu's [archive integrity policy](https://documentation.ubuntu.com/security/software-integrity/archive-verification/)
states that APT verifies official archive signatures automatically. The
matrix records the exact per-architecture source revisions.

In rehearsal [44689767223](https://github.com/cnkang/nginx-markdown-for-agents/actions/runs/44689767223),
APT installed the newer revisions on amd64. The exact-revision guard stopped
those builds against the earlier matrix. That rehearsal was not release
evidence. Before publication, a required-blocking run on the frozen candidate
SHA recorded matching build, load, request, and package evidence. Do not accept
a rehearsal run as release evidence.

A matching ABI or `--with-compat` does not prove compatibility across revisions.
Support requires real build, load, and request evidence for the exact package
revision. Ubuntu backports security fixes. An older upstream version can remain
supported. APT can hold NGINX or propose module removal after an ABI change. The
dependency guard does not guarantee upgrade, restart, or rollback success.

Operators must disable all module directives before running NGINX without the
module.

## 5. Maintainer duties

| Event | Action | Deadline |
|---|---|---|
| nginx.org publishes a new stable or mainline release | Qualify the new patch and preserve frozen targets | Before the next release |
| Ubuntu publishes a new NGINX revision in the same ABI | Update the revision in the matrix and the evidence | Before the next release |
| Ubuntu publishes a revision with a new ABI | Rebuild the module, publish a new package, write an operations note | Before the next release |
| A CVE affects the bundled decoder | Rebuild every artifact that links a decoder | Before the next release |
| A supported row has no evidence record | Produce evidence for every frozen target before release | Before the next release |

## 6. What the project does not promise

- The project does not promise a binary for every historical patch.
- The project does not promise that an nginx.org package works on a
  distribution package with the same version string.
- The project does not promise that an old module loads after an ABI change.
- The project does not publish a package for an architecture that has no
  verified evidence.

## 7. Checks

| Command | Purpose |
|---|---|
| `make release-matrix-check` | Matrix schema, ABI binding, and projection drift |
| `make compatibility-evidence-check` | Evidence contract and verified rows |
| `make release-gates-check-094` | Branch-checkable release gate; candidate-bound performance, fuzz, soak, and RC evidence run separately in the release checklist |

## 8. Upstream security releases

An advisory in NGINX belongs to the NGINX runtime. The module links against one
NGINX build signature. It does not contain the HTTP core, the SSL event layer,
or the `ngx_http_*` modules that these advisories fix. Three consequences
follow:

- Rebuilding the module against the same NGINX version does not fix an upstream
  defect. The rebuild is security-equivalent to the artifact it replaces.
- Upgrading NGINX does require a matching new module artifact. A module built
  for 1.30.8 does not load on 1.30.9.
- An advisory neither implicates the module automatically nor exonerates it
  automatically. The NGINX binary that runs under the module decides the
  operator's exposure.

### What a matrix row records

A matrix row records build, load, request, and lifecycle evidence for one exact
NGINX version or package revision. It does not record a security patch level for
that version. Each origin carries its patch level in a different field:

| Origin | Field that carries the patch level |
|---|---|
| nginx.org source tarball | the version itself, and each release is cumulative |
| nginx.org package repository | the package revision, for example `1.30.9-1~bookworm` |
| Ubuntu native | the Debian revision, for example `1.24.0-2ubuntu7.21`, not `1.24.0` |
| Debian native | the Debian revision, for example `1.26.3-3+deb13u12`, not `1.26.3` |
| Official Docker image | the tag digest, because a floating minor tag can be months stale |
| Project musl artifact | the nginx.org source version the build used |

A distribution can keep one upstream version string for years and still ship a
fixed binary, or ship an unfixed binary at a newer revision. A version string alone proves neither binary compatibility nor security status.

### Required operator action

1. Read the branch-scoped "Not vulnerable" line in the advisory. A statement
   such as `1.30.9+` means the 1.30.x branch from 1.30.9, not every version
   greater than 1.30.9.
2. Identify the NGINX build on the host, including its origin.
3. Install the module artifact whose compatibility identity matches that build.
4. When the origin has no fixed build, wait for its maintainer or move to an
   origin that has one. Do not rebuild the module and describe the host as
   patched.

The project does not state that a module rebuild fixes an upstream CVE. It does
not state that an affected NGINX version is safe because the advisory does not
touch the module binary. It does not state that a distribution has the fix because its
version string looks new.

### Recorded example: the 2026-12-09 advisories

nginx.org published six advisories on 2026-12-09, all rated Medium, and fixed
them in stable 1.30.9 and mainline 1.31.11:

| CVE | Component | First affected | Notes |
|---|---|---|---|
| CVE-2026-137663 | HTTP core request-body discard with subrequests | 0.8.21 | needs a subrequest-issuing feature |
| CVE-2026-141128 | SSL/TLS event layer | 1.13.0 | needs TLS 1.3 and a keepalive transition |
| CVE-2026-141132 | upstream header build with `underscores_in_headers` | 1.23.0 | proxies to FastCGI, SCGI, or uwsgi |
| CVE-2026-141133 | `root`/`alias` built from a variable | 0.7.44 | needs `$document_root` exposed to the client |
| CVE-2026-141135 | HTTP/3 with OCSP | 1.25.0 | the only advisory that skips 1.24.0 |
| CVE-2026-141138 | `ngx_http_mp4_module` | 1.21.4 | needs the `mp4` directive |

Applicability by matrix version at publication time:

| NGINX | Exposed to | Fixed in |
|---|---|---|
| 1.24.0 | five of six (not 141135) | no fixed 1.24.x release exists |
| 1.26.3, 1.28.3 | all six | no fixed release on those tracks |
| 1.30.7, 1.30.8 | all six | 1.30.9 |
| 1.31.9, 1.31.10 | all six | 1.31.11 |
| 1.30.9, 1.31.11 | none | — |

Operator action per origin, as observed on 2026-12-14:

- **nginx.org packages:** the stable repository carries `1.30.9-1~*`. The
  mainline repository index stopped at `1.31.9-1~*`, so an `apt upgrade` on the
  mainline repository does not reach 1.31.11. Match the module to the binary
  that the repository actually installs.
- **Ubuntu native:** [USN-9796-1](https://ubuntu.com/security/notices/USN-9796-1)
  published the fixed revisions `1.24.0-2ubuntu7.23` (24.04) and
  `1.28.3-2ubuntu1.16` (26.04) on 2026-12-14. The notice lists
  CVE-2026-132779, CVE-2026-137663, CVE-2026-141128, CVE-2026-141132,
  CVE-2026-141133, and CVE-2026-141138. It does not list CVE-2026-141135, so
  do not describe these revisions as covering all six advisories. Match the
  module to the exact installed revision.
- **Debian native:** the bookworm and trixie revisions in the security archive
  are the CVE-2026-132779 revision, not this batch. The `+deb*u*` suffix encodes
  a patch level, not a date.
- **Official Docker images:** the floating `stable`, `mainline`, and `latest`
  tags moved to 1.30.9 and 1.31.11 on 2026-12-09. Pin the version or the
  digest. Some minor tags still resolve to images built in April and May.
- **Project musl artifacts:** built from the nginx.org source tarball, so they
  carry exactly that source version's patch level.

On 2026-12-29, [Ubuntu](https://ubuntu.com/security/CVE-2026-141135) still
listed 26.04 as vulnerable and 24.04 as unaffected by CVE-2026-141135.
Check HTTP/3 deployments that use OCSP before rollout.

The dated observations above are evidence for that batch. Re-read the upstream
advisory page and the distribution trackers before repeating them.

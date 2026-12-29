# nginx-markdown-for-agents APT Repository

> v0.9.5 was published on 2026-12-15 as the latest stable release. Use
> release-tag downloads.
> The project published 1.0.0-rc.3 as a prerelease on 2026-12-15.
> The 1.0.0-rc.4 artifacts will become available after publication.
> v0.9.4 was the previous stable release (2026-11-22).

Use the v0.9.5 GitHub Release DEB artifacts as the source for this
self-hosted repository template. Verify each artifact against the published
signed checksums before adding it to your repository.

This is the APT package repository for `nginx-module-markdown-for-agents`, an NGINX dynamic
filter module that serves Markdown to AI agents while keeping HTML for normal
clients.

> **Note**: This is a self-hosted, unofficial repository template. It is not
> part of the Debian, Ubuntu, or any other official distribution archive.
> For the latest GitHub Release artifacts, use the GitHub Release DEB artifacts
> with `SHA256SUMS`. `pkg.example.com` and the commands below are operator
> examples for repositories you publish yourself.

---

## Self-Hosted Quick Start

### 1. Import the GPG signing key

```bash
key_file="$(mktemp)"
curl -fsSL -o "$key_file" \
    https://pkg.example.com/nginx-markdown/gpg.key
expected_fingerprints="$(printf '%s\n' \
    '7A37''4368''7FEE''E031''3128''3550''3872''4643''EA12''C02A' \
    '15C7''9243''8EAA''762B''421E''60D2''1E8D''41E7''D19A''8A75' | sort)"
expected_signing_fingerprint='15C792438EAA762B421E60D21E8D41E7D19A8A75'
set -o pipefail
actual_fingerprints=""
actual_signing_fingerprint=""
fingerprint_status=0
signing_fingerprint_status=0
actual_fingerprints="$(gpg --batch --with-colons --show-keys \
    --fingerprint "$key_file" \
    | awk -F: '$1 == "fpr" { print toupper($10) }' | sort)" || \
    fingerprint_status=$?
actual_signing_fingerprint="$(gpg --batch --with-colons --show-keys \
    --fingerprint "$key_file" \
    | awk -F: -v expected="$expected_signing_fingerprint" \
        '$1 == "fpr" && toupper($10) == expected { print toupper($10) }')" || \
    signing_fingerprint_status=$?
if [[ "$fingerprint_status" -ne 0 \
    || "$signing_fingerprint_status" -ne 0 \
    || "${actual_fingerprints}" != "${expected_fingerprints}" \
    || "${actual_signing_fingerprint}" != "${expected_signing_fingerprint}" ]]; then
    echo "unexpected signing-key fingerprint set" >&2
    rm -f "$key_file"
    exit 1
fi
sudo gpg --dearmor --yes --output \
    /usr/share/keyrings/nginx-markdown-archive-keyring.gpg "$key_file"
rm -f "$key_file"
```

### 2. Add the repository

```bash
echo "deb [signed-by=/usr/share/keyrings/nginx-markdown-archive-keyring.gpg arch=amd64] \
    https://pkg.example.com/nginx-markdown/apt stable main" | \
    sudo tee /etc/apt/sources.list.d/nginx-markdown.list
```

For arm64 systems, replace `arch=amd64` with `arch=arm64`.

### 3. Install the module from your self-hosted repository

```bash
sudo apt-get update
sudo apt-get install nginx-module-markdown-for-agents
```

### 4. Enable the module

After installation, enable the module in your NGINX configuration. This package
targets nginx.org builds, whose default `nginx.conf` does **not** include
`/etc/nginx/modules-enabled/*.conf`. Use a top-level `load_module` directive
instead:

```bash
# Add at the TOP LEVEL of /etc/nginx/nginx.conf (before the http block):
#   load_module /usr/lib/nginx/modules/ngx_http_markdown_filter_module.so;

# Test, then restart (a reload keeps the module the master loaded at start)
sudo nginx -t && sudo systemctl restart nginx
```

### 5. Verify

```bash
# Confirm the module loads and the directive parses (dynamic modules do
# not appear in `nginx -V` — that output reflects the build, not runtime
# load_module).  Run the doctor from a repository clone:
bash tools/doctor/nginx-markdown-doctor.sh

# Or manually: create a temp config with load_module + markdown_filter on,
# then `nginx -t -c <tmp.conf>`.

# Test conversion
curl -H "Accept: text/markdown" http://localhost/
```

---

## Available Distributions

| Codename | Description | Status |
|----------|-------------|--------|
| `stable` | Current stable release | Active |

---

## Available Architectures

| Architecture | Description |
|-------------|-------------|
| `amd64` | x86_64 / AMD64 |
| `arm64` | AArch64 / ARM64 |

---

## Components

| Component | Description |
|-----------|-------------|
| `main` | Primary packages (nginx-module-markdown-for-agents) |

---

## Repository Structure

```
repo/apt/
├── dists/
│   └── stable/
│       ├── main/
│       │   ├── binary-amd64/
│       │   │   ├── Packages
│       │   │   └── Packages.gz
│       │   └── binary-arm64/
│       │       ├── Packages
│       │       └── Packages.gz
│       ├── Release
│       ├── Release.gpg
│       └── InRelease
├── pool/
│   └── main/
│       └── *.deb
└── README.md
```

---

## GPG Key Information

### Key Details

- **Key ID**: `7A37 4368 7FEE E031 3128 3550 3872 4643 EA12 C02A`
- **Key Type**: RSA 4096 (primary certification key, expires 2031-05-19)
- **Key URL**: the repository stores the key at `packaging/nginx-markdown-for-agents-release.asc`
- **Fingerprints (complete allowed key set)**:
  - Primary key: `7A37 4368 7FEE E031 3128 3550 3872 4643 EA12 C02A`
  - Signing subkey: `15C7 9243 8EAA 762B 421E 60D2 1E8D 41E7 D19A 8A75`

### Importing the Key

Modern APT (Debian 12+, Ubuntu 22.04+):

```bash
key_file="$(mktemp)"
curl -fsSL -o "$key_file" \
    https://pkg.example.com/nginx-markdown/gpg.key
expected_fingerprints="$(printf '%s\n' \
    '7A37''4368''7FEE''E031''3128''3550''3872''4643''EA12''C02A' \
    '15C7''9243''8EAA''762B''421E''60D2''1E8D''41E7''D19A''8A75' | sort)"
expected_signing_fingerprint='15C792438EAA762B421E60D21E8D41E7D19A8A75'
set -o pipefail
actual_fingerprints="$(gpg --batch --with-colons --show-keys \
    --fingerprint "$key_file" \
    | awk -F: '$1 == "fpr" { print toupper($10) }' | sort)" \
    || { echo "failed to list key fingerprints" >&2; rm -f "$key_file"; exit 1; }
actual_signing_fingerprint="$(gpg --batch --with-colons --show-keys \
        --fingerprint "$key_file" \
        | awk -F: -v expected="$expected_signing_fingerprint" \
            '$1 == "fpr" && toupper($10) == expected { print toupper($10) }')" \
    || { echo "failed to extract signing fingerprint" >&2; rm -f "$key_file"; exit 1; }
if [[ "${actual_fingerprints}" != "${expected_fingerprints}" ]] \
    || [[ "${actual_signing_fingerprint}" != "${expected_signing_fingerprint}" ]]; then
    echo "unexpected signing-key fingerprint set" >&2
    rm -f "$key_file"
    exit 1
fi
sudo gpg --dearmor --yes --output \
    /usr/share/keyrings/nginx-markdown-archive-keyring.gpg "$key_file"
rm -f "$key_file"
```

Legacy APT (older systems):

```bash
key_file="$(mktemp)"
curl -fsSL -o "$key_file" \
    https://pkg.example.com/nginx-markdown/gpg.key
expected_fingerprints="$(printf '%s\n' \
    '7A37''4368''7FEE''E031''3128''3550''3872''4643''EA12''C02A' \
    '15C7''9243''8EAA''762B''421E''60D2''1E8D''41E7''D19A''8A75' | sort)"
set -o pipefail
actual_fingerprints=""
fingerprint_status=0
actual_fingerprints="$(gpg --batch --with-colons --show-keys \
    --fingerprint "$key_file" \
    | awk -F: '$1 == "fpr" { print toupper($10) }' | sort)" || \
    fingerprint_status=$?
if [[ "$fingerprint_status" -ne 0 \
    || "${actual_fingerprints}" != "${expected_fingerprints}" ]]; then
    echo "unexpected signing-key fingerprint set" >&2
    rm -f "$key_file"
    exit 1
fi
sudo apt-key add "$key_file"
rm -f "$key_file"
```

### Verifying Package Signatures

```bash
# Verify the Release file signature
gpg --verify /var/lib/apt/lists/*nginx-markdown*Release.gpg
```

**Canonical release verification**: For the published release, first download
the exact versioned GitHub Release artifact. Verify the release signature over
`SHA256SUMS.asc`. Then check the downloaded artifacts against the checksums
file. Do all these steps in the same directory. The example below uses the
published v0.9.4 release assets. Asset names follow the canonical
`nginx-module-markdown-for-agents_<ver>_nginx-<nginx-ver>_<arch>.deb` form —
list the exact names with `gh release view v0.9.4 --json assets`:

```bash
VERSION=v0.9.4
BASE_URL="https://github.com/cnkang/nginx-markdown-for-agents/releases/download/${VERSION}"
curl -fsSLo SHA256SUMS "${BASE_URL}/SHA256SUMS"
curl -fsSLo SHA256SUMS.asc "${BASE_URL}/SHA256SUMS.asc"
curl -fsSLo nginx-module-markdown-for-agents_0.9.4_nginx-1.30.7_amd64.deb \
  "${BASE_URL}/nginx-module-markdown-for-agents_0.9.4_nginx-1.30.7_amd64.deb"
# Verify the signature AND the signer identity.  `gpg --verify` alone only
# proves the file was signed by *some* key.  Download the checked-in project
# public key into this working directory first (run from a repository clone),
# then import it into an isolated keyring and verify the signing-subkey
# fingerprint 15C7 9243 8EAA 762B 421E 60D2 1E8D 41E7 D19A 8A75 before trusting the
# signature.
cp "${REPO_ROOT:-.}/packaging/nginx-markdown-for-agents-release.asc" \
  nginx-markdown-for-agents-release.asc
KEYRING="$(mktemp -d)/keyring.gpg"
gpg --no-default-keyring --keyring "$KEYRING" \
    --import nginx-markdown-for-agents-release.asc
set -o pipefail
expected_fingerprints="$(printf '%s\n' \
    '7A37''4368''7FEE''E031''3128''3550''3872''4643''EA12''C02A' \
    '15C7''9243''8EAA''762B''421E''60D2''1E8D''41E7''D19A''8A75' | sort)"
expected_signing_fingerprint='15C792438EAA762B421E60D21E8D41E7D19A8A75'
actual_fingerprints="$(gpg --batch --with-colons --show-keys \
    --fingerprint nginx-markdown-for-agents-release.asc \
    | awk -F: '$1 == "fpr" { print toupper($10) }' | sort)" \
    || { echo "failed to list key fingerprints" >&2; exit 1; }
actual_signing_fingerprint="$(gpg --batch --with-colons --show-keys \
        --fingerprint nginx-markdown-for-agents-release.asc \
        | awk -F: -v expected="$expected_signing_fingerprint" \
            '$1 == "fpr" && toupper($10) == expected { print toupper($10) }')" \
    || { echo "failed to extract signing fingerprint" >&2; exit 1; }
if [[ "${actual_fingerprints}" != "${expected_fingerprints}" ]] \
    || [[ "${actual_signing_fingerprint}" != "${expected_signing_fingerprint}" ]]; then
    echo "unexpected signing-key fingerprint set" >&2
    exit 1
fi
gpg --no-default-keyring --keyring "$KEYRING" --verify SHA256SUMS.asc SHA256SUMS \
    || { echo "signature verification failed for SHA256SUMS" >&2; exit 1; }
# Every file listed in SHA256SUMS must be present before `sha256sum -c`
# passes.  Select the checksum line for the exact artifact you fetched and
# fail unless exactly one entry matches (an empty selection would make
# `sha256sum -c` succeed vacuously):
PACKAGE="nginx-module-markdown-for-agents_0.9.4_nginx-1.30.7_amd64.deb"
awk -v pkg="$PACKAGE" '
  $2 == pkg || $2 == "*" pkg { print; n++ }
  END { exit n == 1 ? 0 : 1 }
' SHA256SUMS > SHA256SUMS.select || {
  echo "ERROR: expected exactly one checksum entry for ${PACKAGE}" >&2
  exit 1
}
sha256sum -c SHA256SUMS.select
```

**Per-package signatures** (only for releases whose workflow produces them,
and not part of the canonical release verification path). The `.deb` carries
an embedded GPG signature over its `debian-binary`, `control.tar.gz` and
`data.tar.gz` members, stored as an ar member named `_gpgorigin`:

```bash
set -euo pipefail
# The signing subkey that signs release artifacts, published in the repository.
expected_signing_fpr="15C792438EAA762B421E60D21E8D41E7D19A8A75"
workdir="$(mktemp -d)"
shopt -s nullglob
debs=(nginx-module-markdown-for-agents_*.deb)
if [ "${#debs[@]}" -ne 1 ]; then
  echo "expected exactly one matching .deb, found ${#debs[@]}" >&2
  exit 1
fi
deb="${debs[0]}"
ar p "$deb" _gpgorigin > "${workdir}/sig"
members="$(ar t "$deb" | grep -v '^_gpgorigin$')"
: > "${workdir}/signed"
for signed_member in $members; do
  ar p "$deb" "$signed_member" >> "${workdir}/signed"
done
# Assert the signer, not just that some signature verifies.  The status stream
# is captured rather than piped, so gpg is never cut short by an early-exiting
# matcher, and its own exit status is required too.
status=""
if ! status="$(gpg --status-fd 1 --verify "${workdir}/sig" "${workdir}/signed" 2>/dev/null)" \
    || ! grep -q "^\[GNUPG:\] VALIDSIG ${expected_signing_fpr} " <<< "$status" \
    || grep -qE "^\[GNUPG:\] (REVKEYSIG|EXPKEYSIG|EXPSIG) " <<< "$status"; then
  echo "signature is not from ${expected_signing_fpr}" >&2
  rm -rf "${workdir}"
  exit 1
fi
echo "OK: signature is from ${expected_signing_fpr}"
rm -rf "${workdir}"
```

An artifact signed by the older `dpkg-sig` tool names its member
`_gpgbuilder` instead. See `docs/guides/GPG_KEY_MANAGEMENT.md` for the full
recipe.

---

## Key Rotation

When you rotate the signing key:

1. Publish the new key alongside the still-valid old key at the key URL.
2. Announce the new fingerprint and have users install and independently
   verify it before repository metadata relies on it.
3. Maintain an overlap period in which clients accept signatures made by
   both keys. Existing clients must refresh their local keyring during this
   overlap, before you remove the old key:

```bash
# Refresh from the checked-in project public key, then verify the
# signing-subkey fingerprint before trusting the repository.  Use a
# private temporary keyring directory so the imported key material
# never lands at a predictable world-readable path.
GNUPGDIR="$(mktemp -d)"
trap 'rm -rf "${GNUPGDIR}"' EXIT
gpg --no-default-keyring --homedir "${GNUPGDIR}" \
    --keyring "${GNUPGDIR}/markdown-keyring.gpg" \
    --import packaging/nginx-markdown-for-agents-release.asc
set -o pipefail
# During a key rotation overlap, the key URL carries both the old and the
# new key: add the new key's fingerprints to this expected set (and keep
# the old ones) until the old key is retired, so the refresh procedure
# accepts signatures made by either key.
expected_fingerprints="$(printf '%s\n' \
    '7A37''4368''7FEE''E031''3128''3550''3872''4643''EA12''C02A' \
    '15C7''9243''8EAA''762B''421E''60D2''1E8D''41E7''D19A''8A75' | sort)"
expected_signing_fingerprint='15C792438EAA762B421E60D21E8D41E7D19A8A75'
actual_fingerprints="$(gpg --batch --with-colons --show-keys \
    --fingerprint packaging/nginx-markdown-for-agents-release.asc \
    | awk -F: '$1 == "fpr" { print toupper($10) }' | sort)" \
    || { echo "failed to list key fingerprints" >&2; exit 1; }
actual_signing_fingerprint="$(gpg --batch --with-colons --show-keys \
        --fingerprint packaging/nginx-markdown-for-agents-release.asc \
        | awk -F: -v expected="$expected_signing_fingerprint" \
            '$1 == "fpr" && toupper($10) == expected { print toupper($10) }')" \
    || { echo "failed to extract signing fingerprint" >&2; exit 1; }
if [[ "${actual_fingerprints}" != "${expected_fingerprints}" ]] \
    || [[ "${actual_signing_fingerprint}" != "${expected_signing_fingerprint}" ]]; then
    echo "unexpected signing-key fingerprint set" >&2
    exit 1
fi
# Install the keyring directly from the checked-in .asc file; the
# temporary keyring above is used only for fingerprint verification.
sudo gpg --dearmor --yes --output \
    /usr/share/keyrings/nginx-markdown-archive-keyring.gpg \
    < packaging/nginx-markdown-for-agents-release.asc
```

4. Remove the old key only after the overlap migration is complete.

The project documents key rotation in its
[PACKAGE_DISTRIBUTION.md](../../../docs/guides/PACKAGE_DISTRIBUTION.md) guide.

---

## NGINX ABI Compatibility

Each package in this repository targets a specific NGINX version.
The DEB declares an exact version range (`nginx (>= X.Y.Z)`,
`nginx (<< X.Y.(Z+1))`). The RPM requires the matching
`nginx-rX.Y.Z` capability. The pre-install script also enforces the exact
version.

If you encounter dependency errors:

1. Verify your NGINX version: `nginx -V`
2. Check the package requires a matching ABI version
3. See the [troubleshooting guide](../../../docs/guides/PACKAGE_INSTALLATION.md)

---

## Troubleshooting

### "NO_PUBKEY" error during apt-get update

```bash
# Re-import the signing key
key_file="$(mktemp)"
curl -fsSL -o "$key_file" \
    https://pkg.example.com/nginx-markdown/gpg.key
expected_fingerprints="$(printf '%s\n' \
    '7A37''4368''7FEE''E031''3128''3550''3872''4643''EA12''C02A' \
    '15C7''9243''8EAA''762B''421E''60D2''1E8D''41E7''D19A''8A75' | sort)"
set -o pipefail
if ! actual_fingerprints="$(gpg --batch --with-colons --show-keys \
    --fingerprint "$key_file" \
    | awk -F: '$1 == "fpr" { print toupper($10) }' | sort)" \
    || [[ "${actual_fingerprints}" != "${expected_fingerprints}" ]]; then
    echo "unexpected signing-key fingerprint set" >&2
    rm -f "$key_file"
    exit 1
fi
sudo gpg --dearmor --yes --output \
    /usr/share/keyrings/nginx-markdown-archive-keyring.gpg "$key_file"
rm -f "$key_file"
sudo apt-get update
```

### "Hash Sum mismatch" error

This may indicate a mirror sync issue or network problem:

```bash
sudo rm -rf /var/lib/apt/lists/*nginx-markdown*
sudo apt-get update
```

### Package dependency not satisfiable

The module requires a specific NGINX ABI version. Install the matching
NGINX version from the official NGINX repository:

```bash
# Add official NGINX repository first, then retry
sudo apt-get install <self-hosted-module-package-name>
```

---

## Building from Source

If pre-built packages are not available for your platform, see the
[build instructions](https://github.com/cnkang/nginx-markdown-for-agents)
in the project repository.

---

## Security

- GPG signs the `SHA256SUMS` checksum manifest for each release
- The APT repository signs metadata (Release) with Release.gpg + InRelease
- Individual `.deb` signatures are conditional: the signed checksum manifest
  is the guaranteed integrity surface for every package
- The system distributes the signing key over HTTPS only
- Report security issues via the project's security policy

---

## Links

- **Project**: https://github.com/cnkang/nginx-markdown-for-agents
- **Issues**: https://github.com/cnkang/nginx-markdown-for-agents/issues
- **Installation Guide**: See `docs/guides/PACKAGE_INSTALLATION.md`
- **Distribution Guide**: See `docs/guides/PACKAGE_DISTRIBUTION.md`

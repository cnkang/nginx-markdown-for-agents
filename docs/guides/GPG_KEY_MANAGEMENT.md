# GPG Key Management

## Overview

This document describes the GPG key lifecycle for signing NGINX Markdown Filter
Module packages (DEB/RPM), prebuilt dynamic-module archives, and repository metadata. It covers key generation,
distribution, import instructions for end users, key rotation, CI/CD
integration, and security considerations.

Current public package channel: GitHub Release DEB/RPM artifacts with
checksum verification. Public APT/YUM repositories are not available yet.
GPG key publication for repository metadata applies to future self-hosted
repository publication.

---

## 1. Key Generation

Generate a dedicated GPG signing key for the project. Do not reuse personal
keys.

### Recommended Parameters

| Parameter | Value |
|-----------|-------|
| Algorithm | RSA 4096 or Ed25519 |
| Expiry | No expiry or 5+ years |
| Usage | Signing only (no encryption) |
| UID | `NGINX Markdown Module <maintainer@example.com>` |
| Subkey | Dedicated signing subkey (keep primary offline) |

### Generation Commands

```bash
# Option A: RSA 4096 (widest compatibility)
gpg --full-generate-key
# Select: (1) RSA and RSA
# Key size: 4096
# Expiry: 0 (no expiry) or 5y
# Real name: NGINX Markdown Module
# Email: maintainer@example.com

# Option B: Ed25519 (modern, smaller signatures)
gpg --quick-generate-key \
  "NGINX Markdown Module <maintainer@example.com>" \
  ed25519 sign 0

# Add a dedicated signing subkey (recommended)
gpg --edit-key <KEY_ID>
# > addkey → select signing-only → save
```

### Future Repository Signing Key Template

The current public package channel uses GitHub Release artifacts plus
`SHA256SUMS`. Fill this table only when the project generates a public
repository signing key for a future APT/YUM repository channel.

| Field | Value |
|-------|-------|
| Key ID | `<KEY_ID>` |
| Fingerprint | `<FINGERPRINT>` |
| UID | `NGINX Markdown Module <maintainer@example.com>` |
| Created | `<YYYY-MM-DD>` |
| Expires | `Never` or `<YYYY-MM-DD>` |

---

## 2. Key Distribution

The project plans to distribute the public key through multiple channels to ensure availability
and verifiability.

### Linux package installation

The [Linux quick start](PACKAGE_INSTALLATION.md#download-and-install)
downloads the public key from the tagged repository into a temporary directory.
For a local copy, set `RELEASE_KEY_PATH` to the public key file.
Confirm `TRUSTED_FINGERPRINT` independently. Use the 40 hexadecimal digits
of the signing subkey without spaces. The primary key has a different fingerprint.

### Distribution Channels

| Channel | URL / Location | Priority |
|---------|---------------|----------|
| HTTPS (primary) | Future repository URL, for example `https://pkg.example.com/nginx-markdown/gpg.key` | Primary |
| Key server (optional) | `keys.openpgp.org` or `keyserver.ubuntu.com` | Optional |

> **Never trust a key file attached to the release itself.** A `gpg.key`
> shipped inside a GitHub Release asset shares the fate of the binaries
> it is meant to authenticate: an attacker who replaces the release
> artifacts can replace the attached key as well. Always obtain the key
> from an independent channel above and verify its fingerprint per §3
> before use. A clone of this project repository is not an independent
> channel: it carries the checked-in key but not an independent statement
> of its identity.

### Export Public Key

```bash
# Export armored public key
gpg --armor --export <KEY_ID> > gpg.key

# Verify export
gpg --show-keys gpg.key
```

### Publish to Key Server (Optional)

```bash
gpg --keyserver keys.openpgp.org --send-keys <KEY_ID>
```

---

## 3. Key Import Instructions

Public APT/YUM repositories are not part of the current GA channel. The examples
below are for self-hosted repository publication after the repository URL and
signing key are real. For current package artifacts, download the package and
`SHA256SUMS` file from the same GitHub Release and follow
`PACKAGE_INSTALLATION.md`.

### Future APT Repository Users (Debian/Ubuntu)

```bash
# Download and install the GPG key into the system keyring
curl -fsSL https://pkg.example.com/nginx-markdown/gpg.key \
  | sudo gpg --dearmor -o /usr/share/keyrings/nginx-markdown.gpg

# Add the repository with signed-by reference
echo "deb [signed-by=/usr/share/keyrings/nginx-markdown.gpg] \
  https://pkg.example.com/nginx-markdown/apt $(lsb_release -cs) main" \
  | sudo tee /etc/apt/sources.list.d/nginx-markdown.list
```

Replace `https://pkg.example.com/nginx-markdown/` only after the public
repository URL exists and has passed release validation.

### Future YUM/DNF Repository Users (RHEL, AlmaLinux, Amazon Linux)

```bash
# Download and fingerprint-check the GPG key before importing it.
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT
curl -fsSL -o "$WORKDIR/nginx-markdown.key" \
  https://pkg.example.com/nginx-markdown/gpg.key
gpg --show-keys --with-fingerprint "$WORKDIR/nginx-markdown.key"
# Compare the printed fingerprint with the value published out-of-band.
sudo rpm --import "$WORKDIR/nginx-markdown.key"

# Add the repository
sudo tee /etc/yum.repos.d/nginx-markdown.repo <<'EOF'
[nginx-markdown]
name=NGINX Markdown Module
baseurl=https://pkg.example.com/nginx-markdown/yum/$releasever/$basearch
enabled=1
gpgcheck=1
gpgkey=https://pkg.example.com/nginx-markdown/gpg.key
EOF
```

Replace `https://pkg.example.com/nginx-markdown/` only after the public
repository URL exists and has passed release validation.

### Verify Key Fingerprint

After importing, verify the key fingerprint matches the published value:

```bash
# APT
gpg --no-default-keyring \
  --keyring /usr/share/keyrings/nginx-markdown.gpg \
  --fingerprint

# RPM
rpm -qa gpg-pubkey* --qf '%{NAME}-%{VERSION}-%{RELEASE}\t%{SUMMARY}\n' \
  | grep -i markdown
```

The project checks the public key in at
`packaging/nginx-markdown-for-agents-release.asc`. Its signing-subkey
fingerprint is `15C792438EAA762B421E60D21E8D41E7D19A8A75` (primary key
`7A3743687FEEE0313128355038724643EA12C02A`). Operators must verify the
fingerprint with `gpg --show-keys` after import and confirm it matches this
published value before trusting release signatures. A key ID, keyserver lookup,
or a key file downloaded from the same release is only a transport mechanism and
cannot establish identity by itself. The fingerprint is the trust anchor.

Packages published before a key rotation carry a historical signing-subkey
fingerprint. Verify those packages against the fingerprint published for
that release. The rotation record in Section 4 lists the
historical fingerprints.

---

## 4. Key Rotation Process

Key rotation becomes required when a key gets compromised, approaches expiry, or as
part of periodic security hygiene.

### Step-by-Step Procedure

#### Step 1: Generate New Key

```bash
gpg --full-generate-key
# Use same parameters as original key (see Section 1)
```

#### Step 2: Publish New Key Alongside Old Key (Transition Period)

During the transition period (recommended: 90 days minimum), both keys are
available:

```bash
# Export both keys into a combined keyring file
gpg --armor --export <OLD_KEY_ID> <NEW_KEY_ID> > gpg.key

# Or publish separately
gpg --armor --export <NEW_KEY_ID> > gpg-new.key
```

Update the HTTPS distribution endpoint to serve the combined key file.

#### Step 3: Sign New Packages with New Key

Update CI/CD secrets (see Section 5) to use the new key for all new package
builds. Use the exact `<fingerprint>!` selector to export only the armored
signing subkey of the new key, never the primary secret key. Store that export
in `GPG_PRIVATE_KEY`:

- Export the new signing subkey (`gpg --armor --export-secret-subkeys '<NEW_SIGNING_SUBKEY_FINGERPRINT>!' > private-signing-subkey.asc`, see Section 5 for the full command) and update the `GPG_PRIVATE_KEY` secret with that export
- Update `GPG_PASSPHRASE` secret with new passphrase
- Update `GPG_KEY_ID` secret with the new signing-subkey fingerprint
- **Publish the new public key**: **append** the new key's armored public
  export to `packaging/nginx-markdown-for-agents-release.asc`. Do not replace
  existing keys. Prior public keys must remain so historical signatures stay
  verifiable. In the Section 3 trust-anchor paragraph ("Verify Key
  Fingerprint"), update the published signing-subkey fingerprint. This makes
  the active fingerprint unambiguous. Document both the active fingerprint and
  the historical fingerprints. Verify before signing packages with the new
  subkey: `gpg --show-keys
  packaging/nginx-markdown-for-agents-release.asc` must list the new signing
  subkey fingerprint alongside the retained historical keys

#### Step 4: Update Repository Metadata Signatures

This step applies **only when a self-hosted APT/YUM repository serves the
packages**. Refresh the repository metadata signatures with the new key so
clients that verify repository metadata accept the rotated key. The GitHub
Release DEB/RPM channel carries no repository metadata. Its rotation stays
unconditional and stops at the package signatures from Step 3.

Re-sign repository metadata with the new key:

```bash
# APT: Re-sign Release file
gpg --default-key <NEW_KEY_ID> -abs -o dists/stable/Release.gpg dists/stable/Release
gpg --default-key <NEW_KEY_ID> --clearsign -o dists/stable/InRelease dists/stable/Release

# YUM: Re-sign repomd.xml
gpg --default-key <NEW_KEY_ID> --detach-sign --armor repodata/repomd.xml
```

#### Step 5: Announce Rotation

Publish a rotation announcement including:

- New key fingerprint
- Transition timeline (start date, end date for old key)
- Instructions for users to import the new key
- Link to the updated key file

Announcement channels:
- GitHub Release notes
- Repository README
- Project documentation

#### Step 6: Remove Old Key (After Transition Period)

After the transition period expires:

1. Remove old key from the combined key file
2. Revoke old key on key servers (if published)
3. Update documentation to reference only the new key
4. Remove old key from CI/CD secrets

```bash
# Revoke old key (generates revocation certificate)
gpg --gen-revoke <OLD_KEY_ID> > revoke-old.asc
gpg --import revoke-old.asc
gpg --keyserver keys.openpgp.org --send-keys <OLD_KEY_ID>
```

### Rotation Timeline

| Phase | Duration | Actions |
|-------|----------|---------|
| Preparation | 1 week | Generate new key, test signing |
| Transition start | Day 0 | Publish both keys, sign with new key |
| Transition period | 90 days | Both keys valid, new packages use new key |
| Transition end | Day 90 | Remove old key from active signing and keyserver publication; retain prior public keys in `packaging/nginx-markdown-for-agents-release.asc` so historical signatures stay verifiable |

---

## 5. CI/CD Integration

GitHub Actions secrets store the GPG signing key for automated package
signing during the release workflow.

### Required Secrets

| Secret Name | Content | Format |
|-------------|---------|--------|
| `GPG_PRIVATE_KEY` | Armored signing-subkey-only export; the primary secret key must not be included | ASCII-armored OpenPGP |
| `GPG_PASSPHRASE` | Key passphrase | Plain text |
| `GPG_KEY_ID` | Full signing-subkey fingerprint used for signing | Exactly 40 hexadecimal characters, matching the published fingerprint |

### Setting Up Secrets

```bash
# Export only the signing subkey for CI. The `!` selects that exact key
# material; never export the primary secret key into CI.
gpg --armor --export-secret-subkeys '<SIGNING_SUBKEY_FINGERPRINT>!' \
  > private-signing-subkey.asc

# Store in GitHub Secrets:
# Settings → Secrets and variables → Actions → New repository secret
#   Name: GPG_PRIVATE_KEY
#   Value: (contents of private-signing-subkey.asc)
#
#   Name: GPG_PASSPHRASE
#   Value: (key passphrase)
#
#   Name: GPG_KEY_ID
#   Value: (40-character signing-subkey fingerprint, e.g. 0123456789ABCDEF0123456789ABCDEF01234567)

# Clean up - remove the exported key from the workspace
# Exported signing subkeys must be handled only in an approved,
# access-controlled workspace. Normal deletion removes only the workspace
# entry; it does not guarantee media sanitization. Before storage reuse or
# disposal, follow the organization's media-sanitization process.
rm -f private-signing-subkey.asc
```

### Workflow Usage

The `release-packages.yml` workflow uses these secrets in its
`integrity-signing` and `integrity-signature` jobs to:

1. Import the private key into the CI runner's GPG keyring
2. Configure gpg-agent for non-interactive signing
3. Sign all `.deb` and `.rpm` packages with the distribution's DEB signing tool
   (`debsigs`) and `rpm --addsign`
4. Sign APT repository metadata (`Release.gpg`, `InRelease`)
5. Sign YUM repository metadata (`repomd.xml.asc`)

Steps 4–5 are **future/planned**. They run only when the workflow's
repository-metadata signing job executes for the planned self-hosted APT/YUM
repositories. The current workflow dispatches this job after package signing.
No public APT/YUM channel exists yet, so production clients do not consume
repository metadata. They are not active requirements for the current GitHub
Release DEB/RPM channel (see the Overview).

### Verifying CI Signing

After a release build, verify signatures locally. Every recipe below uses
`gnupg` and the distribution's own tools. A user can repeat them without
installing the pipeline's signing tools:

```bash
set -euo pipefail
# Download the signed packages and nginx-markdown-for-agents-release.asc (the
# release public key) from the GitHub Release.  Check the key file before
# trusting it: it must carry the published signing fingerprint and hold no
# other primary key, and a key shipped in the same release as the packages
# cannot establish the signer by itself.  The signing subkey is the one that
# signs packages.
expected_signing_fpr="15C792438EAA762B421E60D21E8D41E7D19A8A75"
key_fprs="$(gpg --show-keys --with-colons nginx-markdown-for-agents-release.asc \
  | awk -F: '$1 == "fpr" {print $10}')"
if ! grep -qx "$expected_signing_fpr" <<< "$key_fprs"; then
  echo "release key does not carry the expected signing fingerprint" >&2
  exit 1
fi
primary_count="$(gpg --show-keys --with-colons nginx-markdown-for-agents-release.asc \
  | awk -F: '$1 == "pub" {n++} END {print n+0}')"
if [ "$primary_count" -ne 1 ]; then
  echo "release key file must hold exactly one primary key, found $primary_count" >&2
  exit 1
fi
gpg --import nginx-markdown-for-agents-release.asc
# Export only the validated key, so nothing else from the file can reach the
# RPM database and satisfy its check.
primary_fpr="$(gpg --show-keys --with-colons nginx-markdown-for-agents-release.asc \
  | awk -F: '$1 == "pub" {want = 1; next} $1 == "fpr" && want {print $10; want = 0}')"
gpg --armor --export "$primary_fpr" > release-key.asc

# Assert the signer on every gpg check below.  A good signature is not enough
# when the keyring holds other keys, so require the pinned signing fingerprint.
# The status stream is captured rather than piped, so gpg is never cut short by
# an early-exiting matcher, and its own exit status is required too.
verify_signed_by_release_key() {
  status="$(gpg --status-fd 1 --verify "$1" "$2" 2>/dev/null)" || return 1
  grep -q "^\[GNUPG:\] VALIDSIG ${expected_signing_fpr} " <<< "$status" || return 1
  ! grep -qE "^\[GNUPG:\] (REVKEYSIG|EXPKEYSIG|EXPSIG) " <<< "$status"
}

# Verify the .deb embedded signature.  debsigs stores it as an ar member named
# _gpgorigin covering the package's other members, which for a normal package
# are debian-binary, control.tar.* and data.tar.*.  Every matching
# package is checked:
shopt -s nullglob
debs=(nginx-module-markdown-for-agents_*.deb)
if [ "${#debs[@]}" -eq 0 ]; then
  echo "no .deb matching nginx-module-markdown-for-agents_*.deb in this directory" >&2
  exit 1
fi
for deb in "${debs[@]}"; do
  workdir="$(mktemp -d)"
  ar p "$deb" _gpgorigin > "${workdir}/sig"
  # debsigs signs debian-binary, the control archive and the data archive, in
  # that order, so reconstruct exactly those members.
  members="$(ar t "$deb")"
  control_member="$(grep -m1 '^control\.tar' <<< "$members" || true)"
  data_member="$(grep -m1 '^data\.tar' <<< "$members" || true)"
  : > "${workdir}/signed"
  for signed_member in debian-binary "$control_member" "$data_member"; do
    if [ -z "$signed_member" ] \
        || ! ar p "$deb" "$signed_member" >> "${workdir}/signed"; then
      echo "$(basename "$deb") is missing member ${signed_member:-<unknown>}" >&2
      rm -rf "${workdir}"
      exit 1
    fi
  done
  if ! verify_signed_by_release_key "${workdir}/sig" "${workdir}/signed"; then
    echo "$(basename "$deb") signature is not from ${expected_signing_fpr}" >&2
    rm -rf "${workdir}"
    exit 1
  fi
  echo "OK: $(basename "$deb") signature is from ${expected_signing_fpr}"
  rm -rf "${workdir}"
done

# Verify each RPM header signature in a database holding only the validated
# release key, so a signature from any other key cannot pass:
rpmdb="$(mktemp -d)"
rpm --dbpath "$rpmdb" --initdb
rpm --dbpath "$rpmdb" --import release-key.asc
rpms=(nginx-module-markdown-for-agents-*.rpm)
if [ "${#rpms[@]}" -eq 0 ]; then
  echo "no .rpm matching nginx-module-markdown-for-agents-*.rpm in this directory" >&2
  rm -rf "$rpmdb"
  exit 1
fi
for rpm_pkg in "${rpms[@]}"; do
  checksig_rc=0
  checksig="$(rpm --dbpath "$rpmdb" --checksig "$rpm_pkg" 2>&1)" || checksig_rc=$?
  # Judge on rpm's exit status and the absence of a failure marker, so the
  # exact success wording does not matter.
  if [ "$checksig_rc" -ne 0 ] || grep -q "NOT OK" <<< "$checksig" \
      || ! grep -qi "signature" <<< "$checksig"; then
    echo "$(basename "$rpm_pkg") signature does not verify against the release key" >&2
    echo "$checksig" >&2
    rm -rf "$rpmdb"
    exit 1
  fi
  echo "OK: $(basename "$rpm_pkg") signature is from the release key"
done
rm -rf "$rpmdb"

# Verify the checksum file with the same signer assertion:
if ! verify_signed_by_release_key SHA256SUMS.asc SHA256SUMS; then
  echo "SHA256SUMS signature is not from ${expected_signing_fpr}" >&2
  exit 1
fi
echo "OK: SHA256SUMS signature is from ${expected_signing_fpr}"
sha256sum --check SHA256SUMS
```

`debsigs` cannot verify its own output (`debsigs --verify` reports "Verify not
yet implemented"). The `gpg --verify` recipe above is the way to check the
signature it writes. An artifact signed by the older `dpkg-sig` tool names its
member `_gpgbuilder` instead of `_gpgorigin`.

---

## 6. Security Considerations

### Key Storage

- **Primary key offline**: Keep the primary private key on an air-gapped
  machine or hardware security module (HSM). Only the signing subkey should
  appear in CI.
- **CI secrets**: GitHub Actions encrypts secrets at rest and masks them in
  logs. Limit access to repository administrators.
- **Backup**: Store an encrypted backup of the primary key and revocation
  certificate in a secure, separate location.

### Access Control

- Limit GPG secret access to repository administrators only.
- Use GitHub environment protection rules for the signing workflow.
- Require approval for manual workflow dispatch of `release-packages.yml`.
- Audit secret access through GitHub audit logs.

### Compromise Response

If you suspect the signing key got compromised, rotate immediately:

1. **Immediately** revoke the compromised key:
   ```bash
   gpg --gen-revoke <COMPROMISED_KEY_ID> > revoke.asc
   gpg --import revoke.asc
   gpg --keyserver keys.openpgp.org --send-keys <COMPROMISED_KEY_ID>
   ```

2. **Rotate** all CI/CD secrets (see Section 4 for rotation procedure).

3. **Notify** users through:
   - GitHub Security Advisory
   - Repository README banner
   - Release notes

4. **Re-sign** all affected packages with the new key.

5. **Investigate** the compromise vector and remediate.

### Best Practices

- Use a dedicated signing subkey (not the primary key) in CI.
- Set calendar reminders for key expiry (if you configure expiry).
- Periodically verify that published packages match expected signatures.
- Monitor for unauthorized package publications.
- Keep GPG software updated on CI runners.

---

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-09-17 | Hermes | Removed the source checkout as an acceptable independent channel for the public key |
| 0.9.2 | 2026-09-07 | Kang | Reworded the repository-metadata rotation step to active voice; no behavior change |
| 0.7.0 | 2026-05-17 | spec-agent | Initial GPG key management documentation |

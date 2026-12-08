# nginx-markdown-for-agents YUM/DNF Repository

This is the YUM/DNF package repository for `nginx-module-markdown-for-agents`, an NGINX
dynamic filter module that serves Markdown to AI agents while keeping HTML for
normal clients.

> **Note**: This is a self-hosted, unofficial repository template. It is not
> part of Fedora, EPEL, AlmaLinux, Amazon Linux, or any other official
> distribution archive. For the latest GitHub Release artifacts, use the GitHub
> Release RPM artifacts with `SHA256SUMS`. `pkg.example.com` and the commands
> below are operator examples for repositories you publish yourself.

---

## Self-Hosted Quick Start

### 1. Import the GPG signing key

```bash
WORKDIR="$(mktemp -d)"
trap 'rm -rf "$WORKDIR"' EXIT
curl -fsSL -o "$WORKDIR/nginx-markdown.key" \
  https://pkg.example.com/nginx-markdown/gpg.key
gpg --show-keys --with-fingerprint "$WORKDIR/nginx-markdown.key"
# Compare the printed fingerprint with the value published out-of-band.
# Do not import the key until the fingerprint matches.
sudo install -m 0644 "$WORKDIR/nginx-markdown.key" \
  /etc/pki/rpm-gpg/RPM-GPG-KEY-nginx-markdown
sudo rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-nginx-markdown
```

> Every later `rpm --import` example assumes this downloaded key was
> fingerprint-checked. Never import a key served only by the same repository
> it signs.

### 2. Add the repository

Create a repo file at `/etc/yum.repos.d/nginx-markdown.repo`:

```ini
[nginx-markdown]
name=nginx-markdown-for-agents
baseurl=https://pkg.example.com/nginx-markdown/yum/
enabled=1
gpgcheck=1
gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-nginx-markdown
repo_gpgcheck=1
sslverify=1
```

Or use `yum-config-manager` / `dnf config-manager`:

```bash
# RHEL/CentOS/AlmaLinux
sudo yum-config-manager --add-repo \
    https://pkg.example.com/nginx-markdown/yum/nginx-markdown.repo

# Fedora / DNF-based
sudo dnf config-manager --add-repo \
    https://pkg.example.com/nginx-markdown/yum/nginx-markdown.repo
```

### 3. Install the module from your self-hosted repository

```bash
# YUM (RHEL/CentOS/AlmaLinux/Amazon Linux)
sudo yum install nginx-module-markdown-for-agents

# DNF (Fedora)
sudo dnf install nginx-module-markdown-for-agents
```

### 4. Enable the module

After installation, add the `load_module` directive to the **main context**
(top-level) of your NGINX configuration — it must appear before any `http`
block:

```bash
# Add load_module directive to the main context of nginx.conf:
sudo sed -i '1i load_module /usr/lib64/nginx/modules/ngx_http_markdown_filter_module.so;' \
    /etc/nginx/nginx.conf

# Test, then restart (a reload keeps the module the master loaded at start)
sudo nginx -t && sudo systemctl restart nginx
```

> **Note:** The `load_module` directive is only valid in the main context.
> Placing it inside a `conf.d/` fragment within the `http`
> block will cause an NGINX configuration error.

### 5. Verify

```bash
# Check module is loaded
sudo nginx -t

# Test conversion
curl -H "Accept: text/markdown" http://localhost/
```

---

## Available Packages

| Package | Description |
|---------|-------------|
| `nginx-module-markdown-for-agents` | NGINX dynamic module for HTML-to-Markdown conversion |

Each package is built for a specific NGINX ABI version. The RPM dependency
system ensures you can only install packages compatible with your NGINX build.

---

## Supported Platforms

| Distribution | Versions | Architectures |
|-------------|----------|---------------|
| AlmaLinux | 9 | x86_64, aarch64 |
| Amazon Linux | 2023 | x86_64, aarch64 |
| RHEL | 9 | x86_64, aarch64 |
| Fedora | Latest | x86_64, aarch64 |

---

## Repository Structure

```
repo/yum/
├── packages/
│   └── *.rpm
├── repodata/
│   ├── repomd.xml
│   ├── repomd.xml.asc
│   ├── primary.xml.gz
│   ├── filelists.xml.gz
│   └── other.xml.gz
└── README.md
```

---

## GPG Key Information

### Key Details

- **Key ID**: Published at the key URL below
- **Key Type**: RSA 4096-bit (or Ed25519)
- **Key URL**: `https://pkg.example.com/nginx-markdown/gpg.key`
- **Fingerprint**: Verify against the project README or release notes

### Importing the Key

```bash
sudo rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-nginx-markdown
```

### Verifying Package Signatures

```bash
# Check a single package signature
rpm -K nginx-module-markdown-for-agents-*.rpm

# Verify the repomd.xml signature
gpg --verify repodata/repomd.xml.asc repodata/repomd.xml
```

### Verifying Key Import

```bash
# List imported RPM GPG keys
rpm -qa gpg-pubkey*

# Show details of an imported key
rpm -qi gpg-pubkey-XXXXXXXX-YYYYYYYY
```

---

## Key Rotation

When you rotate the signing key:

1. You publish the new key at the same URL (`gpg.key`)
2. A transition period allows both old and new keys to verify packages
3. Release announcements include the new key fingerprint
4. Users should re-import the key:

```bash
sudo rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-nginx-markdown
```

5. Old packages remain verifiable with the old key during the transition
6. After the transition period, only the new key signs artifacts

The project documents key rotation in its
[PACKAGE_DISTRIBUTION.md](../../../docs/guides/PACKAGE_DISTRIBUTION.md) guide.

---

## NGINX ABI Compatibility

The packages in this repository are built against specific NGINX versions.
Each RPM requires the matching `nginx-rX.Y.Z` capability and
`nginx >= X.Y.Z` to prevent installation on incompatible NGINX builds.

If you encounter dependency errors:

1. Verify your NGINX version: `nginx -V`
2. Check the package requires a matching NGINX version:
   ```bash
   rpm -qpR nginx-module-markdown-for-agents-*.rpm | grep 'nginx-r'
   ```
3. See the [troubleshooting guide](../../../docs/guides/PACKAGE_INSTALLATION.md)

---

## Troubleshooting

### "Public key not installed" error

```bash
# Import the signing key
sudo rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-nginx-markdown

# Retry installation
sudo yum install <self-hosted-module-package-name>
```

### "Signature verification failed" error

This may indicate package tampering or an outdated key:

```bash
# Re-import the latest key
sudo rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-nginx-markdown

# Clean YUM cache and retry
sudo yum clean all
sudo yum install <self-hosted-module-package-name>
```

### "Nothing provides nginx-rX.Y.Z" dependency error

The module requires the matching NGINX version capability. Install the
matching NGINX version from the official NGINX repository:

```bash
# Add official NGINX repository first
sudo yum install -y https://nginx.org/packages/mainline/centos/9/x86_64/RPMS/nginx-*.rpm

# Then retry module installation
sudo yum install <self-hosted-module-package-name>
```

### Repository metadata errors

```bash
# Clean cached metadata
sudo yum clean metadata
sudo yum makecache

# Or force a full cache rebuild
sudo yum clean all
sudo yum makecache
```

---

## Building from Source

If pre-built packages are not available for your platform, see the
[build instructions](https://github.com/cnkang/nginx-markdown-for-agents)
in the project repository.

---

## Security

- GPG signs all RPM packages (`rpm --addsign`)
- The repository signs metadata (`repomd.xml`) with `repomd.xml.asc`
- The system distributes the signing key over HTTPS only
- `repo_gpgcheck=1` in the repo config verifies metadata signatures
- `gpgcheck=1` verifies individual package signatures
- Report security issues via the project's security policy

---

## Links

- **Project**: https://github.com/cnkang/nginx-markdown-for-agents
- **Issues**: https://github.com/cnkang/nginx-markdown-for-agents/issues
- **Installation Guide**: See `docs/guides/PACKAGE_INSTALLATION.md`
- **Distribution Guide**: See `docs/guides/PACKAGE_DISTRIBUTION.md`

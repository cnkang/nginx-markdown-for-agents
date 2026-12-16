"""Regression contract for privileged installer examples, without executing them."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class InstallerBootstrapExamplesTest(unittest.TestCase):
    def test_header_requires_authenticated_private_path(self):
        header = (ROOT / "tools/install.sh").read_text().split("REPO=")[0]
        self.assertIn("docs/guides/INSTALLATION.md#2-shortest-success-path", header)
        self.assertIn("signed SHA256SUMS", header)
        self.assertNotIn("/tmp/", header)
        self.assertNotIn("curl -", header)

    def test_canonical_download_uses_private_staging_before_sudo(self):
        guide = (ROOT / "docs/guides/INSTALLATION.md").read_text()
        recipe = guide.split("# Step 1: Download", 1)[1].split("```", 1)[0]
        staging = recipe.index('WORKDIR="$(mktemp -d)"')
        download = recipe.index("curl --proto")
        verify = recipe.index("--verify")
        privileged = recipe.index("sudo env VERSION=")
        self.assertLess(staging, download)
        self.assertLess(download, verify)
        self.assertLess(verify, privileged)
        self.assertIn("set -euo pipefail", recipe[:download])
        self.assertIn("sha256sum -c -", recipe[:privileged])

    def test_ubuntu_recipes_check_for_loaders_before_apt(self):
        for name, marker in (
            ("INSTALLATION.md", "# Step 1: Download"),
            ("PACKAGE_INSTALLATION.md", "### Download and install"),
        ):
            with self.subTest(guide=name):
                guide = (ROOT / "docs/guides" / name).read_text()
                recipe = guide.split(marker, 1)[1].split("```\n", 1)[0]
                install = recipe.index("as_root apt install")
                self.assertIn("dpkg-query -W", recipe[:install])
                self.assertIn("as_root nginx -T", recipe[:install])
                self.assertIn("ngx_http_markdown_filter_module[.]so", recipe[:install])
                self.assertIn("sha256sum -c -", recipe[:install])
                self.assertIn("as_root nginx -t", recipe[install:])


if __name__ == "__main__":
    unittest.main()

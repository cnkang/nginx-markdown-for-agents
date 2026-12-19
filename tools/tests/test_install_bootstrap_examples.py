"""Regression contract for privileged installer examples, without running installer commands."""
from pathlib import Path
import subprocess
from textwrap import dedent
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
            ("PACKAGE_INSTALLATION.md", "## Appendix A: Verified package installation block"),
        ):
            with self.subTest(guide=name):
                guide = (ROOT / "docs/guides" / name).read_text()
                if name == "PACKAGE_INSTALLATION.md":
                    body = guide.split(marker, 1)[1]
                    recipe = body.split("```bash\n", 1)[1].split("```", 1)[0]
                else:
                    recipe = guide.split(marker, 1)[1].split("```\n", 1)[0]
                install = recipe.index("as_root apt install")
                self.assertIn("dpkg-query -W", recipe[:install])
                self.assertIn("as_root nginx -T", recipe[:install])
                self.assertIn("ngx_http_markdown_filter_module[.]so", recipe[:install])
                self.assertIn("sha256sum -c -", recipe[:install])
                self.assertIn("as_root nginx -t", recipe[install:])

    def test_loader_scan_handles_comments_and_multiline_arguments(self):
        module = "ngx_http_markdown_filter_module.so"
        cases = [
            (f"load_module other.so; # {module}", 0),
            (f"load_module other.so; # load_module {module};", 0),
            (f"load_module modules/other_{module};", 0),
            (f"load_module modules/{module};", 1),
            (f"load_module\n # continued\n 'modules/{module}'\n;", 1),
            (f'load_module "/path with #/modules/{module}";', 1),
            (f"load_module other.so; load_module modules/{module};", 1),
        ]
        script = (ROOT / "packaging/nfpm/scripts/ubuntu-postinstall.sh").read_text()
        scanner = dedent(script.split("if ! awk '\n", 1)[1].split("'", 1)[0])
        for guide in ("INSTALLATION.md", "PACKAGE_INSTALLATION.md"):
            text = (ROOT / "docs/guides" / guide).read_text()
            check = text.split("if ! as_root nginx -T | awk '\n", 1)[1].split("'", 1)[0]
            self.assertEqual(dedent(check), scanner, guide)
        for config, expected in cases:
            with self.subTest(config=config):
                result = subprocess.run(
                    ["awk", scanner], input=config, text=True, capture_output=True, check=False,
                )
                self.assertEqual(result.returncode, expected, result.stderr)


if __name__ == "__main__":
    unittest.main()

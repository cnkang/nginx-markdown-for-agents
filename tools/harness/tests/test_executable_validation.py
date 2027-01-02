"""Regression tests for executable PATH trust-root resolution."""

from pathlib import Path

import pytest

from tools.lib import executable_validation as module


def test_trusted_roots_keep_configured_and_resolved_spellings() -> None:
    roots = module._trusted_roots()

    for configured_root in module._APPROVED_EXECUTABLE_DIRS:
        assert configured_root in roots
        assert configured_root.resolve() in roots


def test_literal_bin_entry_is_trusted_when_bin_is_a_symlink() -> None:
    # The test verifies that a literal /bin entry is trusted when /bin is a
    # symlink (macOS /bin -> /usr/bin) that resolves under an approved root.
    # On systems where /bin is a real directory (not a link), the literal
    # entry is still trusted directly, but the resolution path differs, so
    # only run the symlink-specific assertion when the precondition holds.
    if not Path("/bin").is_symlink():
        pytest.skip("/bin is not a symlink on this platform")
    roots = module._trusted_roots()
    literal_bin = Path("/bin") / "git"

    assert module._is_under(literal_bin, roots)


def test_untrusted_candidate_symlink_into_trusted_root_is_rejected(
    tmp_path: Path, monkeypatch
) -> None:
    """A trusted resolved target cannot legitimize an untrusted PATH entry."""
    trusted_root = tmp_path / "trusted"
    outside_root = tmp_path / "outside"
    trusted_bin = trusted_root / "bin"
    outside_bin = outside_root / "bin"
    trusted_bin.mkdir(parents=True)
    outside_bin.mkdir(parents=True)
    real_git = trusted_bin / "git"
    real_git.write_text("trusted git", encoding="utf-8")
    real_git.chmod(0o755)
    alias = outside_bin / "git"
    alias.symlink_to(real_git)

    monkeypatch.setattr(module.shutil, "which", lambda _name: str(alias))
    monkeypatch.setattr(module, "_trusted_roots", lambda: (trusted_root,))

    assert module.resolve_approved_executable("git") is None


def test_trusted_candidate_symlink_to_untrusted_target_is_rejected(
    tmp_path: Path, monkeypatch
) -> None:
    """An approved search-path spelling cannot launder an outside target."""
    trusted_root = tmp_path / "trusted"
    outside_root = tmp_path / "outside"
    trusted_bin = trusted_root / "bin"
    outside_bin = outside_root / "bin"
    trusted_bin.mkdir(parents=True)
    outside_bin.mkdir(parents=True)
    real_git = outside_bin / "git"
    real_git.write_text("untrusted git", encoding="utf-8")
    real_git.chmod(0o755)
    alias = trusted_bin / "git"
    alias.symlink_to(real_git)

    monkeypatch.setattr(module.shutil, "which", lambda _name: str(alias))
    monkeypatch.setattr(module, "_trusted_roots", lambda: (trusted_root,))

    assert module.resolve_approved_executable("git") is None


def test_homebrew_opt_alias_dirs_are_resolution_gated() -> None:
    """Homebrew `opt` aliases are trusted only via Cellar resolution.

    The alias directories are group-writable on stock installs, so they must
    NOT be plain trusted roots (a planted regular file would be accepted);
    they are accepted through `_is_trusted_opt_alias_candidate`, which
    requires the resolved target to sit under the matching Cellar root.
    """
    roots = module._trusted_roots()

    assert Path("/opt/homebrew/opt") not in roots
    assert Path("/usr/local/opt") not in roots
    alias_roots = {alias for alias, _cellar in module._OPT_ALIAS_ROOTS}
    assert Path("/opt/homebrew/opt") in alias_roots
    assert Path("/usr/local/opt") in alias_roots


def test_planted_regular_file_under_opt_is_rejected(
    tmp_path: Path, monkeypatch
) -> None:
    """A regular file under `opt` that does NOT resolve into Cellar is untrusted.

    Reproduces the widened-trust hazard: with `opt` as a plain trusted root, a
    file at `opt/<anything>/bin/git` is accepted even though no symlink is
    involved.  The resolution gate must reject it.
    """
    opt_root = tmp_path / "opt"
    cellar_root = tmp_path / "Cellar"
    planted_dir = opt_root / "attacker" / "bin"
    planted_dir.mkdir(parents=True)
    cellar_root.mkdir()
    planted = planted_dir / "git"
    planted.write_text("planted", encoding="utf-8")
    planted.chmod(0o755)

    monkeypatch.setattr(module.shutil, "which", lambda _name: str(planted))
    monkeypatch.setattr(
        module, "_OPT_ALIAS_ROOTS", ((opt_root, cellar_root),)
    )

    assert module.resolve_approved_executable("git") is None


def test_git_resolved_through_opt_alias_is_accepted(
    tmp_path: Path, monkeypatch
) -> None:
    """A git under an `opt`-style alias resolving into Cellar is trusted.

    Reproduces the pre-commit failure on Homebrew macOS: `git commit`
    prepends `GIT_EXEC_PATH` (an `opt/.../libexec/git-core` path) to PATH, so
    the hook's `shutil.which("git")` finds the executable at its literal `opt`
    location while it resolves into the `Cellar` install.  The resolution gate
    must accept the real alias shape (candidate under `opt`, resolved target
    under Cellar).
    """
    opt_root = tmp_path / "opt"
    cellar_root = tmp_path / "Cellar"
    opt_core = opt_root / "git" / "libexec" / "git-core"
    cellar_bin = cellar_root / "git" / "2.55.0" / "bin"
    opt_core.mkdir(parents=True)
    cellar_bin.mkdir(parents=True)
    real_git = cellar_bin / "git"
    real_git.write_text("git", encoding="utf-8")
    real_git.chmod(0o755)
    opt_git = opt_core / "git"
    opt_git.symlink_to(real_git)

    monkeypatch.setattr(module.shutil, "which", lambda _name: str(opt_git))
    monkeypatch.setattr(
        module, "_OPT_ALIAS_ROOTS", ((opt_root, cellar_root),)
    )

    assert module.resolve_approved_executable("git") == str(real_git.resolve())


@pytest.mark.parametrize("name", ["cargo", "rustc", "rustfmt"])
@pytest.mark.parametrize(
    "link_shim",
    [
        pytest.param(lambda shim, target: shim.symlink_to(target), id="symlink"),
        pytest.param(lambda shim, target: shim.hardlink_to(target), id="hardlink"),
    ],
)
def test_rustup_shim_forms_resolve_to_active_toolchain(tmp_path, monkeypatch, name, link_shim):
    """Every approved Rustup shim, symlinked or hardlinked, resolves to the tool."""
    home = tmp_path
    cargo_bin = home / ".cargo" / "bin"
    dispatcher = cargo_bin / "rustup"
    shim = cargo_bin / name
    tool = (
        home
        / ".rustup"
        / "toolchains"
        / "stable-x86_64-unknown-linux-gnu"
        / "bin"
        / name
    )
    cargo_bin.mkdir(parents=True)
    tool.parent.mkdir(parents=True)
    dispatcher.write_text("dispatcher", encoding="utf-8")
    dispatcher.chmod(0o755)
    tool.write_text(name, encoding="utf-8")
    tool.chmod(0o755)
    link_shim(shim, dispatcher)

    monkeypatch.setattr(module.Path, "home", lambda: home)
    monkeypatch.setattr(module.shutil, "which", lambda _name: str(shim))
    monkeypatch.setattr(module, "_trusted_roots", set)
    monkeypatch.setattr(
        module,
        "_active_rustup_toolchain",
        lambda _cwd: "stable-x86_64-unknown-linux-gnu",
    )

    assert module.resolve_approved_executable(name) == str(tool)


def test_rustup_shim_resolver_returns_dispatcher(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path
    cargo_bin = home / ".cargo" / "bin"
    dispatcher = cargo_bin / "rustup"
    shim = cargo_bin / "cargo"
    cargo_bin.mkdir(parents=True)
    dispatcher.write_text("dispatcher", encoding="utf-8")
    dispatcher.chmod(0o755)
    shim.symlink_to(dispatcher)

    monkeypatch.setattr(module.Path, "home", lambda: home)

    assert module.resolve_rustup_tool_shim("cargo") == str(shim)


def test_rustup_shim_resolver_rejects_foreign_binary(
    tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path
    cargo_bin = home / ".cargo" / "bin"
    cargo_bin.mkdir(parents=True)
    _write_executable_tool_fixture(
        cargo_bin, "rustup", "dispatcher"
    )
    _write_executable_tool_fixture(
        cargo_bin, "cargo", "concrete"
    )
    monkeypatch.setattr(module.Path, "home", lambda: home)

    assert module.resolve_rustup_tool_shim("cargo") is None


def _write_executable_tool_fixture(
    cargo_bin: Path, tool_name: str, contents: str
) -> None:
    """Write and mark a tool fixture executable.

    Args:
        cargo_bin: Temporary Cargo bin directory.
        tool_name: Filename for the executable fixture.
        contents: Text written to the executable fixture.
    """
    executable_path = cargo_bin / tool_name
    executable_path.write_text(contents, encoding="utf-8")
    executable_path.chmod(0o755)


def test_rustup_shim_resolver_rejects_non_shim_tool(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(module.Path, "home", lambda: tmp_path)
    with pytest.raises(ValueError):
        module.resolve_rustup_tool_shim("git")


def test_docker_desktop_trusts_only_exact_macos_cli(tmp_path, monkeypatch):
    cli = tmp_path / "Docker.app" / "docker"
    cli.parent.mkdir()
    cli.write_text("#!/bin/sh\n", encoding="utf-8")
    cli.chmod(0o755)
    alias = tmp_path / "docker"
    alias.symlink_to(cli)
    monkeypatch.setattr(module, "_DOCKER_DESKTOP", cli)
    monkeypatch.setattr(module.sys, "platform", "darwin")
    monkeypatch.setattr(module.shutil, "which", lambda name: str(cli))
    assert module.resolve_approved_executable("docker") == str(cli)
    monkeypatch.setattr(module.shutil, "which", lambda name: str(alias))
    assert module.resolve_approved_executable("docker") is None
    monkeypatch.setattr(module.shutil, "which", lambda name: str(cli))
    monkeypatch.setattr(module.sys, "platform", "linux")
    assert module.resolve_approved_executable("docker") is None


def test_load_generator_allowlist_requires_hey(monkeypatch):
    """Only hey may be resolved for active load tests."""
    monkeypatch.setattr(module.shutil, "which", lambda name: None)
    assert module.resolve_approved_executable("hey") is None
    with pytest.raises(ValueError, match="not approved"):
        module.resolve_approved_executable("ab")

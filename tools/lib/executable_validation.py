"""Validation helpers for fixed repository tooling executables."""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

_DOCKER_DESKTOP = Path("/Applications/Docker.app/Contents/Resources/bin/docker")
_APPROVED_EXECUTABLES = frozenset(
    {"brotli", "cargo", "docker", "git", "hey", "ps", "rustc", "rustfmt"}
)
# Homebrew's `opt` directory holds version-alias symlinks (for example
# `/opt/homebrew/opt/git`) that point into the matching `Cellar` install.
# `git commit` prepends the tool's `GIT_EXEC_PATH` (an `opt/.../libexec`
# path) to PATH for hooks, so a hook that resolves `git` finds the executable
# under `opt` first.  Unlike the system roots below, `opt` and `/usr/local/opt`
# are NOT trusted by literal location alone: the alias directory itself is
# group-writable on stock Homebrew installs, so a regular file planted under
# an `opt/<anything>/bin` path would otherwise be accepted with no symlink
# involved.  An `opt` candidate is trusted only when its RESOLVED target sits
# under the matching `Cellar` root (see `_opt_alias_root` /
# `_is_under_trusted_alias`), which keeps the real `git-core` case accepted
# (every live entry resolves into Cellar) while rejecting a planted regular
# file.
_APPROVED_EXECUTABLE_DIRS = (
    Path("/bin"),
    Path("/usr/bin"),
    Path("/usr/sbin"),
    Path("/usr/local/bin"),
    Path("/opt/homebrew/bin"),
    Path("/opt/homebrew/Cellar"),
    Path("/opt/local/bin"),
    Path("/opt/local/libexec"),
    Path("/usr/local/Cellar"),
)

# `opt`-style alias roots and the Cellar root each one must resolve into.
_OPT_ALIAS_ROOTS = (
    (Path("/opt/homebrew/opt"), Path("/opt/homebrew/Cellar")),
    (Path("/usr/local/opt"), Path("/usr/local/Cellar")),
)

# Executables that may be Rustup tool shims (resolved through ~/.cargo/bin).
# `rustc` belongs here too: the release gates resolve it the same way.
_RUSTUP_SHIM_TOOLS = frozenset({"cargo", "rustc", "rustfmt"})
_RUSTUP_DIR_NAME = ".rustup"
_CARGO_DIR_NAME = ".cargo"


def _trusted_roots() -> tuple[Path, ...]:
    """Provide configured executable roots and their resolved aliases.

    Keep both forms because a discovered executable is checked first at its
    literal PATH location and then at its resolved target.  On macOS ``/bin``
    can resolve to ``/private/bin``; dropping the configured spelling would
    reject a legitimate literal ``/bin/git`` entry.

    Returns:
        tuple[Path, ...]: The unique configured and resolved executable roots.
    """
    roots: list[Path] = []
    seen: set[Path] = set()
    for configured_root in _APPROVED_EXECUTABLE_DIRS:
        for root in (configured_root, configured_root.resolve()):
            if root not in seen:
                roots.append(root)
                seen.add(root)
    return tuple(roots)


def _is_under(path: Path, roots: tuple[Path, ...]) -> bool:
    """Check whether an (unresolved) path is below a trusted root.

    Containment compares the candidate path against configured and resolved
    trusted roots WITHOUT resolving the candidate itself.  Resolving the
    candidate here would make a user-writable symlink that points into a
    trusted root (for example, ``~/bin/foo -> /usr/bin/foo``) pass as trusted.
    The caller checks the discovered PATH entry with this helper and validates
    the resolved target separately via ``resolved_is_trusted``, so a symlink
    whose literal location is outside the trusted roots stays rejected even
    when its target is trusted.

    Args:
        path: Path to check without resolving it.
        roots: Trusted root directories.

    Returns:
        True if the path is equal to or beneath a trusted root, otherwise false.
    """
    return any(path == root or root in path.parents for root in roots)


def _is_trusted_opt_alias_candidate(candidate: Path, resolved: Path) -> bool:
    """Return whether an `opt`-style alias candidate resolves into its Cellar.

    `opt` alias directories (and their parents) are group-writable on stock
    Homebrew installs, so the literal location alone cannot confer trust: a
    regular file planted under ``opt/<anything>/bin`` would pass an
    unresolved-containment check without any symlink involved.  A candidate
    below an approved alias root is therefore accepted only when its RESOLVED
    target sits below the matching Cellar root - the same target check the
    legitimate symlinked `git-core` case relies on (every live alias entry
    resolves into Cellar).

    Args:
        candidate: The discovered PATH entry (unresolved).
        resolved: The strict-resolved target of the candidate.

    Returns:
        True when the candidate is below an alias root AND resolves into the
        matching Cellar root, otherwise false.
    """
    for alias_root, cellar_root in _OPT_ALIAS_ROOTS:
        alias_spellings = (alias_root, alias_root.resolve())
        if not any(
            candidate == root or root in candidate.parents
            for root in alias_spellings
        ):
            continue
        cellar_spellings = (cellar_root, cellar_root.resolve())
        if any(
            resolved == root or root in resolved.parents
            for root in cellar_spellings
        ):
            return True
    return False


def _channel_from_toolchain_file(
    content: str, *, is_toml: bool = False
) -> str | None:
    """Extract the channel from a rust-toolchain(.toml) file body.

    TOML form: `channel = "1.98.1"`; legacy form: a bare channel on the
    first non-empty line.  The bare-line fallback only applies to the
    legacy `rust-toolchain` file: a `rust-toolchain.toml` without a
    channel key must not fall back to its first line (e.g. a
    `[toolchain]` header).
    """
    if match := re.search(
        r"^\s*channel\s*=\s*[\"']([^\"']+)[\"']", content, re.MULTILINE
    ):
        return match[1]
    if is_toml:
        return None
    first = content.strip().splitlines()
    return first[0].strip() if first and first[0].strip() else None


def _toolchain_from_directory(cwd: Path) -> str | None:
    """Find a rust-toolchain(.toml) override from cwd upward.

    Rustup checks ``rust-toolchain`` before ``rust-toolchain.toml``, so the
    bare file takes precedence within each directory.
    """
    for directory in (cwd, *cwd.parents):
        for name in ("rust-toolchain", "rust-toolchain.toml"):
            candidate = directory / name
            if not candidate.is_file():
                continue
            try:
                content = candidate.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            channel = _channel_from_toolchain_file(
                content, is_toml=(name == "rust-toolchain.toml")
            )
            if channel is not None:
                return channel
            # A candidate file that yields no channel does not end the
            # search; keep looking at the remaining candidates.
    return None


def _active_rustup_toolchain(cwd: Path | None = None) -> str | None:
    """Resolve the active Rustup toolchain name.

    Priority follows Rustup's own selection rules:
    1. the RUSTUP_TOOLCHAIN environment variable;
    2. a `rust-toolchain.toml` / `rust-toolchain` file found from the
       current working directory upward (directory-scoped override);
    3. the `default_toolchain` recorded in ``~/.rustup/settings.toml``.
    Returns None when none is available.  A bare channel (e.g. ``1.98.1``)
    is expanded to its host-triple toolchain name when that toolchain is
    installed (``1.98.1-aarch64-apple-darwin``), matching Rustup's own
    installed-toolchain naming.
    """
    if env_toolchain := os.environ.get("RUSTUP_TOOLCHAIN"):
        # Match the directory-override and settings.toml branches: a bare
        # channel (e.g. "1.98.1") is expanded to its installed host-triple
        # toolchain name so the dispatcher resolves against the same
        # concrete toolchain Rustup would select.
        return _expand_toolchain_name(env_toolchain)

    if cwd is None:
        try:
            cwd = Path.cwd()
        except OSError:
            # A removed or inaccessible working directory has no override.
            cwd = None
    if cwd is not None:
        if directory_toolchain := _toolchain_from_directory(cwd):
            return _expand_toolchain_name(directory_toolchain)

    settings = Path.home() / _RUSTUP_DIR_NAME / "settings.toml"
    try:
        content = settings.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    match = re.search(
        r"^\s*default_toolchain\s*=\s*[\"']([^\"']+)[\"']",
        content, re.MULTILINE)
    return _expand_toolchain_name(match[1]) if match else None


def _expand_toolchain_name(channel: str) -> str:
    """Map a bare channel to its installed host-triple toolchain name.

    Rustup names installed toolchains ``<channel>-<host-triple>`` (e.g.
    ``1.98.1-aarch64-apple-darwin``).  If a toolchain directory with that
    suffix exists, return the full name; otherwise return the channel as-is
    so callers fail closed instead of resolving the wrong binary.
    """
    try:
        toolchain_root = (
            Path.home() / _RUSTUP_DIR_NAME / "toolchains").resolve(strict=True)
    except (OSError, RuntimeError, KeyError):
        return channel
    if (toolchain_root / channel).is_dir():
        return channel
    return next(
        (
            entry.name
            for entry in toolchain_root.iterdir()
            if entry.is_dir() and entry.name.startswith(f"{channel}-")
        ),
        channel,
    )


def _resolve_rustup_tool_shim(
    candidate: Path, resolved: Path, name: str, cwd: Path | None
) -> Path | None:
    """Return the validated active-toolchain target for a Rustup shim.

    The concrete executable must come from the *active* toolchain per
    Rustup's own selection rules (RUSTUP_TOOLCHAIN env, then
    settings.toml default_toolchain) — never from an arbitrary toolchain
    the dispatcher happens to have installed, which could resolve the
    wrong version for the current invocation.
    """
    try:
        home = Path.home()
    except (RuntimeError, KeyError):
        return None
    tool_shim = home / _CARGO_DIR_NAME / "bin" / name
    rustup_toolchains = home / _RUSTUP_DIR_NAME / "toolchains"
    if candidate != tool_shim:
        return None
    if resolved.name == name and rustup_toolchains.resolve() in resolved.parents:
        return resolved

    # Current Rustup installs use a small ``.cargo/bin/rustup`` dispatcher
    # rather than a direct symlink into the selected toolchain.  Resolve the
    # active toolchain name and require the matching executable under that
    # specific toolchain root, not any installed toolchain.
    rustup_dispatcher = home / _CARGO_DIR_NAME / "bin" / "rustup"
    try:
        return _resolve_active_toolchain_tool(
            rustup_dispatcher, resolved, rustup_toolchains, name, cwd
        )
    except (OSError, RuntimeError):
        return None


def _resolve_active_toolchain_tool(
    rustup_dispatcher: Path,
    resolved: Path,
    rustup_toolchains: Path,
    name: str,
    cwd: Path | None,
) -> Path | None:
    """Return the tool binary under the active Rustup toolchain, or None.

    Requires ``resolved`` to be the Rustup dispatcher (either the same
    resolved path or the same file via hardlink), then resolves the tool
    under the active toolchain root and validates it is an executable file
    contained within that root.
    """
    dispatcher_resolved = rustup_dispatcher.resolve(strict=True)
    try:
        same_file = os.path.samefile(resolved, dispatcher_resolved)
    except OSError:
        same_file = False
    # A hardlinked shim resolves to its own path, so accept it when the
    # path is different but the file is the dispatcher itself.
    if resolved != dispatcher_resolved and not same_file:
        return None
    toolchain_root = rustup_toolchains.resolve(strict=True)
    active = _active_rustup_toolchain(cwd)
    if not active:
        return None
    toolchain = toolchain_root / active
    tool = toolchain / "bin" / name
    try:
        tool_resolved = tool.resolve(strict=True)
    except OSError:
        return None
    if (
        tool_resolved.name != name
        or toolchain_root not in tool_resolved.parents
        or not tool_resolved.is_file()
        or not os.access(tool_resolved, os.X_OK)
    ):
        return None
    return tool_resolved


def resolve_rustup_tool_shim(name: str) -> str | None:
    """Return the validated Rustup shim path for a shim-managed tool.

    ``resolve_approved_executable`` deliberately returns the concrete
    active-toolchain binary for Rustup shim tools, which is the right target
    for ordinary invocations.  Callers that use Rustup's ``+toolchain``
    directive need the shim itself (the concrete binary rejects the
    directive), so this resolves ``~/.cargo/bin/<name>`` only after checking
    that it is the Rustup dispatcher (the same file as ``~/.cargo/bin/rustup``).

    Returns None when the shim is absent or is not the dispatcher.
    """
    if name not in _RUSTUP_SHIM_TOOLS:
        raise ValueError(f"executable is not a Rustup shim tool: {name!r}")
    try:
        home = Path.home()
    except (RuntimeError, KeyError):
        return None
    shim = home / _CARGO_DIR_NAME / "bin" / name
    dispatcher = home / _CARGO_DIR_NAME / "bin" / "rustup"
    try:
        dispatcher_resolved = dispatcher.resolve(strict=True)
        shim_resolved = shim.resolve(strict=True)
    except (OSError, RuntimeError):
        # RuntimeError: cyclic symlinks on Python versions that report the
        # loop there instead of as an OSError.
        return None
    try:
        same_file = os.path.samefile(shim_resolved, dispatcher_resolved)
    except OSError:
        same_file = False
    if shim_resolved != dispatcher_resolved and not same_file:
        return None
    if not (shim.is_file() and os.access(shim, os.X_OK)):
        return None
    return str(shim)


def _is_docker_desktop_cli(name: str, candidate: Path, resolved: Path) -> bool:
    """Trust only the macOS CLI and its standard link, never the app directory."""
    return (
        sys.platform == "darwin"
        and name == "docker"
        and candidate in (_DOCKER_DESKTOP, Path("/usr/local/bin/docker"))
        and resolved == _DOCKER_DESKTOP
    )


def resolve_approved_executable(name: str, *, cwd: Path | None = None) -> str | None:
    """Resolve an approved CLI to a canonical executable path.

    PATH lookup is retained for portability, but the resolved target must be a
    regular executable with the expected basename under a trusted system
    executable directory.  This prevents a writable PATH entry or symlink from
    selecting an unintended binary.

    The trusted-system-directory guarantee is stronger for ordinary
    executables than for Rustup-shimmed tools: a standard Rustup shim is
    accepted at ``~/.cargo/bin/<name>`` even though ``~/.cargo/bin`` and the
    ``~/.rustup/toolchains`` roots are user-writable, because the shim is
    additionally constrained to resolve into the *active* toolchain per
    Rustup's own selection rules (see ``_resolve_rustup_tool_shim``).  Every
    non-shim executable must sit under a trusted system root. Pass the child
    process's working directory when Rustup must honor its toolchain file.
    """
    if name not in _APPROVED_EXECUTABLES:
        raise ValueError(f"executable is not approved: {name!r}")

    discovered = shutil.which(name)
    if discovered is None:
        return None

    try:
        candidate = Path(discovered)
        resolved = candidate.resolve(strict=True)
        trusted_roots = _trusted_roots()
    except OSError:
        return None

    if (
        candidate.name != name
        or not resolved.is_file()
        or not os.access(resolved, os.X_OK)
    ):
        return None

    if _is_docker_desktop_cli(name, candidate, resolved):
        return str(resolved)

    alias_ok = _is_trusted_opt_alias_candidate(candidate, resolved)
    candidate_is_trusted = _is_under(candidate, trusted_roots)
    resolved_is_trusted = _is_under(resolved, trusted_roots)
    rustup_target = None
    if name in _RUSTUP_SHIM_TOOLS:
        rustup_target = _resolve_rustup_tool_shim(candidate, resolved, name, cwd)
    if not (
        (candidate_is_trusted and resolved_is_trusted) or alias_ok
    ) and rustup_target is None:
        return None
    # Rustup dispatchers are accepted only after the dedicated shim check has
    # bound the request to the active toolchain. Return that canonical target,
    # never the user-writable dispatcher path.
    return str(rustup_target if rustup_target is not None else resolved)

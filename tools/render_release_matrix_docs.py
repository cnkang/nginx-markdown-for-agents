#!/usr/bin/env python3
"""Render documentation sections from release-matrix.json.

Generates and validates machine-generated documentation sections delimited by
HTML comment markers:

    <!-- BEGIN:release-matrix:section-name -->
    ...generated content...
    <!-- END:release-matrix:section-name -->

Modes:
    --check          Validate that generated sections in target docs match what
                     the matrix would produce. Exits non-zero on mismatch and
                     shows a unified diff of expected vs actual.
    --write          Replace marker-delimited sections in target docs with
                     freshly generated content.
    --release-notes  Emit release notes summary to stdout.

Exit codes:
    0  Success
    1  Check mismatch or runtime error
    2  Schema validation error

The authoritative policy matrix source is tools/release-matrix.json.
The release-contract projection at docs/releases/release-matrix.json is
generated separately by generate_release_contract_matrix.py and is not a
manually maintained input to this renderer.
Schema: tools/release-matrix.schema.json.

Part of release matrix source of truth.
"""


from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
# Direct script execution bootstraps this module root; Pylint cannot infer it.
from path_validation import validate_read_path  # noqa: E402  # pylint: disable=import-error
from path_validation import validate_write_path_within_root  # noqa: E402  # pylint: disable=import-error
sys.path.insert(0, str(Path(__file__).resolve().parent / "release" / "matrix"))
from normalize_matrix import (  # noqa: E402
    MatrixNormalizationError,
    normalize_compatibility_entry,
)


ROOT = Path(__file__).resolve().parents[1]
MATRIX_PATH = ROOT / "tools" / "release-matrix.json"
SCHEMA_PATH = ROOT / "tools" / "release-matrix.schema.json"

# Marker patterns
BEGIN_RE = re.compile(
    r"^([ \t]*)<!-- BEGIN:release-matrix:([a-z][a-z0-9_-]*) -->\s*$"
)
END_RE = re.compile(
    r"^([ \t]*)<!-- END:release-matrix:([a-z][a-z0-9_-]*) -->\s*$"
)

# Section registry: maps target file (relative to ROOT) -> list of section names
SECTION_REGISTRY: dict[str, list[str]] = {
    "README.md": ["support-matrix"],
    "docs/guides/PACKAGE_COMPATIBILITY.md": ["compatibility-matrix"],
    "docs/guides/INSTALLATION.md": ["installation-matrix"],
    "docs/project/PROJECT_STATUS.md": ["status-matrix"],
    "README_zh-CN.md": ["support-matrix"],
    "docs/guides/PACKAGE_DISTRIBUTION.md": ["distribution-matrix"],
}

# All known section names (for validation)
KNOWN_SECTIONS: set[str] = set()
for _sections in SECTION_REGISTRY.values():
    KNOWN_SECTIONS.update(_sections)

# Tier definitions from requirement 3
TIER_DEFINITIONS: dict[str, str] = {
    "supported": "The project commits to this row and blocks release until CI passes, the artifact exists, and installation succeeds. Pending evidence does not prove support. Compatibility-floor maintenance rows carry the same commitment for the platforms they cover.",
    "experimental": "Available, not guaranteed, CI non-blocking, noted in release notes.",
    "best-effort": "The project may produce an artifact for the listed platform but the row is not a release gate. Availability is not guaranteed and the row does not block the release. Source-only rows use this tier when they are not part of the prebuilt-package surface.",
    "unsupported": "No artifacts, no commitment.",
}

# Map legacy tier names to canonical tiers
TIER_ALIASES: dict[str, str] = {
    "full": "supported",
    "source_only": "best-effort",
}


# ---------------------------------------------------------------------------
# Matrix loading and normalization
# ---------------------------------------------------------------------------


def load_matrix(path: Path | None = None) -> dict[str, Any]:
    """Load and return the release matrix JSON."""
    p = path or MATRIX_PATH
    validated = validate_read_path(p, purpose="release matrix loading")
    with open(validated, encoding="utf-8") as f:
        return json.load(f)


def normalize_entry(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a legacy matrix entry to the canonical schema format.

    Handles field aliases (nginx->nginx_version, os_type->libc, support_tier
    alias mapping, arch normalization) so the generator works with both old
    and new formats.
    """
    try:
        entry = normalize_compatibility_entry(raw, require_fields=False)
    except MatrixNormalizationError as exc:
        raise ValueError(f"invalid release-matrix entry: {exc}") from exc

    # macOS is a presentation exception: its libc display is Darwin even if
    # an old row carried a Linux os_type alias.
    if entry.get("os") == "macos":
        entry["libc"] = "darwin"

    target = entry.get("target")
    if target is None:
        # A compatibility presentation row may already carry its arch while
        # an older normalizer omitted target. Preserve that value instead of
        # replacing it with an empty architecture.
        target = entry.get("arch", "")
    if isinstance(target, str):
        if target.startswith("x86_64-"):
            target = "x86_64"
        elif target.startswith("aarch64-"):
            target = "aarch64"
    entry["arch"] = {"x86_64": "amd64", "aarch64": "arm64"}.get(
        target, target
    )
    # ``target`` is the shared internal compatibility identity.  The
    # compatibility renderer's public schema remains the legacy presentation
    # shape and accepts ``arch`` instead.
    entry.pop("target", None)

    return entry


def get_entries(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract and normalize entries from the matrix data.

    Reads from 'entries' array if present (release matrix canonical format),
    otherwise falls back to legacy 'matrix' array.
    """
    raw_entries: list[dict[str, Any]]
    if "entries" in data and data["entries"]:
        raw_entries = data["entries"]
    elif "matrix" in data:
        raw_entries = data["matrix"]
    else:
        return []

    return [normalize_entry(e) for e in raw_entries]


def resolve_tier(data: dict[str, Any], raw_tier: str) -> str:
    """Resolve a tier value through tier_mapping if present, then aliases."""
    mapping = data.get("tier_mapping", {})
    resolved = mapping.get(raw_tier, raw_tier)
    return TIER_ALIASES.get(resolved, resolved)


# ---------------------------------------------------------------------------
# Schema validation
# ---------------------------------------------------------------------------


def validate_schema(
    data: dict[str, Any], entries: list[dict[str, Any]] | None = None
) -> list[str]:
    """Validate matrix data against the schema.

    Uses jsonschema if available, otherwise performs basic structural checks.
    Returns a list of error messages (empty means valid).
    """
    if entries is None:
        try:
            entries = get_entries(data)
        except (KeyError, TypeError, ValueError) as exc:
            return [f"Invalid release matrix entry: {exc}"]

    schema_errors = _try_jsonschema_validation(data, entries)
    if schema_errors is not None:
        return schema_errors
    return _validate_basic_schema(data, entries)


def _try_jsonschema_validation(
    data: dict[str, Any], entries: list[dict[str, Any]]
) -> list[str] | None:
    """Validate with jsonschema when the optional dependency is available."""
    try:
        import jsonschema  # type: ignore[import-untyped]
    except ImportError:
        return None
    if not SCHEMA_PATH.exists():
        return None
    return _validate_against_jsonschema(data, entries, jsonschema)


def _validate_basic_schema(
    data: dict[str, Any], entries: list[dict[str, Any]]
) -> list[str]:
    """Run the structural fallback when jsonschema is unavailable."""
    errors: list[str] = []
    if "schema_version" not in data:
        errors.append("Missing required field: schema_version")

    if not entries:
        errors.append("No entries found (neither 'entries' nor 'matrix' array)")
        return errors

    for i, entry in enumerate(entries):
        errors.extend(_validate_basic_entry(i, entry))

    return errors


def _validate_basic_entry(index: int, entry: dict[str, Any]) -> list[str]:
    """Return fallback-schema errors for one normalized entry."""
    required_fields = {
        "nginx_version", "nginx_channel", "os", "libc", "arch",
        "artifact_type", "test_level", "support_tier",
        "release_blocking", "owner_workflow",
        "feature_manifest_digest", "abi_version",
    }
    missing = required_fields - set(entry.keys())
    if missing:
        return [f"Entry {index}: missing fields: {sorted(missing)}"]

    errors: list[str] = []
    valid_tiers = {"supported", "experimental", "best-effort", "unsupported"}
    valid_channels = {"stable", "mainline", "legacy"}
    tier = entry.get("support_tier", "")
    if tier not in valid_tiers:
        errors.append(
            f"Entry {index}: invalid support_tier '{tier}' "
            f"(expected one of {sorted(valid_tiers)})"
        )
    channel = entry.get("nginx_channel", "")
    if channel not in valid_channels:
        errors.append(
            f"Entry {index}: invalid nginx_channel '{channel}' "
            f"(expected one of {sorted(valid_channels)})"
        )
    blocking = entry.get("release_blocking")
    if blocking is not None and not isinstance(blocking, bool):
        errors.append(
            f"Entry {index}: release_blocking must be boolean, "
            f"got {type(blocking).__name__}"
        )
    digest = entry.get("feature_manifest_digest")
    if not isinstance(digest, str) or re.fullmatch(
        r"sha256:[0-9a-f]{64}", digest
    ) is None:
        errors.append(
            f"Entry {index}: feature_manifest_digest must be "
            f"'sha256:<64 lowercase hex>', got {digest!r}"
        )
    abi_version = entry.get("abi_version")
    if (
        not isinstance(abi_version, int)
        or isinstance(abi_version, bool)
        or abi_version <= 0
    ):
        errors.append(
            f"Entry {index}: abi_version must be a positive integer, "
            f"got {abi_version!r}"
        )
    return errors


def _validate_against_jsonschema(data, entries, jsonschema):
    """Validate matrix entries against the JSON schema file."""
    errors: list[str] = []
    schema_validated = validate_read_path(SCHEMA_PATH, purpose="release matrix schema")
    with open(schema_validated, encoding="utf-8") as f:
        schema = json.load(f)
    # Build an entries-format document from the one normalization pass owned by
    # the caller.  Re-normalizing here could produce a different failure or
    # repeat work for alias-heavy legacy matrices.
    validate_data = {
        "schema_version": data.get("schema_version", "1.0"),
        "entries": entries,
    }
    try:
        jsonschema.validate(validate_data, schema)
    except jsonschema.ValidationError as e:
        # Surface the failing row so a malformed entry is identifiable:
        # prefix the message with the row-level location when the error
        # path points into the entries/matrix array (Entry 0, Entry 1, ...).
        row_prefix = ""
        if len(e.path) >= 2 and isinstance(e.path[0], (int, str)):
            row_index = e.path[1] if isinstance(e.path[0], str) else e.path[0]
            row_prefix = f"Entry {row_index}: "
        errors.append(f"Schema validation: {row_prefix}{e.message}")
    return errors


# ---------------------------------------------------------------------------
# Marker parsing
# ---------------------------------------------------------------------------


class MarkerError(Exception):
    """Raised for malformed marker structure."""


def _handle_begin_marker(
    section_name: str,
    i: int,
    open_section: str | None,
    open_start: int,
    sections: dict[str, tuple[int, int, str]],
) -> tuple[str, int]:
    """Validate and register a BEGIN marker. Returns (section_name, line_index)."""
    if open_section is not None:
        raise MarkerError(
            f"Nested BEGIN marker for '{section_name}' at line {i + 1} "
            f"while '{open_section}' is still open "
            f"(started at line {open_start + 1})"
        )
    if section_name in sections:
        raise MarkerError(
            f"Duplicate section '{section_name}' at line {i + 1}"
        )
    return section_name, i


def _handle_end_marker(
    section_name: str,
    i: int,
    open_section: str | None,
    open_start: int,
    lines: list[str],
    sections: dict[str, tuple[int, int, str]],
) -> None:
    """Validate and close an END marker."""
    if open_section is None:
        raise MarkerError(
            f"END marker for '{section_name}' at line {i + 1} "
            f"without matching BEGIN"
        )
    if section_name != open_section:
        raise MarkerError(
            f"END marker for '{section_name}' at line {i + 1} "
            f"does not match open section '{open_section}' "
            f"(started at line {open_start + 1})"
        )
    inner_lines = lines[open_start + 1 : i]
    sections[section_name] = (open_start, i, "".join(inner_lines))


def parse_markers(content: str) -> dict[str, tuple[int, int, str]]:
    """Parse marker-delimited sections in file content.

    Returns a dict mapping section_name -> (start_line, end_line, existing_content)
    where start_line is the line index of BEGIN and end_line is the line index of
    END.

    Raises MarkerError on mismatched BEGIN/END or duplicate section names.
    """
    lines = content.splitlines(keepends=True)
    sections: dict[str, tuple[int, int, str]] = {}
    open_section: str | None = None
    open_start: int = -1

    for i, line in enumerate(lines):
        begin_m = BEGIN_RE.match(line)
        end_m = END_RE.match(line)

        if begin_m:
            open_section, open_start = _handle_begin_marker(
                begin_m.group(2), i, open_section, open_start, sections
            )
        elif end_m:
            _handle_end_marker(
                end_m.group(2), i, open_section, open_start, lines, sections
            )
            open_section = None

    if open_section is not None:
        raise MarkerError(
            f"Missing END marker for section '{open_section}' "
            f"(BEGIN at line {open_start + 1})"
        )

    return sections


def replace_section_content(
    content: str, section_name: str, new_content: str
) -> str:
    """Replace the content between BEGIN/END markers for a given section."""
    lines = content.splitlines(keepends=True)
    result: list[str] = []
    in_section = False
    replaced = False

    for line in lines:
        begin_m = BEGIN_RE.match(line)
        end_m = END_RE.match(line)

        if begin_m and begin_m.group(2) == section_name:
            result.append(line)
            if new_content and not new_content.endswith("\n"):
                result.append(new_content + "\n")
            elif new_content:
                result.append(new_content)
            in_section = True
            replaced = True
        elif end_m and end_m.group(2) == section_name:
            in_section = False
            result.append(line)
        elif not in_section:
            result.append(line)

    if not replaced:
        raise MarkerError(
            f"Section '{section_name}' not found in file content"
        )

    return "".join(result)


# ---------------------------------------------------------------------------
# Content generators
# ---------------------------------------------------------------------------


def _version_sort_key(version: str) -> tuple[int, ...]:
    """Convert version string to tuple for numeric sorting."""
    parts: list[int] = []
    for part in version.split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def _generate_support_matrix(
    entries: list[dict[str, Any]], data: dict[str, Any]
) -> str:
    """Generate the support matrix table (NGINX versions x platforms x tiers)."""
    additional = data.get("additional_artifacts", [])

    lines = [
        "",
        "| NGINX | Channel | OS | libc | Arch | Artifact | Tier | State | Blocking |",
        "|-------|---------|-----|------|------|----------|------|-------|----------|",
    ]

    sorted_entries = sorted(
        entries,
        key=lambda e: (
            _version_sort_key(e.get("nginx_version", "")),
            e.get("nginx_channel", ""),
            e.get("os", ""),
            e.get("arch", ""),
        ),
        reverse=True,
    )

    for entry in sorted_entries:
        tier = resolve_tier(data, entry.get("support_tier", ""))
        blocking = "Yes" if entry.get("release_blocking") else "No"
        lines.append(
            f"| {entry.get('nginx_version', '')} "
            f"| {entry.get('nginx_channel', '')} "
            f"| {entry.get('os', '')} "
            f"| {entry.get('libc', '')} "
            f"| {entry.get('arch', '')} "
            f"| {entry.get('artifact_type', '')} "
            f"| {tier} "
            f"| {entry.get('verification_state') or 'pending'} "
            f"| {blocking} |"
        )

    if additional:
        lines.extend([
            "",
            "**Additional Artifacts:**",
            "",
            "| Artifact | Channel | Tier | Blocking | Note |",
            "|----------|---------|------|----------|------|",
        ])
        for art in additional:
            tier = resolve_tier(data, art.get("support_tier", ""))
            blocking = "Yes" if art.get("release_blocking") else "No"
            channel = art.get("nginx_channel", "all")
            lines.append(
                f"| {art.get('artifact_type', '')} "
                f"| {channel} "
                f"| {tier} "
                f"| {blocking} "
                f"| {art.get('note', '')} |"
            )

    lines.append("")
    return "\n".join(lines)


def _generate_tier_legend(
    _entries: list[dict[str, Any]], _data: dict[str, Any]
) -> str:
    """Generate the tier legend section."""
    lines = [
        "",
        "| Tier | Definition |",
        "|------|------------|",
    ]
    lines.extend(
        f"| **{tier}** | {definition} |"
        for tier, definition in TIER_DEFINITIONS.items()
    )
    lines.append("")
    return "\n".join(lines)


def _generate_artifact_summary(
    entries: list[dict[str, Any]], data: dict[str, Any]
) -> str:
    """Generate artifact availability summary."""
    additional = data.get("additional_artifacts", [])

    # Group by artifact type
    artifacts: dict[str, dict[str, Any]] = {}
    for e in entries:
        atype = e.get("artifact_type", "unknown")
        if atype not in artifacts:
            artifacts[atype] = {"tiers": set(), "archs": set(), "count": 0}
        artifacts[atype]["tiers"].add(resolve_tier(data, e.get("support_tier", "")))
        artifacts[atype]["archs"].add(e.get("arch", "?"))
        artifacts[atype]["count"] += 1

    for art in additional:
        atype = art.get("artifact_type", "unknown")
        if atype not in artifacts:
            artifacts[atype] = {"tiers": set(), "archs": set(), "count": 0}
        artifacts[atype]["tiers"].add(resolve_tier(data, art.get("support_tier", "")))
        if "arch" in art:
            artifacts[atype]["archs"].add(art["arch"])
        artifacts[atype]["count"] += 1

    lines = [
        "",
        "| Artifact Type | Architectures | Tier(s) | Combinations |",
        "|---------------|---------------|---------|--------------|",
    ]

    for atype in sorted(artifacts.keys()):
        info = artifacts[atype]
        archs = ", ".join(sorted(info["archs"])) if info["archs"] else "various"
        tiers = ", ".join(sorted(info["tiers"]))
        lines.append(f"| {atype} | {archs} | {tiers} | {info['count']} |")

    lines.append("")
    return "\n".join(lines)


def _generate_platform_summary(
    entries: list[dict[str, Any]], data: dict[str, Any]
) -> str:
    """Generate platform support summary."""
    # Group by os/libc combination
    platforms: dict[str, dict[str, Any]] = {}
    for e in entries:
        key = f"{e.get('os', '?')}/{e.get('libc', '?')}"
        if key not in platforms:
            platforms[key] = {"archs": set(), "versions": set(), "tiers": set()}
        platforms[key]["archs"].add(e.get("arch", "?"))
        platforms[key]["versions"].add(e.get("nginx_version", "?"))
        platforms[key]["tiers"].add(resolve_tier(data, e.get("support_tier", "")))

    lines = [
        "",
        "| Platform | Architectures | NGINX Versions | Tier(s) |",
        "|----------|---------------|----------------|---------|",
    ]

    for platform in sorted(platforms.keys()):
        info = platforms[platform]
        archs = ", ".join(sorted(info["archs"]))
        versions = ", ".join(
            sorted(info["versions"], key=_version_sort_key, reverse=True)
        )
        tiers = ", ".join(sorted(info["tiers"]))
        lines.append(f"| {platform} | {archs} | {versions} | {tiers} |")

    lines.append("")
    return "\n".join(lines)


def _generate_compatibility_matrix(
    entries: list[dict[str, Any]], data: dict[str, Any]
) -> str:
    """Generate full compatibility details for docs/guides/PACKAGE_COMPATIBILITY.md.

    Includes all columns: NGINX version, channel, OS, libc, arch, artifact,
    required test level, tier, verification state, blocking flag, and owner workflow.
    """
    lines = [
        "",
        "## Platform Compatibility Matrix",
        "",
        "| NGINX Version | Channel | OS | libc | Arch | Artifact "
        + "| Required Test Level | Tier | State | Blocking | Workflow |",
        "|---------------|---------|-----|------|------|----------"
        + "|---------------------|------|-------|----------|----------|",
    ]

    sorted_entries = sorted(
        entries,
        key=lambda e: (
            _version_sort_key(e.get("nginx_version", "")),
            e.get("nginx_channel", ""),
            e.get("os", ""),
            e.get("arch", ""),
        ),
        reverse=True,
    )

    for entry in sorted_entries:
        tier = resolve_tier(data, entry.get("support_tier", ""))
        blocking = "Yes" if entry.get("release_blocking") else "No"
        lines.append(
            f"| {entry.get('nginx_version', '')} "
            f"| {entry.get('nginx_channel', '')} "
            f"| {entry.get('os', '')} "
            f"| {entry.get('libc', '')} "
            f"| {entry.get('arch', '')} "
            f"| {entry.get('artifact_type', '')} "
            f"| {entry.get('test_level', '')} "
            f"| {tier} "
            f"| {entry.get('verification_state') or 'pending'} "
            f"| {blocking} "
            f"| `{entry.get('owner_workflow', '')}` |"
        )

    lines.extend(("", "### Tier Definitions", ""))
    lines.extend(
        f"- **{tier_name}**: {definition}"
        for tier_name, definition in TIER_DEFINITIONS.items()
    )
    pending_state = (
        "- **pending**: The project has not recorded the required CI or "
        + "installation evidence for the current candidate. This state does "
        + "not count as verified. A supported pending row blocks release "
        + "until its evidence passes."
    )
    lines.extend(
        (
            "",
            "### Verification State",
            "",
            pending_state,
        )
    )
    lines.append("")

    return "\n".join(lines)


def _generate_installation_matrix(
    entries: list[dict[str, Any]], data: dict[str, Any]
) -> str:
    """Generate installation targets for docs/guides/INSTALLATION.md.

    Groups package targets by artifact type.
    """
    additional = data.get("additional_artifacts", [])

    # Group by artifact type
    artifacts: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        atype = entry.get("artifact_type", "unknown")
        artifacts.setdefault(atype, []).append(entry)

    note = (
        "These tables list targets from the release matrix. "
        + "Check the release assets for published packages."
    )
    lines = [
        "",
        "## Package Targets by Platform",
        "",
        note,
        "",
    ]

    for atype in sorted(artifacts.keys()):
        aentries = sorted(
            artifacts[atype],
            key=lambda e: (
                _version_sort_key(e.get("nginx_version", "")),
                e.get("os", ""),
                e.get("arch", ""),
            ),
            reverse=True,
        )
        lines.extend(
            (
                f"### {atype}",
                "",
                "| NGINX | Channel | OS | libc | Arch | Tier | State |",
                "|-------|---------|-----|------|------|------|-------|",
            )
        )
        for entry in aentries:
            tier = resolve_tier(data, entry.get("support_tier", ""))
            lines.append(
                f"| {entry.get('nginx_version', '')} "
                f"| {entry.get('nginx_channel', '')} "
                f"| {entry.get('os', '')} "
                f"| {entry.get('libc', '')} "
                f"| {entry.get('arch', '')} "
                f"| {tier} "
                f"| {entry.get('verification_state') or 'pending'} |"
            )
        lines.append("")

    if additional:
        lines.extend(("### Additional Distribution Channels", ""))
        for art in additional:
            tier = resolve_tier(data, art.get("support_tier", ""))
            lines.append(
                f"- **{art.get('artifact_type', '')}** ({tier}): "
                f"{art.get('note', '')}"
            )
        lines.append("")

    return "\n".join(lines)


def _count_tiers_and_blocking(
    entries: list[dict[str, Any]],
    additional: list[dict[str, Any]],
    data: dict[str, Any],
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Count entries per tier and collect release-blocking entries."""
    tier_counts: dict[str, int] = {}
    blocking_entries: list[dict[str, Any]] = []

    for entry in (*entries, *additional):
        tier = resolve_tier(data, entry.get("support_tier", ""))
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        if entry.get("release_blocking"):
            blocking_entries.append(entry)

    return tier_counts, blocking_entries


def _blocking_entry_desc(entry: dict[str, Any]) -> str:
    """Build a human-readable description for a blocking entry."""
    if "nginx_version" in entry:
        return (
            f"{entry.get('nginx_version', '')} "
            f"{entry.get('os', '')} "
            f"{entry.get('libc', '')} "
            f"{entry.get('arch', '')} "
            f"{entry.get('artifact_type', '')}"
        )
    return entry.get("note", entry.get("artifact_type", ""))


def _generate_status_matrix(
    entries: list[dict[str, Any]], data: dict[str, Any]
) -> str:
    """Generate tier summary and release-blocking entries for PROJECT_STATUS.md."""
    additional = data.get("additional_artifacts", [])
    tier_counts, blocking_entries = _count_tiers_and_blocking(
        entries, additional, data
    )

    lines = [
        "",
        "## Release Matrix Summary",
        "",
        "### Tier Distribution",
        "",
        "| Tier | Count |",
        "|------|-------|",
    ]
    for tier_name in ["supported", "experimental", "best-effort", "unsupported"]:
        count = tier_counts.get(tier_name, 0)
        if count > 0:
            lines.append(f"| {tier_name} | {count} |")
    lines.extend(("", "### Release-Blocking Entries", ""))
    if blocking_entries:
        lines.extend(("| Entry | Workflow |", "|-------|----------|"))
        for entry in blocking_entries:
            desc = _blocking_entry_desc(entry)
            lines.append(f"| {desc} | `{entry.get('owner_workflow', '')}` |")
    else:
        lines.append("No release-blocking entries defined.")
    lines.append("")

    return "\n".join(lines)


def _generate_distribution_matrix(
    entries: list[dict[str, Any]], data: dict[str, Any]
) -> str:
    """Generate package distribution channels for PACKAGE_DISTRIBUTION.md."""
    additional = data.get("additional_artifacts", [])

    # Group entries by workflow
    by_workflow: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        wf = entry.get("owner_workflow", "unknown")
        by_workflow.setdefault(wf, []).append(entry)

    lines = [
        "",
        "### Release Matrix Distribution Overview",
        "",
    ]

    if additional:
        lines.extend(
            (
                "### Package Types",
                "",
                "| Type | Channel | Tier | Blocking | Details |",
                "|------|---------|------|----------|---------|",
            )
        )
        for art in additional:
            tier = resolve_tier(data, art.get("support_tier", ""))
            blocking = "Yes" if art.get("release_blocking") else "No"
            channel = art.get("nginx_channel", "all")
            lines.append(
                f"| {art.get('artifact_type', '')} "
                f"| {channel} "
                f"| {tier} "
                f"| {blocking} "
                f"| {art.get('note', '')} |"
            )
        lines.append("")

    lines.extend(
        (
            "### Build Workflows",
            "",
            "| Workflow | Entries | Tiers |",
            "|----------|---------|-------|",
        )
    )
    for wf, wf_entries in sorted(by_workflow.items()):
        tiers = sorted(
            {resolve_tier(data, e.get("support_tier", "")) for e in wf_entries}
        )
        lines.append(f"| `{wf}` | {len(wf_entries)} | {', '.join(tiers)} |")
    lines.append("")

    return "\n".join(lines)


def _resolve_section_doc_path(rel_path: str) -> Path:
    """Resolve a registered documentation target path."""
    if rel_path not in SECTION_REGISTRY:
        raise ValueError(
            f"Refusing unregistered release matrix documentation target: "
            f"{rel_path}"
        )
    file_path = ROOT / rel_path
    validated = validate_write_path_within_root(
        file_path, ROOT, purpose="release matrix doc"
    )
    return validated


# Section name -> generator function mapping
SECTION_GENERATORS: dict[
    str,
    Any,
] = {
    "support-matrix": _generate_support_matrix,
    "tier-legend": _generate_tier_legend,
    "artifact-summary": _generate_artifact_summary,
    "platform-summary": _generate_platform_summary,
    "compatibility-matrix": _generate_compatibility_matrix,
    "installation-matrix": _generate_installation_matrix,
    "status-matrix": _generate_status_matrix,
    "distribution-matrix": _generate_distribution_matrix,
}


def generate_section(
    section_name: str, entries: list[dict[str, Any]], data: dict[str, Any]
) -> str:
    """Generate content for a named section."""
    generator = SECTION_GENERATORS.get(section_name)
    if generator is None:
        raise ValueError(f"No generator for section '{section_name}'")
    return generator(entries, data)


# ---------------------------------------------------------------------------
# Release notes
# ---------------------------------------------------------------------------


def generate_release_notes(
    data: dict[str, Any],
    entries: list[dict[str, Any]],
    previous_data: dict[str, Any] | None = None,
) -> str:
    """Generate release notes markdown from the matrix.

    Includes:
      1. Supported NGINX versions with channels
      2. Artifact availability table (type x tier x platforms)
      3. Platform/architecture coverage summary
      4. Tier summary with counts
      5. Changes from previous (if previous_data provided)
    """
    lines = _rn_header()
    _rn_append_versions(lines, entries)
    _rn_append_artifact_table(lines, data, entries)
    _rn_append_coverage_summary(lines, data, entries)

    # --- Section 4: Changes from previous ---
    if previous_data is not None:
        try:
            changes = _rn_generate_changes(data, entries, previous_data)
        except (KeyError, TypeError, ValueError) as exc:
            raise SystemExit(
                "ERROR: the previous release data does not carry the fields the "
                f"change summary reads: {exc}"
            ) from exc
        lines.extend(changes)

    return "\n".join(lines)


def _rn_header() -> list[str]:
    """Return the static header lines for release notes."""
    return [
        "## Platform Support Matrix",
        "",
        "### Supported NGINX Versions",
        "",
    ]


def _rn_append_versions(lines: list[str], entries: list[dict[str, Any]]) -> None:
    """Append the supported NGINX versions list."""
    versions = sorted(
        {e.get("nginx_version", "") for e in entries if e.get("nginx_version")},
        key=_version_sort_key,
        reverse=True,
    )
    for v in versions:
        channel = next(
            (e.get("nginx_channel", "?") for e in entries if e.get("nginx_version") == v),
            "?",
        )
        lines.append(f"- {v} ({channel})")
    lines.extend(
        (
            "",
            "### Artifacts",
            "",
            "| Type | Tier | Platforms |",
            "|------|------|-----------|",
        )
    )


def _rn_append_artifact_table(
    lines: list[str],
    data: dict[str, Any],
    entries: list[dict[str, Any]],
) -> None:
    """Append the artifact availability table."""
    additional = data.get("additional_artifacts", [])
    artifact_rows = _rn_build_artifact_rows(data, entries, additional)
    lines.extend(
        f"| {row['type']} | {row['tier']} | {row['platforms']} |"
        for row in artifact_rows
    )
    lines.extend(("", "### Coverage Summary", ""))


def _rn_append_coverage_summary(
    lines: list[str],
    data: dict[str, Any],
    entries: list[dict[str, Any]],
) -> None:
    """Append the tier coverage summary."""
    additional = data.get("additional_artifacts", [])
    tier_counts: dict[str, int] = {}
    for entry in entries:
        tier = resolve_tier(data, entry.get("support_tier", ""))
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
    for art in additional:
        tier = resolve_tier(data, art.get("support_tier", ""))
        tier_counts[tier] = tier_counts.get(tier, 0) + 1

    tier_descriptions = {
        "supported": "release blocking",
        "experimental": "non-blocking",
        "best-effort": "",
    }
    for tier in ("supported", "experimental", "best-effort"):
        count = tier_counts.get(tier, 0)
        desc = tier_descriptions.get(tier, "")
        if count > 0:
            if desc:
                lines.append(f"- **{tier}**: {count} entries ({desc})")
            else:
                lines.append(f"- **{tier}**: {count} entries")
    lines.append("")


def _rn_normalize_arch(arch: str) -> str:
    """Normalize architecture names for release notes display."""
    mapping = {"x86_64": "amd64", "aarch64": "arm64"}
    return mapping.get(arch, arch)


def _rn_display_artifact(artifact: str) -> str:
    """Map artifact_type to human-friendly display name."""
    mapping = {
        "dynamic-module": "Dynamic module (binary)",
        "deb-package": "DEB package",
        "rpm-package": "RPM package",
        "docker-image": "Docker image",
        "homebrew-formula": "Homebrew formula",
        "source": "Source",
    }
    return mapping.get(artifact, artifact)


def _rn_build_artifact_rows(
    data: dict[str, Any],
    entries: list[dict[str, Any]],
    additional: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Build artifact table rows grouped by type and tier."""
    rows: list[dict[str, str]] = []

    # Group matrix entries by (artifact_type, tier) -> set of platform strings
    type_tier_platforms: dict[tuple[str, str], set[str]] = {}
    for entry in entries:
        artifact = entry.get("artifact_type", "unknown")
        tier = resolve_tier(data, entry.get("support_tier", "unknown"))
        os_name = entry.get("os", "unknown")
        libc = entry.get("libc", "")
        arch = _rn_normalize_arch(entry.get("arch", ""))
        platform_str = f"{os_name} {libc} {arch}"
        key = (artifact, tier)
        type_tier_platforms.setdefault(key, set()).add(platform_str)

    for (artifact, tier), platforms in sorted(type_tier_platforms.items()):
        display_type = _rn_display_artifact(artifact)
        platform_summary = _rn_summarize_platforms(platforms)
        rows.append({"type": display_type, "tier": tier, "platforms": platform_summary})

    # Additional artifacts (docker, deb, rpm, homebrew, source)
    for item in additional:
        artifact = item.get("artifact_type", "unknown")
        tier = resolve_tier(data, item.get("support_tier", "unknown"))
        display_type = _rn_display_artifact(artifact)
        note = item.get("note", "")
        os_name = item.get("os", "")
        platform_summary = note or (os_name or "any")
        rows.append({"type": display_type, "tier": tier, "platforms": platform_summary})

    return rows


def _rn_summarize_platforms(platforms: set[str]) -> str:
    """Collapse a set of platform strings into a compact summary.

    Groups by os+libc and collects unique architectures.
    """
    groups: dict[str, set[str]] = {}
    for p in platforms:
        parts = p.split()
        if len(parts) >= 3:
            os_libc = f"{parts[0]} {parts[1]}"
            arch = parts[2]
        elif len(parts) == 2:
            os_libc = parts[0]
            arch = parts[1]
        else:
            os_libc = p
            arch = ""
        groups.setdefault(os_libc, set())
        if arch:
            groups[os_libc].add(arch)

    summaries = []
    for os_libc, arches in sorted(groups.items()):
        if arches:
            arch_str = "/".join(sorted(arches))
            summaries.append(f"{os_libc} {arch_str}")
        else:
            summaries.append(os_libc)
    return ", ".join(summaries)


def _rn_entry_key(entry: dict[str, Any]) -> tuple[str, ...]:
    """Build a unique key for a matrix entry."""
    version = entry.get("nginx_version") or entry.get("nginx", "")
    os_name = entry.get("os", "")
    libc = entry.get("libc", "")
    arch = _rn_normalize_arch(entry.get("arch", ""))
    artifact = entry.get("artifact_type", "")
    return (version, os_name, libc, arch, artifact)


def _rn_generate_changes(
    data: dict[str, Any],
    current_entries: list[dict[str, Any]],
    previous_data: dict[str, Any],
) -> list[str]:
    """Generate a 'Changes from Previous' section comparing two matrices."""
    lines: list[str] = ["### Changes from Previous", ""]
    prev_entries = get_entries(previous_data)

    added_versions, removed_versions, added_keys, removed_keys = (
        _rn_compute_version_and_platform_diffs(current_entries, prev_entries)
    )

    tier_changes = _rn_detect_tier_changes(data, current_entries, prev_entries, previous_data=previous_data)

    _rn_append_change_sections(
        lines, added_versions, removed_versions, added_keys, removed_keys, tier_changes
    )
    return lines


def _rn_compute_version_and_platform_diffs(
    current_entries: list[dict[str, Any]],
    prev_entries: list[dict[str, Any]],
) -> tuple[list[str], list[str], set, set]:
    """Compute added/removed versions and platform-level keys."""
    cur_versions = {
        e.get("nginx_version", "")
        for e in current_entries
        if e.get("nginx_version")
    }
    prev_versions = {
        e.get("nginx_version", "")
        for e in prev_entries
        if e.get("nginx_version")
    }

    added_versions = sorted(
        cur_versions - prev_versions,
        key=_version_sort_key,
        reverse=True,
    )
    removed_versions = sorted(
        prev_versions - cur_versions,
        key=_version_sort_key,
        reverse=True,
    )

    cur_keys = {_rn_entry_key(e) for e in current_entries}
    prev_keys = {_rn_entry_key(e) for e in prev_entries}
    added_keys = cur_keys - prev_keys
    removed_keys = prev_keys - cur_keys

    return added_versions, removed_versions, added_keys, removed_keys


def _rn_append_change_sections(
    lines: list[str],
    added_versions: list[str],
    removed_versions: list[str],
    added_keys: set,
    removed_keys: set,
    tier_changes: list[str],
) -> None:
    """Append all change sections to *lines*."""
    if added_versions:
        _rn_append_change_bullets(lines, "**Added versions:**", added_versions)
    if removed_versions:
        _rn_append_change_bullets(lines, "**Removed versions:**", removed_versions)

    # Platform-level adds/removes (excluding version-level changes)
    platform_added = [k for k in added_keys if k[0] not in added_versions]
    platform_removed = [k for k in removed_keys if k[0] not in removed_versions]

    if platform_added:
        lines.extend((f"**Added platforms:** {len(platform_added)} new entries", ""))
    if platform_removed:
        lines.extend(
            (
                f"**Removed platforms:** {len(platform_removed)} entries removed",
                "",
            )
        )
    if tier_changes:
        _rn_append_change_bullets(lines, "**Tier changes:**", tier_changes)
    if not (added_versions or removed_versions or platform_added
            or platform_removed or tier_changes):
        lines.extend(("No changes detected.", ""))


def _rn_append_change_bullets(
    lines: list[str],
    heading: str,
    items: list[str],
) -> None:
    lines.append(heading)
    lines.extend(f"- {item}" for item in items)
    lines.append("")


def _rn_detect_tier_changes(
    data: dict[str, Any],
    current_entries: list[dict[str, Any]],
    previous_entries: list[dict[str, Any]],
    previous_data: dict[str, Any] | None = None,
) -> list[str]:
    """Detect tier changes for entries present in both matrices."""
    changes: list[str] = []
    prev_resolve_data = previous_data if previous_data is not None else data
    prev_map: dict[tuple[str, ...], str] = {}
    for entry in previous_entries:
        key = _rn_entry_key(entry)
        prev_map[key] = resolve_tier(prev_resolve_data, entry.get("support_tier", "unknown"))

    for entry in current_entries:
        key = _rn_entry_key(entry)
        if key in prev_map:
            cur_tier = resolve_tier(data, entry.get("support_tier", "unknown"))
            prev_tier = prev_map[key]
            if cur_tier != prev_tier:
                desc = (
                    f"{key[0]} {key[1]} {key[2]} {key[3]} {key[4]}: "
                    f"{prev_tier} \u2192 {cur_tier}"
                )
                changes.append(desc)
    return changes


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------


def _missing_expected_sections(rel_path: str, sections: set) -> list:
    """Return registry sections expected for ``rel_path`` that are absent.

    A partial render that silently drops a section is a failure, not a
    warning (missing-section regression guard).
    """
    return [
        f"{rel_path}: missing expected section '{name}'"
        for name in SECTION_REGISTRY.get(rel_path, [])
        if name not in sections
    ]


def check_file(
    rel_path: str,
    entries: list[dict[str, Any]],
    data: dict[str, Any],
    _verbose: bool = False,  # noqa: ARG001 — kept for API symmetry with write_file
) -> list[str]:
    """Check a single file for marker consistency.

    Returns list of errors. Missing files and missing markers are failures,
    because a checked section without a source document cannot be verified.
    """
    errors: list[str] = []
    try:
        file_path = _resolve_section_doc_path(rel_path)
    except ValueError as e:
        errors.append(str(e))
        return errors

    if not file_path.exists():
        errors.append(f"{rel_path}: target file not found")
        return errors

    content = file_path.read_text(encoding="utf-8")

    try:
        sections = parse_markers(content)
    except MarkerError as e:
        errors.append(f"{rel_path}: {e}")
        return errors

    if not sections:
        errors.append(f"{rel_path}: no release-matrix markers")
        return errors

    # Every section the registry expects for this file must be present;
    # a partial render that silently drops a section is a failure, not a
    # warning (missing-section regression guard).
    errors.extend(_missing_expected_sections(rel_path, sections))

    # Warn about unknown sections
    for section_name in sections:
        if section_name not in KNOWN_SECTIONS:
            print(
                f"WARNING: {rel_path}: unknown section '{section_name}'",
                file=sys.stderr,
            )

    # Check expected sections (missing ones are already reported as errors
    # by _missing_expected_sections above).
    expected_sections = SECTION_REGISTRY.get(rel_path, [])
    for section_name in expected_sections:
        if section_name not in sections:
            continue

        _, _, existing = sections[section_name]
        expected = generate_section(section_name, entries, data)

        if existing.rstrip("\n") != expected.rstrip("\n"):
            # Show unified diff for mismatch
            diff = difflib.unified_diff(
                expected.splitlines(keepends=True),
                existing.splitlines(keepends=True),
                fromfile="expected",
                tofile="actual",
            )
            mismatch_msg = (
                f"MISMATCH: {rel_path} section '{section_name}'"
            )
            if diff_text := "".join(diff):
                mismatch_msg += f"\n{diff_text}"
            errors.append(mismatch_msg)

    return errors


def write_file(
    rel_path: str,
    entries: list[dict[str, Any]],
    data: dict[str, Any],
    verbose: bool = False,
) -> list[str]:
    """Write generated content into marker sections of a file.

    Returns list of errors encountered.
    """
    errors: list[str] = []
    try:
        file_path = _resolve_section_doc_path(rel_path)
    except ValueError as e:
        errors.append(str(e))
        return errors

    if not file_path.exists():
        errors.append(f"{rel_path}: file does not exist (cannot write)")
        return errors

    content = file_path.read_text(encoding="utf-8")

    try:
        sections = parse_markers(content)
    except MarkerError as e:
        errors.append(f"{rel_path}: {e}")
        return errors

    # Warn about unknown sections
    for section_name in sections:
        if section_name not in KNOWN_SECTIONS and verbose:
            print(
                f"  WARNING: {rel_path}: unknown section '{section_name}'",
                file=sys.stderr,
            )

    expected_sections = SECTION_REGISTRY.get(rel_path, [])
    for section_name in expected_sections:
        if section_name not in sections:
            errors.append(
                f"{rel_path}: expected section '{section_name}' not found "
                f"(add markers to the file)"
            )
            continue

        new_content = generate_section(section_name, entries, data)
        try:
            content = replace_section_content(content, section_name, new_content)
        except MarkerError as e:
            errors.append(f"{rel_path}: {e}")
            return errors

    validated_path = validate_write_path_within_root(
        file_path,
        ROOT,
        purpose="release matrix doc write target",
    )
    with open(validated_path, "w", encoding="utf-8") as f:
        f.write(content)
    if verbose:
        print(f"  Updated: {rel_path}", file=sys.stderr)

    return errors


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_arg_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Generate/validate documentation sections from release-matrix.json.",
        epilog="Part of release matrix source of truth.",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--check",
        action="store_true",
        help="Validate generated sections match matrix (exit 1 on mismatch).",
    )
    group.add_argument(
        "--write",
        action="store_true",
        help="Write generated sections into target docs.",
    )
    group.add_argument(
        "--release-notes",
        action="store_true",
        help="Print release notes summary to stdout.",
    )
    parser.add_argument(
        "--matrix",
        type=Path,
        default=MATRIX_PATH,
        help="Path to release-matrix.json (default: tools/release-matrix.json).",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Verbose output.",
    )
    parser.add_argument(
        "--previous",
        type=Path,
        default=None,
        help="Path to a previous release-matrix.json for change comparison (--release-notes only).",
    )
    return parser


def _handle_release_notes(
    matrix_data: dict[str, Any],
    entries: list[dict[str, Any]],
    previous_path: Path | None,
) -> int:
    """Handle --release-notes mode. Returns exit code."""
    previous_data = None
    if previous_path:
        try:
            validated_prev = validate_read_path(
                previous_path, purpose="previous release matrix"
            )
        except (OSError, ValueError) as e:
            print(
                f"ERROR: Previous matrix not found: {e}",
                file=sys.stderr,
            )
            return 1
        try:
            previous_data = load_matrix(validated_prev)
        except (OSError, ValueError) as e:
            print(
                f"ERROR: Failed to load previous matrix: {e}",
                file=sys.stderr,
            )
            return 1
    print(generate_release_notes(matrix_data, entries, previous_data))
    return 0


def _handle_check_or_write(
    matrix_data: dict[str, Any],
    entries: list[dict[str, Any]],
    *,
    check: bool,
    verbose: bool,
) -> int:
    """Handle --check or --write mode. Returns exit code."""
    all_errors: list[str] = []

    for rel_path in SECTION_REGISTRY:
        if check:
            errors = check_file(rel_path, entries, matrix_data, _verbose=verbose)
        else:
            errors = write_file(rel_path, entries, matrix_data, verbose=verbose)
        all_errors.extend(errors)

    if all_errors:
        mode_label = "CHECK" if check else "WRITE"
        print(
            f"{mode_label} FAILED ({len(all_errors)} error(s)):",
            file=sys.stderr,
        )
        for err in all_errors:
            print(f"  - {err}", file=sys.stderr)
        if check:
            print(
                (
                    "\nRun 'python3 tools/render_release_matrix_docs.py "
                    + "--write' to update."
                ),
                file=sys.stderr,
            )
        return 1

    if check:
        print("CHECK PASSED: all sections consistent with matrix.", file=sys.stderr)
    else:
        print("WRITE COMPLETE: all sections updated.", file=sys.stderr)
    return 0


def main() -> int:
    """Main entry point."""
    args = _build_arg_parser().parse_args()

    # Load matrix
    try:
        matrix_path = validate_read_path(
            args.matrix, purpose="release matrix"
        )
        matrix_data = load_matrix(matrix_path)
    except (OSError, ValueError) as e:
        print(f"ERROR: Failed to load matrix: {e}", file=sys.stderr)
        return 2

    # Get normalized entries. Invalid alias/shape data is a schema failure,
    # not an uncaught traceback from the renderer.
    try:
        entries = get_entries(matrix_data)
    except (KeyError, TypeError, ValueError) as exc:
        print(f"ERROR: Invalid release matrix entry: {exc}", file=sys.stderr)
        return 2
    if not entries:
        print("WARNING: No entries found in release matrix.", file=sys.stderr)

    if schema_errors := validate_schema(matrix_data, entries):
        print("Schema validation failed:", file=sys.stderr)
        for err in schema_errors:
            print(f"  - {err}", file=sys.stderr)
        return 2

    # Dispatch mode
    if args.release_notes:
        return _handle_release_notes(matrix_data, entries, args.previous)

    return _handle_check_or_write(
        matrix_data, entries, check=args.check, verbose=args.verbose
    )


if __name__ == "__main__":
    sys.exit(main())

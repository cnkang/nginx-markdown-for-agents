# Guides Documentation

This directory contains the canonical operational guides for building, installing, configuring, deploying, and running the project.

Use these documents when you need decisions and procedures you can act on directly in an environment.

## Recommended Reading Order

1. [PACKAGE_INSTALLATION.md](PACKAGE_INSTALLATION.md) — canonical Linux path for an existing NGINX. It covers package selection, signature verification, installation, module loading, enablement, verification, tuning, upgrade, rollback, and uninstall.
2. [INSTALLATION.md](INSTALLATION.md) — source builds, Docker, automated installer setup, Homebrew, and other environments.
3. [DEPLOYMENT_EXAMPLES.md](DEPLOYMENT_EXAMPLES.md) — working configuration patterns and CDN or shared-cache guidance.
4. [CONFIGURATION.md](CONFIGURATION.md) — directive reference, defaults, and configuration behavior.
5. [PERFORMANCE_TUNING.md](PERFORMANCE_TUNING.md) — tuning order and bounded settings.
6. [OPERATIONS.md](OPERATIONS.md) — monitoring, troubleshooting, and runtime runbooks.
7. [ROLLOUT_COOKBOOK.md](ROLLOUT_COOKBOOK.md) — controlled enablement and staged rollout.
8. [BUILD_INSTRUCTIONS.md](BUILD_INSTRUCTIONS.md) — source builds and local verification.
9. [RELEASE-QUALIFICATION-REUSE.md](RELEASE-QUALIFICATION-REUSE.md) — same-SHA release preflight.

## Guide Index

| Guide | What it covers |
|-------|----------------|
| [INSTALLATION.md](INSTALLATION.md) | Every installation method outside the Linux package path: source builds, Docker, installer, Homebrew |
| [PACKAGE_INSTALLATION.md](PACKAGE_INSTALLATION.md) | Canonical Linux path for signed DEB, RPM, and Ubuntu-native packages |
| [PACKAGE_DISTRIBUTION.md](PACKAGE_DISTRIBUTION.md) | Release and packaging-maintainer distribution contract |
| [PACKAGE_COMPATIBILITY.md](PACKAGE_COMPATIBILITY.md) | Package and platform compatibility matrix and ABI model |
| [COMPATIBILITY-SUPPORT-POLICY.md](COMPATIBILITY-SUPPORT-POLICY.md) | Support tiers, evidence, and promotion rules |
| [UBUNTU-LTS-NGINX-COMPATIBILITY.md](UBUNTU-LTS-NGINX-COMPATIBILITY.md) | Ubuntu 24.04 and 26.04 native NGINX packages |
| [DEPLOYMENT_EXAMPLES.md](DEPLOYMENT_EXAMPLES.md) | Configuration patterns, verification, and CDN or shared-cache deployment |
| [CONFIGURATION.md](CONFIGURATION.md) | Active directive reference, defaults, and configuration behavior |
| [PERFORMANCE_TUNING.md](PERFORMANCE_TUNING.md) | Tuning order, presets, and pressure monitoring |
| [OPERATIONS.md](OPERATIONS.md) | Monitoring, metrics, troubleshooting, and runtime runbooks |
| [OPERATIONAL_ROLLBACK.md](OPERATIONAL_ROLLBACK.md) | Runtime mitigation: disable or narrow conversion without a binary replacement |
| [ROLLOUT_COOKBOOK.md](ROLLOUT_COOKBOOK.md) | Controlled enablement and staged rollout |
| [BUILD_INSTRUCTIONS.md](BUILD_INSTRUCTIONS.md) | Source builds, development workflows, and local verification |
| [KUBERNETES_DEPLOYMENT.md](KUBERNETES_DEPLOYMENT.md) | Kubernetes and Ingress Controller deployment |
| [doctor.md](doctor.md) | nginx-markdown-doctor diagnostics tool |
| [prometheus-metrics.md](prometheus-metrics.md) | Prometheus metrics contract |
| [GPG_KEY_MANAGEMENT.md](GPG_KEY_MANAGEMENT.md) | Release signing key management |
| [HOMEBREW_TAP_RELEASE.md](HOMEBREW_TAP_RELEASE.md) | Homebrew tap publication and post-release verification |
| [streaming-troubleshooting.md](streaming-troubleshooting.md) | Streaming-specific troubleshooting |
| [RELEASE-QUALIFICATION-REUSE.md](RELEASE-QUALIFICATION-REUSE.md) | Same-SHA release preflight, qualification reuse, and fallback behavior |
| [UPGRADE-TO-0.9.5.md](UPGRADE-TO-0.9.5.md) | Current stable upgrade sequence |
| [VERSION_ROLLBACK-0.9.5.md](VERSION_ROLLBACK-0.9.5.md) | Current stable rollback sequence |
| [UPGRADE-TO-1.0.0-rc.3.md](UPGRADE-TO-1.0.0-rc.3.md) | Current prerelease upgrade sequence |
| [VERSION_ROLLBACK-1.0.0-rc.3.md](VERSION_ROLLBACK-1.0.0-rc.3.md) | Current prerelease rollback sequence |
| [MIGRATION-0.9.2.md](MIGRATION-0.9.2.md) | Last breaking configuration migration (0.9.1 to 0.9.2) |
| [MIGRATION-0.9.5.md](MIGRATION-0.9.5.md) | Current stable migration (no configuration change) |
| [MIGRATION-1.0.0-rc.3.md](MIGRATION-1.0.0-rc.3.md) | Current prerelease migration |
| [0.9.5-breaking-changes.md](0.9.5-breaking-changes.md) | Current stable breaking-change summary |
| [1.0.0-rc.3-breaking-changes.md](1.0.0-rc.3-breaking-changes.md) | Current prerelease breaking-change summary |

An upgrade from before 0.9.2 that crosses 0.9.2 must also complete
[MIGRATION-0.9.2.md](MIGRATION-0.9.2.md), even when the target is 0.9.5 or
1.0.0-rc.3.

## Historical Version Guides

These guides stay for traceability. They are not current guidance, and each
page carries a historical banner.

- Upgrade guides: [0.9.2](UPGRADE-TO-0.9.2.md), [0.9.3](UPGRADE-TO-0.9.3.md), [0.9.4](UPGRADE-TO-0.9.4.md), [rc.1](UPGRADE-TO-1.0.0-rc.1.md), [rc.2](UPGRADE-TO-1.0.0-rc.2.md).
- Rollback guides: [0.9.2 rollback](VERSION_ROLLBACK-0.9.2.md), [0.9.3 rollback](VERSION_ROLLBACK-0.9.3.md), [0.9.4 rollback](VERSION_ROLLBACK-0.9.4.md), [rc.1 rollback](VERSION_ROLLBACK-1.0.0-rc.1.md), [rc.2 rollback](VERSION_ROLLBACK-1.0.0-rc.2.md).
- Migrations: [0.8](MIGRATION-0.8.md), [0.9.0](MIGRATION-0.9.0.md), [0.9.1](MIGRATION-0.9.1.md), [0.9.3](MIGRATION-0.9.3.md), [0.9.4](MIGRATION-0.9.4.md), [rc.1](MIGRATION-1.0.0-rc.1.md), [rc.2](MIGRATION-1.0.0-rc.2.md).
- Breaking-change records: [0.9.2](0.9.2-breaking-changes.md), [0.9.3](0.9.3-breaking-changes.md), [0.9.4](0.9.4-breaking-changes.md), [rc.1](1.0.0-rc.1-breaking-changes.md), [rc.2](1.0.0-rc.2-breaking-changes.md).
- Other retired guidance: [DYNAMIC_CONFIG.md](DYNAMIC_CONFIG.md) (dynamic configuration removed in 0.9.2) and [performance-rollout-091.md](performance-rollout-091.md) (0.9.1 rollout).

## Scope

Use these guides for maintained how-to documentation. For deeper implementation detail, use [../features/README.md](../features/README.md). For test references, use [../testing/README.md](../testing/README.md). For the repo-owned harness, use [../harness/README.md](../harness/README.md).

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0.0-rc.3 | 2026-12-19 | Hermes | Pointed current stable migration links to 0.9.5 and noted that 0.9.2 migrations still apply when crossing 0.9.2. |
| 1.0.0-rc.3 | 2026-12-18 | Hermes | Made the Linux package path primary, marked older versioned guides historical, and refreshed the guide index |
| 0.9.2 | 2026-08-29 | Hermes | Retained INSTALL.md as the legacy-link and package-layout compatibility stub (INSTALLATION.md remains canonical); moved HARNESS_MAINTENANCE to ../harness/; added rollback/upgrade/migration/rollout index rows |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Added update tracking section |

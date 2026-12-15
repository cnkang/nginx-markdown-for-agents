# Security Policy

## Supported Versions

This project is currently maintained on the `0.9.x` line.

| Version | Supported |
|---------|-----------|
| `0.9.x` | Yes |
| `0.8.x` | No |
| `0.7.x` | No |
| `0.6.x` | No |
| `0.5.x` | No |
| `0.4.x` | No |
| `0.3.x` | No |
| `0.2.x` | No |
| `0.1.x` | No |
| `< 0.1.0` | No |

Security fixes are normally released on the latest supported line only.

The `0.9.x` stable line ships BLAKE3 1.8.7. On x86_64, the 1.8.7 AVX2 and
AVX-512 assembly can read a few bytes past the end of the final input block.
The default `markdown_cache_validation ims_only` mode and the `off` mode never
hash the converted Markdown body. The non-default `full` mode reaches that
code. No CVE, data exposure, or reproduced crash is known. The 1.0 line ships
BLAKE3 1.8.9 with the upstream fix.

## Reporting a Vulnerability

Do **not** open a public GitHub issue for a suspected security vulnerability.

Please use one of these private channels instead:

- GitHub Security Advisories for this repository
- A private report shared directly with the maintainers, if a maintainer-provided secure channel is available

When reporting, include:

- affected version or commit
- deployment context (`NGINX` version, platform, module configuration)
- reproduction steps or a minimal proof of concept
- impact assessment
- whether the issue is already publicly known

Response times are best effort for this maintainer-run project and can be slower during holidays or periods of limited availability.

We will try to:

- acknowledge the report within 14 calendar days
- complete initial triage within 45 calendar days when enough detail is available
- coordinate disclosure and release timing with the reporter

## Scope

This policy covers vulnerabilities in the code and release artifacts shipped by this repository, including:

- the NGINX C module in `components/nginx-module/`
- the Rust converter and FFI boundary in `components/rust-converter/`
- installation and release tooling in `tools/`
- official container and NGINX examples when used as documented

Examples of in-scope issues:

- memory safety issues, unsafe FFI misuse, or crashes triggered by crafted input
- bypasses of sanitization intended to block script execution, dangerous URLs, XXE-style behavior, or SSRF-style fetch behavior
- authentication or cache-policy flaws that can expose protected content
- denial-of-service conditions that bypass documented resource limits or timeout protections
- supply-chain issues in shipped dependencies or release workflows with a realistic impact on users

Examples that are usually out of scope unless they demonstrate a concrete vulnerability in this project:

- missing TLS, WAF, CSP, or security headers in a user's own deployment
- unsafe local NGINX configuration unrelated to this module
- bugs in unsupported versions
- markdown quality issues, parsing inaccuracies, or content-loss bugs without security impact
- self-XSS or browser-only behavior that does not survive the module's Markdown conversion path

## Disclosure and Fixes

Please give maintainers reasonable time to investigate and ship a fix before public disclosure.

When the team confirms a report:

- the team fixes critical issues in a patch release when feasible
- lower-severity fixes can wait for the next planned release
- release notes and `CHANGELOG.md` must document the fix and can include CVE references when appropriate

## Operational Expectations

This project processes **untrusted upstream HTML**. Operators must treat it as a security-sensitive component in the request path.

Recommended operator practices:

- run supported versions of NGINX and Rust toolchains
- keep resource limits and timeouts enabled
- review authenticated-request and cache settings carefully
- keep metrics and diagnostics on loopback, and restrict any management relay
- treat metrics as instance-wide shared counters when setting alerts or dashboards
- apply normal least-privilege controls to NGINX workers and deployment environments

## Continuous Security Validation

The repository includes `cargo-fuzz` targets for parser, FFI, and security-validator paths under `components/rust-converter/fuzz/`.

Local smoke example:

```bash
make test-rust-fuzz-smoke
```

Nightly GitHub Actions coverage lives in `.github/workflows/nightly-fuzz.yml`.

## Related Documentation

- implementation threat model and defenses: `docs/features/SECURITY_MODEL.md`
- configuration guidance: `docs/guides/CONFIGURATION.md`
- operations and monitoring guidance: `docs/guides/OPERATIONS.md`

## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-10-03 | Codex | Align documentation with current implementation and release publication state |
| 0.9.2 | 2026-08-08 | Kang | STE-inspired writing-style cleanup (passive voice) |
| 0.9.1 | 2026-07-19 | Kang | Update supported version line to 0.9.x |
| 0.8.3 | 2026-06-26 | Kang | No changes; version alignment with 0.8.3 release |
| 0.8.0 | 2026-06-16 | Kang | Update supported version line to 0.8.x |
| 0.7.0 | 2026-05-25 | Kang | Update supported version line to 0.7.x |
| 0.6.3 | 2026-05-14 | Kang | Update supported version line to 0.6.x |
| 0.5.0 | 2026-04-21 | docs-standardization | Added update tracking section |

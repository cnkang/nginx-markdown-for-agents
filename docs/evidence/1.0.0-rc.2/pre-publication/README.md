# Pre-publication qualification evidence: v1.0.0-rc.2

This directory holds qualification records produced before the RC.2 tag
exists. They are not an observation record, and they do not start the public
observation clock.

The subject of the present records is the published v1.0.0-rc.1 artifact set at
commit `3c1238516cb18f5f94544e9b56c6c85f3f6f5d5f`. RC.1 artifacts were the only
real candidate artifacts available, so the release gates ran against them. A
record produced from the final RC.2 artifacts supersedes this one at the RC.2
freeze.

| File | Holds |
|------|-------|
| `sbom-gate-rehearsal.json` | The SBOM index binding for six RC.1 assets, per-artifact package counts, the negative cases that were blocked, and finding `SBOM-INV-01` |
| `sboms/sbom-index.json` | Historical binding index from the first rehearsal. It does not carry `production_rust_inventory`. Revalidation under the SBOM-INV-01 gate fails closed |
| `sboms/rust-production-inventory.local-rehearsal.json` | Supplemental cargo-metadata Normal closure for candidate `3c123851` (`--filter-platform x86_64-unknown-linux-gnu`) |
| `sboms/sbom-index.local-rehearsal-with-inventory.json` | Supplemental six-artifact index that binds the local inventory and validates under SBOM-INV-01 |
| `release-manifest.json` | The six-row manifest input, with each artifact digest taken from the signed `SHA256SUMS` |
| `official-build-feature-manifest.json` | The feature manifest from `artifacts/release/1.0.0-rc.1/`, whose digest the index binds |

## What the rehearsal proves

- The generator binds each entry to the artifact digest from the release
  manifest and to the candidate SHA.
- The validator rejects a wrong candidate, a wrong artifact digest, a missing
  SBOM file, tampered SBOM bytes, a malformed SPDX document, an invalid
  producer run id, incomplete artifact coverage, and an index whose ABI differs
  from the header.
- The gate checks the feature-manifest digest and ABI version against the
  checked-out build inputs, not against the index's own claims.

## What it does not prove

- Coverage of all 66 published assets. The rehearsal covers six representative
  artifacts and exercises the coverage rule as a negative case.
- Dependency completeness for binary artifacts. Syft reports 1–2 packages for
  the module tarball, DEB, and RPM, and no Rust crates. The source bundle SBOM
  is the record that carries `blake3` and `brotli-decompressor`.

## How to reproduce

A clean checkout regenerates the SPDX inputs before it builds the index. The
generator expects `sboms/<artifact-filename>.spdx.json` for every manifest
entry. Syft must create those files. The generator does not invent them.

```bash
gh release download v1.0.0-rc.1 -R cnkang/nginx-markdown-for-agents --dir artifacts
mkdir -p sboms
# One SPDX document per manifest artifact. Name each file after the artifact.
# For module tarballs, extract first so Syft scans the ELF, not the archive.
while IFS= read -r name; do
  src="artifacts/${name}"
  scan_path="${src}"
  case "${name}" in
    *.tar.gz)
      scan_dir="$(mktemp -d)"
      tar -xzf "${src}" -C "${scan_dir}"
      scan_path="${scan_dir}"
      ;;
  esac
  syft "${scan_path}" -o spdx-json --file "sboms/${name}.spdx.json"
  [[ -d "${scan_dir:-}" ]] && rm -rf "${scan_dir}"
done < <(python3 -c 'import json,sys; print("\n".join(p["filename"] for p in json.load(open(sys.argv[1]))["packages"]))' \
  docs/evidence/1.0.0-rc.2/pre-publication/release-manifest.json)

# The release-workflow producer fields remain numeric run ids. A local
# rehearsal that only regenerates SPDX inputs for gate testing must record
# artifact producer and evidence producer separately in the evidence ledger
# (see sbom-gate-rehearsal.json). Do not invent a GitHub Actions run id for
# locally generated evidence.
# Production Rust inventory for binary artifacts (SBOM-INV-01). Use the
# candidate SHA under test. Dev-only crates such as proptest and serde_json
# must not appear.
python3 tools/release/gates/generate_rust_production_inventory.py \
  --candidate-sha 3c1238516cb18f5f94544e9b56c6c85f3f6f5d5f \
  --target x86_64-unknown-linux-gnu \
  --output sboms/rust-production-inventory.json

python3 tools/release/gates/generate_sbom_index.py \
  --root . --artifacts artifacts --sboms sboms \
  --manifest docs/evidence/1.0.0-rc.2/pre-publication/release-manifest.json \
  --candidate-sha 3c1238516cb18f5f94544e9b56c6c85f3f6f5d5f \
  --feature-manifest docs/evidence/1.0.0-rc.2/pre-publication/official-build-feature-manifest.json \
  --abi-version 3 --workflow "Release Packages" \
  --run-id 47297663773 --attempt 1 \
  --production-inventory sboms/rust-production-inventory.json \
  --output sboms/sbom-index.json
python3 tools/release/gates/validate_sbom_index.py \
  --root . --index sboms/sbom-index.json \
  --manifest docs/evidence/1.0.0-rc.2/pre-publication/release-manifest.json \
  --candidate-sha 3c1238516cb18f5f94544e9b56c6c85f3f6f5d5f \
  --feature-manifest docs/evidence/1.0.0-rc.2/pre-publication/official-build-feature-manifest.json \
  --expected-abi-version 3 --sbom-dir sboms
```

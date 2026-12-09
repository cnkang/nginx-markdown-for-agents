# Pre-publication qualification evidence: v1.0.0-rc.2

This directory holds qualification records produced before the RC.2 tag
exists. They are not an observation record, and they do not start the public
observation clock.

The subject of these records is the published v1.0.0-rc.1 artifact set at
commit `3c1238516cb18f5f94544e9b56c6c85f3f6f5d5f`. RC.1 artifacts were the only
real candidate artifacts available, so the release gates ran against them. A
record produced from the final RC.2 artifacts supersedes them at the RC.2
freeze.

| File | Holds |
|------|-------|
| `sbom-gate-rehearsal.json` | The first SBOM index binding for six RC.1 assets, per-artifact package counts, the negative cases that were blocked, and finding `SBOM-INV-01` |
| `sbom-gate-rehearsal-per-arch.json` | The current rehearsal. Binds one production Rust inventory per architecture, records the closure digests, and lists five fail-closed probes run against the real artifact set |
| `sboms/sbom-index.per-arch-rehearsal.json` | The index the record describes. Its digest is `index_sha256` in the record, and its inventory references resolve to the two files below |
| `sboms/rust-production-inventory-x86_64.json` | The 51-crate x86_64 closure, covering both libc targets, with its closure digest |
| `sboms/rust-production-inventory-aarch64.json` | The 49-crate aarch64 closure, covering both libc targets, with its closure digest |
| `sboms/sbom-index.json` | Historical binding index from the first rehearsal. It does not carry `production_rust_inventory`. Revalidation under the current gate fails closed on `schema_version` |
| `sboms/rust-production-inventory.local-rehearsal.json` | Historical single inventory for candidate `3c123851` (`--filter-platform x86_64-unknown-linux-gnu`). Superseded by the per-architecture documents |
| `sboms/sbom-index.local-rehearsal-with-inventory.json` | Historical six-artifact index in the single-inventory shape. Kept as the record of that step, not as a valid index |
| `release-manifest.json` | The six-row manifest input, with each artifact digest taken from the signed `SHA256SUMS` |
| `official-build-feature-manifest.json` | The feature manifest from `artifacts/release/1.0.0-rc.1/`, whose digest the index binds |

## What the rehearsal proves

- The generator binds each entry to the artifact digest from the release
  manifest and to the candidate SHA.
- The validator rejects a wrong candidate, a wrong artifact digest, a missing
  SBOM file, tampered SBOM bytes, a malformed SPDX document, an invalid
  producer run id, incomplete artifact coverage, and an index whose ABI differs
  from the header.
- The gate checks the feature-manifest digest, the ABI version, the production
  feature set, the covered target triples, the closure digest, and every crate
  version against the checked-out build inputs. It does not trust the index or
  the inventory to describe themselves.
- The gate regenerates each closure from the checked-out converter manifest and
  requires the same digest. A dropped-crate inventory with recomputed digests
  therefore fails, and so does the same index evaluated against a tree whose
  lock resolves different crate versions.
- One inventory per architecture. The index requires a document for every
  architecture that a binary artifact names, and a missing family fails closed.
- The x86_64 closure and the aarch64 closure differ. On the RC.1 tree the
  x86_64 closure holds 51 crates and the aarch64 closure holds 49, because
  `core_detect` and `cpufeatures` are x86-gated. The glibc and musl closures
  agree within each architecture, so one document per architecture covers both
  libc variants.

## What it does not prove

- Coverage of all 66 published assets. The rehearsal covers six representative
  artifacts and exercises the coverage rule as a negative case.
- Binary-level completeness. The inventory is the resolved normal dependency
  closure from `cargo metadata --locked`. It does not prove that every crate's
  machine code survives linking or that the linker dropped nothing. Syft still
  reports one or two packages for the module tarball, DEB, and RPM.
- Authoritative publication evidence. No CI run executed this path on a frozen
  candidate. That belongs to the RC.2 release rehearsal.

The `producer` fields in the index name the RC.1 publication run that produced
the artifacts. The index itself comes from a local run on the integration
branch, and no GitHub Actions run produced it.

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
# One production Rust inventory per architecture (SBOM-INV-01).
# --candidate-sha only records the label. The generator reads this checkout's
# converter Cargo.toml and Cargo.lock. Stage the RC.1 inputs first, generate
# and validate, then restore the branch files even when a command fails.
rc1=3c1238516cb18f5f94544e9b56c6c85f3f6f5d5f
manifest=components/rust-converter/Cargo.toml
lock=components/rust-converter/Cargo.lock
cp "${manifest}" "${manifest}.branch"
cp "${lock}" "${lock}.branch"
(
  set -euo pipefail
  git show "${rc1}:${manifest}" > "${manifest}"
  git show "${rc1}:${lock}" > "${lock}"
  for arch in x86_64 aarch64; do
    python3 tools/release/gates/generate_rust_production_inventory.py \
      --candidate-sha "${rc1}" \
      --arch "${arch}" \
      --feature-manifest docs/evidence/1.0.0-rc.2/pre-publication/official-build-feature-manifest.json \
      --output "sboms/rust-production-inventory-${arch}.json"
  done

  python3 tools/release/gates/generate_sbom_index.py \
    --root . --artifacts artifacts --sboms sboms \
    --manifest docs/evidence/1.0.0-rc.2/pre-publication/release-manifest.json \
    --candidate-sha "${rc1}" \
    --feature-manifest docs/evidence/1.0.0-rc.2/pre-publication/official-build-feature-manifest.json \
    --abi-version 3 --workflow "Release Packages" \
    --run-id 47297663773 --attempt 1 \
    --production-inventory-dir sboms \
    --output sboms/sbom-index.json
  python3 tools/release/gates/validate_sbom_index.py \
    --root . --index sboms/sbom-index.json \
    --manifest docs/evidence/1.0.0-rc.2/pre-publication/release-manifest.json \
    --candidate-sha "${rc1}" \
    --feature-manifest docs/evidence/1.0.0-rc.2/pre-publication/official-build-feature-manifest.json \
    --expected-abi-version 3 --sbom-dir sboms \
    --cargo-lock "${lock}" \
    --verify-inventory-source
)
rc=$?
mv "${manifest}.branch" "${manifest}"
mv "${lock}.branch" "${lock}"
exit "${rc}"
```

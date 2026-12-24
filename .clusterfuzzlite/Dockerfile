# ClusterFuzzLite build environment for nginx-markdown-for-agents fuzz targets.
#
# This Dockerfile is Linux-only and runs exclusively inside ClusterFuzzLite CI
# containers. It does NOT require macOS compatibility.

FROM gcr.io/oss-fuzz-base/base-builder-rust

ARG FUZZ_UID=1001
ARG FUZZ_GID=1001

# Install Rust nightly toolchain (required by cargo-fuzz)
RUN rustup toolchain install nightly --profile minimal

# Install cargo-fuzz at the version pinned by the release workflow.
RUN CARGO_NET_RETRY=6 cargo +nightly install cargo-fuzz --version 0.13.2 --locked

# Match the GitHub-hosted runner UID/GID used for ClusterFuzzLite bind mounts.
# The OSS-Fuzz base image keeps /src, /work, and /out as its mount contract;
# /rust is the shared Cargo/rustup home provided by base-builder-rust. The
# compile wrapper stages Rust standard-library sources under /rustc and
# installs libFuzzer at a fixed /usr/lib path after startup, so pre-create only
# those paths with non-root ownership.
RUN groupadd --gid "${FUZZ_GID}" fuzzer \
    && useradd --uid "${FUZZ_UID}" --gid "${FUZZ_GID}" \
        --create-home --shell /bin/bash fuzzer \
    && chown -R fuzzer:fuzzer /rust /src /work /out \
    && mkdir -p /rustc \
    && chown fuzzer:fuzzer /rustc \
    && touch /usr/lib/libFuzzingEngine.a \
    && chown fuzzer:fuzzer /usr/lib/libFuzzingEngine.a

WORKDIR /src
COPY --chown=fuzzer:fuzzer . /src
COPY --chown=fuzzer:fuzzer --chmod=0755 .clusterfuzzlite/build.sh /src/build.sh

USER fuzzer

# Fetch with the same Cargo home and user that run the sanitizer build.
# A transient registry outage during compile must not interrupt the batch.
RUN CARGO_NET_RETRY=6 cargo +nightly fetch --locked \
    --manifest-path components/rust-converter/fuzz/Cargo.toml

ENV CARGO_NET_OFFLINE=true
# Fail the image build if the locked dependency graph is incomplete.
RUN cargo +nightly metadata --frozen --format-version 1 \
    --manifest-path components/rust-converter/fuzz/Cargo.toml >/dev/null

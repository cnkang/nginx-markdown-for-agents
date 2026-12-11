# Bounded property result

The property step remains **INCONCLUSIVE**. All registry classes remain open.
The lifecycle class offered a generator and observable anchored to the
LTS-R018 FFI mapping, specifically row `lts-r018:7`.

The `prop_header_plan_content_type_and_release` test in
`components/rust-converter/tests/ffi_test.rs` exercises the production
header-plan functions through their public FFI. It generates valid media
subtypes and varies the ETag flag. A NULL input or a zero length yields the
default Markdown content type. A valid input preserves its content type.
Freeing the plan clears its handle, entry pointer, and count.

In `components/rust-converter`, run
`cargo test --locked --test ffi_test prop_header_plan_content_type_and_release`.
The test failed with the smallest generated subtype `0` and ETag disabled
when a temporary mutation changed the default content type to HTML.

The test covers one part of the FFI row. The remaining FFI claims include
panic containment and ABI matching. The lifecycle class also includes seven
other rows, such as downstream suspension and request-pool cleanup.
Each row needs its own disposition and supporting evidence before closure.

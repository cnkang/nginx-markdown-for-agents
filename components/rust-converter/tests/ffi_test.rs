//! FFI integration tests
//!
//! These tests verify that the FFI functions work correctly and handle
//! memory management properly.

use nginx_markdown_converter::ffi::*;
use proptest::prelude::*;
use std::ptr;
use std::slice;

fn ffi_markdown_convert(
    handle: *mut MarkdownConverterHandle,
    html: *const u8,
    html_len: usize,
    options: *const MarkdownOptions,
    result: *mut MarkdownResult,
) {
    unsafe {
        nginx_markdown_converter::ffi::markdown_convert(handle, html, html_len, options, result)
    }
}

fn ffi_markdown_result_free(result: *mut MarkdownResult) {
    unsafe { nginx_markdown_converter::ffi::markdown_result_free(result) }
}

fn ffi_markdown_converter_free(handle: *mut MarkdownConverterHandle) {
    unsafe { nginx_markdown_converter::ffi::markdown_converter_free(handle) }
}

fn ffi_test_default_options() -> MarkdownOptions {
    MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    }
}

fn ffi_test_empty_result() -> MarkdownResult {
    MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    }
}

/// Verify that `markdown_result_free` clears `peak_memory_estimate` to 0.
#[test]
fn test_result_free_clears_peak_memory_estimate() {
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let html = b"<h1>Test</h1><p>Content</p>";
    let options = ffi_test_default_options();
    let mut result = ffi_test_empty_result();

    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    assert_eq!(result.error_code, 0, "Conversion should succeed");

    /* peak_memory_estimate is only populated by streaming finalize,
     * so it remains 0 for full-buffer conversions. Verify free clears it. */
    ffi_markdown_result_free(&mut result);

    assert_eq!(
        result.peak_memory_estimate, 0,
        "peak_memory_estimate should be 0 after free"
    );

    ffi_markdown_converter_free(converter);
}

#[test]
fn test_converter_lifecycle() {
    // Create converter
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    // Free converter
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_basic_conversion() {
    // Create converter
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    // Prepare input
    let html = b"<h1>Hello World</h1><p>This is a test.</p>";

    // Prepare options
    let options = MarkdownOptions {
        flavor: 0, // CommonMark
        timeout_ms: 5000,
        generate_etag: 1,
        estimate_tokens: 1,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    // Perform conversion
    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    // Check result
    assert_eq!(result.error_code, 0, "Conversion should succeed");
    assert!(!result.markdown.is_null(), "Markdown should not be NULL");
    assert!(result.markdown_len > 0, "Markdown length should be > 0");

    // Verify markdown content
    unsafe {
        let markdown_slice = slice::from_raw_parts(result.markdown, result.markdown_len);
        let markdown_str = std::str::from_utf8(markdown_slice).expect("Valid UTF-8");
        assert!(
            markdown_str.contains("# Hello World"),
            "Should contain heading"
        );
        assert!(
            markdown_str.contains("This is a test"),
            "Should contain paragraph"
        );
    }

    // Check ETag was generated
    assert!(!result.etag.is_null(), "ETag should be generated");
    assert!(result.etag_len > 0, "ETag length should be > 0");

    // Check token estimate
    assert!(result.token_estimate > 0, "Token estimate should be > 0");

    // Free result
    ffi_markdown_result_free(&mut result);

    // Verify pointers are NULL after free
    assert!(
        result.markdown.is_null(),
        "Markdown should be NULL after free"
    );
    assert!(result.etag.is_null(), "ETag should be NULL after free");

    // Free converter
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_reuse_result_releases_previous_buffers() {
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let options = ffi_test_default_options();
    let first_html = b"<h1>First</h1><p>Pass</p>";
    let second_html = b"<h2>Second</h2><p>Pass</p>";

    let mut result = ffi_test_empty_result();

    ffi_markdown_convert(
        converter,
        first_html.as_ptr(),
        first_html.len(),
        &options,
        &mut result,
    );

    assert_eq!(result.error_code, 0, "First conversion should succeed");
    assert!(
        !result.markdown.is_null(),
        "First conversion should allocate markdown"
    );

    let first_markdown_ptr = result.markdown;
    let first_markdown_len = result.markdown_len;

    ffi_markdown_convert(
        converter,
        second_html.as_ptr(),
        second_html.len(),
        &options,
        &mut result,
    );

    assert_eq!(result.error_code, 0, "Second conversion should succeed");
    assert!(
        !result.markdown.is_null(),
        "Second conversion should allocate markdown"
    );
    assert!(
        result.markdown_len > 0,
        "Second conversion should return markdown"
    );
    assert!(
        result.markdown != first_markdown_ptr || result.markdown_len != first_markdown_len,
        "Reused result should be refreshed with the latest output"
    );

    let markdown = unsafe {
        let bytes = slice::from_raw_parts(result.markdown, result.markdown_len);
        std::str::from_utf8(bytes)
            .expect("markdown must be valid utf-8")
            .to_string()
    };
    assert!(
        markdown.contains("## Second"),
        "Second conversion output should be present"
    );

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

fn take_planned_content_type(plan: &mut FFIHeaderPlan) -> Option<Vec<u8>> {
    let content_type = if plan.count == 0 || plan.entries.is_null() {
        None
    } else {
        // SAFETY: A populated plan owns its entries and their buffers until free.
        unsafe { slice::from_raw_parts(plan.entries, plan.count) }
            .iter()
            .find(|entry| {
                entry.op_type == 0
                    && !entry.key.is_null()
                    && entry.key_len == "Content-Type".len()
                    && unsafe { slice::from_raw_parts(entry.key, entry.key_len) }
                        == "Content-Type".as_bytes()
            })
            .filter(|entry| !entry.value.is_null())
            .map(|entry| unsafe { slice::from_raw_parts(entry.value, entry.value_len).to_vec() })
    };
    unsafe { markdown_header_plan_free(plan) };
    content_type
}

proptest! {
    /// LTS-R018: Header-plan FFI owns its output and defaults absent content types.
    #[test]
    fn prop_header_plan_content_type_and_release(
        subtype in "[a-z0-9]{1,32}",
        has_etag in any::<bool>(),
    ) {
        let content_type = format!("text/x-{subtype}");
        let default = "text/markdown; charset=utf-8".as_bytes();
        let cases = [
            (ptr::null(), 0, default),
            (content_type.as_ptr(), 0, default),
            (content_type.as_ptr(), content_type.len(), content_type.as_bytes()),
        ];
        for (input, len, expected) in cases {
            let mut plan = std::mem::MaybeUninit::<FFIHeaderPlan>::uninit();
            let mut plan = unsafe {
                markdown_build_header_plan(input, len, u8::from(has_etag), plan.as_mut_ptr());
                plan.assume_init()
            };
            let value = take_planned_content_type(&mut plan);
            prop_assert_eq!(value.as_deref(), Some(expected));
            prop_assert!(plan.handle.is_null());
            prop_assert!(plan.entries.is_null());
            prop_assert_eq!(plan.count, 0);
        }
    }

    /// Property 25: Token Estimate Header (FFI token_estimate field source)
    /// Validates: FR-15.1, FR-15.2
    #[test]
    fn prop_token_estimate_matches_markdown_output_formula(
        heading in "[A-Za-z0-9 ]{1,24}",
        paragraph in "[A-Za-z0-9 ]{1,64}",
        estimate_enabled in any::<bool>(),
    ) {
        let converter = markdown_converter_new();
        prop_assert!(!converter.is_null(), "Converter handle should be created");

        let html = format!("<h1>{}</h1><p>{}</p>", heading, paragraph);

        let mut options = ffi_test_default_options();
        options.estimate_tokens = u8::from(estimate_enabled);

        let mut result = ffi_test_empty_result();
        ffi_markdown_convert(
            converter,
            html.as_ptr(),
            html.len(),
            &options,
            &mut result,
        );

        prop_assert_eq!(result.error_code, 0, "Conversion should succeed in property test");
        prop_assert!(!result.markdown.is_null(), "Markdown should be returned on success");

        let markdown = unsafe {
            let markdown_slice = slice::from_raw_parts(result.markdown, result.markdown_len);
            std::str::from_utf8(markdown_slice)
                .expect("FFI markdown must be valid UTF-8")
                .to_string()
        };

        let expected = (markdown.chars().count() as f32 / 4.0).ceil() as u32;
        if estimate_enabled {
            prop_assert_eq!(
                result.token_estimate,
                expected,
                "Enabled token estimation should match character-count/4 heuristic"
            );
        } else {
            prop_assert_eq!(result.token_estimate, 0, "Disabled token estimation should return 0");
        }

        ffi_markdown_result_free(&mut result);
        ffi_markdown_converter_free(converter);
    }
}

// ============================================================================
// Migrated proptest regression seeds
// ============================================================================
//
// `proptest-regressions/ffi_test.txt` (and the sibling
// `tests/ffi_test.proptest-regressions` file that preceded it) recorded a
// shrunken counterexample for `prop_token_estimate_matches_markdown_output_formula`.
// Integration tests build with `SourceParallel("proptest-regressions")`, and
// proptest resolves that path by walking up from the test source until it
// finds a `lib.rs` or `main.rs`; `tests/` has neither, so proptest prints
// "failed to find lib.rs or main.rs" and never reads the seeds.  The seed is
// kept here as a deterministic case instead.

/// Seed `ae6ff0...`: `heading = "a"`, `paragraph = "0  a"`.
///
/// Property 25: `MarkdownResult.token_estimate` is
/// `ceil(markdown_char_count / 4.0)` when estimation is enabled, and 0 when it
/// is disabled.  The seed's paragraph carries a double space, which the
/// converter collapses — the estimate must follow the *emitted* Markdown, not
/// the input HTML, which is exactly the discrepancy the seed exposed.
#[test]
fn regression_seed_token_estimate_follows_emitted_markdown() {
    for estimate_enabled in [true, false] {
        let converter = markdown_converter_new();
        assert!(!converter.is_null(), "Converter handle should be created");

        let html = "<h1>a</h1><p>0  a</p>";

        let mut options = ffi_test_default_options();
        options.estimate_tokens = u8::from(estimate_enabled);

        let mut result = ffi_test_empty_result();
        ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

        assert_eq!(
            result.error_code, 0,
            "seed HTML must convert (estimate_enabled={estimate_enabled})"
        );
        assert!(!result.markdown.is_null(), "Markdown should be returned");

        let markdown = unsafe {
            let slice = slice::from_raw_parts(result.markdown, result.markdown_len);
            std::str::from_utf8(slice)
                .expect("FFI markdown must be valid UTF-8")
                .to_string()
        };

        if estimate_enabled {
            let expected = (markdown.chars().count() as f32 / 4.0).ceil() as u32;
            assert_eq!(
                result.token_estimate, expected,
                "estimate must track the emitted markdown {markdown:?}, \
                 not the input HTML"
            );
        } else {
            assert_eq!(result.token_estimate, 0);
        }

        ffi_markdown_result_free(&mut result);
        ffi_markdown_converter_free(converter);
    }
}

#[test]
fn test_null_pointer_handling() {
    // Create converter
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let html = b"<p>Test</p>";
    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    // Test NULL converter handle
    ffi_markdown_convert(
        ptr::null_mut(),
        html.as_ptr(),
        html.len(),
        &options,
        &mut result,
    );
    assert_ne!(result.error_code, 0, "Should return error for NULL handle");
    assert!(!result.error_message.is_null(), "Should have error message");
    ffi_markdown_result_free(&mut result);

    // Reset result
    result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    // Test NULL HTML pointer with zero length (allowed, treated as empty input)
    ffi_markdown_convert(converter, ptr::null(), 0, &options, &mut result);
    assert_eq!(
        result.error_code, 0,
        "NULL HTML with zero length should succeed"
    );
    assert_eq!(
        result.markdown_len, 0,
        "Zero-length input should produce empty output"
    );
    ffi_markdown_result_free(&mut result);

    // Reset result
    result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    // Test NULL options pointer
    ffi_markdown_convert(
        converter,
        html.as_ptr(),
        html.len(),
        ptr::null(),
        &mut result,
    );
    assert_ne!(result.error_code, 0, "Should return error for NULL options");
    assert!(!result.error_message.is_null(), "Should have error message");
    ffi_markdown_result_free(&mut result);

    // Free converter
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_multiple_conversions() {
    // Create converter
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    // Perform multiple conversions
    for i in 0..5 {
        let html = format!("<h1>Test {}</h1><p>Content {}</p>", i, i);
        let html_bytes = html.as_bytes();

        let mut result = ffi_test_empty_result();

        ffi_markdown_convert(
            converter,
            html_bytes.as_ptr(),
            html_bytes.len(),
            &options,
            &mut result,
        );

        assert_eq!(result.error_code, 0, "Conversion {} should succeed", i);
        assert!(
            !result.markdown.is_null(),
            "Markdown {} should not be NULL",
            i
        );

        // Free result
        ffi_markdown_result_free(&mut result);
    }

    // Free converter
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_idempotent_free() {
    // Create converter
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let html = b"<p>Test</p>";
    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    assert_eq!(result.error_code, 0, "Conversion should succeed");

    // Free result multiple times (should be safe)
    ffi_markdown_result_free(&mut result);
    ffi_markdown_result_free(&mut result);
    ffi_markdown_result_free(&mut result);

    // Free converter
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_content_type_charset_detection() {
    // Create converter
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let html = b"<p>Test</p>";
    let content_type = b"text/html; charset=UTF-8";

    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: content_type.as_ptr(),
        content_type_len: content_type.len(),
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    assert_eq!(
        result.error_code, 0,
        "Conversion should succeed with Content-Type"
    );
    assert!(!result.markdown.is_null(), "Markdown should not be NULL");

    // Free result
    ffi_markdown_result_free(&mut result);

    // Free converter
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_gfm_flavor() {
    // Create converter
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let html = b"<table><tr><th>Header</th></tr><tr><td>Cell</td></tr></table>";

    let options = MarkdownOptions {
        flavor: 1, // GFM
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    assert_eq!(result.error_code, 0, "Conversion should succeed with GFM");
    assert!(!result.markdown.is_null(), "Markdown should not be NULL");

    // Verify table was converted
    unsafe {
        let markdown_slice = slice::from_raw_parts(result.markdown, result.markdown_len);
        let markdown_str = std::str::from_utf8(markdown_slice).expect("Valid UTF-8");
        assert!(
            markdown_str.contains("Header"),
            "Should contain table header"
        );
        assert!(markdown_str.contains("Cell"), "Should contain table cell");
    }

    // Free result
    ffi_markdown_result_free(&mut result);

    // Free converter
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_removed_mdx_flavor_rejected() {
    let converter = markdown_converter_new();
    assert!(!converter.is_null());

    let html = b"<p>hello</p>";

    let mut options = ffi_test_default_options();
    options.flavor = 2;

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    assert_eq!(
        result.error_code, ERROR_INVALID_INPUT,
        "removed flavor=2 should be rejected with ERROR_INVALID_INPUT"
    );
    assert!(
        result.markdown.is_null(),
        "No markdown output on invalid flavor"
    );

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

// ============================================================================
// Additional Tests for FFI Null Pointer Handling
// ============================================================================

#[test]
fn test_null_result_pointer() {
    // Test that markdown_convert handles NULL result pointer gracefully
    // This should not crash - the function should return early
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let html = b"<p>Test</p>";
    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    // Call with NULL result pointer - should not crash
    ffi_markdown_convert(
        converter,
        html.as_ptr(),
        html.len(),
        &options,
        ptr::null_mut(),
    );

    // If we get here, the function handled NULL result gracefully
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_free_null_converter() {
    // Test that markdown_converter_free handles NULL gracefully
    ffi_markdown_converter_free(ptr::null_mut());
    // If we get here, the function handled NULL gracefully
}

#[test]
fn test_free_null_result() {
    // Test that markdown_result_free handles NULL gracefully
    ffi_markdown_result_free(ptr::null_mut());
    // If we get here, the function handled NULL gracefully
}

#[test]
fn test_free_empty_result() {
    // Test freeing a result with all NULL pointers
    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    // Should handle empty result gracefully
    ffi_markdown_result_free(&mut result);

    // Verify all fields remain NULL/zero
    assert!(result.markdown.is_null());
    assert_eq!(result.markdown_len, 0);
    assert!(result.etag.is_null());
    assert_eq!(result.etag_len, 0);
}

#[test]
fn test_memory_cleanup_with_all_fields() {
    // Test that all allocated fields are properly freed
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let html = b"<h1>Test</h1><p>Content</p>";
    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 1,   // Enable ETag
        estimate_tokens: 1, // Enable token estimation
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    assert_eq!(result.error_code, 0, "Conversion should succeed");
    assert!(!result.markdown.is_null(), "Markdown should be allocated");
    assert!(!result.etag.is_null(), "ETag should be allocated");
    assert!(result.token_estimate > 0, "Token estimate should be set");

    // Free should clean up all fields
    ffi_markdown_result_free(&mut result);

    // Verify all pointers are NULL and lengths are 0
    assert!(
        result.markdown.is_null(),
        "Markdown should be NULL after free"
    );
    assert_eq!(result.markdown_len, 0, "Markdown length should be 0");
    assert!(result.etag.is_null(), "ETag should be NULL after free");
    assert_eq!(result.etag_len, 0, "ETag length should be 0");
    assert_eq!(result.token_estimate, 0, "Token estimate should be 0");
    assert_eq!(result.error_code, 0, "Error code should be 0");

    ffi_markdown_converter_free(converter);
}

#[test]
fn test_memory_cleanup_error_case() {
    // Test that error message is properly freed
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let _html = b"<p>Test</p>";
    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    // Trigger error with NULL HTML pointer and non-zero length.
    ffi_markdown_convert(converter, ptr::null(), 1, &options, &mut result);

    assert_ne!(result.error_code, 0, "Should have error code");
    assert!(
        !result.error_message.is_null(),
        "Error message should be allocated"
    );
    assert!(result.error_len > 0, "Error message length should be > 0");

    // Free should clean up error message
    ffi_markdown_result_free(&mut result);

    // Verify error message is freed
    assert!(
        result.error_message.is_null(),
        "Error message should be NULL after free"
    );
    assert_eq!(result.error_len, 0, "Error length should be 0");

    ffi_markdown_converter_free(converter);
}

#[test]
fn test_panic_catching_invalid_utf8() {
    // Test that panics during conversion are caught and converted to errors
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    // Create invalid UTF-8 sequence
    let invalid_utf8 = [0xFF, 0xFE, 0xFD];

    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    ffi_markdown_convert(
        converter,
        invalid_utf8.as_ptr(),
        invalid_utf8.len(),
        &options,
        &mut result,
    );

    // Should return error, not panic
    assert_ne!(
        result.error_code, 0,
        "Should return error for invalid UTF-8"
    );
    assert!(!result.error_message.is_null(), "Should have error message");

    // Verify error message is valid UTF-8
    unsafe {
        let error_slice = slice::from_raw_parts(result.error_message, result.error_len);
        let error_str = std::str::from_utf8(error_slice);
        assert!(error_str.is_ok(), "Error message should be valid UTF-8");
    }

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_zero_length_html() {
    // Test conversion with zero-length HTML
    // Zero-length HTML should succeed and produce empty markdown.
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    // Use a valid pointer to empty slice (not NULL)
    let html = b"";
    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    assert_eq!(result.error_code, 0, "Zero-length input should succeed");
    assert_eq!(result.markdown_len, 0, "Markdown output should be empty");
    assert!(
        result.markdown.is_null(),
        "Empty markdown output should use the NULL/0 FFI convention"
    );

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_zero_length_html_with_null_pointer() {
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = ffi_test_empty_result();
    ffi_markdown_convert(converter, ptr::null(), 0, &options, &mut result);

    assert_eq!(
        result.error_code, 0,
        "NULL pointer with zero length should succeed"
    );
    assert_eq!(result.markdown_len, 0, "Markdown output should be empty");
    assert!(
        result.markdown.is_null(),
        "Empty markdown output should use the NULL/0 FFI convention"
    );

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_null_content_type_with_zero_length() {
    // Test that NULL content_type with zero length is handled correctly
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let _html = b"<p>Test</p>";
    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 0,
        estimate_tokens: 0,
        front_matter: 0,
        content_type: ptr::null(), // NULL pointer
        content_type_len: 0,       // Zero length
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    ffi_markdown_convert(
        converter,
        _html.as_ptr(),
        _html.len(),
        &options,
        &mut result,
    );

    assert_eq!(
        result.error_code, 0,
        "Should succeed with NULL content_type"
    );
    assert!(!result.markdown.is_null(), "Markdown should be generated");

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

#[test]
fn test_error_state_consistency() {
    // Test that error state is consistent across all fields
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let _html = b"<p>Test</p>";
    let options = MarkdownOptions {
        flavor: 0,
        timeout_ms: 5000,
        generate_etag: 1,
        estimate_tokens: 1,
        front_matter: 0,
        content_type: ptr::null(),
        content_type_len: 0,
        base_url: ptr::null(),
        base_url_len: 0,
        streaming_budget: 0,
        prune_noise: 1,
        memory_budget: 0,
        parse_timeout_ms: 0,
        parser_memory_budget: 0,
        flush_threshold: 0,
    };

    let mut result = MarkdownResult {
        markdown: ptr::null_mut(),
        markdown_len: 0,
        etag: ptr::null_mut(),
        etag_len: 0,
        token_estimate: 0,
        error_code: 0,
        error_message: ptr::null_mut(),
        error_len: 0,
        peak_memory_estimate: 0,
    };

    // Trigger error with NULL converter
    ffi_markdown_convert(
        ptr::null_mut(),
        _html.as_ptr(),
        _html.len(),
        &options,
        &mut result,
    );

    // Verify error state consistency
    assert_ne!(result.error_code, 0, "Should have error code");
    assert!(
        result.markdown.is_null(),
        "Markdown should be NULL on error"
    );
    assert_eq!(
        result.markdown_len, 0,
        "Markdown length should be 0 on error"
    );
    assert!(result.etag.is_null(), "ETag should be NULL on error");
    assert_eq!(result.etag_len, 0, "ETag length should be 0 on error");
    assert_eq!(
        result.token_estimate, 0,
        "Token estimate should be 0 on error"
    );
    assert!(
        !result.error_message.is_null(),
        "Error message should be set"
    );
    assert!(result.error_len > 0, "Error length should be > 0");

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

proptest! {
    /// Property 28: Crash Resistance
    /// Validates: NFR-01.1, NFR-01.4
    #[test]
    fn prop_random_bytes_do_not_crash_ffi_conversion(input in proptest::collection::vec(any::<u8>(), 0..128)) {
        let converter = markdown_converter_new();
        prop_assert!(!converter.is_null());

        let options = ffi_test_default_options();
        let mut result = ffi_test_empty_result();

        ffi_markdown_convert(
            converter,
            input.as_ptr(),
            input.len(),
            &options,
            &mut result,
        );

        if result.error_code == 0 {
            prop_assert!(result.error_message.is_null());
            prop_assert!(!result.markdown.is_null() || result.markdown_len == 0);
        } else {
            prop_assert!(result.markdown.is_null());
            prop_assert_eq!(result.markdown_len, 0);
            prop_assert!(result.etag.is_null());
            prop_assert_eq!(result.etag_len, 0);
            prop_assert_eq!(result.token_estimate, 0);
            prop_assert!(!result.error_message.is_null());
            prop_assert!(result.error_len > 0);
        }

        ffi_markdown_result_free(&mut result);
        ffi_markdown_converter_free(converter);
    }

    /// Property 29: Graceful Error Recovery
    /// Validates: NFR-01.2, NFR-01.5
    #[test]
    fn prop_converter_recovers_after_error(
        heading in "[A-Za-z0-9 ]{1,24}",
        paragraph in "[A-Za-z0-9 ]{1,64}",
    ) {
        let converter = markdown_converter_new();
        prop_assert!(!converter.is_null());

        let options = ffi_test_default_options();
        let invalid = [0xFF, 0xFE, 0xFD];

        let mut error_result = ffi_test_empty_result();
        ffi_markdown_convert(
            converter,
            invalid.as_ptr(),
            invalid.len(),
            &options,
            &mut error_result,
        );
        prop_assert_ne!(error_result.error_code, 0, "Invalid UTF-8 should fail");
        prop_assert!(!error_result.error_message.is_null());
        ffi_markdown_result_free(&mut error_result);

        let html = format!("<h1>{}</h1><p>{}</p>", heading, paragraph);
        let mut success_result = ffi_test_empty_result();
        ffi_markdown_convert(
            converter,
            html.as_ptr(),
            html.len(),
            &options,
            &mut success_result,
        );

        prop_assert_eq!(success_result.error_code, 0, "Converter should recover for next request");
        prop_assert!(!success_result.markdown.is_null());
        prop_assert!(success_result.markdown_len > 0);

        let markdown = unsafe {
            let bytes = slice::from_raw_parts(success_result.markdown, success_result.markdown_len);
            std::str::from_utf8(bytes).expect("markdown must be valid utf-8").to_string()
        };
        prop_assert!(markdown.contains('#'));

        ffi_markdown_result_free(&mut success_result);
        ffi_markdown_converter_free(converter);
    }
}

/// Regression (TEST-2): the parser memory budget must be enforced at the
/// conversion entry point, not merely classified at the error-code level.
///
/// Drives `markdown_convert` with a tiny `parser_memory_budget` against an
/// input that exceeds it, asserting the conversion fails with
/// `ERROR_PARSE_BUDGET_EXCEEDED`.
#[test]
fn test_parser_memory_budget_enforced() {
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let html = b"<h1>Hello World</h1><p>This input is larger than the budget.</p>";
    let mut options = ffi_test_default_options();
    /* Budget far smaller than the input length forces early rejection. */
    options.parser_memory_budget = 8;

    let mut result = ffi_test_empty_result();
    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    assert_eq!(
        result.error_code, ERROR_PARSE_BUDGET_EXCEEDED,
        "oversized input must be rejected with ERROR_PARSE_BUDGET_EXCEEDED"
    );

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

/// Verify that an input within the parser memory budget is NOT rejected,
/// so the budget check does not over-trigger.
#[test]
fn test_parser_memory_budget_allows_small_input() {
    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let html = b"<p>hi</p>";
    let mut options = ffi_test_default_options();
    /* Budget comfortably larger than the input. */
    options.parser_memory_budget = 4096;

    let mut result = ffi_test_empty_result();
    ffi_markdown_convert(converter, html.as_ptr(), html.len(), &options, &mut result);

    assert_eq!(
        result.error_code, ERROR_SUCCESS,
        "input within budget must convert successfully"
    );

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

/// Regression (TEST-2): a parse that overruns `parse_timeout` must fail with
/// `ERROR_PARSE_TIMEOUT` rather than returning partial output.
///
/// Uses a 1 ms parser deadline against a 60,000-paragraph document
/// (4 MiB capacity).  The parser timer starts after FFI option
/// decoding and input-budget setup, so total FFI call time can exceed the
/// parser budget even when parsing itself finishes in time.  Every run must
/// report `ERROR_PARSE_TIMEOUT`; a parser that ignored the deadline would
/// return `ERROR_SUCCESS` and fail the assertion.
#[test]
fn test_parse_timeout_enforced_when_overrun() {
    use std::time::{Duration, Instant};

    let converter = markdown_converter_new();
    assert!(!converter.is_null(), "Converter should not be NULL");

    let mut large_html = Vec::with_capacity(4 * 1024 * 1024);
    large_html.extend_from_slice(b"<html><body>");
    for i in 0..60000 {
        large_html.extend_from_slice(
            format!("<p>paragraph number {i} with enough text to ensure parsing cost</p>")
                .as_bytes(),
        );
    }
    large_html.extend_from_slice(b"</body></html>");

    let mut options = ffi_test_default_options();
    options.parse_timeout_ms = 1;
    options.parser_memory_budget = 0;

    let mut result = ffi_test_empty_result();
    let start = Instant::now();
    ffi_markdown_convert(
        converter,
        large_html.as_ptr(),
        large_html.len(),
        &options,
        &mut result,
    );
    let elapsed = start.elapsed();

    // The approximately 4 MiB fixture (60,000 paragraphs) cannot parse
    // within a 1 ms parser sub-deadline,
    // so this overrun conversion must report ERROR_PARSE_TIMEOUT
    // deterministically.  A parser that ignored parse_timeout_ms would
    // return ERROR_SUCCESS here and fail the assertion.
    let parser_deadline = Duration::from_millis(u64::from(options.parse_timeout_ms));
    assert_eq!(
        result.error_code, ERROR_PARSE_TIMEOUT,
        "overrun conversion must report the parser timeout"
    );
    assert!(
        elapsed >= parser_deadline,
        "parser timeout reported before its configured deadline"
    );

    ffi_markdown_result_free(&mut result);
    ffi_markdown_converter_free(converter);
}

// ── Decision/negotiation/conditional FFI boundary tests (FFI-3) ──────────
//
// These exercise the unsafe extern "C" wrappers directly — NULL result
// handling, malformed UTF-8, optional_str empty-vs-null, and crafted inputs —
// which the pure-Rust unit tests on the underlying modules do not cover.

#[test]
fn test_negotiate_accept_null_result_is_safe() {
    /* A NULL result pointer must be a no-op, not a crash. */
    let header = b"text/markdown";
    unsafe {
        markdown_negotiate_accept(header.as_ptr(), header.len(), std::ptr::null_mut());
    }
}

#[test]
fn test_negotiate_accept_markdown_preferred() {
    let header = b"text/markdown";
    let mut result = FFIAcceptResult {
        should_convert: 9,
        reason: 9,
    };
    unsafe {
        markdown_negotiate_accept(header.as_ptr(), header.len(), &mut result);
    }
    assert_eq!(result.should_convert, 1);
    assert_eq!(result.reason, NEGOTIATE_REASON_CONVERT);
}

#[test]
fn test_negotiate_accept_null_header_is_no_accept() {
    /* NULL header with zero length is the documented empty-Accept case. */
    let mut result = FFIAcceptResult {
        should_convert: 9,
        reason: 9,
    };
    unsafe {
        markdown_negotiate_accept(std::ptr::null(), 0, &mut result);
    }
    assert_eq!(result.should_convert, 0);
    assert_eq!(result.reason, NEGOTIATE_REASON_NO_ACCEPT);
}

#[test]
fn test_negotiate_accept_malformed_utf8() {
    /* Invalid UTF-8 in the Accept header must classify as malformed, not
     * panic or read past the slice. */
    let header = [0xff, 0xfe, 0x80];
    let mut result = FFIAcceptResult {
        should_convert: 9,
        reason: 9,
    };
    unsafe {
        markdown_negotiate_accept(header.as_ptr(), header.len(), &mut result);
    }
    assert_eq!(result.should_convert, 0);
    assert_eq!(result.reason, NEGOTIATE_REASON_MALFORMED);
}

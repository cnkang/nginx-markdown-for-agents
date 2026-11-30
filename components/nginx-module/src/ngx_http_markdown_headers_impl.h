/*
 * Shared header-update implementation used by:
 * - ngx_http_markdown_headers.c (production module)
 * - tests/helpers/headers_standalone.c (unit-test harness)
 */

#ifndef NGX_HTTP_MARKDOWN_HEADERS_IMPL_H
#define NGX_HTTP_MARKDOWN_HEADERS_IMPL_H

#ifndef NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED
#define NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED  -107
#endif

#ifndef NGX_HTTP_MARKDOWN_LOG_DEBUG1
#define NGX_HTTP_MARKDOWN_LOG_DEBUG1(level, log, err, fmt, arg) \
    do {                                                            \
        ngx_log_debug1((level), (log), (err), (fmt), (arg));        \
    } while (0)
#endif

#include "ngx_http_markdown_exports.h"

#ifndef NGX_HTTP_MARKDOWN_AUTH_CACHE_CONTROL_HELPER_DEFINED
#define NGX_HTTP_MARKDOWN_AUTH_CACHE_CONTROL_HELPER_DEFINED 1

/*
 * Keep the standalone header harness and production translation units on
 * the same final-header authentication decision. Production includes this
 * file after filter_module.h, which supplies the identical helper first;
 * the guard prevents a duplicate static definition there. The standalone
 * harness supplies a test adapter for the authentication implementation.
 */
static ngx_int_t
ngx_http_markdown_auth_cache_control_required(
    ngx_http_request_t *r, const ngx_http_markdown_conf_t *conf,
    ngx_flag_t *required)
{
    if (required == NULL) {
        return NGX_ERROR;
    }

    if (r == NULL) {
        return NGX_ERROR;
    }

    *required = (conf != NULL
                 && ngx_http_markdown_is_authenticated(r, conf));

    return NGX_OK;
}

#endif /* NGX_HTTP_MARKDOWN_AUTH_CACHE_CONTROL_HELPER_DEFINED */

/*
 * Include the header plan header for the atomic apply function.
 * In standalone test mode, the test harness provides its own stub.
 */
#ifndef NGX_HTTP_MARKDOWN_HEADERS_STANDALONE_TYPES_H
#include "ngx_http_markdown_header_plan.h"
#endif

#ifndef NGX_HTTP_MARKDOWN_SPRINTF_TOKEN
#define NGX_HTTP_MARKDOWN_SPRINTF_TOKEN(buf, token_count) \
    ngx_sprintf((buf), "%ui", (token_count))
#endif

#ifndef ngx_tolower
#define ngx_tolower(c) ((u_char) ((c) >= 'A' && (c) <= 'Z' ? ((c) | 0x20) : (c)))
#endif

static u_char ngx_http_markdown_hdr_vary[] = "Vary";
static u_char ngx_http_markdown_hdr_accept[] = "Accept";
static u_char ngx_http_markdown_vary_wildcard[] = "*";
static u_char ngx_http_markdown_hdr_etag[] = "ETag";
static u_char ngx_http_markdown_hdr_content_encoding[] = "Content-Encoding";
static u_char ngx_http_markdown_hdr_accept_ranges[] = "Accept-Ranges";
static u_char ngx_http_markdown_hdr_token_count[] = "X-Markdown-Tokens";
static u_char ngx_http_markdown_hdr_last_modified[] = "Last-Modified";
u_char ngx_http_markdown_content_type[] = NGX_HTTP_MARKDOWN_CONTENT_TYPE_LITERAL;
static u_char ngx_http_markdown_vary_suffix[] = ", Accept";

/*
 * Case-insensitive comparison of up to n bytes from two byte strings.
 *
 * Like ngx_strncasecmp, this function compares raw byte pointers and
 * returns early when both characters are NUL (treating it as a match
 * boundary).  Unlike a strict n-byte comparison, encountering NUL in
 * both strings before n bytes yields 0 even if the strings differ
 * beyond the NUL.  This mirrors strncasecmp semantics.
 *
 * Returns 0 when the compared bytes match (case-insensitively) or
 * both bytes are NUL, or the difference of the first mismatching
 * lowercase byte pair.
 *
 * Parameters:
 *   s1 - first byte string
 *   s2 - second byte string
 *   n  - number of bytes to compare
 *
 * Returns:
 *   0 if equal, negative if s1 < s2, positive if s1 > s2
 */
static ngx_int_t
ngx_http_markdown_strncasecmp_const(const u_char *s1, const u_char *s2, size_t n)
{
    ngx_uint_t c1;
    ngx_uint_t c2;

    while (n != 0) {
        c1 = (ngx_uint_t) *s1++;
        c2 = (ngx_uint_t) *s2++;
        c1 = ngx_tolower(c1);
        c2 = ngx_tolower(c2);

        if (c1 == c2) {
            if (c1 == 0) {
                return 0;
            }

            n--;
            continue;
        }

        return c1 - c2;
    }

    return 0;
}

/*
 * Search for a response header by name within a header list part.
 *
 * Walks the linked list of ngx_list_part_t nodes starting from
 * the given part, performing case-insensitive name comparison.
 *
 * part     - first list part to search
 * name     - header name to match (case-insensitive)
 * name_len - length of the header name
 *
 * Returns:
 *   pointer to the matching ngx_table_elt_t on success
 *   NULL if no header with the given name is found
 */
static ngx_table_elt_t *
ngx_http_markdown_find_header_in_part(ngx_list_part_t *part,
                                      const u_char *name,
                                      size_t name_len)
{
    while (part != NULL) {
        ngx_table_elt_t *headers;
        ngx_uint_t i;

        headers = part->elts;
        if (part->nelts != 0 && headers == NULL) {
            return NULL;
        }
        i = 0;
        while (i < part->nelts) {
            if (headers[i].hash == 0) {
                i++;
                continue;
            }

            if (headers[i].key.len == name_len
                && ngx_http_markdown_strncasecmp_const(headers[i].key.data,
                                                       name,
                                                       name_len)
                   == 0)
            {
                return &headers[i];
            }
            i++;
        }

        part = part->next;
    }

    return NULL;
}

/*
 * Search for a response header by name in the request's output headers.
 *
 * Convenience wrapper around ngx_http_markdown_find_header_in_part
 * that starts from r->headers_out.headers.part.
 *
 * r        - current HTTP request
 * name     - header name to match (case-insensitive)
 * name_len - length of the header name
 *
 * Returns:
 *   pointer to the matching ngx_table_elt_t on success
 *   NULL if the header list is empty or no match is found
 */
static ngx_table_elt_t *
ngx_http_markdown_find_header(ngx_http_request_t *r, const u_char *name, size_t name_len)
{
    return ngx_http_markdown_find_header_in_part(&r->headers_out.headers.part,
                                                 name, name_len);
}


/*
 * Whether any ACTIVE response header with the given name satisfies the
 * token predicate.  Multiple same-name fields are legal in HTTP, so a
 * predicate decided from one field alone ignores what the others declare.
 *
 * r          - current HTTP request
 * name       - header name to match (case-insensitive)
 * name_len   - length of the header name
 * predicate  - called with each active entry's value; non-zero matches
 *
 * Returns:
 *   1 when any active entry matches, 0 otherwise
 */
static ngx_flag_t
ngx_http_markdown_any_header_value_matches(ngx_http_request_t *r,
    const u_char *name, size_t name_len,
    ngx_flag_t (*predicate)(const ngx_str_t *))
{
    ngx_list_part_t  *part;
    const ngx_table_elt_t  *headers;

    part = &r->headers_out.headers.part;
    while (part != NULL) {
        headers = part->elts;
        if (part->nelts != 0 && headers == NULL) {
            return 0;
        }
        for (ngx_uint_t i = 0; i < part->nelts; i++) {
            if (headers[i].hash == 0) {
                continue;
            }
            if (headers[i].key.len == name_len
                && ngx_http_markdown_strncasecmp_const(headers[i].key.data,
                                                       name, name_len) == 0
                && predicate(&headers[i].value))
            {
                return 1;
            }
        }
        part = part->next;
    }
    return 0;
}

/*
 * Invalidate response headers by name within a header list part.
 *
 * Walks the linked list of ngx_list_part_t nodes and sets hash = 0
 * on each matching header, which marks it as removed in NGINX's
 * header output. Optionally stops after the first match and emits
 * a debug log message.
 *
 * r                - current HTTP request (used for logging)
 * part             - first list part to search
 * name             - header name to match (case-insensitive)
 * name_len         - length of the header name
 * stop_after_first - if 1, return after invalidating the first match
 * log_message      - debug message to log per invalidation, or NULL
 */
static void
ngx_http_markdown_invalidate_headers_in_part(const ngx_http_request_t *r,
                                             ngx_list_part_t *part,
                                             const u_char *name,
                                             size_t name_len,
                                             ngx_flag_t stop_after_first,
                                             const char *log_message)
{
    while (part != NULL) {
        ngx_table_elt_t *headers;
        ngx_uint_t i;

        headers = part->elts;
        if (part->nelts != 0 && headers == NULL) {
            return;
        }
        i = 0;
        while (i < part->nelts) {
            if (headers[i].hash == 0) {
                i++;
                continue;
            }

            if (headers[i].key.len != name_len
                || ngx_http_markdown_strncasecmp_const(headers[i].key.data,
                                                       name,
                                                       name_len)
                   != 0)
            {
                i++;
                continue;
            }

            headers[i].hash = 0;
            if (log_message != NULL && r != NULL
                && r->connection != NULL && r->connection->log != NULL)
            {
                ngx_log_debug0(NGX_LOG_DEBUG_HTTP, r->connection->log, 0, log_message);
            }

            if (stop_after_first) {
                return;
            }
            i++;
        }

        part = part->next;
    }
}

/*
 * Invalidate response headers by name in the request's output headers.
 *
 * Convenience wrapper around ngx_http_markdown_invalidate_headers_in_part
 * that starts from r->headers_out.headers.part.
 *
 * r                - current HTTP request
 * name             - header name to match (case-insensitive)
 * name_len         - length of the header name
 * stop_after_first - if 1, stop after invalidating the first match
 * log_message      - debug message to log per invalidation, or NULL
 */
static void
ngx_http_markdown_invalidate_headers(ngx_http_request_t *r,
                                     const u_char *name,
                                     size_t name_len,
                                     ngx_flag_t stop_after_first,
                                     const char *log_message)
{
    ngx_http_markdown_invalidate_headers_in_part(r, &r->headers_out.headers.part,
                                                 name, name_len, stop_after_first,
                                                 log_message);
}

/*
 * Invalidate every entry in r->headers_out.trailers.
 *
 * The response trailer list is a second, independent ngx_list_t
 * (headers_out.trailers) that HTTP/2/3 and chunked encodings emit
 * WITHOUT requiring an HTTP/1.1 `Trailer` declaration header.  After an
 * HTML->Markdown representation change, upstream trailers (Content-Digest,
 * Repr-Digest, Digest, Content-MD5, X-Markdown-Tokens, ...) describe the
 * source HTML body and must not be propagated; invalidating the `Trailer`
 * declaration header alone is insufficient (HTTP/2/3 do not depend on it).
 *
 * The output filters (ngx_http_chunked_filter_module,
 * ngx_http_v2_filter_module) skip entries whose hash == 0, so marking
 * every entry hash=0 fully suppresses the trailer block.
 *
 * r - current HTTP request
 */
void
ngx_http_markdown_clear_trailers(ngx_http_request_t *r)
{
    ngx_list_part_t  *part;
    ngx_table_elt_t  *elts;

    part = &r->headers_out.trailers.part;

    while (part != NULL) {
        elts = part->elts;
        if (part->nelts != 0 && elts == NULL) {
            return;
        }
        for (ngx_uint_t i = 0; i < part->nelts; i++) {
            elts[i].hash = 0;
        }
        part = part->next;
    }

    ngx_log_debug0(NGX_LOG_DEBUG_HTTP, r->connection->log, 0,
                   "markdown: cleared upstream response trailers "
                   "(representation change)");
}

/*
 * Check whether a comma-separated header value contains a specific token.
 *
 * Parses the value as a comma-delimited list, trims whitespace from
 * each token, and performs case-insensitive comparison against the
 * target token.
 *
 * value     - the header value string to search
 * token     - the token to look for (case-insensitive)
 * token_len - length of the token
 *
 * Returns:
 *   1 if the token is found in the CSV list
 *   0 otherwise
 */
static ngx_flag_t
ngx_http_markdown_contains_csv_token(const ngx_str_t *value,
                                     const u_char *token,
                                     size_t token_len)
{
    size_t i;

    i = 0;
    while (i < value->len) {
        size_t start;
        size_t end;

        while (i < value->len
               && (value->data[i] == ' ' || value->data[i] == '\t'
                   || value->data[i] == ','))
        {
            i++;
        }

        start = i;
        while (i < value->len && value->data[i] != ',') {
            i++;
        }
        end = i;

        while (end > start
               && (value->data[end - 1] == ' '
                   || value->data[end - 1] == '\t'))
        {
            end--;
        }

        if (end - start == token_len
            && ngx_http_markdown_strncasecmp_const(value->data + start,
                                                   token,
                                                   token_len)
               == 0)
        {
            return 1;
        }

        if (i < value->len) {
            i++;
        }
    }

    return 0;
}

/*
 * Token predicates for the multi-Vary scan.  Each takes one header value
 * and reports whether it carries the token the caller is deciding on.
 *
 * value - header value to inspect
 *
 * Returns:
 *   1 when the token is present, 0 otherwise
 */
static ngx_flag_t
ngx_http_markdown_value_has_accept_token(const ngx_str_t *value)
{
    return ngx_http_markdown_contains_csv_token(value,
        ngx_http_markdown_hdr_accept,
        sizeof(ngx_http_markdown_hdr_accept) - 1);
}


static ngx_flag_t
ngx_http_markdown_value_has_wildcard_token(const ngx_str_t *value)
{
    return ngx_http_markdown_contains_csv_token(value,
        ngx_http_markdown_vary_wildcard,
        sizeof(ngx_http_markdown_vary_wildcard) - 1);
}


/*
 * Add or append "Accept" to the Vary response header.
 *
 * If no Vary header exists, creates one with value "Accept".
 * If a Vary header exists but does not already contain the
 * "Accept" token, appends ", Accept" to the existing value.
 * Skips modification if "Accept" is already present.
 * Skips modification when the value contains the "*" member:
 * RFC 9110 section 12.5.5 — a Vary list with "*" already states
 * the response cannot be reused without revalidation, so the
 * metadata is representation-complete as-is.
 *
 * r - current HTTP request
 *
 * Returns:
 *   NGX_OK    on success (header added, appended, already present,
 *             or wildcard present)
 *   NGX_ERROR on allocation failure or overflow
 */
ngx_int_t
ngx_http_markdown_add_vary_accept(ngx_http_request_t *r)
{
    ngx_table_elt_t *vary;
    ngx_table_elt_t *h;
    u_char *p;
    size_t len;

    vary = ngx_http_markdown_find_header(r,
                                         ngx_http_markdown_hdr_vary,
                                         sizeof(ngx_http_markdown_hdr_vary) - 1);

    if (vary == NULL) {
        h = ngx_list_push(&r->headers_out.headers);
        if (h == NULL) {
            return NGX_ERROR;
        }

        h->hash = 1;
        h->key.data = ngx_http_markdown_hdr_vary;
        h->key.len = sizeof(ngx_http_markdown_hdr_vary) - 1;
        h->value.data = ngx_http_markdown_hdr_accept;
        h->value.len = sizeof(ngx_http_markdown_hdr_accept) - 1;

        ngx_log_debug0(NGX_LOG_DEBUG_HTTP, r->connection->log, 0,
                      "markdown: added Vary: Accept header");
        return NGX_OK;
    }

    /* Multiple active Vary fields are legal (Vary: User-Agent + Vary: *),
     * so the token checks span every active entry: a later field's Accept
     * makes the append redundant, and a later field's wildcard makes it
     * unnecessary. */
    if (ngx_http_markdown_any_header_value_matches(r,
            ngx_http_markdown_hdr_vary, sizeof(ngx_http_markdown_hdr_vary) - 1,
            ngx_http_markdown_value_has_accept_token))
    {
        NGX_HTTP_MARKDOWN_LOG_DEBUG1(NGX_LOG_DEBUG_HTTP, r->connection->log, 0,
                                     "markdown: Vary header already contains Accept: \"%V\"",
                                     &vary->value);
        return NGX_OK;
    }

    /* RFC 9110 section 12.5.5: a Vary list containing "*" already makes
     * the response non-reusable without revalidation; appending Accept
     * would change metadata without adding information. No-op exactly
     * like the Accept-present branch above. */
    if (ngx_http_markdown_any_header_value_matches(r,
            ngx_http_markdown_hdr_vary, sizeof(ngx_http_markdown_hdr_vary) - 1,
            ngx_http_markdown_value_has_wildcard_token))
    {
        NGX_HTTP_MARKDOWN_LOG_DEBUG1(NGX_LOG_DEBUG_HTTP, r->connection->log, 0,
                                     "markdown: Vary header wildcard present, "
                                     "leaving value unchanged: \"%V\"",
                                     &vary->value);
        return NGX_OK;
    }

    if (vary->value.len > ((size_t) -1) - (sizeof(ngx_http_markdown_vary_suffix) - 1)) {
        return NGX_ERROR;
    }

    len = vary->value.len + sizeof(ngx_http_markdown_vary_suffix) - 1;
    p = ngx_pnalloc(r->pool, len);
    if (p == NULL) {
        return NGX_ERROR;
    }

    p = ngx_cpymem(p, vary->value.data, vary->value.len);
    p = ngx_cpymem(p,
                   ngx_http_markdown_vary_suffix,
                   sizeof(ngx_http_markdown_vary_suffix) - 1);

    vary->value.data = p - len;
    vary->value.len = len;

    NGX_HTTP_MARKDOWN_LOG_DEBUG1(NGX_LOG_DEBUG_HTTP, r->connection->log, 0,
                                 "markdown: updated Vary header: \"%V\"",
                                 &vary->value);

    return NGX_OK;
}

/*
 * Set or clear the ETag response header.
 *
 * First invalidates all existing ETag headers in the output list.
 * If etag is NULL or etag_len is 0, clears r->headers_out.etag
 * (removes the ETag). Otherwise, allocates a new header entry
 * with the provided ETag value.
 *
 * r        - current HTTP request
 * etag     - ETag value bytes, or NULL to clear
 * etag_len - length of the ETag value
 *
 * Returns:
 *   NGX_OK    on success
 *   NGX_ERROR on allocation failure
 */
ngx_int_t
ngx_http_markdown_set_etag(ngx_http_request_t *r, const u_char *etag, size_t etag_len)
{
    ngx_table_elt_t *h;

    ngx_http_markdown_invalidate_headers(r,
                                         ngx_http_markdown_hdr_etag,
                                         sizeof(ngx_http_markdown_hdr_etag) - 1,
                                         0,
                                         NULL);

    if (etag == NULL || etag_len == 0) {
        r->headers_out.etag = NULL;
        return NGX_OK;
    }

    h = ngx_list_push(&r->headers_out.headers);
    if (h == NULL) {
        return NGX_ERROR;
    }

    h->hash = 1;
    h->key.data = ngx_http_markdown_hdr_etag;
    h->key.len = sizeof(ngx_http_markdown_hdr_etag) - 1;

    h->value.data = ngx_pnalloc(r->pool, etag_len);
    if (h->value.data == NULL) {
        /*
         * ngx_list_push does not zero the slot.  Leave the entry inert so a
         * caller that does not roll the header list back cannot emit an
         * uninitialized value length.
         */
        h->hash = 0;
        h->key.data = NULL;
        h->key.len = 0;
        h->value.len = 0;
        return NGX_ERROR;
    }

    ngx_memcpy(h->value.data, etag, etag_len);
    h->value.len = etag_len;
    r->headers_out.etag = h;

    NGX_HTTP_MARKDOWN_LOG_DEBUG1(NGX_LOG_DEBUG_HTTP, r->connection->log, 0,
                                 "markdown: set ETag: \"%V\"", &h->value);

    return NGX_OK;
}

/*
 * Remove the Content-Encoding response header.
 *
 * Clears r->headers_out.content_encoding and invalidates the
 * matching Content-Encoding entries in the output header list.
 * Called after decompression so the downstream response does
 * not claim a transfer encoding that no longer applies.
 *
 * r - current HTTP request
 */
ngx_int_t
ngx_http_markdown_remove_content_encoding(ngx_http_request_t *r)
{
    r->headers_out.content_encoding = NULL;

    ngx_http_markdown_invalidate_headers(r,
                                         ngx_http_markdown_hdr_content_encoding,
                                         sizeof(ngx_http_markdown_hdr_content_encoding) - 1,
                                         0,
                                         "markdown: removed Content-Encoding header");
    return NGX_OK;
}

/*
 * Apply the Markdown representation Content-Type to a response.
 *
 * NGINX can carry Content-Type both as the dedicated
 * r->headers_out.content_type field and as ordinary entries in the
 * headers_out.headers list (e.g. when upstream or an earlier filter
 * pushed one explicitly).  If a stale list entry survives a
 * representation change, the response emits two Content-Type headers.
 * Every representation-change path (fullcov HeaderPlan, stream commit,
 * 304, HEAD) must therefore delete all list entries before pointing
 * the dedicated field at the Markdown media type.
 *
 * Also clears the lowercased/hash cache of the upstream media type:
 * the header filter matches against content_type_lowcase/hash, so a
 * stale text/html cache would let downstream matching (e.g. gzip or
 * SSI) treat the Markdown response as HTML.
 *
 * Infallible: list invalidation and pointer/scalar assignment only.
 *
 * r - current HTTP request
 */
void
ngx_http_markdown_set_representation_content_type(ngx_http_request_t *r)
{
    static u_char  hdr_content_type[] = "Content-Type";

    ngx_http_markdown_invalidate_headers(r,
                                         hdr_content_type,
                                         sizeof(hdr_content_type) - 1,
                                         0,
                                         "markdown: removed stale Content-Type header");

    /* Point at the Markdown media type a GET conversion would select,
     * using the shared writable array so all paths reference the same
     * storage.  NGX_HTTP_MARKDOWN_CONTENT_TYPE_LEN is defined by
     * ngx_http_markdown_filter_module.h, which every production TU
     * includes before this header. */
    r->headers_out.content_type.data = ngx_http_markdown_content_type;
    r->headers_out.content_type.len = NGX_HTTP_MARKDOWN_CONTENT_TYPE_LEN;
    r->headers_out.content_type_len = NGX_HTTP_MARKDOWN_CONTENT_TYPE_LEN;
    r->headers_out.charset.len = NGX_HTTP_MARKDOWN_CHARSET_LEN;
    r->headers_out.charset.data =
        (u_char *) NGX_HTTP_MARKDOWN_CHARSET_LITERAL;
    r->headers_out.content_type_lowcase = NULL;
    r->headers_out.content_type_hash = 0;
}

/*
 * Full-coverage HeaderPlan prepare/commit for full-buffer conversion.
 *
 * 0.9.2 two-phase protocol (Requirement 9, Properties 14–15):
 *
 *   PREPARE PHASE — performs ALL fallible operations:
 *     - Rust FFI plan build and atomic apply (Content-Type delete-all,
 *       Content-Encoding delete-all, Content-Length delete-all, ETag
 *       placeholder)
 *     - ETag header allocation and value copy
 *     - Vary: Accept lookup, dedup, and append allocation
 *     - X-Markdown-Tokens header allocation and value formatting
 *     - Cache-Control in-place value rewrite (auth) with allocation
 *     A bounded transaction snapshot is taken before the first operation.
 *     Prepare is therefore NOT a no-mutation phase: the plan apply
 *     invalidates matching entries (hash==0, removed from the response)
 *     and the helpers rewrite or append entries.  Those mutations are
 *     permitted only because the snapshot precedes them: ANY failure
 *     restores the snapshot exactly, leaving the pre-conversion
 *     representation intact.  Rust-owned plan resources are freed and
 *     `header_plan_apply_error` is logged on the failure path.
 *
 *   COMMIT PHASE — pointer/scalar assignment only, zero allocations,
 *     unconditional success after successful prepare:
 *     - Content-Type dedicated field assignment
 *     - ETag header entry populated from pre-allocated memory
 *     - Vary header entry populated or value pointer swapped
 *     - Content-Length numeric field set
 *     - X-Markdown-Tokens entry populated from pre-allocated memory
 *     - Accept-Ranges invalidation (hash=0, pointer clear)
 *     - Content-Encoding pointer clear
 *
 *   Cache-Control rewrites (value rewrite/append) are applied in-place
 *   during the PREPARE phase; the commit phase never touches them.
 *
 *   Nothing occurs between commit and ngx_http_send_header.
 *
 * Exception inventory (<5 entries):
 *   - Metrics endpoint (full response synthesis)
 *   - Diagnostics endpoint (full response synthesis)
 *   No postcommit HeaderPlan exception — postcommit body errors do NOT
 *   produce new status/header modifications.
 *
 * r      - current HTTP request
 * result - completed MarkdownResult from the Rust converter
 * conf   - location configuration
 *
 * Returns:
 *   NGX_OK    on success (all headers committed)
 *   NGX_ERROR on prepare failure (headers restored, plan freed,
 *             header_plan_apply_error logged)
 */

/*
 * Bounded transaction snapshot for full-buffer header preparation.
 *
 * The individual header helpers have their own prepare/commit behavior, but
 * the full-buffer path combines several helpers and the authentication
 * policy still has in-place rewrites.  Snapshot all existing header
 * entries and dedicated response fields before the first helper so any
 * prepare failure can restore the exact pre-conversion representation.
 * Newly pushed list slots are made unreachable by restoring the saved list
 * metadata, including the original last part's next pointer.  The snapshot
 * is bounded to keep request-path allocation explicit and predictable.
 */
#define NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_MAX_ENTRIES  1024

typedef struct {
    ngx_table_elt_t   saved;
} ngx_http_markdown_header_snapshot_entry_t;

typedef struct {
    ngx_http_headers_out_t  headers_out;
    unsigned int            allow_ranges;
    ngx_http_markdown_header_snapshot_entry_t  *entries;
    ngx_uint_t              entry_count;
    ngx_list_part_t        *original_last;
    ngx_uint_t              original_last_nelts;
    ngx_list_part_t        *original_last_next;
} ngx_http_markdown_header_snapshot_t;


/**
 * Captures the response-header state needed to roll back a header update.
 *
 * @param r Request whose response headers are captured.
 * @param snapshot Destination for the captured header state.
 * @returns NGX_OK on success, or NGX_ERROR if the header list exceeds the snapshot limit, allocation fails, or a nonempty part has no element storage.
 */
static ngx_int_t
ngx_http_markdown_header_snapshot_prepare(
    ngx_http_request_t *r,
    ngx_http_markdown_header_snapshot_t *snapshot)
{
    ngx_list_part_t  *part;
    const ngx_table_elt_t  *headers;
    ngx_uint_t        count;

    ngx_memzero(snapshot, sizeof(*snapshot));
    snapshot->headers_out = r->headers_out;
    snapshot->allow_ranges = r->allow_ranges ? 1U : 0U;
    snapshot->original_last = r->headers_out.headers.last;
    if (snapshot->original_last != NULL) {
        snapshot->original_last_nelts = snapshot->original_last->nelts;
        snapshot->original_last_next = snapshot->original_last->next;
    }

    count = 0;
    for (part = &r->headers_out.headers.part;
         part != NULL;
         part = part->next)
    {
        if (part->nelts > NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_MAX_ENTRIES
            - count)
        {
            return NGX_ERROR;
        }
        count += part->nelts;
    }

    snapshot->entry_count = count;
    if (count == 0) {
        return NGX_OK;
    }

    snapshot->entries = ngx_pnalloc(r->pool,
        (size_t) count * sizeof(ngx_http_markdown_header_snapshot_entry_t));
    if (snapshot->entries == NULL) {
        return NGX_ERROR;
    }

    count = 0;
    for (part = &r->headers_out.headers.part;
         part != NULL;
         part = part->next)
    {
        if (part->nelts > 0 && part->elts == NULL) {
            return NGX_ERROR;
        }

        headers = part->elts;
        for (ngx_uint_t i = 0; i < part->nelts; i++) {
            snapshot->entries[count].saved = headers[i];
            count++;
        }
    }

    return NGX_OK;
}


/**
 * Restores response headers and range settings from a saved snapshot.
 *
 * @param r Request whose response state is restored.
 * @param snapshot Snapshot containing the saved response state.
 * @return NGX_OK on success, or NGX_ERROR if the arguments or live header list are invalid.
 */
static ngx_int_t
ngx_http_markdown_header_snapshot_restore(
    ngx_http_request_t *r,
    const ngx_http_markdown_header_snapshot_t *snapshot)
{
    ngx_list_part_t  *part;
    ngx_table_elt_t  *headers;
    ngx_uint_t        restored;

    if (r == NULL || snapshot == NULL
        || (snapshot->entry_count != 0 && snapshot->entries == NULL))
    {
        return NGX_ERROR;
    }

    if (snapshot->original_last != NULL) {
        snapshot->original_last->nelts = snapshot->original_last_nelts;
        snapshot->original_last->next = snapshot->original_last_next;
    }

    r->headers_out = snapshot->headers_out;
    r->allow_ranges = snapshot->allow_ranges;

    /*
     * Validate the restored list before writing any saved elements.  NGINX
     * normally appends a new part without moving existing elements, but a
     * compatible list implementation may relocate a part while pushing.
     * Ordinal restoration avoids writing through snapshot-time element
     * pointers and rejects a truncated or malformed live list.
     */
    restored = 0;
    for (part = &r->headers_out.headers.part;
         part != NULL;
         part = part->next)
    {
        if (restored > snapshot->entry_count
            || part->nelts > snapshot->entry_count - restored
            || (part->nelts != 0 && part->elts == NULL))
        {
            return NGX_ERROR;
        }

        restored += part->nelts;
    }

    if (restored != snapshot->entry_count) {
        return NGX_ERROR;
    }

    restored = 0;
    for (part = &r->headers_out.headers.part;
         part != NULL;
         part = part->next)
    {
        headers = part->elts;
        for (ngx_uint_t i = 0; i < part->nelts; i++) {
            headers[i] = snapshot->entries[restored].saved;
            restored++;
        }
    }

    return NGX_OK;
}


/**
 * Restores a saved response-header snapshot and reports restoration failure.
 *
 * @param r Request whose response headers are restored.
 * @param snapshot Saved response-header state to restore.
 * @return NGX_OK on success; NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED if restoration fails.
 */
static ngx_int_t
ngx_http_markdown_header_snapshot_restore_status(
    ngx_http_request_t *r,
    const ngx_http_markdown_header_snapshot_t *snapshot)
{
    if (ngx_http_markdown_header_snapshot_restore(r, snapshot) != NGX_OK) {
        return NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED;
    }

    return NGX_OK;
}


/*
 * Prepared state for the full-coverage commit phase.
 * All memory referenced here is allocated from r->pool during prepare.
 * The commit phase consumes these fields via assignment only.
 */
typedef struct {
    /* ETag: pre-allocated header slot and value copy */
    ngx_flag_t          has_etag;
    ngx_table_elt_t    *etag_header;       /* pushed inert slot or NULL */
    u_char             *etag_value_data;    /* pool copy of ETag bytes */
    size_t              etag_value_len;

    /* Vary: Accept */
    ngx_flag_t          vary_needs_new;     /* no existing Vary: push new */
    ngx_flag_t          vary_needs_append;  /* existing Vary: append Accept */
    ngx_flag_t          vary_already_has;   /* existing Vary already has Accept */
    ngx_table_elt_t    *vary_header;        /* new slot or existing entry */
    u_char             *vary_value_data;    /* pool copy of new/appended value */
    size_t              vary_value_len;

    /* X-Markdown-Tokens */
    ngx_flag_t          has_token_header;
    ngx_table_elt_t    *token_header;       /* pushed inert slot */
    u_char             *token_value_data;   /* pool-formatted decimal */
    size_t              token_value_len;

} ngx_http_markdown_fullcov_prepared_t;


/*
 * Prepare ETag: invalidate stale entries, push inert slot, copy value.
 *
 * Returns NGX_OK on success (or no-op when ETag not needed),
 * NGX_ERROR on allocation failure.
 */
static ngx_int_t
ngx_http_markdown_fullcov_prepare_etag(ngx_http_request_t *r,
    const struct MarkdownResult *result,
    const ngx_http_markdown_conf_t *conf,
    ngx_http_markdown_fullcov_prepared_t *prep)
{
    static u_char  utf8[] = "utf-8";
    ngx_table_elt_t  *h;

    ngx_http_markdown_invalidate_headers(r,
        ngx_http_markdown_hdr_etag,
        sizeof(ngx_http_markdown_hdr_etag) - 1,
        0, NULL);
    r->headers_out.etag = NULL;

    if (!conf->policy.generate_etag
        || result->etag == NULL
        || result->etag_len == 0)
    {
        return NGX_OK;
    }

    /*
     * If downstream charset transcoding overrides charset to a non-UTF-8
     * encoding, suppress ETag so the wire payload is not paired with a stale
     * UTF-8-derived validator.
     */
    if (r->headers_out.override_charset != NULL
        && r->headers_out.override_charset->len > 0
        && (r->headers_out.override_charset->len != 5
            || ngx_strncasecmp(r->headers_out.override_charset->data,
                               utf8, 5) != 0))
    {
        return NGX_OK;
    }

    h = ngx_list_push(&r->headers_out.headers);
    if (h == NULL) {
        return NGX_ERROR;
    }

    /* Inert until commit (Rule 40: hash==0 filtered everywhere) */
    h->hash = 0;
    h->key.data = NULL;
    h->key.len = 0;
    h->value.data = NULL;
    h->value.len = 0;

    prep->etag_value_data = ngx_pnalloc(r->pool, result->etag_len);
    if (prep->etag_value_data == NULL) {
        return NGX_ERROR;
    }

    ngx_memcpy(prep->etag_value_data, result->etag, result->etag_len);
    prep->etag_value_len = result->etag_len;
    prep->etag_header = h;
    prep->has_etag = 1;

    return NGX_OK;
}


/*
 * Prepare Vary: Accept — lookup, dedup, push inert slot or allocate
 * appended value.
 *
 * A Vary value that already contains the Accept token, or the "*"
 * member (RFC 9110 section 12.5.5 — the response is already
 * non-reusable without revalidation), is left unchanged: the
 * already-has flag makes the commit phase skip the value swap.
 *
 * Returns NGX_OK on success, NGX_ERROR on allocation/overflow failure.
 */
static ngx_int_t
ngx_http_markdown_fullcov_prepare_vary(ngx_http_request_t *r,
    ngx_http_markdown_fullcov_prepared_t *prep)
{
    ngx_table_elt_t  *vary;
    ngx_table_elt_t  *h;
    u_char           *p;
    size_t            len;

    vary = ngx_http_markdown_find_header(r,
        ngx_http_markdown_hdr_vary,
        sizeof(ngx_http_markdown_hdr_vary) - 1);

    if (vary == NULL) {
        h = ngx_list_push(&r->headers_out.headers);
        if (h == NULL) {
            return NGX_ERROR;
        }

        h->hash = 0;
        h->key.data = NULL;
        h->key.len = 0;
        h->value.data = NULL;
        h->value.len = 0;

        prep->vary_needs_new = 1;
        prep->vary_header = h;
        prep->vary_value_data = ngx_http_markdown_hdr_accept;
        prep->vary_value_len = sizeof(ngx_http_markdown_hdr_accept) - 1;
        return NGX_OK;
    }

    /* Multiple active Vary fields are legal: a later field's Accept or
     * wildcard decides the same way the first field's does. */
    if (ngx_http_markdown_any_header_value_matches(r,
            ngx_http_markdown_hdr_vary, sizeof(ngx_http_markdown_hdr_vary) - 1,
            ngx_http_markdown_value_has_accept_token))
    {
        prep->vary_already_has = 1;
        prep->vary_header = vary;
        return NGX_OK;
    }

    /* RFC 9110 section 12.5.5: "*" already makes the response
     * non-reusable without revalidation; leave the value unchanged. */
    if (ngx_http_markdown_any_header_value_matches(r,
            ngx_http_markdown_hdr_vary, sizeof(ngx_http_markdown_hdr_vary) - 1,
            ngx_http_markdown_value_has_wildcard_token))
    {
        prep->vary_already_has = 1;
        prep->vary_header = vary;
        return NGX_OK;
    }

    /* Append ", Accept" to existing value */
    if (vary->value.len
        > ((size_t) -1) - (sizeof(ngx_http_markdown_vary_suffix) - 1))
    {
        return NGX_ERROR;
    }

    len = vary->value.len + sizeof(ngx_http_markdown_vary_suffix) - 1;
    p = ngx_pnalloc(r->pool, len);
    if (p == NULL) {
        return NGX_ERROR;
    }

    ngx_memcpy(p, vary->value.data, vary->value.len);
    ngx_memcpy(p + vary->value.len,
        ngx_http_markdown_vary_suffix,
        sizeof(ngx_http_markdown_vary_suffix) - 1);

    prep->vary_needs_append = 1;
    prep->vary_header = vary;
    prep->vary_value_data = p;
    prep->vary_value_len = len;

    return NGX_OK;
}


/*
 * Prepare X-Markdown-Tokens: push inert slot, format decimal value.
 *
 * Returns NGX_OK on success (or no-op when tokens disabled/zero),
 * NGX_ERROR on allocation failure.
 */
static ngx_int_t
ngx_http_markdown_fullcov_prepare_token(ngx_http_request_t *r,
    const struct MarkdownResult *result,
    const ngx_http_markdown_conf_t *conf,
    ngx_http_markdown_fullcov_prepared_t *prep)
{
    ngx_table_elt_t  *h;
    u_char           *p;

    if (!conf->token_estimate || result->token_estimate == 0) {
        return NGX_OK;
    }

    h = ngx_list_push(&r->headers_out.headers);
    if (h == NULL) {
        return NGX_ERROR;
    }

    h->hash = 0;
    h->key.data = NULL;
    h->key.len = 0;
    h->value.data = NULL;
    h->value.len = 0;

    p = ngx_pnalloc(r->pool, NGX_INT32_LEN);
    if (p == NULL) {
        return NGX_ERROR;
    }

    prep->token_value_data = p;
    prep->token_value_len = (size_t)
        (NGX_HTTP_MARKDOWN_SPRINTF_TOKEN(p, result->token_estimate) - p);
    prep->token_header = h;
    prep->has_token_header = 1;

    return NGX_OK;
}


/*
 * Commit all prepared header mutations (infallible, zero allocations).
 */
static void
ngx_http_markdown_fullcov_commit(ngx_http_request_t *r,
    const struct MarkdownResult *result,
    const ngx_http_markdown_fullcov_prepared_t *prep)
{
    /* C0: Invalidate upstream representation-integrity metadata BEFORE the
     * module pushes its own values to make the mutation contract uniform across paths. The 4 digest headers and any
     * upstream X-Markdown-Tokens describe the source HTML body; leaving
     * them on a converted response would make integrity-checking clients
     * validate the wrong bytes.  Streaming (stream_commit.c) and 304
     * (conditional.c) already strip these; this closes the full-buffer
     * path so the mutation contract is uniform. */
    static u_char  hdr_content_md5[] = "Content-MD5";
    static u_char  hdr_digest[] = "Digest";
    static u_char  hdr_content_digest[] = "Content-Digest";
    static u_char  hdr_repr_digest[] = "Repr-Digest";
    static u_char  hdr_token_count[] = "X-Markdown-Tokens";
    static u_char  hdr_trailer[] = "Trailer";
    static u_char  hdr_content_location[] = "Content-Location";

    ngx_http_markdown_invalidate_headers(r,
        hdr_content_md5, sizeof(hdr_content_md5) - 1, 0, NULL);
    ngx_http_markdown_invalidate_headers(r,
        hdr_digest, sizeof(hdr_digest) - 1, 0, NULL);
    ngx_http_markdown_invalidate_headers(r,
        hdr_content_digest, sizeof(hdr_content_digest) - 1, 0, NULL);
    ngx_http_markdown_invalidate_headers(r,
        hdr_repr_digest, sizeof(hdr_repr_digest) - 1, 0, NULL);
    /* X-Markdown-Tokens: invalidate the upstream (HTML) value.  If the
     * module's own token header is enabled (C5), the inert slot replaces
     * it with the Markdown value; otherwise the upstream value stays
     * invalidated. */
    ngx_http_markdown_invalidate_headers(r,
        hdr_token_count, sizeof(hdr_token_count) - 1, 0, NULL);
    /* Upstream trailers describe the HTML body (digests, token counts).
     * The converted response replaces the body, so the Trailer declaration
     * header must not be forwarded. */
    ngx_http_markdown_invalidate_headers(r,
        hdr_trailer, sizeof(hdr_trailer) - 1, 0, NULL);
    /* Content-Location: the source HTML representation's location is
     * stale once the body is converted to Markdown; a client resolving
     * it would fetch the original HTML.  Clear it so the converted
     * response never advertises the source representation. */
    ngx_http_markdown_invalidate_headers(r,
        hdr_content_location, sizeof(hdr_content_location) - 1, 0, NULL);
    /* Clear the actual trailer entries too: headers_out.trailers is an
     * independent list that HTTP/2/3 and chunked encodings emit without
     * an HTTP/1.1 Trailer declaration.  Suppress them so the Markdown
     * response never propagates source-HTML representation trailers. */
    ngx_http_markdown_clear_trailers(r);

    /* C1: Content-Type dedicated field and charset */
    ngx_http_markdown_set_representation_content_type(r);
    r->headers_out.content_encoding = NULL;

    /* C2: ETag — populate the pre-allocated inert slot */
    if (prep->has_etag) {
        prep->etag_header->key.data = ngx_http_markdown_hdr_etag;
        prep->etag_header->key.len = sizeof(ngx_http_markdown_hdr_etag) - 1;
        prep->etag_header->value.data = prep->etag_value_data;
        prep->etag_header->value.len = prep->etag_value_len;
        prep->etag_header->hash = 1;
        r->headers_out.etag = prep->etag_header;
    }

    /* C3: Vary: Accept — populate new slot or swap value pointer */
    if (prep->vary_needs_new) {
        prep->vary_header->key.data = ngx_http_markdown_hdr_vary;
        prep->vary_header->key.len = sizeof(ngx_http_markdown_hdr_vary) - 1;
        prep->vary_header->value.data = prep->vary_value_data;
        prep->vary_header->value.len = prep->vary_value_len;
        prep->vary_header->hash = 1;
    } else if (prep->vary_needs_append) {
        prep->vary_header->value.data = prep->vary_value_data;
        prep->vary_header->value.len = prep->vary_value_len;
    }

    /* C4: Content-Length — scalar assignment */
    ngx_http_clear_content_length(r);
    r->headers_out.content_length_n = result->markdown_len;

    /* C5: X-Markdown-Tokens — populate the pre-allocated inert slot */
    if (prep->has_token_header) {
        prep->token_header->key.data = ngx_http_markdown_hdr_token_count;
        prep->token_header->key.len =
            sizeof(ngx_http_markdown_hdr_token_count) - 1;
        prep->token_header->value.data = prep->token_value_data;
        prep->token_header->value.len = prep->token_value_len;
        prep->token_header->hash = 1;
    }

    /* C6: Accept-Ranges removal — scalar assignment */
    r->allow_ranges = 0;
    r->headers_out.accept_ranges = NULL;
    /* Invalidate every matching list entry (stop_after_first=0), matching
     * the ETag invalidation path: a duplicate upstream Accept-Ranges must
     * not survive in the headers list. */
    ngx_http_markdown_invalidate_headers(r,
        ngx_http_markdown_hdr_accept_ranges,
        sizeof(ngx_http_markdown_hdr_accept_ranges) - 1,
        0, NULL);

    /* C7: Last-Modified removal — the converted representation's weak
     * validator must not describe the source HTML mtime (decision G).
     * ETag (Markdown-derived, strong) is the sole validator for converted
     * responses; the 304 path must not restore the source mtime either.
     * Clear the typed pointer too: the header filter synthesizes
     * Last-Modified whenever last_modified_time != -1 AND
     * last_modified == NULL is false, so both fields must be reset. */
    r->headers_out.last_modified_time = (time_t) -1;
    r->headers_out.last_modified = NULL;
    ngx_http_markdown_invalidate_headers(r,
        ngx_http_markdown_hdr_last_modified,
        sizeof(ngx_http_markdown_hdr_last_modified) - 1,
        0, NULL);
}


/**
 * Updates response headers for the Markdown representation.
 *
 * Restores the original headers when a preparation step fails.
 *
 * @param r      Request whose response headers are updated.
 * @param result Markdown conversion result containing representation metadata.
 * @param conf   Module configuration controlling header generation.
 * @return NGX_OK on success, NGX_ERROR on preparation failure, or
 *         NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED if rollback fails.
 */
ngx_int_t
ngx_http_markdown_update_headers(ngx_http_request_t *r,
                                 const struct MarkdownResult *result,
                                 const ngx_http_markdown_conf_t *conf)
{
    ngx_int_t                              rc;
    ngx_flag_t                             auth_cache_control_required;
    struct FFIHeaderPlan                   plan;
    ngx_http_markdown_fullcov_prepared_t   prep;
    ngx_http_markdown_header_snapshot_t    snapshot;

    auth_cache_control_required = 0;

    if (r == NULL || result == NULL || conf == NULL) {
        return NGX_ERROR;
    }

    if (ngx_http_markdown_header_snapshot_prepare(r, &snapshot)
        != NGX_OK)
    {
        ngx_log_error(NGX_LOG_ERR, r->connection->log, 0,
            "markdown: header_plan_apply_error: "
            "header snapshot prepare failed");
        return NGX_ERROR;
    }

    ngx_memzero(&prep, sizeof(ngx_http_markdown_fullcov_prepared_t));

    /* ================================================================
     * PREPARE PHASE: all fallible operations plus the plan-driven
     * invalidations.  This phase is NOT free of r->headers_out mutation:
     * the FFI plan apply invalidates matching entries (Content-Type /
     * Content-Encoding / Content-Length set to hash==0) and later helpers
     * rewrite or append entries.  Those mutations are safe because the
     * bounded transaction snapshot above was taken first: every failure
     * below restores the snapshot exactly before returning, so an
     * aborted prepare leaves the pre-conversion representation intact.
     * ================================================================ */

    /* FFI plan (Content-Type/Encoding/Length delete-all, ETag placeholder). */
    markdown_header_plan_init(&plan);
    markdown_build_header_plan(
        ngx_http_markdown_content_type,
        NGX_HTTP_MARKDOWN_CONTENT_TYPE_LEN,
        (conf->policy.generate_etag
         && result->etag != NULL
         && result->etag_len > 0) ? 1 : 0,
        &plan);

    rc = ngx_http_markdown_apply_header_plan(r, &plan);
    if (rc != NGX_OK) {
        ngx_log_error(NGX_LOG_ERR, r->connection->log, 0,
            "markdown: header_plan_apply_error: "
            "FFI plan prepare aborted");
        if (ngx_http_markdown_header_snapshot_restore_status(r, &snapshot)
            != NGX_OK)
        {
            ngx_log_error(NGX_LOG_CRIT, r->connection->log, 0,
                "markdown: header snapshot restore failed");
            return NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED;
        }
        return NGX_ERROR;
    }

    /* ETag. */
    rc = ngx_http_markdown_fullcov_prepare_etag(r, result, conf, &prep);
    if (rc != NGX_OK) {
        ngx_log_error(NGX_LOG_ERR, r->connection->log, 0,
            "markdown: header_plan_apply_error: "
            "ETag prepare failed");
        if (ngx_http_markdown_header_snapshot_restore_status(r, &snapshot)
            != NGX_OK)
        {
            ngx_log_error(NGX_LOG_CRIT, r->connection->log, 0,
                "markdown: header snapshot restore failed");
            return NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED;
        }
        return NGX_ERROR;
    }

    /* Vary: Accept. */
    rc = ngx_http_markdown_fullcov_prepare_vary(r, &prep);
    if (rc != NGX_OK) {
        ngx_log_error(NGX_LOG_ERR, r->connection->log, 0,
            "markdown: header_plan_apply_error: "
            "Vary prepare failed");
        if (ngx_http_markdown_header_snapshot_restore_status(r, &snapshot)
            != NGX_OK)
        {
            ngx_log_error(NGX_LOG_CRIT, r->connection->log, 0,
                "markdown: header snapshot restore failed");
            return NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED;
        }
        return NGX_ERROR;
    }

    /* X-Markdown-Tokens. */
    rc = ngx_http_markdown_fullcov_prepare_token(r, result, conf, &prep);
    if (rc != NGX_OK) {
        ngx_log_error(NGX_LOG_ERR, r->connection->log, 0,
            "markdown: header_plan_apply_error: "
            "token header prepare failed");
        if (ngx_http_markdown_header_snapshot_restore_status(r, &snapshot)
            != NGX_OK)
        {
            ngx_log_error(NGX_LOG_CRIT, r->connection->log, 0,
                "markdown: header snapshot restore failed");
            return NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED;
        }
        return NGX_ERROR;
    }

    /* P5: Cache-Control auth modification */
    rc = ngx_http_markdown_auth_cache_control_required(
        r, conf, &auth_cache_control_required);
    if (rc == NGX_OK && auth_cache_control_required) {
        rc = ngx_http_markdown_modify_cache_control_for_auth(r);
    }
    if (rc != NGX_OK) {
        ngx_log_error(NGX_LOG_ERR, r->connection->log, 0,
            "markdown: header_plan_apply_error: "
            "Cache-Control auth modification failed");
        if (ngx_http_markdown_header_snapshot_restore_status(r, &snapshot)
            != NGX_OK)
        {
            ngx_log_error(NGX_LOG_CRIT, r->connection->log, 0,
                "markdown: header snapshot restore failed");
            return NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED;
        }
        return NGX_ERROR;
    }

    /* ================================================================
     * COMMIT PHASE: pointer/scalar assignment only, zero allocations,
     * unconditional success after successful prepare.
     * Nothing occurs between this commit and ngx_http_send_header.
     * ================================================================ */
    ngx_http_markdown_fullcov_commit(r, result, &prep);

    NGX_HTTP_MARKDOWN_LOG_DEBUG1(NGX_LOG_DEBUG_HTTP,
        r->connection->log, 0,
        "markdown: headers committed (full-coverage); "
        "Content-Length: %uz",
        result->markdown_len);

    return NGX_OK;
}

/**
 * Rewrites HEAD response headers to describe the negotiated Markdown representation.
 *
 * Removes source representation metadata and body-derived fields, sets the
 * Markdown content type, and adds `Vary: Accept`.
 *
 * @param r Current HTTP request.
 * @return NGX_OK on success; NGX_ERROR if header preparation or allocation
 * fails; NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED if the snapshot
 * cannot be restored.
 */
ngx_int_t
ngx_http_markdown_head_representation_headers(ngx_http_request_t *r)
{
    static u_char  hdr_content_md5[] = "Content-MD5";
    static u_char  hdr_digest[] = "Digest";
    static u_char  hdr_content_digest[] = "Content-Digest";
    static u_char  hdr_repr_digest[] = "Repr-Digest";
    static u_char  hdr_token_count[] = "X-Markdown-Tokens";
    static u_char  hdr_trailer[] = "Trailer";
    static u_char  hdr_content_location[] = "Content-Location";
    static u_char  hdr_content_length[] = "Content-Length";
    static u_char  hdr_etag[] = "ETag";
    ngx_http_markdown_header_snapshot_t  snapshot;
    ngx_int_t                             rc;

    if (r == NULL) {
        return NGX_ERROR;
    }

    if (ngx_http_markdown_header_snapshot_prepare(r, &snapshot) != NGX_OK) {
        ngx_log_error(NGX_LOG_ERR, r->connection->log, 0,
                      "markdown: HEAD header snapshot prepare failed");
        return NGX_ERROR;
    }

    /* The HEAD response describes the Markdown representation: strip
     * source-HTML representation-integrity metadata (digests, token
     * counts, Trailer declaration) exactly like the conversion commit
     * paths (fullcov / streaming / 304) so the header contract is
     * uniform across paths. */
    ngx_http_markdown_invalidate_headers(r,
        hdr_content_md5, sizeof(hdr_content_md5) - 1, 0, NULL);
    ngx_http_markdown_invalidate_headers(r,
        hdr_digest, sizeof(hdr_digest) - 1, 0, NULL);
    ngx_http_markdown_invalidate_headers(r,
        hdr_content_digest, sizeof(hdr_content_digest) - 1, 0, NULL);
    ngx_http_markdown_invalidate_headers(r,
        hdr_repr_digest, sizeof(hdr_repr_digest) - 1, 0, NULL);
    ngx_http_markdown_invalidate_headers(r,
        hdr_token_count, sizeof(hdr_token_count) - 1, 0, NULL);
    ngx_http_markdown_invalidate_headers(r,
        hdr_trailer, sizeof(hdr_trailer) - 1, 0, NULL);
    /* Content-Location: the source HTML representation's location is
     * stale once the representation is converted to Markdown; clear it
     * so the HEAD response never advertises the source representation. */
    ngx_http_markdown_invalidate_headers(r,
        hdr_content_location, sizeof(hdr_content_location) - 1, 0, NULL);
    /* Content-Type / Content-Encoding: the Markdown representation
     * replaces the upstream HTML one.  Apply both through the shared
     * representation helpers so stale header-list entries are deleted
     * together with the dedicated fields (a surviving list entry would
     * emit a second Content-Type or a phantom Content-Encoding). */
    ngx_http_markdown_set_representation_content_type(r);
    ngx_http_markdown_remove_content_encoding(r);

    /* Content-Length / ETag: body-derived fields are unknowable for a
     * HEAD response (no body was converted); remove rather than
     * fabricate, per the representation contract. */
    ngx_http_clear_content_length(r);
    r->headers_out.content_length_n = -1;
    ngx_http_markdown_invalidate_headers(r,
        hdr_content_length, sizeof(hdr_content_length) - 1, 0, NULL);
    r->headers_out.etag = NULL;
    ngx_http_markdown_invalidate_headers(r,
        hdr_etag, sizeof(hdr_etag) - 1, 0, NULL);

    /* Last-Modified: the weak validator must not reference the source
     * HTML mtime (Decision G applies to HEAD representation headers).
     * Mirror completeness: reset the numeric mirror, the typed pointer
     * (the header filter synthesizes Last-Modified whenever
     * last_modified_time != -1 AND last_modified == NULL is false), and
     * invalidate ALL duplicate list entries — the 304 and stream-commit
     * paths already maintain this exact invariant. */
    r->headers_out.last_modified_time = (time_t) -1;
    r->headers_out.last_modified = NULL;
    ngx_http_markdown_invalidate_headers(r,
        ngx_http_markdown_hdr_last_modified,
        sizeof(ngx_http_markdown_hdr_last_modified) - 1, 0, NULL);

    /* Accept-Ranges: byte ranges apply to the HTML representation;
     * the Markdown representation does not support them. */
    r->allow_ranges = 0;
    r->headers_out.accept_ranges = NULL;
    ngx_http_markdown_invalidate_headers(r,
        ngx_http_markdown_hdr_accept_ranges,
        sizeof(ngx_http_markdown_hdr_accept_ranges) - 1, 0, NULL);

    /* Vary: Accept — the representation varies by Accept negotiation. */
    rc = ngx_http_markdown_add_vary_accept(r);
    if (rc != NGX_OK) {
        if (ngx_http_markdown_header_snapshot_restore_status(r, &snapshot)
            != NGX_OK)
        {
            ngx_log_error(NGX_LOG_CRIT, r->connection->log, 0,
                "markdown: HEAD header snapshot restore failed");
            return NGX_HTTP_MARKDOWN_HEADER_SNAPSHOT_RESTORE_FAILED;
        }
        return rc;
    }

    /* This is the first non-fallible operation after all header preparation
     * has succeeded.  HEAD has no converted body, so it must not forward
     * upstream trailer entries either.  HTTP/2/3 can emit them without a
     * Trailer declaration. */
    ngx_http_markdown_clear_trailers(r);

    return NGX_OK;
}

#endif /* NGX_HTTP_MARKDOWN_HEADERS_IMPL_H */

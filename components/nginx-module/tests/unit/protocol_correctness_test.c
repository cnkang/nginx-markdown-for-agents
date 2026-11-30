/*
 * Test: protocol_correctness
 *
 * Comprehensive protocol correctness tests for HTTP metadata handling
 * in the NGINX Markdown filter module. Covers:
 *
 * - ETag generation and upstream replacement/removal
 * - If-None-Match parsing and weak comparison
 * - 304 Not Modified response construction
 * - Vary header management
 * - HEAD request routing and header parity
 * - Content-Type and Content-Length consistency
 * - Streaming path protocol metadata
 * - Configuration mode behavior
 * - Request/response matrix verification
 * - Full-buffer / streaming parity checks
 *
 * DIVERGENCE RISK: This test reimplements minimal NGINX types and stubs
 * to exercise the production headers_impl.h inline functions directly.
 * If production struct layouts or header update semantics change, update
 * these stubs and tests in the same change set.
 */

#include "../include/test_common.h"
#include <ctype.h>
#include <stdint.h>
#include <sys/types.h>

/* ── Type definitions mirroring production NGINX types ──────────── */
/* Forward declarations needed before including headers_impl.h */

typedef unsigned char u_char;
typedef intptr_t ngx_int_t;
typedef uintptr_t ngx_uint_t;
typedef uintptr_t ngx_flag_t;
typedef uintptr_t ngx_msec_t;
typedef struct ngx_list_part_s ngx_list_part_t;

#define NGX_OK 0
#define NGX_ERROR -1
#define NGX_DECLINED (-5)
#define NGX_HTTP_NOT_MODIFIED 304
#define NGX_HTTP_HEAD 4
#define NGX_HTTP_GET 2
#define NGX_LOG_DEBUG_HTTP 0
#define NGX_LOG_CRIT 2
#define NGX_LOG_ERR 1
#define NGX_LOG_WARN 2
#define NGX_INT32_LEN 11

typedef struct {
    u_char *data;
    size_t len;
} ngx_str_t;

typedef struct {
    ngx_str_t key;
    ngx_str_t value;
    ngx_uint_t hash;
} ngx_table_elt_t;

struct ngx_list_part_s {
    void *elts;
    ngx_uint_t nelts;
    ngx_list_part_t *next;
};

typedef struct {
    ngx_list_part_t *last;
    ngx_list_part_t  part;
    size_t size;
    ngx_uint_t nalloc;
    void *pool;
} ngx_list_t;

typedef struct pool_alloc_s pool_alloc_t;
struct pool_alloc_s {
    void *ptr;
    pool_alloc_t *next;
};

typedef struct {
    pool_alloc_t *allocs;
} ngx_pool_t;

typedef struct { void *log; } ngx_connection_t;

typedef struct {
    ngx_str_t content_type;
    ngx_str_t charset;
    ngx_str_t *override_charset;
    size_t content_type_len;
    u_char *content_type_lowcase;
    ngx_uint_t content_type_hash;
    off_t content_length_n;
    time_t last_modified_time;
    ngx_table_elt_t *etag;
    ngx_table_elt_t *last_modified;
    ngx_table_elt_t *content_encoding;
    ngx_table_elt_t *accept_ranges;
    ngx_list_t headers;
    ngx_list_t trailers;
} ngx_http_headers_out_t;

typedef struct {
    ngx_pool_t *pool;
    ngx_connection_t *connection;
    ngx_http_headers_out_t headers_out;
    ngx_flag_t allow_ranges;
    void *main;
} ngx_http_request_t;

typedef struct {
    ngx_flag_t enabled;
    size_t max_size;
    ngx_msec_t timeout;
    ngx_uint_t on_error;
    ngx_uint_t flavor;
    ngx_flag_t token_estimate;
    ngx_flag_t front_matter;
    ngx_flag_t on_wildcard;
    struct {
        ngx_uint_t auth_policy;
        void *auth_cookies;
        ngx_flag_t generate_etag;
        ngx_uint_t conditional_requests;
    } policy;
    void *stream_types;
} ngx_http_markdown_conf_t;

typedef struct MarkdownResult {
    uint8_t *markdown;
    uintptr_t markdown_len;
    uint8_t *etag;
    uintptr_t etag_len;
    uint32_t token_estimate;
    uint32_t error_code;
    uint8_t *error_message;
    uintptr_t error_len;
    uintptr_t peak_memory_estimate;
} MarkdownResult;

/* ── Mock implementations for headers_impl.h ──────────────────── */

static int g_pnalloc_call_count;
static int g_fail_pnalloc_call;

void *
ngx_pnalloc(ngx_pool_t *pool, size_t size)
{
    pool_alloc_t *node;
    void *ptr;
    if (pool == NULL) {
        return NULL;
    }
    g_pnalloc_call_count++;
    if (g_fail_pnalloc_call > 0
        && g_pnalloc_call_count == g_fail_pnalloc_call)
    {
        return NULL;
    }
    ptr = malloc(size);
    if (ptr == NULL) {
        return NULL;
    }
    node = (pool_alloc_t *) malloc(sizeof(*node));
    if (node == NULL) {
        free(ptr);
        return NULL;
    }
    node->ptr = ptr;
    node->next = pool->allocs;
    pool->allocs = node;
    return ptr;
}

ngx_table_elt_t *
ngx_list_push(ngx_list_t *list)
{
    ngx_table_elt_t *elts;
    if (list->part.elts == NULL) {
        return NULL;
    }
    if (list->part.nelts >= list->nalloc) {
        return NULL;
    }
    elts = (ngx_table_elt_t *) list->part.elts;
    return &elts[list->part.nelts++];
}

void
ngx_http_clear_content_length(ngx_http_request_t *r)
{
    r->headers_out.content_length_n = -1;
}

#ifdef ngx_log_error
#undef ngx_log_error
#endif
#define ngx_log_error(level, log, err, fmt, ...)                                    \
    do {                                                                             \
        UNUSED(level); UNUSED(log); UNUSED(err); UNUSED(fmt);                        \
    } while (0)

#ifdef ngx_log_debug0
#undef ngx_log_debug0
#endif
#define ngx_log_debug0(level, log, err, fmt)                                        \
    do {                                                                             \
        UNUSED(level); UNUSED(log); UNUSED(err); UNUSED(fmt);                        \
    } while (0)

#ifdef ngx_http_markdown_log_debug1
#undef ngx_http_markdown_log_debug1
#endif
#define ngx_http_markdown_log_debug1(level, log, err, fmt, arg)                     \
    do {                                                                             \
        UNUSED(level); UNUSED(log); UNUSED(err); UNUSED(fmt); UNUSED(arg);          \
    } while (0)

int
ngx_strncasecmp(const u_char *s1, const u_char *s2, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        int c1 = tolower(s1[i]);
        int c2 = tolower(s2[i]);
        if (c1 != c2) {
            return c1 - c2;
        }
        /* Deliberate test-only simplification: early NUL-stop breaks
         * on embedded NULs. Production NGINX treats buffers as
         * length-bounded and may allow embedded NULs. */
        if (s1[i] == '\0' || s2[i] == '\0') {
            break;
        }
    }
    return 0;
}

/*
 * ngx_cpymem as a macro (matching NGINX's own definition) to avoid
 * static-analysis warnings about returned pointers past the original
 * object when the result is used for pointer arithmetic.
 */
#define ngx_cpymem(dst, src, n) \
    (((u_char *) memcpy(dst, src, n)) + (n))

u_char *
ngx_http_markdown_sprintf_token(u_char *buf, ngx_uint_t token_count)
{
    int len = snprintf((char *) buf, 128, "%u", (unsigned int) token_count);
    if (len < 0) {
        len = 0;
    }
    return buf + len;
}

#ifdef NGX_HTTP_MARKDOWN_LOG_DEBUG1
#undef NGX_HTTP_MARKDOWN_LOG_DEBUG1
#endif
#define NGX_HTTP_MARKDOWN_LOG_DEBUG1(level, log, err, fmt, arg)                     \
    do {                                                                             \
        UNUSED(level); UNUSED(log); UNUSED(err); UNUSED(fmt); UNUSED(arg);          \
    } while (0)

#define NGX_HTTP_MARKDOWN_SPRINTF_TOKEN(buf, token_count) \
    ngx_http_markdown_sprintf_token((buf), (token_count))

#define ngx_str_set(str, text) \
    (str)->len = sizeof(text) - 1; (str)->data = (u_char *) text

#define ngx_memcpy memcpy
#define ngx_memzero(dst, n) memset((dst), 0, (n))
#define NGX_HTTP_MARKDOWN_CONTENT_TYPE_LITERAL  "text/markdown"
#define NGX_HTTP_MARKDOWN_CHARSET_LITERAL      "utf-8"
#define NGX_HTTP_MARKDOWN_CONTENT_TYPE_LEN \
    (sizeof(NGX_HTTP_MARKDOWN_CONTENT_TYPE_LITERAL) - 1)
#define NGX_HTTP_MARKDOWN_CHARSET_LEN \
    (sizeof(NGX_HTTP_MARKDOWN_CHARSET_LITERAL) - 1)

/*
 * Test adapter for the unconditional production authentication contract.
 * This header-only harness does not exercise authenticated cache policy.
 */
static ngx_int_t
ngx_http_markdown_is_authenticated(ngx_http_request_t *r,
    const ngx_http_markdown_conf_t *conf)
{
    UNUSED(r);
    UNUSED(conf);
    return 0;
}

static ngx_int_t
ngx_http_markdown_modify_cache_control_for_auth(ngx_http_request_t *r)
{
    UNUSED(r);
    return NGX_OK;
}

/*
 * FFI header plan types and stub implementations.
 * Required by ngx_http_markdown_headers_impl.h.
 */
typedef struct FFIHeaderPlanHandle {
    uint8_t _private[0];
} FFIHeaderPlanHandle;

typedef struct FFIHeaderEntry {
    uint8_t    op_type;
    const uint8_t *key;
    uintptr_t  key_len;
    const uint8_t *value;
    uintptr_t  value_len;
} FFIHeaderEntry;

typedef struct FFIHeaderPlan {
    struct FFIHeaderPlanHandle *handle;
    const struct FFIHeaderEntry *entries;
    uintptr_t  count;
} FFIHeaderPlan;

static struct FFIHeaderEntry g_pc_stub_entries[4];
static uintptr_t g_pc_stub_count = 0;

static const uint8_t pc_ct_key[] = "Content-Type";
static const uint8_t pc_ct_val[] =
    "text/markdown; charset=utf-8";
static const uint8_t pc_ce_key[] = "Content-Encoding";
static const uint8_t pc_cl_key[] = "Content-Length";

static void
markdown_header_plan_init(struct FFIHeaderPlan *result)
{
    if (result == NULL) { return; }
    memset(result, 0, sizeof(*result));
}

static void
markdown_build_header_plan(const uint8_t *ct,
    uintptr_t ct_len, uint8_t has_etag,
    struct FFIHeaderPlan *result)
{
    (void) ct; (void) ct_len;
    if (result == NULL) { return; }
    g_pc_stub_count = 0;
    g_pc_stub_entries[0].op_type = 0;
    g_pc_stub_entries[0].key = pc_ct_key;
    g_pc_stub_entries[0].key_len = sizeof(pc_ct_key) - 1;
    g_pc_stub_entries[0].value = pc_ct_val;
    g_pc_stub_entries[0].value_len = sizeof(pc_ct_val) - 1;
    g_pc_stub_count++;
    g_pc_stub_entries[1].op_type = 1;
    g_pc_stub_entries[1].key = pc_ce_key;
    g_pc_stub_entries[1].key_len = sizeof(pc_ce_key) - 1;
    g_pc_stub_entries[1].value = NULL;
    g_pc_stub_entries[1].value_len = 0;
    g_pc_stub_count++;
    g_pc_stub_entries[2].op_type = 1;
    g_pc_stub_entries[2].key = pc_cl_key;
    g_pc_stub_entries[2].key_len = sizeof(pc_cl_key) - 1;
    g_pc_stub_entries[2].value = NULL;
    g_pc_stub_entries[2].value_len = 0;
    g_pc_stub_count++;
    /* Entry 3: MODIFY ETag (op_type=2) — only when has_etag */
    if (has_etag) {
        g_pc_stub_entries[3].op_type = 2;
        g_pc_stub_entries[3].key = (const uint8_t *) "ETag";
        g_pc_stub_entries[3].key_len = 4;
        g_pc_stub_entries[3].value = NULL;
        g_pc_stub_entries[3].value_len = 0;
        g_pc_stub_count++;
    }
    result->handle = NULL;
    result->entries =
        (const struct FFIHeaderEntry *) g_pc_stub_entries;
    result->count = g_pc_stub_count;
}

static void
markdown_header_plan_free(struct FFIHeaderPlan *plan)
{
    if (plan == NULL) { return; }
    plan->handle = NULL;
    plan->entries = NULL;
    plan->count = 0;
}

/*
 * Include the production header implementation directly.
 *
 * This #include is intentionally placed after the type definitions,
 * mock implementations, and macro overrides above, because
 * headers_impl.h depends on all of them being visible. Moving it
 * to the top of the file would break compilation.
 */
#define NGX_HTTP_MARKDOWN_HEADERS_STANDALONE_TYPES_H

/* Forward declaration for the stub defined after the include. */
static ngx_int_t
ngx_http_markdown_apply_header_plan(ngx_http_request_t *r,
    struct FFIHeaderPlan *plan);

#include "../../src/ngx_http_markdown_headers_impl.h" /* SONAR_NOTE: must follow stubs */

/*
 * Stub for ngx_http_markdown_apply_header_plan.
 * Defined AFTER headers_impl.h so it can call helper functions
 * defined therein (remove_content_encoding, set_etag, etc.).
 *
 * This stub applies plan entries directly without rollback
 * (sufficient for unit test verification).
 */
static ngx_int_t
ngx_http_markdown_apply_header_plan(ngx_http_request_t *r,
    struct FFIHeaderPlan *plan)
{
    const struct FFIHeaderEntry *entry;

    if (plan == NULL || plan->count == 0) {
        return NGX_OK;
    }

    if (r == NULL) {
        if (plan != NULL) {
            markdown_header_plan_free(plan);
        }
        return NGX_ERROR;
    }

    for (uintptr_t i = 0; i < plan->count; i++) {
        entry = &plan->entries[i];

        switch (entry->op_type) {
        case 0: /* SET */
            if (entry->key_len == sizeof("Content-Type") - 1
                && ngx_strncasecmp((u_char *) entry->key,
                    (u_char *) "Content-Type",
                    entry->key_len) == 0)
            {
                r->headers_out.content_type.data =
                    (u_char *) entry->value;
                r->headers_out.content_type.len =
                    entry->value_len;
                r->headers_out.content_type_len =
                    entry->value_len;
            }
            else if (entry->key_len == sizeof("Vary") - 1
                     && ngx_strncasecmp((u_char *) entry->key,
                         (u_char *) "Vary",
                         entry->key_len) == 0)
            {
                ngx_http_markdown_add_vary_accept(r);
            }
            break;
        case 1: /* DELETE */
            if (entry->key_len
                == sizeof("Content-Encoding") - 1
                && ngx_strncasecmp((u_char *) entry->key,
                    (u_char *) "Content-Encoding",
                    entry->key_len) == 0)
            {
                ngx_http_markdown_remove_content_encoding(r);
            }
            else if (entry->key_len
                == sizeof("Content-Length") - 1
                && ngx_strncasecmp((u_char *) entry->key,
                    (u_char *) "Content-Length",
                    entry->key_len) == 0)
            {
                r->headers_out.content_length_n = -1;
            }
            break;
        case 2: /* MODIFY (ETag placeholder) */
            break;
        case 3: /* DELETE_ALL */
            {
                ngx_list_part_t  *part;
                ngx_table_elt_t  *header;
                ngx_uint_t        index;

                part = &r->headers_out.headers.part;
                header = part->elts;
                for (index = 0; /* void */; index++) {
                    if (index >= part->nelts) {
                        if (part->next == NULL) {
                            break;
                        }
                        part = part->next;
                        header = part->elts;
                        index = 0;
                    }
                    if (header[index].hash == 0) {
                        continue;
                    }
                    if (header[index].key.len == entry->key_len
                        && ngx_strncasecmp(header[index].key.data,
                            (u_char *) entry->key,
                            entry->key_len) == 0)
                    {
                        header[index].hash = 0;
                    }
                }
            }
            break;
        default:
            break;
        }
    }

    markdown_header_plan_free(plan);
    return NGX_OK;
}

/* ── Test helpers ──────────────────────────────────────────────── */

static void
init_headers_list(ngx_list_t *list, ngx_uint_t capacity)
{
    list->last = &list->part;
    list->size = sizeof(ngx_table_elt_t);
    list->nalloc = capacity;
    list->pool = NULL;
    list->part.elts = calloc(capacity, sizeof(ngx_table_elt_t));
    list->part.nelts = 0;
    list->part.next = NULL;
}

static void
destroy_pool(ngx_pool_t *pool)
{
    pool_alloc_t *node;
    if (pool == NULL) {
        return;
    }
    node = pool->allocs;
    while (node != NULL) {
        pool_alloc_t *next = node->next;
        free(node->ptr);
        free(node);
        node = next;
    }
    free(pool);
}

static ngx_http_request_t
new_request(void)
{
    ngx_http_request_t r;
    ngx_pool_t *pool = (ngx_pool_t *) calloc(1, sizeof(ngx_pool_t));
    ngx_connection_t *conn = (ngx_connection_t *) calloc(1, sizeof(ngx_connection_t));
    memset(&r, 0, sizeof(r));
    r.pool = pool;
    r.connection = conn;
    init_headers_list(&r.headers_out.headers, 32);
    init_headers_list(&r.headers_out.trailers, 4);
    return r;
}

static void
free_request(ngx_http_request_t *r)
{
    if (r == NULL) {
        return;
    }
    free(r->headers_out.headers.part.elts);
    r->headers_out.headers.part.elts = NULL;
    r->headers_out.headers.part.nelts = 0;
    free(r->headers_out.trailers.part.elts);
    r->headers_out.trailers.part.elts = NULL;
    r->headers_out.trailers.part.nelts = 0;
    free(r->connection);
    r->connection = NULL;
    destroy_pool(r->pool);
    r->pool = NULL;
}

static ngx_table_elt_t *
push_header_to_list(ngx_pool_t *pool, ngx_list_t *list,
                    const char *key, const char *value)
{
    size_t key_data_len = test_cstrnlen(key, 256);
    size_t val_data_len = test_cstrnlen(value, 512);
    char *key_copy = (char *) ngx_pnalloc(pool, key_data_len + 1);
    char *val_copy = (char *) ngx_pnalloc(pool, val_data_len + 1);
    ngx_table_elt_t *h = ngx_list_push(list);
    TEST_ASSERT(h != NULL, "header list push failed");
    TEST_ASSERT(key_copy != NULL, "alloc key failed");
    TEST_ASSERT(val_copy != NULL, "alloc value failed");
    memcpy(key_copy, key, key_data_len + 1);
    memcpy(val_copy, value, val_data_len + 1);
    h->hash = 1;
    h->key.data = (u_char *) key_copy;
    h->key.len = key_data_len;
    h->value.data = (u_char *) val_copy;
    h->value.len = val_data_len;
    return h;
}

static ngx_table_elt_t *
push_header(ngx_http_request_t *r, const char *key, const char *value)
{
    return push_header_to_list(r->pool, &r->headers_out.headers, key, value);
}

static ngx_table_elt_t *
find_header(ngx_http_request_t *r, const char *key)
{
    ngx_table_elt_t *elts = (ngx_table_elt_t *) r->headers_out.headers.part.elts;
    size_t key_len = test_cstrnlen(key, 256);
    const u_char *key_u = (const u_char *) key;
    for (ngx_uint_t i = 0; i < r->headers_out.headers.part.nelts; i++) {
        if (elts[i].hash != 0
            && elts[i].key.len == key_len
            && ngx_strncasecmp(elts[i].key.data, key_u, elts[i].key.len) == 0)
        {
            return &elts[i];
        }
    }
    return NULL;
}

static ngx_uint_t
count_active_headers(const ngx_http_request_t *r, const char *key)
{
    const ngx_table_elt_t *elts =
        (const ngx_table_elt_t *) r->headers_out.headers.part.elts;
    ngx_uint_t count = 0;
    size_t key_len = test_cstrnlen(key, 256);
    const u_char *key_u = (const u_char *) key;
    for (ngx_uint_t i = 0; i < r->headers_out.headers.part.nelts; i++) {
        if (elts[i].hash != 0
            && elts[i].key.len == key_len
            && ngx_strncasecmp(elts[i].key.data, key_u, elts[i].key.len) == 0)
        {
            count++;
        }
    }
    return count;
}

/* ── If-None-Match parsing and comparison simulation ───────────── */
/*
 * DIVERGENCE RISK: These functions mirror the production parsing and
 * comparison logic in ngx_http_markdown_conditional.c. If the production
 * code changes, these must be updated in the same change set.
 *
 * The production implementations use NGINX-native types (ngx_array_t,
 * ngx_pool_t, ngx_str_t with u_char pointer + length) and are
 * static-scoped, making direct reuse in this test build infeasible
 * without a significant refactoring (exporting the functions, creating
 * a shared header, and adapting the test mock infrastructure to
 * provide ngx_array_t and ngx_pool_t). The test uses simplified
 * C-string-based equivalents instead.
 *
 * Key differences from production:
 * - parse_if_none_match: uses char[][] output instead of ngx_array_t
 * - normalize_etag: uses char* instead of u_char pointer + len
 * - etag_matches: combines parse + normalize + compare in one call
 *   (production splits this across parse_if_none_match + compare_etag)
 *
 * When production ETag normalization or INM parsing logic changes,
 * update these functions accordingly and add regression tests.
 */

#define TEST_ETAG_INPUT_MAX 1024
#define RC_MATCH 304
#define RC_MATCH_DECLINED (-5)
#define RC_PARSE_ERROR (-1)

#define MODE_FULL_SUPPORT 0
#define MODE_IF_MODIFIED_SINCE_ONLY 1
#define MODE_DISABLED 2

static const char *
skip_inm_separators(const char *p)
{
    while (*p == ' ' || *p == '\t' || *p == ',') {
        p++;
    }
    return p;
}

static int
parse_quoted_token(const char **cursor, char *out, size_t out_size)
{
    size_t len;
    const char *p = *cursor + 1;
    len = 0;
    while (*p && *p != '"' && len + 1 < out_size) {
        out[len++] = *p++;
    }
    if (*p != '"') {
        return RC_PARSE_ERROR;
    }
    out[len] = '\0';
    *cursor = p + 1;
    return RC_MATCH;
}

static void
parse_unquoted_token(const char **cursor, char *out, size_t out_size)
{
    size_t len = 0;
    const char *p = *cursor;
    while (*p && *p != ',' && *p != ' ' && *p != '\t' && len + 1 < out_size) {
        out[len++] = *p++;
    }
    out[len] = '\0';
    *cursor = p;
}

static size_t
parse_if_none_match(const char *header, char tokens[][128], size_t max_tokens)
{
    const char *p;
    size_t n = 0;
    int rc;
    if (header == NULL || *header == '\0') {
        return 0;
    }
    p = header;
    while (*p && n < max_tokens) {
        p = skip_inm_separators(p);
        if (*p == '\0') {
            break;
        }
        if (*p == '"') {
            rc = parse_quoted_token(&p, tokens[n], 128);
            if (rc != RC_MATCH) {
                return 0;
            }
        } else {
            parse_unquoted_token(&p, tokens[n], 128);
        }
        n++;
        while (*p && *p != ',') {
            p++;
        }
        if (*p == ',') {
            p++;
        }
    }
    return n;
}

static void
normalize_etag(const char *input, char *out, size_t out_len)
{
    const char *start = input;
    size_t len;
    if (out_len == 0) {
        return;
    }
    if (input == NULL) {
        out[0] = '\0';
        return;
    }
    len = test_cstrnlen(input, TEST_ETAG_INPUT_MAX);
    if (len >= 2 && (start[0] == 'W' || start[0] == 'w') && start[1] == '/') {
        start += 2;
        len -= 2;
    }
    if (len >= 2 && start[0] == '"' && start[len - 1] == '"') {
        len -= 2;
        for (size_t i = 0; i < len && i + 1 < out_len; i++) {
            out[i] = start[i + 1];
        }
        out[len < out_len ? len : out_len - 1] = '\0';
        return;
    }
    for (size_t i = 0; i < len && i + 1 < out_len; i++) {
        out[i] = start[i];
    }
    out[len < out_len ? len : out_len - 1] = '\0';
}

static int
etag_matches(const char *if_none_match, const char *generated_etag)
{
    char tokens[16][128];
    size_t count;
    char gen_norm[128];
    char tok_norm[128];
    normalize_etag(generated_etag, gen_norm, sizeof(gen_norm));
    count = parse_if_none_match(if_none_match, tokens, ARRAY_SIZE(tokens));
    if (count == 0) {
        return RC_MATCH_DECLINED;
    }
    for (size_t i = 0; i < count; i++) {
        if (STR_EQ(tokens[i], "*")) {
            return RC_MATCH;
        }
        normalize_etag(tokens[i], tok_norm, sizeof(tok_norm));
        if (STR_EQ(tok_norm, gen_norm)) {
            return RC_MATCH;
        }
    }
    return RC_MATCH_DECLINED;
}

static int
handle_if_none_match(int mode, const char *if_none_match,
                     const char *generated_etag, int etag_enabled)
{
    if (mode == MODE_DISABLED || mode == MODE_IF_MODIFIED_SINCE_ONLY) {
        return RC_MATCH_DECLINED;
    }
    if (!etag_enabled) {
        return RC_MATCH_DECLINED;
    }
    if (if_none_match == NULL || *if_none_match == '\0') {
        return RC_MATCH_DECLINED;
    }
    return etag_matches(if_none_match, generated_etag);
}

/* ── Engine selector simulation ────────────────────────────────── */

#define PATH_FULLBUFFER 0
#define PATH_STREAMING 1
#define ENGINE_OFF 0
#define ENGINE_ON 1
#define ENGINE_AUTO 2

static ngx_uint_t
simulate_select_path(ngx_uint_t method, ngx_uint_t status,
                     ngx_uint_t cond_mode, ngx_uint_t engine_mode)
{
    if (engine_mode == ENGINE_OFF) {
        return PATH_FULLBUFFER;
    }
    if (method == NGX_HTTP_HEAD) {
        return PATH_FULLBUFFER;
    }
    if (status == NGX_HTTP_NOT_MODIFIED) {
        return PATH_FULLBUFFER;
    }
    if (cond_mode == MODE_FULL_SUPPORT) {
        return PATH_FULLBUFFER;
    }
    /* ENGINE_ON and ENGINE_AUTO both select streaming */
    return PATH_STREAMING;
}

/* ══════════════════════════════════════════════════════════════════
 * ETag generation correctness
 * ══════════════════════════════════════════════════════════════════ */

static void
test_upstream_etag_replaced_when_enabled(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    static uint8_t etag_val[] = "W/\"md-abc123\"";

    TEST_SUBSECTION("Upstream ETag replaced when ETag generation enabled");

    memset(&conf, 0, sizeof(conf));
    conf.policy.generate_etag = 1;
    memset(&result, 0, sizeof(result));
    result.markdown_len = 100;
    result.etag = etag_val;
    result.etag_len = sizeof(etag_val) - 1;

    r.headers_out.etag = push_header(&r, "ETag", "\"upstream-html-etag\"");

    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");
    TEST_ASSERT(r.headers_out.etag != NULL, "ETag should be set");
    TEST_ASSERT(count_active_headers(&r, "ETag") == 1,
                "Exactly one active ETag header should remain");

    free_request(&r);
    TEST_PASS("Upstream ETag replaced with Markdown ETag");
}

static void
test_upstream_etag_removed_when_disabled(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;

    TEST_SUBSECTION("Upstream ETag removed when ETag generation disabled");

    memset(&conf, 0, sizeof(conf));
    conf.policy.generate_etag = 0;
    memset(&result, 0, sizeof(result));
    result.markdown_len = 50;

    r.headers_out.etag = push_header(&r, "ETag", "\"upstream-html-etag\"");

    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");
    TEST_ASSERT(r.headers_out.etag == NULL,
                "ETag pointer should be NULL when generation disabled");
    TEST_ASSERT(find_header(&r, "ETag") == NULL,
                "No active ETag header should remain");

    free_request(&r);
    TEST_PASS("Upstream ETag removed when generation disabled");
}

/* ══════════════════════════════════════════════════════════════════
 * If-None-Match parsing and comparison
 * ══════════════════════════════════════════════════════════════════ */

static void
test_inm_parsing_cases(void)
{
    char tokens[16][128];
    size_t count;

    TEST_SUBSECTION("If-None-Match parsing cases");

    count = parse_if_none_match("\"abc\"", tokens, 16);
    TEST_ASSERT(count == 1, "Single quoted ETag: 1 token");
    TEST_ASSERT(STR_EQ(tokens[0], "abc"), "Token should be 'abc'");

    count = parse_if_none_match("\"abc\", \"def\", \"ghi\"", tokens, 16);
    TEST_ASSERT(count == 3, "Three quoted ETags: 3 tokens");

    count = parse_if_none_match("abc123", tokens, 16);
    TEST_ASSERT(count == 1, "Unquoted ETag: 1 token");

    count = parse_if_none_match("*", tokens, 16);
    TEST_ASSERT(count == 1, "Wildcard: 1 token");
    TEST_ASSERT(STR_EQ(tokens[0], "*"), "Token should be '*'");

    count = parse_if_none_match("", tokens, 16);
    TEST_ASSERT(count == 0, "Empty header: 0 tokens");

    count = parse_if_none_match(NULL, tokens, 16);
    TEST_ASSERT(count == 0, "NULL header: 0 tokens");

    count = parse_if_none_match("\"abc", tokens, 16);
    TEST_ASSERT(count == 0, "Malformed (missing close quote): 0 tokens");

    TEST_PASS("If-None-Match parsing cases verified");
}

static void
test_weak_comparison(void)
{
    TEST_SUBSECTION("Weak comparison normalization");

    TEST_ASSERT(etag_matches("W/\"abc\"", "\"abc\"") == RC_MATCH,
                "W/\"abc\" matches \"abc\"");
    TEST_ASSERT(etag_matches("\"abc\"", "W/\"abc\"") == RC_MATCH,
                "\"abc\" matches W/\"abc\"");
    TEST_ASSERT(etag_matches("w/\"abc\"", "\"abc\"") == RC_MATCH,
                "w/\"abc\" matches \"abc\" (case-insensitive)");
    TEST_ASSERT(etag_matches("W/\"abc\"", "W/\"abc\"") == RC_MATCH,
                "W/\"abc\" matches W/\"abc\"");
    TEST_ASSERT(etag_matches("W/\"abc\"", "W/\"xyz\"") == RC_MATCH_DECLINED,
                "W/\"abc\" does not match W/\"xyz\"");

    TEST_PASS("Weak comparison normalization verified");
}

/* ══════════════════════════════════════════════════════════════════
 * 304 Not Modified response construction
 * ══════════════════════════════════════════════════════════════════ */

static void
test_304_response_properties(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    static uint8_t etag_val[] = "\"md-304\"";

    TEST_SUBSECTION("304 response properties");

    memset(&conf, 0, sizeof(conf));
    conf.policy.generate_etag = 1;
    memset(&result, 0, sizeof(result));
    result.markdown_len = 100;
    result.etag = etag_val;
    result.etag_len = sizeof(etag_val) - 1;

    /* Exercise the header mutations that occur before send_304 */
    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed for 304 prelude");

    /* ETag: present and matching result->etag */
    TEST_ASSERT(r.headers_out.etag != NULL,
                "304 ETag set from result->etag");
    TEST_ASSERT(r.headers_out.etag->value.len == result.etag_len,
                "304 ETag value length matches result->etag");

    /* Vary: Accept present */
    TEST_ASSERT(find_header(&r, "Vary") != NULL,
                "304 Vary: Accept added");

    /* Content-Length cleared via ngx_http_clear_content_length */
    ngx_http_clear_content_length(&r);
    TEST_ASSERT(r.headers_out.content_length_n == -1,
                "304 Content-Length cleared to -1");

    /*
     * DIVERGENCE RISK: The following 304 properties cannot be driven
     * in this unit test because ngx_http_markdown_send_304 sends headers
     * and returns NGX_DONE; the body-filter caller returns that terminal
     * status to NGINX, which performs the request finalization. These are
     * verified by e2e tests instead:
     * - Status: 304 (NGX_HTTP_NOT_MODIFIED)
     * - Body: absent (send_304 emits no body and returns NGX_DONE)
     * - Cache-Control: authenticated responses are normalized through the
     *   shared auth helper before send_304 sends headers; no-store remains
     *   preserved. The auth-cache e2e covers this production-only branch.
     * - Last-Modified: REMOVED by send_304 (Decision G: the converted
     *   representation's weak validator must not describe the source
     *   HTML mtime; ETag is the sole validator) — see conditional.c
     *   send_304 and conversion_impl.h resolve_conditional_result
     */

    free_request(&r);
    TEST_PASS("304 response properties verified");
}

/* ══════════════════════════════════════════════════════════════════
 * Vary header management
 * ══════════════════════════════════════════════════════════════════ */

static void
test_vary_no_existing(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    ngx_table_elt_t *vary;

    TEST_SUBSECTION("Vary: Accept added when no existing Vary");

    memset(&conf, 0, sizeof(conf));
    memset(&result, 0, sizeof(result));
    result.markdown_len = 10;

    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");
    vary = find_header(&r, "Vary");
    TEST_ASSERT(vary != NULL, "Vary header should exist");
    TEST_ASSERT(STR_EQ((char *) vary->value.data, "Accept"),
                "Vary should be 'Accept'");

    free_request(&r);
    TEST_PASS("Vary: Accept added when no existing Vary");
}

static void
test_vary_existing_without_accept(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    ngx_table_elt_t *vary;

    TEST_SUBSECTION("Accept appended to existing Vary");

    memset(&conf, 0, sizeof(conf));
    memset(&result, 0, sizeof(result));
    result.markdown_len = 10;

    push_header(&r, "Vary", "User-Agent");

    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");
    vary = find_header(&r, "Vary");
    TEST_ASSERT(vary != NULL, "Vary header should exist");
    TEST_ASSERT(strstr((char *) vary->value.data, "Accept") != NULL,
                "Vary should contain Accept");

    free_request(&r);
    TEST_PASS("Accept appended to existing Vary");
}

static void
test_vary_existing_with_accept(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;

    TEST_SUBSECTION("Accept not duplicated when already in Vary");

    memset(&conf, 0, sizeof(conf));
    memset(&result, 0, sizeof(result));
    result.markdown_len = 10;

    push_header(&r, "Vary", "Accept");

    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");
    TEST_ASSERT(count_active_headers(&r, "Vary") == 1,
                "Only one Vary header (no duplicate)");

    free_request(&r);
    TEST_PASS("Accept not duplicated when already present");
}

static void
test_vary_multiple_tokens(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    ngx_table_elt_t *vary;

    TEST_SUBSECTION("Vary with multiple tokens");

    memset(&conf, 0, sizeof(conf));
    memset(&result, 0, sizeof(result));
    result.markdown_len = 10;

    push_header(&r, "Vary", "User-Agent, Accept-Encoding");

    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");
    vary = find_header(&r, "Vary");
    TEST_ASSERT(vary != NULL, "Vary header should exist");
    TEST_ASSERT(strstr((char *) vary->value.data, "Accept") != NULL,
                "Vary should contain Accept");

    free_request(&r);
    TEST_PASS("Vary with multiple tokens handled correctly");
}

/* ══════════════════════════════════════════════════════════════════
 * HEAD request handling
 * ══════════════════════════════════════════════════════════════════ */

static void
test_head_routes_to_fullbuffer(void)
{
    TEST_SUBSECTION("HEAD request routes to full-buffer path");

    TEST_ASSERT(simulate_select_path(NGX_HTTP_HEAD, 200, MODE_DISABLED, ENGINE_ON)
                == PATH_FULLBUFFER,
                "HEAD + engine on -> full-buffer");
    TEST_ASSERT(simulate_select_path(NGX_HTTP_HEAD, 200, MODE_DISABLED, ENGINE_AUTO)
                == PATH_FULLBUFFER,
                "HEAD + engine auto -> full-buffer");
    TEST_ASSERT(simulate_select_path(NGX_HTTP_HEAD, 200, MODE_FULL_SUPPORT, ENGINE_ON)
                == PATH_FULLBUFFER,
                "HEAD + full_support -> full-buffer");

    TEST_PASS("HEAD request routing to full-buffer verified");
}

static void
test_head_response_parity(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    static uint8_t etag_val[] = "\"md-head\"";

    TEST_SUBSECTION("HEAD response header parity with GET");

    memset(&conf, 0, sizeof(conf));
    conf.policy.generate_etag = 1;
    conf.token_estimate = 1;
    memset(&result, 0, sizeof(result));
    result.markdown_len = 1234;
    result.etag = etag_val;
    result.etag_len = sizeof(etag_val) - 1;
    result.token_estimate = 42;

    /* HEAD uses same update_headers as GET */
    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed for HEAD");

    TEST_ASSERT(STR_EQ((char *) r.headers_out.content_type.data,
                        "text/markdown"),
                "HEAD Content-Type media type matches GET");
    TEST_ASSERT(STR_EQ((char *) r.headers_out.charset.data, "utf-8"),
                "HEAD Content-Type charset matches GET");
    TEST_ASSERT(r.headers_out.content_length_n == 1234,
                "HEAD Content-Length matches GET markdown length");
    TEST_ASSERT(r.headers_out.etag != NULL, "HEAD has ETag");
    TEST_ASSERT(find_header(&r, "Vary") != NULL, "HEAD has Vary");
    TEST_ASSERT(find_header(&r, "X-Markdown-Tokens") != NULL,
                "HEAD has X-Markdown-Tokens");

    free_request(&r);
    TEST_PASS("HEAD response header parity with GET verified");
}

static void
test_head_vary_failure_rolls_back_headers(void)
{
    ngx_http_request_t  r = new_request();
    ngx_table_elt_t    *etag;
    ngx_table_elt_t    *vary;
    ngx_table_elt_t    *trailer;
    ngx_int_t           rc;
    static u_char       original_content_type[] = "text/html";

    TEST_SUBSECTION("HEAD Vary allocation failure rolls back headers");

    etag = push_header(&r, "ETag", "\"html-etag\"");
    vary = push_header(&r, "Vary", "User-Agent");
    trailer = push_header_to_list(r.pool, &r.headers_out.trailers,
                                  "Digest", "sha-256=upstream");
    r.headers_out.content_type.data = original_content_type;
    r.headers_out.content_type.len = sizeof(original_content_type) - 1;
    r.headers_out.content_type_len = sizeof(original_content_type) - 1;
    r.headers_out.content_length_n = 2048;
    r.headers_out.etag = etag;
    r.allow_ranges = 1;

    /* Snapshot allocation succeeds; Vary append allocation fails. */
    g_pnalloc_call_count = 0;
    g_fail_pnalloc_call = 2;
    rc = ngx_http_markdown_head_representation_headers(&r);
    g_fail_pnalloc_call = 0;

    TEST_ASSERT(rc == NGX_ERROR,
                "HEAD header rewrite reports Vary allocation failure");
    TEST_ASSERT(r.headers_out.content_type.data == original_content_type,
                "HEAD failure restores Content-Type storage");
    TEST_ASSERT(r.headers_out.content_type.len
                    == sizeof(original_content_type) - 1,
                "HEAD failure restores Content-Type length");
    TEST_ASSERT(r.headers_out.content_length_n == 2048,
                "HEAD failure restores Content-Length");
    TEST_ASSERT(r.headers_out.etag == etag && etag->hash != 0,
                "HEAD failure restores ETag header state");
    TEST_ASSERT(vary->value.len == sizeof("User-Agent") - 1
                    && memcmp(vary->value.data, "User-Agent",
                              sizeof("User-Agent") - 1) == 0,
                "HEAD failure restores Vary value");
    TEST_ASSERT(r.allow_ranges == 1,
                "HEAD failure restores range support");
    TEST_ASSERT(trailer->hash != 0
                    && trailer->value.len == sizeof("sha-256=upstream") - 1
                    && memcmp(trailer->value.data, "sha-256=upstream",
                              sizeof("sha-256=upstream") - 1) == 0,
                "HEAD failure restores actual trailer entry");

    free_request(&r);
    TEST_PASS("HEAD Vary failure rollback verified");
}

/* ══════════════════════════════════════════════════════════════════
 * Content-Type and Content-Length consistency
 * ══════════════════════════════════════════════════════════════════ */

static void
test_content_type_and_length(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;

    TEST_SUBSECTION("Content-Type and Content-Length in full-buffer");

    memset(&conf, 0, sizeof(conf));
    memset(&result, 0, sizeof(result));
    result.markdown_len = 256;

    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");
    TEST_ASSERT(STR_EQ((char *) r.headers_out.content_type.data,
                        "text/markdown"),
                "Content-Type media type correct");
    TEST_ASSERT(STR_EQ((char *) r.headers_out.charset.data, "utf-8"),
                "Content-Type charset correct");
    TEST_ASSERT(r.headers_out.content_length_n == 256,
                "Content-Length matches markdown_len");

    free_request(&r);
    TEST_PASS("Content-Type and Content-Length verified");
}

static void
test_encoding_and_ranges_removal(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;

    TEST_SUBSECTION("Content-Encoding and Accept-Ranges removal");

    memset(&conf, 0, sizeof(conf));
    memset(&result, 0, sizeof(result));
    result.markdown_len = 50;

    r.headers_out.content_encoding = push_header(&r, "Content-Encoding", "gzip");
    r.headers_out.accept_ranges = push_header(&r, "Accept-Ranges", "bytes");

    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");
    TEST_ASSERT(r.headers_out.content_encoding == NULL,
                "Content-Encoding pointer cleared");
    TEST_ASSERT(r.headers_out.accept_ranges == NULL,
                "Accept-Ranges pointer cleared");

    free_request(&r);
    TEST_PASS("Content-Encoding and Accept-Ranges removal verified");
}

/* ══════════════════════════════════════════════════════════════════
 * Streaming path protocol metadata
 * ══════════════════════════════════════════════════════════════════ */

static void
test_streaming_etag_clearing(void)
{
    ngx_http_request_t r = new_request();
    ngx_table_elt_t *vary;

    TEST_SUBSECTION("Streaming path clears upstream ETag");

    /* Seed request with upstream ETag to simulate pre-streaming state */
    push_header(&r, "ETag", "\"upstream-html\"");
    r.headers_out.etag = find_header(&r, "ETag");

    /* Simulate streaming path: ngx_http_markdown_set_etag(r, NULL, 0)
     * invalidates all ETag headers and sets etag = NULL */
    TEST_ASSERT(ngx_http_markdown_set_etag(&r, NULL, 0) == NGX_OK,
                "set_etag(NULL, 0) should succeed");
    TEST_ASSERT(r.headers_out.etag == NULL,
                "Streaming path clears ETag pointer");

    /* Streaming path clears Content-Length to -1 (chunked transfer) */
    ngx_http_clear_content_length(&r);
    r.headers_out.content_length_n = -1;
    TEST_ASSERT(r.headers_out.content_length_n == -1,
                "Streaming path sets Content-Length to -1");

    /* Streaming path adds Vary: Accept */
    TEST_ASSERT(ngx_http_markdown_add_vary_accept(&r) == NGX_OK,
                "add_vary_accept should succeed");
    vary = find_header(&r, "Vary");
    TEST_ASSERT(vary != NULL, "Streaming path adds Vary header");
    TEST_ASSERT(STR_EQ((char *) vary->value.data, "Accept"),
                "Streaming Vary is 'Accept'");

    free_request(&r);
    TEST_PASS("Streaming path clears upstream ETag");
}

static void
test_engine_forces_fullbuffer_for_full_support(void)
{
    TEST_SUBSECTION("Engine forces full-buffer when conditional requests fully supported");

    TEST_ASSERT(simulate_select_path(NGX_HTTP_GET, 200, MODE_FULL_SUPPORT, ENGINE_ON)
                == PATH_FULLBUFFER,
                "full_support + engine on -> full-buffer");
    TEST_ASSERT(simulate_select_path(NGX_HTTP_GET, 200, MODE_FULL_SUPPORT, ENGINE_AUTO)
                == PATH_FULLBUFFER,
                "full_support + engine auto -> full-buffer");
    TEST_ASSERT(simulate_select_path(NGX_HTTP_GET, 200, MODE_IF_MODIFIED_SINCE_ONLY, ENGINE_ON)
                == PATH_STREAMING,
                "ims_only + engine on -> streaming");
    TEST_ASSERT(simulate_select_path(NGX_HTTP_GET, 200, MODE_DISABLED, ENGINE_ON)
                == PATH_STREAMING,
                "disabled + engine on -> streaming");

    TEST_PASS("Engine forces full-buffer for full_support verified");
}

/* ══════════════════════════════════════════════════════════════════
 * Upstream ETag handling
 * ══════════════════════════════════════════════════════════════════ */

static void
test_upstream_etag_all_invalidated(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    static uint8_t etag_val[] = "\"md-new\"";

    TEST_SUBSECTION("All upstream ETags invalidated on replacement");

    memset(&conf, 0, sizeof(conf));
    conf.policy.generate_etag = 1;
    memset(&result, 0, sizeof(result));
    result.markdown_len = 100;
    result.etag = etag_val;
    result.etag_len = sizeof(etag_val) - 1;

    push_header(&r, "ETag", "\"upstream-1\"");
    r.headers_out.etag = push_header(&r, "ETag", "\"upstream-2\"");

    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");
    TEST_ASSERT(count_active_headers(&r, "ETag") == 1,
                "Only one active ETag after replacement");

    free_request(&r);
    TEST_PASS("All upstream ETags invalidated on replacement");
}

static void
test_upstream_etag_preserved_failopen(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_request_t r_control = new_request();
    ngx_table_elt_t *etag_h;
    ngx_table_elt_t *etag_h_control;
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    static uint8_t md_etag[] = "\"md-etag\"";

    TEST_SUBSECTION("Upstream ETag preserved on fail-open");

    /* Seed request with upstream ETag via push_header/new_request */
    etag_h = push_header(&r, "ETag", "\"upstream-html\"");
    r.headers_out.etag = etag_h;

    /*
     * On fail-open, ngx_http_markdown_update_headers is NOT called.
     * The fail-open path (ngx_http_markdown_fail_open_buffered_response
     * or ngx_http_markdown_streaming_failopen_passthrough) forwards the
     * original response without modifying headers, so the upstream ETag
     * must remain intact. We simulate this by simply not calling
     * update_headers and asserting the ETag is preserved.
     *
     * NOTE: This is a fail-open header preservation simulation, not
     * production fail-open path coverage.  The test proves that
     * omitting update_headers preserves the upstream ETag.  Production
     * path coverage is provided by E2E test case 10.12 in
     * verify_streaming_failure_cache_e2e.sh, which triggers a real
     * conversion failure and asserts the upstream ETag is preserved.
     */
    TEST_ASSERT(r.headers_out.etag == etag_h,
                "ETag pointer unchanged on fail-open");
    TEST_ASSERT(count_active_headers(&r, "ETag") == 1,
                "One active ETag remains");

    /*
     * Control case: verify that the normal (non-fail-open) update path
     * DOES change the ETag when conversion succeeds.  This proves the
     * fail-open test is non-trivial — the update path would replace
     * the upstream ETag with a conversion ETag.
     */
    etag_h_control = push_header(&r_control, "ETag", "\"upstream-html\"");
    r_control.headers_out.etag = etag_h_control;

    memset(&conf, 0, sizeof(conf));
    conf.policy.generate_etag = 1;
    conf.token_estimate = 1;
    memset(&result, 0, sizeof(result));
    result.markdown_len = 100;
    result.etag = md_etag;
    result.etag_len = sizeof(md_etag) - 1;
    result.token_estimate = 10;

    TEST_ASSERT(ngx_http_markdown_update_headers(&r_control, &result, &conf) == NGX_OK,
                "Control: update_headers should succeed");
    TEST_ASSERT(r_control.headers_out.etag != etag_h_control,
                "Control: ETag pointer changed after update_headers (proves fail-open bypass is non-trivial)");

    free_request(&r);
    free_request(&r_control);
    TEST_PASS("Upstream ETag preserved on fail-open");
}

/* ══════════════════════════════════════════════════════════════════
 * Configuration mode behavior
 * ══════════════════════════════════════════════════════════════════ */

static void
test_config_modes(void)
{
    TEST_SUBSECTION("Configuration mode handling");

    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "\"abc\"", "\"abc\"", 1)
                == RC_MATCH,
                "full_support + match -> 304");
    TEST_ASSERT(handle_if_none_match(MODE_IF_MODIFIED_SINCE_ONLY, "\"abc\"", "\"abc\"", 1)
                == RC_MATCH_DECLINED,
                "ims_only -> skip INM");
    TEST_ASSERT(handle_if_none_match(MODE_DISABLED, "\"abc\"", "\"abc\"", 1)
                == RC_MATCH_DECLINED,
                "disabled -> skip INM");

    TEST_PASS("Configuration mode handling verified");
}

static void
test_full_support_etag_off(void)
{
    TEST_SUBSECTION("full_support mode with generate_etag off");

    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "\"abc\"", "\"abc\"", 0)
                == RC_MATCH_DECLINED,
                "full_support + etag off -> graceful decline");

    TEST_PASS("full_support with etag off degrades gracefully");
}

/* ══════════════════════════════════════════════════════════════════
 * Request/response matrix verification
 * ══════════════════════════════════════════════════════════════════ */

static void
test_matrix_get_absent_inm(void)
{
    TEST_SUBSECTION("GET absent If-None-Match");

    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, NULL, "W/\"md\"", 1)
                == RC_MATCH_DECLINED, "absent/full_support/on -> 200");
    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, NULL, "W/\"md\"", 0)
                == RC_MATCH_DECLINED, "absent/full_support/off -> 200");
    TEST_ASSERT(handle_if_none_match(MODE_IF_MODIFIED_SINCE_ONLY, NULL, "W/\"md\"", 1)
                == RC_MATCH_DECLINED, "absent/ims_only/on -> 200");
    TEST_ASSERT(handle_if_none_match(MODE_DISABLED, NULL, "W/\"md\"", 1)
                == RC_MATCH_DECLINED, "absent/disabled/on -> 200");

    TEST_PASS("GET absent INM matrix rows verified");
}

static void
test_matrix_get_match_inm(void)
{
    TEST_SUBSECTION("GET matching If-None-Match");

    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "W/\"md\"", "W/\"md\"", 1)
                == RC_MATCH, "match/full_support/on -> 304");
    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "W/\"md\"", "W/\"md\"", 0)
                == RC_MATCH_DECLINED, "match/full_support/off -> 200");

    TEST_PASS("GET match INM matrix rows verified");
}

static void
test_matrix_get_mismatch_inm(void)
{
    TEST_SUBSECTION("GET mismatching If-None-Match");

    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "\"other\"", "W/\"md\"", 1)
                == RC_MATCH_DECLINED, "mismatch/full_support/on -> 200");

    TEST_PASS("GET mismatch INM matrix rows verified");
}

static void
test_matrix_get_wildcard_inm(void)
{
    TEST_SUBSECTION("GET wildcard If-None-Match");

    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "*", "W/\"md\"", 1)
                == RC_MATCH, "wildcard/full_support/on -> 304");
    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "*", "W/\"md\"", 0)
                == RC_MATCH_DECLINED, "wildcard/full_support/off -> 200");

    TEST_PASS("GET wildcard INM matrix rows verified");
}

static void
test_matrix_get_malformed_inm(void)
{
    TEST_SUBSECTION("GET malformed If-None-Match");

    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "\"abc", "W/\"md\"", 1)
                == RC_MATCH_DECLINED, "malformed/full_support/on -> 200");
    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "\"abc", "W/\"md\"", 0)
                == RC_MATCH_DECLINED, "malformed/full_support/off -> 200");

    TEST_PASS("GET malformed INM matrix rows verified");
}

static void
test_matrix_head_rows(void)
{
    TEST_SUBSECTION("HEAD request matrix rows");

    TEST_ASSERT(simulate_select_path(NGX_HTTP_HEAD, 200, MODE_FULL_SUPPORT, ENGINE_ON)
                == PATH_FULLBUFFER, "HEAD always full-buffer");
    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, NULL, "W/\"md\"", 1)
                == RC_MATCH_DECLINED, "HEAD absent INM -> 200");
    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "W/\"md\"", "W/\"md\"", 1)
                == RC_MATCH, "HEAD match INM -> 304");
    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "\"other\"", "W/\"md\"", 1)
                == RC_MATCH_DECLINED, "HEAD mismatch INM -> 200");
    TEST_ASSERT(handle_if_none_match(MODE_FULL_SUPPORT, "*", "W/\"md\"", 1)
                == RC_MATCH, "HEAD wildcard INM -> 304");

    TEST_PASS("HEAD request matrix rows verified");
}

static void
test_matrix_streaming_exceptions(void)
{
    TEST_SUBSECTION("Streaming path protocol exceptions");

    /* Streaming: ETag absent, Content-Length absent, INM not evaluated */
    TEST_ASSERT(simulate_select_path(NGX_HTTP_GET, 200, MODE_FULL_SUPPORT, ENGINE_ON)
                == PATH_FULLBUFFER,
                "full_support forces full-buffer (INM not evaluated in streaming)");

    TEST_PASS("Streaming path protocol exceptions verified");
}

/* ══════════════════════════════════════════════════════════════════
 * Full-buffer/streaming parity checks
 * ══════════════════════════════════════════════════════════════════ */

/*
 * Simulate the streaming header update path.
 *
 * Mirrors the production streaming path which sets Content-Type,
 * clears Content-Length, and calls set_etag + add_vary_accept.
 * Centralizes the streaming header setup so parity tests don't
 * duplicate manual field assignments.
 */
static ngx_int_t
simulate_streaming_update_headers(ngx_http_request_t *r)
{
    r->headers_out.content_type.data =
        (u_char *) NGX_HTTP_MARKDOWN_CONTENT_TYPE_LITERAL;
    r->headers_out.content_type.len = NGX_HTTP_MARKDOWN_CONTENT_TYPE_LEN;
    r->headers_out.content_type_len = NGX_HTTP_MARKDOWN_CONTENT_TYPE_LEN;
    r->headers_out.charset.data =
        (u_char *) NGX_HTTP_MARKDOWN_CHARSET_LITERAL;
    r->headers_out.charset.len = NGX_HTTP_MARKDOWN_CHARSET_LEN;
    ngx_http_clear_content_length(r);
    r->headers_out.content_length_n = -1;

    if (ngx_http_markdown_set_etag(r, NULL, 0) != NGX_OK) {
        return NGX_ERROR;
    }
    if (ngx_http_markdown_add_vary_accept(r) != NGX_OK) {
        return NGX_ERROR;
    }

    return NGX_OK;
}

static void
test_parity_content_type(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_request_t r_stream = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    const ngx_table_elt_t *vary_fb;
    const ngx_table_elt_t *vary_st;

    TEST_SUBSECTION("Content-Type parity between full-buffer and streaming");

    memset(&conf, 0, sizeof(conf));
    memset(&result, 0, sizeof(result));
    result.markdown_len = 100;

    /* Full-buffer path */
    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");

    /* Streaming path: simulate via centralized helper */
    TEST_ASSERT(simulate_streaming_update_headers(&r_stream) == NGX_OK,
                "streaming update_headers simulation should succeed");

    /* Both paths produce the same media type and charset. */
    TEST_ASSERT(STR_EQ((char *) r.headers_out.content_type.data,
                        "text/markdown"),
                "Full-buffer Content-Type media type correct");
    TEST_ASSERT(STR_EQ((char *) r.headers_out.charset.data, "utf-8"),
                "Full-buffer Content-Type charset correct");
    TEST_ASSERT(r.headers_out.content_type.len == r_stream.headers_out.content_type.len,
                "Content-Type length parity between FB and streaming");

    /* Both paths have Vary: Accept */
    vary_fb = find_header(&r, "Vary");
    vary_st = find_header(&r_stream, "Vary");
    TEST_ASSERT(vary_fb != NULL, "Full-buffer has Vary");
    TEST_ASSERT(vary_st != NULL, "Streaming has Vary");

    free_request(&r);
    free_request(&r_stream);
    TEST_PASS("Content-Type and Vary parity verified");
}

static void
test_parity_exceptions(void)
{
    ngx_http_request_t r = new_request();
    ngx_http_request_t r_stream = new_request();
    ngx_http_markdown_conf_t conf;
    MarkdownResult result;
    static uint8_t etag_val[] = "\"md-parity\"";

    TEST_SUBSECTION("Parity exceptions: ETag, Content-Length, X-Markdown-Tokens differ");

    memset(&conf, 0, sizeof(conf));
    conf.policy.generate_etag = 1;
    conf.token_estimate = 1;
    memset(&result, 0, sizeof(result));
    result.markdown_len = 200;
    result.etag = etag_val;
    result.etag_len = sizeof(etag_val) - 1;
    result.token_estimate = 50;

    /* Full-buffer path */
    TEST_ASSERT(ngx_http_markdown_update_headers(&r, &result, &conf) == NGX_OK,
                "update_headers should succeed");

    /* Streaming path: simulate via centralized helper */
    TEST_ASSERT(simulate_streaming_update_headers(&r_stream) == NGX_OK,
                "streaming update_headers simulation should succeed");

    /* Exception 1: ETag - FB present, ST absent */
    TEST_ASSERT(r.headers_out.etag != NULL, "FB has ETag");
    TEST_ASSERT(r_stream.headers_out.etag == NULL, "ST clears ETag");

    /* Exception 2: Content-Length - FB exact, ST absent (-1) */
    TEST_ASSERT(r.headers_out.content_length_n == 200, "FB has exact CL");
    TEST_ASSERT(r_stream.headers_out.content_length_n == -1, "ST sets CL to -1");

    /* Exception 3: X-Markdown-Tokens - FB present, ST absent */
    TEST_ASSERT(find_header(&r, "X-Markdown-Tokens") != NULL,
                "FB has X-Markdown-Tokens");
    TEST_ASSERT(find_header(&r_stream, "X-Markdown-Tokens") == NULL,
                "ST has no X-Markdown-Tokens");

    /* Shared: Content-Type parity */
    TEST_ASSERT(STR_EQ((char *) r.headers_out.content_type.data,
                        (char *) r_stream.headers_out.content_type.data),
                "Content-Type parity between FB and ST");
    TEST_ASSERT(STR_EQ((char *) r.headers_out.charset.data,
                        (char *) r_stream.headers_out.charset.data),
                "Content-Type charset parity between FB and ST");

    /* Shared: Vary parity */
    TEST_ASSERT(find_header(&r, "Vary") != NULL, "FB has Vary");
    TEST_ASSERT(find_header(&r_stream, "Vary") != NULL, "ST has Vary");

    free_request(&r);
    free_request(&r_stream);
    TEST_PASS("Parity exceptions documented and verified");
}

/* ══════════════════════════════════════════════════════════════════
 * Main entry point
 * ══════════════════════════════════════════════════════════════════ */

int
main(void)
{
    printf("\n========================================\n");
    printf("protocol_correctness Tests\n");
    printf("========================================\n");

    /* ETag generation correctness */
    test_upstream_etag_replaced_when_enabled();
    test_upstream_etag_removed_when_disabled();

    /* If-None-Match parsing and comparison */
    test_inm_parsing_cases();
    test_weak_comparison();

    /* 304 Not Modified response construction */
    test_304_response_properties();

    /* Vary header management */
    test_vary_no_existing();
    test_vary_existing_without_accept();
    test_vary_existing_with_accept();
    test_vary_multiple_tokens();

    /* HEAD request handling */
    test_head_routes_to_fullbuffer();
    test_head_response_parity();
    test_head_vary_failure_rolls_back_headers();

    /* Content-Type and Content-Length consistency */
    test_content_type_and_length();
    test_encoding_and_ranges_removal();

    /* Streaming path protocol metadata */
    test_streaming_etag_clearing();
    test_engine_forces_fullbuffer_for_full_support();

    /* Upstream ETag handling */
    test_upstream_etag_all_invalidated();
    test_upstream_etag_preserved_failopen();

    /* Configuration mode behavior */
    test_config_modes();
    test_full_support_etag_off();

    /* Request/response matrix verification */
    test_matrix_get_absent_inm();
    test_matrix_get_match_inm();
    test_matrix_get_mismatch_inm();
    test_matrix_get_wildcard_inm();
    test_matrix_get_malformed_inm();
    test_matrix_head_rows();
    test_matrix_streaming_exceptions();

    /* Full-buffer/streaming parity checks */
    test_parity_content_type();
    test_parity_exceptions();

    printf("\n========================================\n");
    printf("All protocol_correctness tests passed!\n");
    printf("========================================\n\n");
    return 0;
}

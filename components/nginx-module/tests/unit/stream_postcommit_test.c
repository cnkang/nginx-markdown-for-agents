/*
 * Test: stream_postcommit
 *
 * Validates the post-commit safety property for the streaming
 * fallback state machine and the postcommit guard/delivery paths.
 */

#include "../include/test_common.h"

/* Pull in base NGINX types from stubs */
#include <ngx_config.h>
#include <ngx_core.h>
#include <ngx_http.h>

#ifndef NGX_LOG_DEBUG_HTTP
#define NGX_LOG_DEBUG_HTTP 0
#endif

#define ngx_log_debug0(level, log, err, fmt) \
    do { (void)(level); (void)(log); (void)(err); (void)(fmt); } while (0)

#define ngx_log_debug1(level, log, err, fmt, a1) \
    do { (void)(level); (void)(log); (void)(err); (void)(fmt); (void)(a1); } while (0)

#define ngx_log_debug3(level, log, err, fmt, a1, a2, a3) \
    do { (void)(level); (void)(log); (void)(err); (void)(fmt); (void)(a1); (void)(a2); (void)(a3); } while (0)

#ifndef NGX_HTTP_BAD_GATEWAY
#define NGX_HTTP_BAD_GATEWAY  502
#endif

#ifndef POST_COMMIT_SAFE_FINISH
#define POST_COMMIT_SAFE_FINISH 3
#endif

#ifndef POST_COMMIT_ABORT
#define POST_COMMIT_ABORT 4
#endif

#ifndef NGX_CONF_UNSET
#define NGX_CONF_UNSET (-1)
#endif

#ifndef NGX_CONF_UNSET_UINT
#define NGX_CONF_UNSET_UINT ((ngx_uint_t) -1)
#endif

#ifndef NGX_CONF_UNSET_SIZE
#define NGX_CONF_UNSET_SIZE ((size_t) -1)
#endif

#ifndef NGX_MAX_SIZE_T_VALUE
#define NGX_MAX_SIZE_T_VALUE ((size_t) -1)
#endif

#define MARKDOWN_STREAMING_ENABLED 1

#ifndef ngx_str_set
#define ngx_str_set(str, text)                                    \
    (str)->len = sizeof(text) - 1; (str)->data = (u_char *) text
#endif

#ifndef ngx_strncasecmp
#define ngx_strncasecmp(s1, s2, n) \
    strncasecmp((const char *) (s1), (const char *) (s2), (n))
#endif

#ifndef ngx_memcpy
#define ngx_memcpy(dst, src, n) memcpy((dst), (src), (n))
#endif

#ifndef NGX_HTTP_MARKDOWN_BUFFERED
#define NGX_HTTP_MARKDOWN_BUFFERED 0x08
#endif

typedef intptr_t ngx_err_t;

/* Define structs that the stubs only forward-declare */
struct ngx_log_s { int dummy; };
struct ngx_pool_s { ngx_log_t *log; };
struct ngx_array_s {
    void       *elts;
    ngx_uint_t  nelts;
    size_t      size;
    ngx_uint_t  nalloc;
    ngx_pool_t *pool;
};
struct ngx_shm_zone_s { int dummy; };
struct ngx_module_s { int dummy; };
struct ngx_command_s { int dummy; };
struct ngx_conf_s { ngx_pool_t *pool; };
struct ngx_chain_s { ngx_buf_t *buf; struct ngx_chain_s *next; };
struct ngx_http_complex_value_s { ngx_str_t value; };

typedef struct {
    ngx_log_t *log;
} ngx_connection_impl_t;

typedef struct {
    ngx_str_t     content_type;
    size_t        content_type_len;
    u_char       *content_type_lowcase;
    ngx_uint_t    status;
    off_t         content_length_n;
} ngx_http_headers_out_t;

struct ngx_http_request_s {
    ngx_connection_impl_t  *connection;
    ngx_pool_t             *pool;
    ngx_http_headers_out_t  headers_out;
    struct ngx_http_request_s *main;
    ngx_uint_t              buffered;
};

/* Include the module header for types */
#include "../../src/ngx_http_markdown_filter_module.h"

ngx_module_t ngx_http_markdown_filter_module;

static ngx_int_t (*ngx_http_next_body_filter)(ngx_http_request_t *r,
    ngx_chain_t *in);
#include "../../src/ngx_http_markdown_filter_chain_impl.h"

void
ngx_http_markdown_metrics_record_postcommit_pending(size_t bytes)
{
    UNUSED(bytes);
}

void
ngx_http_markdown_metrics_record_postcommit_copied_delivery(size_t bytes)
{
    UNUSED(bytes);
}

/* Track postcommit_abort metric invocations */
static int test_abort_metric_count;
static int test_safe_finish_metric_count;
static int test_terminal_abort_metric_count;

void
ngx_http_markdown_metrics_record_postcommit_abort(void)
{
    test_abort_metric_count++;
}

void
ngx_http_markdown_metrics_record_postcommit_safe_finish(void)
{
    test_safe_finish_metric_count++;
}

void
ngx_http_markdown_metrics_record_terminal_abort(void)
{
    test_terminal_abort_metric_count++;
}

/* Include the postcommit header for guard function */
#include "../../src/ngx_http_markdown_stream_postcommit.h"

/* Test infrastructure */
static ngx_log_t             test_log;
static struct ngx_pool_s     test_pool;
static ngx_connection_impl_t test_connection;
static ngx_http_request_t    test_request;

/* Track output_filter calls */
static int test_output_filter_called;
static int test_output_filter_rc;
static ngx_chain_t *test_output_filter_chain;
static ngx_buf_t *test_output_filter_buf;
static int test_poison_top_filter_called;

/* Saved downstream body filter used by the production delegation helper. */
static ngx_int_t
test_next_body_filter(ngx_http_request_t *r, ngx_chain_t *in)
{
    UNUSED(r);
    test_output_filter_called++;
    test_output_filter_chain = in;
    test_output_filter_buf = (in != NULL) ? in->buf : NULL;
    return test_output_filter_rc;
}

/* Poison top filter: these paths must never re-enter the global chain. */
ngx_int_t
ngx_http_output_filter(ngx_http_request_t *r, ngx_chain_t *in)
{
    UNUSED(r);
    UNUSED(in);
    test_poison_top_filter_called++;
    return NGX_ERROR;
}

/* Track ngx_calloc_buf behavior */
static int test_calloc_buf_called;
static ngx_buf_t *test_calloc_buf_result;
static ngx_buf_t  test_calloc_buf_storage;
static ngx_chain_t test_chain_link_storage;
static u_char test_palloc_storage[256];
static int test_palloc_called;
static int test_palloc_fail;
static size_t test_palloc_size;

/* Mock: ngx_calloc_buf */
ngx_buf_t *
ngx_calloc_buf(ngx_pool_t *pool)
{
    UNUSED(pool);
    test_calloc_buf_called++;
    if (test_calloc_buf_result != NULL) {
        return test_calloc_buf_result;
    }
    memset(&test_calloc_buf_storage, 0, sizeof(test_calloc_buf_storage));
    return &test_calloc_buf_storage;
}

void *
ngx_palloc(ngx_pool_t *pool, size_t size)
{
    UNUSED(pool);
    test_palloc_called++;
    test_palloc_size = size;
    if (test_palloc_fail || size > sizeof(test_palloc_storage)) {
        return NULL;
    }
    memset(test_palloc_storage, 0, sizeof(test_palloc_storage));
    return test_palloc_storage;
}

ngx_chain_t *
ngx_alloc_chain_link(ngx_pool_t *pool)
{
    UNUSED(pool);
    memset(&test_chain_link_storage, 0, sizeof(test_chain_link_storage));
    return &test_chain_link_storage;
}

/* Stub: ngx_log_error_core */
void
ngx_log_error_core(ngx_uint_t level, ngx_log_t *log,
                   ngx_err_t err, const char *fmt, ...)
{
    UNUSED(level); UNUSED(log); UNUSED(err); UNUSED(fmt);
}

/*
 * subrequest: stream_postcommit.c now includes inflight_impl.h (shared
 * inflight lifecycle).  Provide the atomic/pool stubs it needs
 * (single-threaded test — no real contention).  ngx_atomic_t and
 * friends come from nginx_stubs/ngx_core.h.
 */
static ngx_inline ngx_atomic_int_t
ngx_atomic_fetch_add(ngx_atomic_t *value, ngx_atomic_int_t add)
{
    ngx_atomic_int_t  old = *value;
    *value += add;
    return old;
}

static ngx_inline ngx_atomic_uint_t
ngx_atomic_cmp_set(ngx_atomic_uint_t *lock, ngx_atomic_uint_t old,
    ngx_atomic_uint_t set)
{
    if (*(volatile ngx_atomic_uint_t *) lock == old) {
        *lock = set;
        return 1;
    }
    return 0;
}

typedef struct ngx_pool_cleanup_s {
    void                         (*handler)(void *data);
    void                          *data;
    struct ngx_pool_cleanup_s     *next;
} ngx_pool_cleanup_t;

static ngx_pool_cleanup_t  test_cleanup;
static void               *test_cleanup_payload;

ngx_pool_cleanup_t *
ngx_pool_cleanup_add(ngx_pool_t *pool, size_t size)
{
    (void) pool;
    (void) size;
    memset(&test_cleanup, 0, sizeof(test_cleanup));
    test_cleanup.data = test_cleanup_payload;
    return &test_cleanup;
}

#define ngx_log_debug2(level, log, err, fmt, a1, a2) \
    do { (void)(level); (void)(log); (void)(err); (void)(fmt); \
         (void)(a1); (void)(a2); } while (0)

/* Include markdown_converter.h first for FFI type declarations */
#include "../../src/markdown_converter.h"

static uint32_t test_safe_finish_rc;
static u_char *test_safe_finish_data;
static uintptr_t test_safe_finish_len;
static int test_streaming_abort_called;
static int test_output_free_called;
static u_char *test_output_free_data;
static uintptr_t test_output_free_len;
static ngx_atomic_uint_t test_pending_output_requests;

/* Stub: markdown_streaming_safe_finish */
uint32_t
markdown_streaming_safe_finish(struct StreamingConverterHandle *handle,
    u_char **out_data, uintptr_t *out_len)
{
    UNUSED(handle);
    if (out_data != NULL) *out_data = test_safe_finish_data;
    if (out_len != NULL) *out_len = test_safe_finish_len;
    return test_safe_finish_rc;
}

/* Stub: markdown_streaming_abort */
void
markdown_streaming_abort(struct StreamingConverterHandle *handle)
{
    UNUSED(handle);
    test_streaming_abort_called++;
}

/* Stub: markdown_streaming_output_free */
void
markdown_streaming_output_free(u_char *data, uintptr_t len)
{
    test_output_free_called++;
    test_output_free_data = data;
    test_output_free_len = len;
}

void
ngx_http_markdown_pending_output_set(ngx_chain_t **slot, ngx_chain_t *value)
{
    if (slot == NULL) {
        return;
    }
    if (*slot == NULL && value != NULL) {
        test_pending_output_requests++;
    } else if (*slot != NULL && value == NULL
               && test_pending_output_requests > 0)
    {
        test_pending_output_requests--;
    }
    *slot = value;
}

ngx_atomic_uint_t
ngx_http_markdown_pending_output_current(void)
{
    return test_pending_output_requests;
}

/* Track the terminal trailer clear without pulling the full header TU. */
static ngx_uint_t test_clear_trailers_called;

void
ngx_http_markdown_clear_trailers(ngx_http_request_t *r)
{
    (void) r;
    test_clear_trailers_called++;
}

/* Include the postcommit source (for guard function) */
#include "../../src/ngx_http_markdown_stream_postcommit.c"

ngx_http_markdown_inflight_t ngx_http_markdown_g_inflight;
static ngx_http_markdown_inflight_cleanup_t test_inflight_cleanup_data;

static void test_setup(void)
{
    memset(&test_log, 0, sizeof(test_log));
    memset(&test_pool, 0, sizeof(test_pool));
    memset(&test_connection, 0, sizeof(test_connection));
    memset(&test_request, 0, sizeof(test_request));
    test_pool.log = &test_log;
    test_connection.log = &test_log;
    test_request.connection = &test_connection;
    test_request.pool = &test_pool;
    test_request.main = &test_request;
    test_output_filter_called = 0;
    test_output_filter_rc = NGX_OK;
    test_output_filter_chain = NULL;
    test_output_filter_buf = NULL;
    test_poison_top_filter_called = 0;
    ngx_http_next_body_filter = test_next_body_filter;
    test_calloc_buf_called = 0;
    test_calloc_buf_result = NULL;
    memset(&test_calloc_buf_storage, 0, sizeof(test_calloc_buf_storage));
    memset(&test_chain_link_storage, 0, sizeof(test_chain_link_storage));
    memset(test_palloc_storage, 0, sizeof(test_palloc_storage));
    test_palloc_called = 0;
    test_palloc_fail = 0;
    test_palloc_size = 0;
    test_safe_finish_rc = POST_COMMIT_ABORT;
    test_safe_finish_data = NULL;
    test_safe_finish_len = 0;
    test_streaming_abort_called = 0;
    test_output_free_called = 0;
    test_output_free_data = NULL;
    test_output_free_len = 0;
    test_pending_output_requests = 0;
    test_abort_metric_count = 0;
    test_safe_finish_metric_count = 0;
    test_terminal_abort_metric_count = 0;
    memset(&test_cleanup, 0, sizeof(test_cleanup));
    test_cleanup_payload = NULL;
    test_clear_trailers_called = 0;
}


/* --- Postcommit guard function tests --- */

static void test_guard_passes_non_html(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "# Hello Markdown";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_OK, "guard passes for Markdown content");
    TEST_PASS("Guard passes for non-HTML content");
}

static void test_guard_fails_doctype(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "<!DOCTYPE html><html><body>Hi</body></html>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard fails for DOCTYPE content");
    TEST_PASS("Guard fails for content starting with <!DOCTYPE");
}

static void test_guard_fails_html_tag(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "<html><head></head><body>Hi</body></html>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard fails for <html tag");
    TEST_PASS("Guard fails for content starting with <html");
}

static void test_guard_fails_leading_whitespace_doctype(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = " \r\n\t<!doctype html><html></html>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard fails for whitespace-prefixed doctype");
    TEST_PASS("Guard detects whitespace-prefixed doctype");
}

static void test_guard_fails_bom_prefixed_html(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "\xef\xbb\xbf<html><body>Hi</body></html>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard fails for BOM-prefixed html tag");
    TEST_PASS("Guard detects BOM-prefixed html");
}

static void test_guard_fails_meta_prefix(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "<meta charset=\"utf-8\"><html></html>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard fails for meta-prefixed HTML");
    TEST_PASS("Guard detects meta-prefixed HTML");
}

static void test_guard_passes_non_committed_state(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "<!DOCTYPE html><html>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_PRE_COMMIT;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_OK,
                "guard passes in non-committed state");
    TEST_PASS("Guard passes in non-committed states");
}

static void test_guard_null_params(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    rc = ngx_http_markdown_stream_postcommit_guard(
        NULL, &ctx, NULL);
    TEST_ASSERT(rc == NGX_ERROR, "guard NULL request -> ERROR");

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, NULL, NULL);
    TEST_ASSERT(rc == NGX_ERROR, "guard NULL ctx -> ERROR");

    TEST_PASS("Guard NULL parameters return NGX_ERROR");
}


/* --- safe_finish tests --- */

static void test_safe_finish_happy_path(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_OK, "safe_finish returns NGX_OK");
    TEST_ASSERT(ctx.stream_sm.state
                == NGX_HTTP_MD_STATE_POST_COMMIT_SAFE_FINISH,
                "state = POST_COMMIT_SAFE_FINISH");
    TEST_ASSERT(test_output_filter_called == 1,
                "send_terminal called saved downstream filter");
    TEST_ASSERT(test_output_filter_chain != NULL,
                "delegation helper forwarded the terminal chain");
    TEST_ASSERT(test_poison_top_filter_called == 0,
                "send_terminal bypassed the poison top filter");
    TEST_ASSERT(test_streaming_abort_called == 0,
                "streaming abort must not be called on success");
    TEST_ASSERT(test_safe_finish_metric_count == 1,
                "safe_finish lifecycle metric must record first entry");
    TEST_ASSERT(test_clear_trailers_called == 1,
                "terminal send must clear upstream trailers");
    TEST_PASS("safe_finish happy path");
}

static void test_safe_finish_empty_rust_output_sends_terminal(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;
    ctx.streaming.handle =
        (struct StreamingConverterHandle *) (uintptr_t) 0x1;
    test_safe_finish_rc = POST_COMMIT_SAFE_FINISH;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_OK,
                "empty Rust safe_finish output should succeed");
    TEST_ASSERT(test_output_filter_called == 1,
                "empty safe_finish should send terminal chain");
    TEST_ASSERT(test_output_filter_buf != NULL
                && test_output_filter_buf->last_buf == 1,
                "empty safe_finish terminal should set last_buf");
    TEST_ASSERT(test_output_free_called == 0,
                "empty safe_finish should not free a NULL output");
    TEST_ASSERT(ctx.streaming.handle == NULL,
                "safe_finish consumes the streaming handle");
    TEST_ASSERT(test_streaming_abort_called == 0,
                "streaming abort must not be called on empty output success");
    TEST_PASS("safe_finish empty Rust output sends terminal");
}

static void test_safe_finish_copies_rust_output_before_free(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;
    u_char closing[] = "\n```";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;
    ctx.streaming.handle =
        (struct StreamingConverterHandle *) (uintptr_t) 0x1;
    test_safe_finish_rc = POST_COMMIT_SAFE_FINISH;
    test_safe_finish_data = closing;
    test_safe_finish_len = sizeof(closing) - 1;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_OK,
                "non-empty Rust safe_finish output should succeed");
    TEST_ASSERT(test_output_filter_buf != NULL,
                "closing bytes should be sent");
    TEST_ASSERT(test_output_filter_buf->pos != closing,
                "closing bytes should be copied to pool memory");
    TEST_ASSERT(test_palloc_called == 1,
                "pool allocation should be used for closing bytes");
    TEST_ASSERT(test_palloc_size == sizeof(closing) - 1,
                "pool allocation size should match closing length");
    TEST_ASSERT(memcmp(test_output_filter_buf->pos, closing,
                       sizeof(closing) - 1) == 0,
                "pool copy should preserve closing bytes");
    TEST_ASSERT(test_output_free_called == 1,
                "Rust output should be freed exactly once");
    TEST_ASSERT(test_output_free_data == closing,
                "Rust free should use original output pointer");
    TEST_ASSERT(test_output_free_len == sizeof(closing) - 1,
                "Rust free should use original output length");
    TEST_ASSERT(test_streaming_abort_called == 0,
                "streaming abort must not be called on successful copy path");
    TEST_PASS("safe_finish copies Rust output before free");
}

/*
 * Handle consumption ends conversion work before closure delivery. Release
 * the slot even when downstream backpressures the closing bytes.
 */
static void
test_safe_finish_releases_inflight_before_terminal_drain(void)
{
    ngx_http_markdown_ctx_t  ctx;
    ngx_http_markdown_conf_t conf;
    ngx_int_t                rc;
    u_char                   closing[] = "\n```";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    memset(&conf, 0, sizeof(conf));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;
    ctx.streaming.handle =
        (struct StreamingConverterHandle *) (uintptr_t) 0x1;
    conf.routing.max_inflight = 1;
    test_safe_finish_rc = POST_COMMIT_SAFE_FINISH;
    test_safe_finish_data = closing;
    test_safe_finish_len = sizeof(closing) - 1;
    test_output_filter_rc = NGX_AGAIN;
    memset(&test_inflight_cleanup_data, 0, sizeof(test_inflight_cleanup_data));
    test_cleanup_payload = &test_inflight_cleanup_data;
    ngx_http_markdown_inflight_reset();

    rc = ngx_http_markdown_inflight_try_increment(
        &test_request, &conf, &ctx);
    TEST_ASSERT(rc == NGX_OK && ngx_http_markdown_inflight_current() == 1,
        "safe-finish request must hold one conversion slot");

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);
    TEST_ASSERT(rc == NGX_AGAIN,
        "backpressured safe-finish output remains pending");
    TEST_ASSERT(ctx.streaming.handle == NULL,
        "safe-finish consumes its Rust handle before output drains");
    TEST_ASSERT(ctx.lifecycle.inflight_cleanup == NULL
                && ngx_http_markdown_inflight_current() == 0,
        "conversion completion releases its slot before terminal drain");

    TEST_ASSERT(test_cleanup.handler != NULL,
        "the request pool retains an idempotent cleanup backstop");
    test_cleanup.handler(test_cleanup.data);
    TEST_ASSERT(ngx_http_markdown_inflight_current() == 0,
        "later pool cleanup must not release the slot twice");
    TEST_PASS("safe-finish releases inflight before terminal drain");
}


/*
 * Two backpressures in a row, then success: the pending chain must stay the
 * one the downstream owns, the resume counter must count each resume, and the
 * terminal must be confirmed exactly once. A resume that re-sent the original
 * chain, or cleared the pending state on the first NGX_AGAIN, fails here.
 */
static void test_safe_finish_repeated_backpressure_resumes_without_resending(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;
    ngx_chain_t *owned;
    u_char closing[] = "\n```";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;
    ctx.streaming.handle =
        (struct StreamingConverterHandle *) (uintptr_t) 0x1;
    test_safe_finish_rc = POST_COMMIT_SAFE_FINISH;
    test_safe_finish_data = closing;
    test_safe_finish_len = sizeof(closing) - 1;

    test_output_filter_rc = NGX_AGAIN;
    rc = ngx_http_markdown_stream_postcommit_safe_finish(&test_request, &ctx);
    TEST_ASSERT(rc == NGX_AGAIN, "first backpressure returns NGX_AGAIN");
    TEST_ASSERT(ctx.streaming.pending_output == test_output_filter_chain,
                "first backpressure keeps the downstream-owned chain");
    TEST_ASSERT(ngx_http_markdown_pending_output_current() == 1,
                "first backpressure counts one pending delivery");

    /* The downstream owns the chain from the first attempt, so the resume must
     * hand it NULL instead of the original chain. */
    owned = ctx.streaming.pending_output;
    test_output_filter_rc = NGX_AGAIN;
    rc = ngx_http_markdown_stream_postcommit_safe_finish(&test_request, &ctx);
    TEST_ASSERT(rc == NGX_AGAIN, "second backpressure still returns NGX_AGAIN");
    TEST_ASSERT(test_output_filter_called == 2,
                "each resume reaches the downstream");
    TEST_ASSERT(test_output_filter_chain == NULL,
                "the resume must pass NULL, not the chain the downstream owns");
    TEST_ASSERT(owned != NULL && test_output_filter_chain != owned,
                "the original chain is never handed over twice");
    /* The gauge counts outstanding pending deliveries, so a repeated
     * backpressure on the same delivery must not add a second one. */
    TEST_ASSERT(ngx_http_markdown_pending_output_current() == 1,
                "a repeated backpressure does not double-count the delivery");
    TEST_ASSERT(ctx.streaming.main_terminal_sent == 0,
                "two backpressures must not confirm the terminal");

    test_output_filter_rc = NGX_DONE;
    rc = ngx_http_markdown_stream_postcommit_safe_finish(&test_request, &ctx);
    TEST_ASSERT(rc == NGX_OK, "the drained resume completes");
    TEST_ASSERT(ctx.streaming.pending_output == NULL,
                "a completed resume clears the pending chain");
    TEST_ASSERT(ngx_http_markdown_pending_output_current() == 0,
                "a completed resume clears the pending count");
    TEST_ASSERT(ctx.streaming.main_terminal_sent == 1,
                "the terminal is confirmed exactly once");
    TEST_ASSERT(test_streaming_abort_called == 0,
                "no resume aborts the handle");
    TEST_ASSERT(test_poison_top_filter_called == 0,
                "no resume bypasses the saved downstream filter");
}

static void test_safe_finish_backpressure_preserves_pending_chain(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;
    u_char closing[] = "\n```";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;
    ctx.streaming.handle =
        (struct StreamingConverterHandle *) (uintptr_t) 0x1;
    test_safe_finish_rc = POST_COMMIT_SAFE_FINISH;
    test_safe_finish_data = closing;
    test_safe_finish_len = sizeof(closing) - 1;
    test_output_filter_rc = NGX_AGAIN;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_AGAIN,
                "closing-byte backpressure should return NGX_AGAIN");
    TEST_ASSERT(test_output_filter_called == 1,
                "NGX_AGAIN came from the saved downstream filter");
    TEST_ASSERT(test_poison_top_filter_called == 0,
                "backpressured send bypassed the poison top filter");
    TEST_ASSERT(ctx.streaming.pending_output == test_output_filter_chain,
                "pending chain should be the pool-owned output chain");
    TEST_ASSERT(ctx.streaming.pending_meta.has_data == 1,
                "pending chain should be marked as data-bearing");
    TEST_ASSERT(ctx.streaming.pending_meta.bytes == sizeof(closing) - 1,
                "pending byte count should match closing length");
    TEST_ASSERT(ctx.streaming.pending_meta.main_terminal == 1,
                "main terminal metadata must survive NGX_AGAIN");
    TEST_ASSERT(ctx.streaming.pending_meta.subrequest_terminal == 0,
                "main terminal must not set subrequest metadata");
    TEST_ASSERT(ctx.streaming.main_terminal_sent == 0,
                "NGX_AGAIN must not confirm main terminal delivery");
    TEST_ASSERT((test_request.buffered & NGX_HTTP_MARKDOWN_BUFFERED) != 0,
                "request should be marked buffered on backpressure");
    TEST_ASSERT(test_output_free_called == 1,
                "Rust output should still be freed after pool copy");
    TEST_ASSERT(ngx_http_markdown_pending_output_current() == 1,
                "pending-output counter should increment on backpressure");
    TEST_ASSERT(test_streaming_abort_called == 0,
                "streaming abort must not be called on backpressure");

    /* Re-enter through the production safe-finish path to drain the
     * downstream-owned chain with NULL after backpressure clears. */
    test_output_filter_rc = NGX_DONE;
    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);
    TEST_ASSERT(rc == NGX_OK,
                "safe_finish should consume NGX_DONE from pending output");
    TEST_ASSERT(test_output_filter_called == 2,
                "safe_finish re-entry should call downstream with NULL");
    TEST_ASSERT(test_output_filter_chain == NULL,
                "pending output must be resumed with NULL");
    TEST_ASSERT(ctx.streaming.pending_output == NULL,
                "pending chain should clear after successful re-entry");
    TEST_ASSERT(ngx_http_markdown_pending_output_current() == 0,
                "pending-output counter should decrement after re-entry");
    TEST_ASSERT(ctx.streaming.main_terminal_sent == 1,
                "re-entry should latch the delivered main terminal");
    TEST_ASSERT((test_request.buffered & NGX_HTTP_MARKDOWN_BUFFERED) == 0,
                "successful re-entry should clear module buffering");
    TEST_PASS("safe_finish backpressure preserves pending chain");
}

static void test_safe_finish_data_only_pending_continues_to_terminal(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t data_buf;
    ngx_int_t rc;
    u_char payload[] = "pending markdown";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    memset(&data_buf, 0, sizeof(data_buf));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;
    data_buf.pos = payload;
    data_buf.last = payload + sizeof(payload) - 1;
    data_buf.memory = 1;

    test_output_filter_rc = NGX_AGAIN;
    rc = ngx_http_markdown_stream_postcommit_send_chain(
        &test_request, &ctx, &data_buf, 1, sizeof(payload) - 1);

    TEST_ASSERT(rc == NGX_AGAIN,
                "data-only pending send should return NGX_AGAIN");
    TEST_ASSERT(ctx.streaming.pending_output != NULL,
                "data-only pending send should retain the chain");
    TEST_ASSERT(ctx.streaming.pending_meta.has_data == 1,
                "data-only pending send should preserve has_data");
    TEST_ASSERT(ctx.streaming.pending_meta.main_terminal == 0,
                "data-only pending send must not mark main terminal");
    TEST_ASSERT(ctx.streaming.main_terminal_sent == 0,
                "data-only pending send must not latch main terminal");

    test_output_filter_rc = NGX_OK;
    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_OK,
                "safe_finish should drain data-only pending output");
    TEST_ASSERT(test_output_filter_called == 3,
                "safe_finish should resume data then send a terminal chain");
    TEST_ASSERT(ctx.streaming.pending_output == NULL,
                "data-only pending output should clear after resume");
    TEST_ASSERT(ctx.streaming.main_terminal_sent == 1,
                "safe_finish should send the terminal after data-only resume");
    TEST_PASS("data-only pending output does not swallow terminal delivery");
}

static void test_safe_finish_idempotent_reentry(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_POST_COMMIT_SAFE_FINISH;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_OK,
                "safe_finish idempotent returns NGX_OK");
    TEST_ASSERT(ctx.stream_sm.state
                == NGX_HTTP_MD_STATE_POST_COMMIT_SAFE_FINISH,
                "state stays POST_COMMIT_SAFE_FINISH");
    TEST_PASS("safe_finish idempotent re-entry");
}

static void test_safe_finish_then_abort_does_not_double_send(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);
    TEST_ASSERT(rc == NGX_OK, "safe_finish should succeed");
    TEST_ASSERT(ctx.streaming.main_terminal_sent == 1,
                "safe_finish should latch terminal send");

    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, &ctx);
    TEST_ASSERT(rc == NGX_OK, "abort after safe_finish should be OK");
    TEST_ASSERT(test_output_filter_called == 1,
                "abort after safe_finish should not send second terminal");
    TEST_PASS("safe_finish followed by abort is terminal-idempotent");
}

static void test_subrequest_terminal_delivery_lifecycle(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_http_request_t main_request;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    memset(&main_request, 0, sizeof(main_request));
    test_request.main = &main_request;
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);
    TEST_ASSERT(rc == NGX_OK, "subrequest safe_finish should succeed");
    TEST_ASSERT(ctx.streaming.main_terminal_sent == 0,
                "subrequest terminal must not latch main terminal state");
    TEST_ASSERT(ctx.streaming.subrequest_terminal_sent == 1,
                "subrequest terminal should latch after confirmed delivery");
    TEST_ASSERT(test_output_filter_buf != NULL,
                "subrequest terminal chain must be present");
    TEST_ASSERT(test_output_filter_buf->last_buf == 0,
                "subrequest terminal must not carry last_buf");
    TEST_ASSERT(test_output_filter_buf->last_in_chain == 1,
                "subrequest terminal must carry last_in_chain");

    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, &ctx);
    TEST_ASSERT(rc == NGX_OK, "subrequest abort after finish should be OK");
    TEST_ASSERT(test_output_filter_called == 1,
                "confirmed subrequest terminal must not be sent twice");

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    memset(&main_request, 0, sizeof(main_request));
    test_request.main = &main_request;
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;
    test_output_filter_rc = NGX_AGAIN;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);
    TEST_ASSERT(rc == NGX_AGAIN,
                "subrequest terminal backpressure should propagate");
    TEST_ASSERT(ctx.streaming.subrequest_terminal_sent == 0,
                "NGX_AGAIN must not confirm subrequest terminal delivery");
    TEST_ASSERT(ctx.streaming.pending_meta.main_terminal == 0,
                "subrequest pending chain must not set main metadata");
    TEST_ASSERT(ctx.streaming.pending_meta.subrequest_terminal == 1,
                "subrequest terminal metadata must survive NGX_AGAIN");
    TEST_PASS("subrequest terminal delivery lifecycle is request-aware");
}

static void test_safe_finish_invalid_state(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_PRE_COMMIT;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_ERROR,
                "safe_finish from PRE_COMMIT -> NGX_ERROR");

    ctx.stream_sm.state = NGX_HTTP_MD_STATE_PASSTHROUGH;
    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_ERROR,
                "safe_finish from PASSTHROUGH -> NGX_ERROR");
    TEST_PASS("safe_finish invalid state returns NGX_ERROR");
}

static void test_safe_finish_null_params(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(NULL, &ctx);
    TEST_ASSERT(rc == NGX_ERROR, "safe_finish NULL r -> ERROR");

    rc = ngx_http_markdown_stream_postcommit_safe_finish(&test_request, NULL);
    TEST_ASSERT(rc == NGX_ERROR, "safe_finish NULL ctx -> ERROR");
    TEST_PASS("safe_finish NULL parameters return NGX_ERROR");
}

/*
 * Feature: pre-lts-convergence-092, Property 11: Non-deliverable failures
 * never re-send bytes or count as fail-open success
 */
static void test_safe_finish_send_terminal_fails(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    /* Make send_terminal fail */
    test_output_filter_rc = NGX_ERROR;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_ERROR,
                "safe_finish send_terminal fails -> NGX_ERROR");
    TEST_ASSERT(test_streaming_abort_called == 0,
                "streaming abort must not be called when send_terminal fails");
    TEST_PASS("safe_finish send_terminal failure propagates");
}


static void test_safe_finish_invalid_input_aborts_handle(void)
{
    ngx_http_markdown_ctx_t ctx;
    struct StreamingConverterHandle *handle;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;
    handle = (struct StreamingConverterHandle *) (uintptr_t) 0x1;
    ctx.streaming.handle = handle;
    test_safe_finish_rc = ERROR_INVALID_INPUT;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_ERROR,
                "invalid FFI input should propagate as NGX_ERROR");
    TEST_ASSERT(test_streaming_abort_called == 1,
                "invalid FFI input must explicitly abort the handle");
    TEST_ASSERT(ctx.streaming.handle == NULL,
                "aborted handle must be cleared");
    TEST_PASS("safe_finish invalid input aborts Rust handle");
}

/* --- abort tests --- */

static void test_abort_happy_path(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, &ctx);

    TEST_ASSERT(rc == NGX_OK, "abort returns NGX_OK");
    TEST_ASSERT(ctx.stream_sm.state == NGX_HTTP_MD_STATE_POST_COMMIT_ABORT,
                "state = POST_COMMIT_ABORT");
    TEST_ASSERT(test_output_filter_called == 1,
                "send_terminal called output_filter");
    TEST_ASSERT(test_terminal_abort_metric_count == 1,
                "terminal abort metric recorded once on delivery");
    TEST_PASS("abort happy path");
}

static void test_abort_from_safe_finish_state(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_POST_COMMIT_SAFE_FINISH;

    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, &ctx);

    TEST_ASSERT(rc == NGX_OK, "abort from SAFE_FINISH returns NGX_OK");
    TEST_ASSERT(ctx.stream_sm.state == NGX_HTTP_MD_STATE_POST_COMMIT_ABORT,
                "state = POST_COMMIT_ABORT");
    TEST_ASSERT(test_terminal_abort_metric_count == 1,
                "terminal abort metric recorded once on delivery");
    TEST_PASS("abort from POST_COMMIT_SAFE_FINISH state");
}

static void test_abort_idempotent_reentry(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_POST_COMMIT_ABORT;

    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, &ctx);

    TEST_ASSERT(rc == NGX_OK, "abort idempotent returns NGX_OK");
    TEST_ASSERT(ctx.stream_sm.state == NGX_HTTP_MD_STATE_POST_COMMIT_ABORT,
                "state stays POST_COMMIT_ABORT");
    TEST_PASS("abort idempotent re-entry");
}

static void test_abort_invalid_state(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_PRE_COMMIT;

    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, &ctx);

    TEST_ASSERT(rc == NGX_ERROR,
                "abort from PRE_COMMIT -> NGX_ERROR");

    ctx.stream_sm.state = NGX_HTTP_MD_STATE_NOT_ELIGIBLE;
    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, &ctx);

    TEST_ASSERT(rc == NGX_ERROR,
                "abort from NOT_ELIGIBLE -> NGX_ERROR");
    TEST_PASS("abort invalid state returns NGX_ERROR");
}

static void test_abort_null_params(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    rc = ngx_http_markdown_stream_postcommit_abort(NULL, &ctx);
    TEST_ASSERT(rc == NGX_ERROR, "abort NULL r -> ERROR");

    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, NULL);
    TEST_ASSERT(rc == NGX_ERROR, "abort NULL ctx -> ERROR");
    TEST_PASS("abort NULL parameters return NGX_ERROR");
}

static void test_abort_send_terminal_fails(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    /* Make send_terminal fail */
    test_output_filter_rc = NGX_ERROR;

    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, &ctx);

    TEST_ASSERT(rc == NGX_ERROR,
                "abort send_terminal fails -> NGX_ERROR");
    TEST_ASSERT(test_terminal_abort_metric_count == 0,
                "terminal abort metric NOT recorded on failed delivery");
    TEST_PASS("abort send_terminal failure propagates");
}

/* --- postcommit_log tests --- */

static void test_postcommit_log_null_params(void)
{
    test_setup();

    /* Should not crash with NULL params */
    ngx_http_markdown_stream_postcommit_log(NULL, NULL, NULL,
        MARKDOWN_REASON_CODE_STREAMING_MID_FLIGHT_ERROR);
    ngx_http_markdown_stream_postcommit_log(&test_request, NULL, "abort",
        MARKDOWN_REASON_CODE_STREAMING_MID_FLIGHT_ERROR);
    TEST_PASS("postcommit_log NULL params handled safely");
}

static void test_postcommit_log_happy_path(void)
{
    ngx_http_markdown_ctx_t ctx;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_POST_COMMIT_ABORT;

    /* Should not crash */
    ngx_http_markdown_stream_postcommit_log(
        &test_request, &ctx, "safe_finish",
        MARKDOWN_REASON_CODE_STREAMING_MID_FLIGHT_ERROR);

    ngx_http_markdown_stream_postcommit_log(
        &test_request, &ctx, "abort",
        MARKDOWN_REASON_CODE_STREAMING_MID_FLIGHT_ERROR);

    TEST_PASS("postcommit_log emits log without crashing");
}

/* --- send_terminal subrequest test --- */

static void test_send_terminal_subrequest(void)
{
    ngx_http_request_t subrequest;
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&subrequest, 0, sizeof(subrequest));
    memset(&ctx, 0, sizeof(ctx));

    subrequest.connection = &test_connection;
    subrequest.pool = &test_pool;
    /* subrequest.main points to a different request */
    subrequest.main = &test_request;
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    rc = ngx_http_markdown_stream_postcommit_abort(&subrequest, &ctx);

    TEST_ASSERT(rc == NGX_OK, "subrequest abort returns NGX_OK");
    /* For subrequest, last_buf should be 0 (not main request) */
    TEST_ASSERT(test_calloc_buf_storage.last_buf == 0,
                "subrequest: last_buf = 0");
    TEST_ASSERT(test_calloc_buf_storage.last_in_chain == 1,
                "subrequest: last_in_chain = 1");
    TEST_PASS("send_terminal handles subrequest correctly");
}

/* --- Guard with multi-buffer chain --- */

static void test_guard_multi_buffer_chain(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf1, buf2;
    ngx_chain_t chain1, chain2;
    ngx_int_t rc;
    u_char data1[] = "# Markdown content";
    u_char data2[] = "<!DOCTYPE html>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf1, 0, sizeof(buf1));
    buf1.pos = data1;
    buf1.last = data1 + sizeof(data1) - 1;
    buf1.memory = 1;
    chain1.buf = &buf1;
    chain1.next = &chain2;

    memset(&buf2, 0, sizeof(buf2));
    buf2.pos = data2;
    buf2.last = data2 + sizeof(data2) - 1;
    buf2.memory = 1;
    chain2.buf = &buf2;
    chain2.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain1);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard detects DOCTYPE in second buffer");
    TEST_PASS("Guard detects HTML in multi-buffer chain");
}

/* --- Guard with short buffer --- */

static void test_guard_short_buffer(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "<htm";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + 4;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_OK,
                "guard passes for short buffer (< 5 bytes)");
    TEST_PASS("Guard passes for buffer shorter than signature");
}

/* --- Guard with NULL buf in chain --- */

static void test_guard_null_buf_in_chain(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_chain_t chain;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    chain.buf = NULL;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_OK, "guard passes with NULL buf");
    TEST_PASS("Guard handles NULL buf in chain");
}

/* --- Guard case-insensitive DOCTYPE --- */

static void test_guard_case_insensitive_doctype(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "<!doctype HTML>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard detects lowercase <!doctype");
    TEST_PASS("Guard case-insensitive DOCTYPE detection");
}


/*
 * Regression test: safe_finish success + close_len == 0 +
 * send_terminal returns NGX_AGAIN.
 *
 * Validates that the terminal-only branch in finish_via_rust()
 * preserves NGX_AGAIN (backpressure) instead of converting it
 * to NGX_ERROR.  Without this fix, downstream backpressure on
 * the terminal buffer would incorrectly trigger the abort path.
 */
static void test_safe_finish_no_closing_bytes_backpressure(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;
    ctx.streaming.handle =
        (struct StreamingConverterHandle *) (uintptr_t) 0x1;

    /* Rust safe_finish succeeds with no closing bytes */
    test_safe_finish_rc = POST_COMMIT_SAFE_FINISH;
    test_safe_finish_data = NULL;
    test_safe_finish_len = 0;

    /* Downstream returns NGX_AGAIN on terminal chain */
    test_output_filter_rc = NGX_AGAIN;

    rc = ngx_http_markdown_stream_postcommit_safe_finish(
        &test_request, &ctx);

    TEST_ASSERT(rc == NGX_AGAIN,
                "no-closing-bytes + terminal NGX_AGAIN "
                "should propagate NGX_AGAIN");
    TEST_ASSERT(ctx.streaming.pending_output != NULL,
                "pending_output should be set on backpressure");
    TEST_ASSERT(ctx.streaming.pending_meta.has_data == 0,
                "pending_has_data should be 0 (terminal only)");
    TEST_ASSERT(ctx.streaming.pending_meta.main_terminal == 1,
                "terminal-only metadata must survive NGX_AGAIN");
    TEST_ASSERT(
        (test_request.buffered & NGX_HTTP_MARKDOWN_BUFFERED) != 0,
        "request should be marked buffered");
    TEST_ASSERT(ctx.streaming.handle == NULL,
                "handle should be consumed regardless");
    TEST_PASS("safe_finish no-closing-bytes backpressure preserved");
}


/*
 * Guard test: detect <body tag (extended signatures in 0.8.0+).
 */
static void test_guard_fails_body_tag(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "<body class=\"main\">Content</body>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard detects <body tag");
    TEST_PASS("Guard detects <body> tag");
}


/*
 * Guard test: detect <script tag (extended signatures in 0.8.0+).
 */
static void test_guard_fails_script_tag(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "<script>alert('xss')</script>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard detects <script tag");
    TEST_PASS("Guard detects <script> tag");
}


/*
 * Guard test: detect <!-- HTML comment (extended signatures in 0.8.0+).
 */
static void test_guard_fails_html_comment(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_buf_t buf;
    ngx_chain_t chain;
    ngx_int_t rc;
    u_char data[] = "<!-- This is a comment --><div>test</div>";

    test_setup();
    memset(&ctx, 0, sizeof(ctx));
    ctx.stream_sm.state = NGX_HTTP_MD_STATE_COMMITTED;

    memset(&buf, 0, sizeof(buf));
    buf.pos = data;
    buf.last = data + sizeof(data) - 1;
    buf.memory = 1;
    chain.buf = &buf;
    chain.next = NULL;

    rc = ngx_http_markdown_stream_postcommit_guard(
        &test_request, &ctx, &chain);

    TEST_ASSERT(rc == NGX_ERROR,
                "guard detects <!-- comment");
    TEST_PASS("Guard detects <!-- HTML comment");
}


/*
 * Production-path test: abort metric suppressed when terminal was already
 * sent (e.g., safe_finish succeeded, then abort is erroneously called).
 */
static void test_abort_metric_suppressed_terminal_already_sent(void)
{
    ngx_http_markdown_ctx_t ctx;
    ngx_int_t rc;

    test_setup();
    memset(&ctx, 0, sizeof(ctx));

    ctx.stream_sm.state = NGX_HTTP_MD_STATE_POST_COMMIT_SAFE_FINISH;
    ctx.streaming.main_terminal_sent = 1;
    test_request.main = &test_request;

    /* Terminal already sent — abort metric must not fire */
    test_output_filter_rc = NGX_OK;
    rc = ngx_http_markdown_stream_postcommit_abort(&test_request, &ctx);
    TEST_ASSERT(rc == NGX_OK, "abort succeeds");
    TEST_ASSERT(test_abort_metric_count == 0,
        "abort metric must be 0 when terminal was already sent");
    TEST_ASSERT(ctx.streaming.completion.postcommit_abort_recorded == 0,
        "latch must not be set when terminal was already sent");
    TEST_PASS("abort metric suppressed when terminal already sent");
}


int main(void)
{
    TEST_SECTION("Post-commit Safety Property (streaming fallback state machine, post-commit safety)");

    test_guard_passes_non_html();
    test_guard_fails_doctype();
    test_guard_fails_html_tag();
    test_guard_fails_leading_whitespace_doctype();
    test_guard_fails_bom_prefixed_html();
    test_guard_fails_meta_prefix();
    test_guard_passes_non_committed_state();
    test_guard_null_params();
    test_guard_multi_buffer_chain();
    test_guard_short_buffer();
    test_guard_null_buf_in_chain();
    test_guard_case_insensitive_doctype();
    test_guard_fails_body_tag();
    test_guard_fails_script_tag();
    test_guard_fails_html_comment();

    TEST_SECTION("Post-commit safe_finish (safe_finish)");
    test_safe_finish_happy_path();
    test_safe_finish_empty_rust_output_sends_terminal();
    test_safe_finish_copies_rust_output_before_free();
    test_safe_finish_releases_inflight_before_terminal_drain();
    test_safe_finish_backpressure_preserves_pending_chain();
    test_safe_finish_repeated_backpressure_resumes_without_resending();
    test_safe_finish_data_only_pending_continues_to_terminal();
    test_safe_finish_no_closing_bytes_backpressure();
    test_safe_finish_idempotent_reentry();
    test_safe_finish_then_abort_does_not_double_send();
    test_subrequest_terminal_delivery_lifecycle();
    test_safe_finish_invalid_state();
    test_safe_finish_null_params();
    test_safe_finish_send_terminal_fails();
    test_safe_finish_invalid_input_aborts_handle();

    TEST_SECTION("Post-commit abort (abort)");
    test_abort_happy_path();
    test_abort_from_safe_finish_state();
    test_abort_idempotent_reentry();
    test_abort_invalid_state();
    test_abort_null_params();
    test_abort_send_terminal_fails();

    TEST_SECTION("Post-commit log and send_terminal");
    test_postcommit_log_null_params();
    test_postcommit_log_happy_path();
    test_send_terminal_subrequest();

    test_abort_metric_suppressed_terminal_already_sent();

    printf("\n  All post-commit safety tests passed\n\n");
    return 0;
}

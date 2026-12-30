#ifndef NGX_HTTP_MARKDOWN_REJECT_IMPL_H
#define NGX_HTTP_MARKDOWN_REJECT_IMPL_H

/*
 * The finalizer keeps our context and runs the error page through both
 * filters again.  Bypass conversion before entering it so the attempted
 * conversion cannot swallow the error body.  Keep eligibility unchanged:
 * streaming uses !eligible to select fail-open replay on a feed failure.
 */
static ngx_inline ngx_int_t
ngx_http_markdown_reject_before_commit(ngx_http_request_t *r,
    ngx_http_markdown_ctx_t *ctx, const ngx_http_markdown_conf_t *conf)
{
    ctx->error.header_reject = 1;
    return ngx_http_filter_finalize_request(r,
        &ngx_http_markdown_filter_module,
        (ngx_int_t) ngx_http_markdown_effective_error_status(
            ctx->effective_conf, conf));
}

#endif

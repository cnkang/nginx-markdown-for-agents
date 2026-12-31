#ifndef NGX_HTTP_MARKDOWN_REJECT_IMPL_H
#define NGX_HTTP_MARKDOWN_REJECT_IMPL_H

/* Request-local header_reject phases. Zero means normal processing. */
#define NGX_HTTP_MD_REJECT_PAGE   1
#define NGX_HTTP_MD_REJECT_DRAIN  2

/*
 * NGINX submits the generated page recursively. Once that call returns
 * NGX_AGAIN, new upstream buffers must never follow the queued page.
 */
static ngx_inline ngx_int_t
ngx_http_markdown_finalize_rejection(ngx_http_request_t *r,
    ngx_http_markdown_ctx_t *ctx, ngx_int_t status)
{
    ngx_int_t  rc;

    rc = ngx_http_filter_finalize_request(r,
        &ngx_http_markdown_filter_module, status);
    if (rc == NGX_AGAIN) {
        ctx->error.header_reject = NGX_HTTP_MD_REJECT_DRAIN;
    }
    return rc;
}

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
    ctx->error.header_reject = NGX_HTTP_MD_REJECT_PAGE;
    return ngx_http_markdown_finalize_rejection(r, ctx,
        (ngx_int_t) ngx_http_markdown_effective_error_status(
            ctx->effective_conf, conf));
}

#endif

#ifndef NGX_HTTP_MARKDOWN_PRODUCT_VERSION_H
#define NGX_HTTP_MARKDOWN_PRODUCT_VERSION_H

/*
 * Public module version reported in diagnostics and metrics.  Keep this value
 * aligned with the Cargo package version.
 *
 * Include this header before ngx_http_markdown_filter_module.h.  The legacy
 * definition in that header stays byte-identical because the header is part of
 * the frozen directive-source contract, and its include guard then keeps the
 * legacy value out of the build.
 */
#ifndef NGX_HTTP_MARKDOWN_PRODUCT_VERSION
#define NGX_HTTP_MARKDOWN_PRODUCT_VERSION "1.0.0-rc.1"
#endif

#endif /* NGX_HTTP_MARKDOWN_PRODUCT_VERSION_H */

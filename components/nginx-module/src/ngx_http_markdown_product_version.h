#ifndef NGX_HTTP_MARKDOWN_PRODUCT_VERSION_H
#define NGX_HTTP_MARKDOWN_PRODUCT_VERSION_H

/*
 * Public module version reported in diagnostics and metrics.  Keep this value
 * aligned with the Cargo package version.
 *
 * The legacy definition in ngx_http_markdown_filter_module.h stays
 * byte-identical because that header is part of the frozen directive-source
 * contract.  This header overrides the legacy value at compile time.
 */
#ifdef NGX_HTTP_MARKDOWN_PRODUCT_VERSION
#undef NGX_HTTP_MARKDOWN_PRODUCT_VERSION
#endif
#define NGX_HTTP_MARKDOWN_PRODUCT_VERSION "1.0.0-rc.1"

#endif /* NGX_HTTP_MARKDOWN_PRODUCT_VERSION_H */

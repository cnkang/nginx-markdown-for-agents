# NGINX Configuration Examples

This directory contains ready-to-use NGINX configuration templates for common deployment scenarios.

## Available Templates

1. **00-minimal-demo.conf** - Smallest working demo with a local static file
2. **01-minimal-reverse-proxy.conf** - Minimal setup for reverse proxy deployments
3. **02-minimal-php-fpm.conf** - Minimal setup for PHP-FPM applications
4. **03-global-with-exceptions.conf** - Global enablement with path-based exceptions
5. **04-production-full.conf** - Production-ready configuration with all features
6. **05-high-performance.conf** - Optimized for maximum throughput
7. **06-bot-targeted-conversion.conf** - Serve Markdown to specific AI bots by User-Agent

## How to Use

1. Choose the template that best matches your deployment scenario
2. Copy the template to your NGINX configuration directory
3. Customize the following placeholders:
   - `example.com` → your domain name
   - `/path/to/backend` → your backend server address
   - `/usr/local/nginx` → your NGINX installation path
4. Test the configuration: `nginx -t`
5. Reload NGINX: `nginx -s reload`

## Template Selection Guide

| Scenario | Recommended Template | Key Features |
|----------|---------------------|--------------|
| First test or demo | 00-minimal-demo.conf | Single static file, local verification |
| Simple reverse proxy | 01-minimal-reverse-proxy.conf | Basic conversion, single location |
| WordPress/PHP site | 02-minimal-php-fpm.conf | PHP-FPM integration |
| Multi-path site | 03-global-with-exceptions.conf | Global on, selective off |
| Production deployment | 04-production-full.conf | Security, caching, monitoring |
| High-traffic site | 05-high-performance.conf | Aggressive optimization |
| AI bot targeting | 06-bot-targeted-conversion.conf | User-Agent based Markdown for bots |

## Configuration Checklist

Before deploying to production:

- [ ] Replace all placeholder values
- [ ] Adjust resource limits (`markdown_limits conversion_memory=<size> conversion_timeout=<time> parser_budget=<size> parser_timeout=<time>`)
- [ ] Set the worker-wide `max_inflight=<count>` key in an `http`-context `markdown_limits` directive
- [ ] Configure authentication cookie patterns if needed
- [ ] Set up metrics endpoint with proper access controls
- [ ] Enable caching with appropriate cache keys
- [ ] Add security headers
- [ ] Test with both `Accept: text/markdown` and `Accept: text/html`
- [ ] Verify cache behavior (different variants cached separately)
- [ ] Monitor initial deployment for errors

## Additional Resources

- [Configuration Guide](../../docs/guides/CONFIGURATION.md) - Complete directive reference
- [Installation Guide](../../docs/guides/INSTALLATION.md) - Installation instructions
- [Operations Guide](../../docs/guides/OPERATIONS.md) - Monitoring and troubleshooting

## Support

For issues or questions:
- Check the [troubleshooting guide](../../docs/guides/OPERATIONS.md#troubleshooting)
- Review [deployment examples](../../docs/guides/DEPLOYMENT_EXAMPLES.md)
- Consult your repository's issue tracker


## Document Updates

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.9.2 | 2026-10-03 | Codex | Align documentation with current implementation and release publication state |
| 0.6.2 | 2026-05-08 | Kang | Unified version narrative to 0.6.2 current release line |
| 0.5.0 | 2026-04-21 | docs-standardization | Added update tracking section |

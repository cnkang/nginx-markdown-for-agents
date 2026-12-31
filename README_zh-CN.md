# NGINX Markdown for Agents

[![Latest Release](https://img.shields.io/github/v/release/cnkang/nginx-markdown-for-agents?sort=semver)](https://github.com/cnkang/nginx-markdown-for-agents/releases) [![NGINX](https://img.shields.io/badge/NGINX-%3E%3D1.24.0-009639?logo=nginx&logoColor=white)](https://github.com/cnkang/nginx-markdown-for-agents/blob/main/docs/guides/INSTALLATION.md) [![CI](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/ci.yml) [![Security Scanning](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/codeql.yml) [![License](https://img.shields.io/github/license/cnkang/nginx-markdown-for-agents)](https://github.com/cnkang/nginx-markdown-for-agents/blob/main/LICENSE) [![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=cnkang_nginx-markdown-for-agents&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=cnkang_nginx-markdown-for-agents)

[English](README.md) | 简体中文

> HTML 进，Markdown 出。
> 客户端请求时返回，或者由你决定何时提供。

**Linux 用户** · [快速安装并验证 Markdown 响应](#快速上手)

> 当前版本线：v0.9.5 已于 2026-12-15 正式发布，是最新公开稳定版本。
> 项目于 2026-12-15 发布了 1.0.0-rc.3 预发布版本，稳定版默认仍为 v0.9.5。
> 1.0.0-rc.4 候选版本尚未发布。
> v0.9.5 是兼容性维护版本，保持 20 个活动指令及其默认值、HTTP 表示、指标、诊断、原因码与 FFI ABI v3 不变。
> v0.9.2 仍是 v1.0 前最后一次计划内的破坏性版本。安装包可通过 release 标签下载。

> 正式发布要求兼容矩阵中每个标为 `verified` 的目标都有绑定到获批发布提交及其 workflow run 的 CI 构建、加载和请求证据。请查看各目标状态，并参阅 [0.9.5 发布说明](docs/releases/0.9.5-release-notes.md) 与 [1.0.0-rc.3 发布说明](docs/releases/1.0.0-rc.3-release-notes.md)。

v0.9.5 为补丁版 NGINX 1.30.9 与 mainline 1.31.11 准备模块产物，并刷新 Ubuntu 原生软件包修订。v0.9.4 还将错误处理、配置合并、大响应、流式失败与缓存等端到端测试，以及模块性能阈值判定迁移到 Rust。现有测试和性能门禁命令仍可使用。

NGINX Markdown for Agents 为现有 HTML 页面增加适合机器消费的 Markdown
表示。发送 `Accept: text/markdown` 的客户端会收到 Markdown。浏览器和其他
客户端仍然收到原始 HTML。

模块在 NGINX 边缘层完成转换。不需要改造应用、维护第二套内容 API 或运行
额外的抓取服务。你也可以通过 User-Agent 匹配只为指定 bot 开启转换。

## 功能概览

| 请求 | 结果 |
|------|------|
| `Accept: text/markdown` | 返回带有 `Content-Type: text/markdown` 的 Markdown |
| `Accept: text/html` | 返回原始 HTML |
| 匹配的 User-Agent 与 `markdown_accept force` | 返回 Markdown，且不修改发往上游的 `Accept` 请求头 |

模块会移除面向浏览器的噪声元素，便于 Agent 直接消费页面内容。这可以减少
token 使用量，也让页面结构更容易理解。同一个 URL 仍然可以为浏览器提供 HTML。

## 快速上手

Linux 已有 NGINX 时，请按 [Linux 软件包快速安装](docs/guides/PACKAGE_INSTALLATION.md#linux-quick-start) 操作。该流程根据 `nginx -v` 与软件包来源选择安装包，验签、安装并加载 `ngx_http_markdown_filter_module.so`，启用转换，并验证两种响应。

从源码构建、Docker、自动安装脚本或 macOS Homebrew 安装时，请使用[安装指南](docs/guides/INSTALLATION.md#2-shortest-success-path)。

模块加载后，在已有的 HTML `location` 中加入以下指令，并保留原来的 `root` 或 `proxy_pass`：

```nginx
markdown_filter on;
```

仅修改配置时，请按下方命令检查并重载服务。替换模块后，请按[重启检查步骤](docs/guides/PACKAGE_INSTALLATION.md#upgrade)操作。配置检查失败时，保持 NGINX 运行。

```bash
sudo nginx -t && sudo nginx -s reload
```

验证两种响应。把下面的 URL 换成该 location 中实际存在的 HTML 页面：

```bash
curl -sD - -o /dev/null -H "Accept: text/markdown" http://localhost/
curl -sD - -o /dev/null -H "Accept: text/html" http://localhost/
```

先确认实际生效的 Accept 策略。默认 `markdown_accept strict` 下，`Accept: text/markdown` 请求返回 `Content-Type: text/markdown` 和 Markdown 内容，`Accept: text/html` 请求返回原始 HTML。如果该 location 使用 `markdown_accept force`，符合条件的 HTML 对两种请求都会转换为 Markdown。当该 location 协商或转换响应时，两个响应都带 `Vary: Accept`。以上结果假定页面是符合条件的 HTML 且不带 `Cache-Control: no-transform`。带 `no-transform` 的响应会跳过转换，也不添加 `Vary: Accept`。

需要直接确认正文时，可以查看响应体：

```bash
curl -s -H 'Accept: text/markdown' http://localhost/ | head -20
curl -s -H 'Accept: text/html' http://localhost/ | head -20
```

如果 NGINX 前面有 CDN 或共享缓存，请按[CDN 与共享缓存配置](docs/guides/DEPLOYMENT_EXAMPLES.md#cdn-and-shared-caches)分别缓存 HTML 和 Markdown，并验证边缘节点的两种格式。

默认的 `markdown_flavor commonmark` 会把 HTML 表格展平为文本。需要管道符表格时使用 `markdown_flavor gfm`。对包含表格的路由设置 `markdown_streaming off;`。两种格式在 `auto` 和 `force` 模式下都只能在首次提交输出前回退到完整缓冲。之后遇到表格可能中断转换。请[监控上线情况](docs/guides/OPERATIONS.md)，必要时[关闭转换](docs/guides/OPERATIONAL_ROLLBACK.md)。

## 配置要点

公共配置包含 20 条有效指令。已移除的指令会使 `nginx -t` 报告 NGINX 标准的
`unknown directive` 错误。请显式配置行为，使 `nginx -T` 能展示你选择的设置。

v0.9.5 和 v1.0.0-rc.3 流式处理 Brotli 响应时，可能
[返回 HTTP 200 但 Markdown 正文被截断](docs/development/1.0.0-ga-readiness.md#brotli-regression-and-replacement-decision)。
受影响的路由请保持 `markdown_streaming off`。先执行 `nginx -t`，通过后再重载。
检查失败时保持现有服务运行。核对源站正文完整性，并清除已截断的缓存副本。

```nginx
http {
    markdown_cache_validation ims_only;
    markdown_streaming off;
    markdown_limits conversion_memory=64m conversion_timeout=30s
        parser_timeout=10s max_inflight=64;

    server {
        listen 80;

        location /docs/ {
            markdown_filter on;
            markdown_accept strict;
            proxy_pass http://backend;
        }
    }
}
```

- `markdown_streaming off` 选择全缓冲转换。`auto` 对所有通过准入检查的响应优先流式转换；
  可转换但不具备流式资格的响应用全缓冲转换，不具备转换资格的响应原样透传。
  `force` 会在同样的检查通过后请求流式转换。
- `markdown_limits` 限制转换内存、处理时间、解压、流式缓冲区和并发工作量。
- `markdown_accept strict` 适合分阶段上线。只有在明确需要时才使用
  `force`。
- `markdown_error_policy` 决定转换失败时透传原响应，或返回指定状态码。

完整指令表见[配置参考](docs/guides/CONFIGURATION.md)。从 0.9.1 升级时，
请按[0.9.2 迁移指南](docs/guides/MIGRATION-0.9.2.md)操作。

## 针对指定 bot

许多 AI 爬虫发送浏览器风格的 `Accept` 请求头。可以用 NGINX 的 `map`
匹配已知 User-Agent，再为该 location 设置 `markdown_accept force`。
模块不会改写发往上游的 `Accept` 请求头。

```nginx
http {
    map $http_user_agent $markdown_for_bot {
        default       off;
        "~*ClaudeBot" on;
        "~*GPTBot"    on;
        "~*Googlebot" on;
    }

    server {
        listen 80;

        location /docs/ {
            markdown_filter $markdown_for_bot;
            markdown_accept force;
            proxy_pass http://backend;
        }
    }
}
```

```bash
curl -sS -D - -o /dev/null \
    -A "ClaudeBot/1.0" -H "Accept: text/html" http://localhost/docs/
```

[Bot 定向示例](examples/nginx-configs/06-bot-targeted-conversion.conf)包含
更完整的 User-Agent map。状态码、Content-Type、大小和其他准入检查仍然生效。

## 核心能力

| 能力 | 说明 |
|------|------|
| 内容协商 | 按请求或按指定 bot 返回 Markdown |
| HTML 透传 | 浏览器和不符合条件的响应保持不变 |
| 压缩处理 | 处理上游 gzip、deflate 和 Brotli 响应 |
| 有界转换 | 支持全缓冲转换和有界流式转换 |
| 缓存感知响应 | 为不同表示支持 ETag 和条件请求 |
| 输出控制 | 清洗链接、删除噪声并添加可选元数据 |
| 失败策略与可观测性 | 配置错误策略、Diagnostics 和 Prometheus 指标 |

## 平台支持

下面的矩阵由 release policy 源文件生成，列出经过测试的 NGINX 版本、
平台、制品和支持级别。安装细节请参阅[软件包兼容性指南](docs/guides/PACKAGE_COMPATIBILITY.md)。

`Blocking` 表示发布时必须通过的检查，`State` 表示本矩阵中的证据状态。
四条 `pending` 的 Ubuntu 记录仍是发布必检项。
[v0.9.5](docs/evidence/0.9.5/post-publication/README.md) 和
[RC.3](docs/evidence/1.0.0-rc.3/post-publication/lifecycle/README.md)
均已发布并测试 Ubuntu 24.04 与 26.04 原生包。请只使用所选版本中与实际 NGINX 构建完全匹配的制品。

<!-- BEGIN:release-matrix:support-matrix -->

| NGINX | Channel | OS | libc | Arch | Artifact | Tier | State | Blocking |
|-------|---------|-----|------|------|----------|------|-------|----------|
| 1.31.11 | mainline | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.11 | mainline | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.11 | mainline | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.11 | mainline | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.10 | mainline | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.10 | mainline | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.10 | mainline | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.10 | mainline | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.9 | mainline | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.9 | mainline | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.31.9 | mainline | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.31.9 | mainline | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.9 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.9 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.9 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.9 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.8 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.8 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.8 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.8 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.7 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.7 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.30.7 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.30.7 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | ubuntu-26.04 | glibc | arm64 | deb-package | supported | pending | Yes |
| 1.28.3 | stable | ubuntu-26.04 | glibc | amd64 | deb-package | supported | pending | Yes |
| 1.28.3 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.28.3 | stable | debian12 | glibc | arm64 | deb-package | supported | verified | Yes |
| 1.28.3 | stable | debian12 | glibc | amd64 | deb-package | supported | verified | Yes |
| 1.28.3 | stable | any | n/a | any | source | best-effort | pending | No |
| 1.28.3 | stable | almalinux9 | glibc | arm64 | rpm-package | supported | verified | Yes |
| 1.28.3 | stable | almalinux9 | glibc | amd64 | rpm-package | supported | verified | Yes |
| 1.26.3 | stable | macos | darwin | arm64 | homebrew-formula | experimental | pending | No |
| 1.26.3 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.26.3 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.26.3 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.26.3 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.26.3 | stable | debian12 | glibc | arm64 | deb-package | supported | verified | Yes |
| 1.26.3 | stable | debian12 | glibc | arm64 | docker-image | supported | verified | Yes |
| 1.26.3 | stable | debian12 | glibc | amd64 | deb-package | supported | verified | Yes |
| 1.26.3 | stable | debian12 | glibc | amd64 | docker-image | supported | verified | Yes |
| 1.26.3 | stable | any | n/a | any | source | best-effort | pending | No |
| 1.26.3 | stable | alpine3.20 | musl | arm64 | docker-image | supported | verified | Yes |
| 1.26.3 | stable | alpine3.20 | musl | amd64 | docker-image | supported | verified | Yes |
| 1.26.3 | stable | almalinux9 | glibc | arm64 | rpm-package | supported | verified | Yes |
| 1.26.3 | stable | almalinux9 | glibc | amd64 | rpm-package | supported | verified | Yes |
| 1.24.0 | stable | ubuntu-24.04 | glibc | arm64 | deb-package | supported | pending | Yes |
| 1.24.0 | stable | ubuntu-24.04 | glibc | amd64 | deb-package | supported | pending | Yes |
| 1.24.0 | stable | linux | glibc | arm64 | dynamic-module | supported | verified | Yes |
| 1.24.0 | stable | linux | musl | arm64 | dynamic-module | supported | verified | Yes |
| 1.24.0 | stable | linux | glibc | amd64 | dynamic-module | supported | verified | Yes |
| 1.24.0 | stable | linux | musl | amd64 | dynamic-module | supported | verified | Yes |
| 1.24.0 | stable | debian12 | glibc | arm64 | deb-package | supported | verified | Yes |
| 1.24.0 | stable | debian12 | glibc | amd64 | deb-package | supported | verified | Yes |
| 1.24.0 | stable | almalinux9 | glibc | arm64 | rpm-package | supported | verified | Yes |
| 1.24.0 | stable | almalinux9 | glibc | amd64 | rpm-package | supported | verified | Yes |
<!-- END:release-matrix:support-matrix -->

## 文档导航

| 需求 | 规范文档 |
|------|----------|
| 安装或构建 | [Linux 软件包安装](docs/guides/PACKAGE_INSTALLATION.md)、[安装指南](docs/guides/INSTALLATION.md)、[构建说明](docs/guides/BUILD_INSTRUCTIONS.md) |
| 配置指令 | [配置参考](docs/guides/CONFIGURATION.md) |
| 部署与运维 | [部署示例](docs/guides/DEPLOYMENT_EXAMPLES.md)、[运维指南](docs/guides/OPERATIONS.md) |
| 升级或回滚 | [0.9.5 升级](docs/guides/UPGRADE-TO-0.9.5.md)、[0.9.5 回滚](docs/guides/VERSION_ROLLBACK-0.9.5.md)、[0.9.2 迁移](docs/guides/MIGRATION-0.9.2.md) |
| 1.0.0-rc.3 预发布版 | [升级](docs/guides/UPGRADE-TO-1.0.0-rc.3.md)、[迁移](docs/guides/MIGRATION-1.0.0-rc.3.md)、[回滚](docs/guides/VERSION_ROLLBACK-1.0.0-rc.3.md) |
| 了解功能 | [功能索引](docs/features/README.md)、[解压缩](docs/features/DECOMPRESSION.md)、[流式转换](docs/features/STREAMING_COMPATIBILITY.md) |
| 了解架构 | [架构索引](docs/architecture/README.md)、[系统架构](docs/architecture/SYSTEM_ARCHITECTURE.md) |
| 验证或贡献 | [测试索引](docs/testing/README.md)、[Harness 索引](docs/harness/README.md) |
| 准备正式发布 | [同一 SHA 资格复用指南](docs/guides/RELEASE-QUALIFICATION-REUSE.md) |
| 参与贡献或报告漏洞 | [贡献指南](CONTRIBUTING.md)、[安全政策](SECURITY.md) |

## 开发与验证

针对变更运行最小的相关检查：

```bash
make test
make test-rust
make test-nginx-unit
make test-e2e-rust
```

涉及文档和仓库 contract 的变更还需要运行：

```bash
make docs-check
make harness-check
```

在完整预演成功之后，若正式 tag 指向同一完整 SHA，tag 工作流会在重新校验来源
run、artifact、attestation 和资格记录后复用 fuzz 与 short soak 结果；软件包构建、
兼容性取证、RC 和性能门禁仍会重新执行。任一证据缺失或不匹配时，工作流会回退到长测。
详情见[资格复用指南](docs/guides/RELEASE-QUALIFICATION-REUSE.md)。

提交变更前，请运行完整的本地门禁和推送检查：

```bash
make test-all
make pre-push-check
```

`test-all` 会明确报告与平台有关的跳过项。运行时 E2E 和覆盖率使用独立目标：
`test-all-e2e` 和 `test-all-coverage`。

运行时集成测试和 native E2E 检查需要真实的 NGINX 二进制文件。
如果 NGINX 不在 `PATH` 中，请设置 `NGINX_BIN=/absolute/path/to/nginx`。
完整测试矩阵见[测试文档](docs/testing/README.md)。

从源码构建需要 Rust 1.98.1（MSRV 1.98，由 `rust-toolchain.toml` 固定）。

## 版本历史

当前稳定版本为 v0.9.5，当前预发布版本为 1.0.0-rc.3。近期变更请阅读
[0.9.5 发布说明](docs/releases/0.9.5-release-notes.md)、
[1.0.0-rc.3 发布说明](docs/releases/1.0.0-rc.3-release-notes.md) 和
[CHANGELOG](CHANGELOG.md)。

[0.9.3 发布说明](docs/releases/0.9.3-release-notes.md) 与
[0.9.2 发布说明](docs/releases/0.9.2-release-notes.md) 及
[0.9.2 迁移指南](docs/guides/MIGRATION-0.9.2.md) 涵盖较早的发布线。0.9.1 是
0.9.2 的直接兼容性基线。0.9.0 及更早版本请查看
CHANGELOG 和对应的版本迁移指南。本 README 不重复维护历史版本日志。

## 路线图

- 保持冻结的 Prometheus 与 Diagnostics 合同兼容外部监控系统。
- 扩展官方 APT 与 YUM 分发渠道。
- 扩展 `nginx-markdown-doctor` 和运行时监控指南。

## 许可证

BSD 2-Clause "Simplified" License。详见 [LICENSE](LICENSE)。

## 文档更新

| 版本 | 日期 | 变更 |
|------|------|------|
| 1.0.0-rc.3 | 2026-12-19 | 恢复快速上手中的 URL 替换说明和两种响应的预期结果。 |
| 1.0.0-rc.3 | 2026-12-18 | 用发布说明链接替换历史变更摘要，并说明矩阵中 `pending` 状态的含义。 |
| 1.0.0-rc.3 | 2026-12-15 | 发布 RC.3 预发布版，并记录资格认证、观察与发布后核验结果。 |
| 1.0.0-rc.1 | 2026-11-25 | 记录候选版本身份与 1.0 系列的发布状态文档。 |
| 0.9.5 | 2026-12-15 | 发布 v0.9.5 兼容性维护版本，并记录发布后核验结果。 |
| 0.9.4 | 2026-11-23 | 增加同一 SHA 发布预演资格复用说明。 |
| 0.9.2 | 2026-10-08 | 发布日期统一为 2026-10-08，并按已发布状态表述；支持矩阵新增 Ubuntu 26.04 默认仓库的 NGINX 1.28.3 条目 |
| 0.9.2 | 2026-10-03 | 同步发布目标日期、中英文结构、迁移说明与完整验证命令 |
| 0.9.2 | 2026-09-30 | 将入口文档定稿为 v0.9.2 正式发布状态（发布日期与状态）。 |
| 0.9.2 | 2026-09-01 | 围绕 0.9.2 合同重组入口文档，并链接规范指南。 |

更早的 README 修改记录请查看 Git 历史。

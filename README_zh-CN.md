# NGINX Markdown for Agents

[![Latest Release](https://img.shields.io/github/v/release/cnkang/nginx-markdown-for-agents?sort=semver)](https://github.com/cnkang/nginx-markdown-for-agents/releases) [![NGINX](https://img.shields.io/badge/NGINX-%3E%3D1.24.0-009639?logo=nginx&logoColor=white)](https://github.com/cnkang/nginx-markdown-for-agents/blob/main/docs/guides/INSTALLATION.md) [![CI](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/ci.yml) [![Security Scanning](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/cnkang/nginx-markdown-for-agents/actions/workflows/codeql.yml) [![License](https://img.shields.io/github/license/cnkang/nginx-markdown-for-agents)](https://github.com/cnkang/nginx-markdown-for-agents/blob/main/LICENSE) [![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=cnkang_nginx-markdown-for-agents&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=cnkang_nginx-markdown-for-agents)

[English](README.md) | 简体中文

> HTML 进，Markdown 出。
> 客户端请求时返回，或者由你决定何时提供。

**Linux 用户** · [快速安装并验证 Markdown 响应](#快速上手)

> 当前版本线：v0.9.5 已于 2026-12-15 正式发布，是最新公开稳定版本。
> 项目于 2026-12-15 发布了 1.0.0-rc.3 预发布版本，稳定版默认仍为 v0.9.5。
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

### 1. 安装模块

**Linux** 先运行 `nginx -v`。Debian 和 Ubuntu 用户还需运行
`apt-cache policy nginx`，确认已安装的 NGINX 来自哪个软件源。
按 [Linux 快速安装](docs/guides/PACKAGE_INSTALLATION.md#linux-quick-start) 选择对应的软件包并验签安装。

| 已安装的 NGINX | 在 Bash 中运行 |
|---|---|
| Debian / Ubuntu 上的 nginx.org 包 | `SOURCE=deb` |
| Ubuntu 24.04 / 26.04 官方仓库包 | `SOURCE=ubuntu` |
| RHEL 系列的 nginx.org 包 | `SOURCE=rpm` |

如果 `nginx -v` 以 `(Ubuntu)` 结尾，请在 Bash 中运行 `SOURCE=ubuntu`，
然后在同一终端执行[原生 DEB 安装命令](docs/guides/PACKAGE_INSTALLATION.md#download-and-install)。
跳过通用安装器。Ubuntu 原生包会自动加载模块，无需再添加 `load_module`。
即使 NGINX 版本号相同，Ubuntu 原生包与 nginx.org 包也不能混用。
其他环境请参阅[安装指南](docs/guides/INSTALLATION.md#2-shortest-success-path)。

macOS 用户可以使用项目 Homebrew tap 安装基于 release tag 的软件包：

```bash
brew tap cnkang/nginx-markdown
brew install cnkang/nginx-markdown/nginx-markdown-module
```

动态模块必须与加载它的 NGINX 精确版本一致。选择安装包或从源码构建前，
请使用 `nginx -v` 检查版本。

### 2. 在一个 location 上启用 Markdown

先按[软件包加载说明](docs/guides/PACKAGE_INSTALLATION.md#serve-your-first-markdown-page)确认只加载一次 `ngx_http_markdown_filter_module.so`。
在已有的 HTML 页面对应的 `location` 中加入以下指令，保留原来的 `root` 或 `proxy_pass`。

```nginx
markdown_filter on;
```

首次安装时，检查配置并重载正在运行的 NGINX。升级模块需要重启。

```bash
sudo nginx -t && sudo nginx -s reload
```

将下方地址换成该位置实际提供的 HTML 页面。

### 3. 验证两种表示

```bash
curl -sD - -o /dev/null -H "Accept: text/markdown" http://localhost/
curl -sD - -o /dev/null -H "Accept: text/html" http://localhost/
```

第一个请求应返回 `Content-Type: text/markdown`。第二个请求应保留上游的
HTML 响应。如果结果不符合预期，请查看[安装故障排查指南](docs/guides/INSTALLATION.md#10-troubleshooting)。

如果使用 Cloudflare，请按[CDN 配置指南](docs/guides/DEPLOYMENT_EXAMPLES.md#cloudflare-cdn)分别缓存 HTML 和 Markdown，并验证两种格式的缓存命中情况。

## 0.9.2 配置要点

0.9.2 将公共配置冻结为 20 条有效指令。已移除的指令会使 `nginx -t`
报告 NGINX 标准的 `unknown directive` 错误。
请按照[迁移指南](docs/guides/MIGRATION-0.9.2.md)替换这些指令。
请显式配置行为，使 `nginx -T` 能展示你选择的设置。

```nginx
http {
    markdown_cache_validation ims_only;
    markdown_streaming auto;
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

完整指令表见[配置参考](docs/guides/CONFIGURATION.md)。修改现有 0.9.1
配置前，请先阅读[0.9.2 迁移指南](docs/guides/MIGRATION-0.9.2.md)。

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

## 0.9.3 的变化

0.9.3 是兼容性维护发布。0.9.2 的配置无需修改即可使用，本版本不新增、不移除、也不重命名任何指令。

- 0.9.3 面向 nginx.org 当时的 stable 1.30.6 与 mainline 1.31.8，覆盖 glibc 与 musl、amd64 与 arm64。发布工作流记录构建、加载与请求证据后，对应条目才成为 supported。
- 在 v0.9.3 中，1.30.5 与 1.31.6 的动态模块目标，以及对应 Debian 12 与 AlmaLinux 9 软件包目标，从 supported 降为 best-effort。这些目标不再阻塞发布。1.30.4 仍为 supported，并因性能基线要求继续阻塞发布。
- 本项目通过 `nginx-module-markdown-for-agents-ubuntu` 包支持 Ubuntu 24.04 LTS 与 Ubuntu 26.04 LTS 的原生 NGINX，覆盖 amd64 与 arm64。该包依赖 Ubuntu 的 ABI，因此安全更新改变 ABI 时，模块不会被继续加载到不兼容的二进制上。
- 新增的晋升流程把 supported 条目与证据文件绑定。每周的自动发现任务仍把新版本记为 best-effort 与 pending。

请阅读 [0.9.3 发布说明](docs/releases/0.9.3-release-notes.md)。[Ubuntu 兼容指南](docs/guides/UBUNTU-LTS-NGINX-COMPATIBILITY.md)说明发行版原生构建，[兼容支持政策](docs/guides/COMPATIBILITY-SUPPORT-POLICY.md)定义支持合同。

## 0.9.2 的变化

0.9.2 是破坏性发布。升级前请阅读[发布说明](docs/releases/0.9.2-release-notes.md)。

- profile、OTel、按路径指标、shadow mode 和已退役指令不再属于有效配置。
  [迁移指南](docs/guides/MIGRATION-0.9.2.md)列出了旧设置的替换方式。
  迁移后运行 `nginx -t`。
- 运行时动态配置文件、watcher、dry-run 提升和 last-known-good 快照已移除。
  请把需要的值迁移到静态指令，再通过验证后的 reload 或 restart 应用。
- Diagnostics 使用只读 JSON schema v3，并且只接受 `GET` 和 `HEAD`。
  内置访问边界仅允许 loopback。Prometheus 指标使用冻结的 v1 合同。
- 内部 C/Rust FFI ABI 升级到 v3。请同时重新构建模块和转换器。
  FFI 只供内部使用，不保证跨版本兼容。

[升级指南](docs/guides/UPGRADE-TO-0.9.2.md)介绍二进制替换、配置迁移、服务
重启和升级后检查。需要降级时请使用[回滚指南](docs/guides/VERSION_ROLLBACK-0.9.2.md)。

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

支持矩阵描述当前发布版本的资格认证结果。已发布的 v0.9.5 包含
1.30.9 与 1.31.11 安装包。请只使用目标 release 中实际存在的资产。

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
| 安装或构建 | [安装指南](docs/guides/INSTALLATION.md)、[构建说明](docs/guides/BUILD_INSTRUCTIONS.md) |
| 配置指令 | [配置参考](docs/guides/CONFIGURATION.md) |
| 部署与运维 | [部署示例](docs/guides/DEPLOYMENT_EXAMPLES.md)、[运维指南](docs/guides/OPERATIONS.md) |
| 升级或回滚 | [0.9.5 升级](docs/guides/UPGRADE-TO-0.9.5.md)、[0.9.5 回滚](docs/guides/VERSION_ROLLBACK-0.9.5.md)、[0.9.4 升级](docs/guides/UPGRADE-TO-0.9.4.md)、[0.9.4 回滚](docs/guides/VERSION_ROLLBACK-0.9.4.md)、[0.9.2 迁移](docs/guides/MIGRATION-0.9.2.md) |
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

## 较早版本

0.9.1 是 0.9.2 的直接兼容性基线。升级时请使用
[0.9.2 迁移指南](docs/guides/MIGRATION-0.9.2.md)。
0.9.0 及更早版本请查看 [CHANGELOG](CHANGELOG.md) 和对应的版本迁移指南。
本 README 不重复维护历史版本日志。

## 路线图

- 保持冻结的 Prometheus 与 Diagnostics 合同兼容外部监控系统。
- 扩展官方 APT 与 YUM 分发渠道。
- 扩展 `nginx-markdown-doctor` 和运行时监控指南。

## 许可证

BSD 2-Clause "Simplified" License。详见 [LICENSE](LICENSE)。

## 文档更新

| 版本 | 日期 | 变更 |
|------|------|------|
| 1.0.0-rc.3 | 2026-12-15 | 发布 RC.3 预发布版，并记录资格认证、观察与发布后核验结果。 |
| 1.0.0-rc.1 | 2026-11-25 | 记录候选版本身份与 1.0 系列的发布状态文档。 |
| 0.9.5 | 2026-12-15 | 发布 v0.9.5 兼容性维护版本，并记录发布后核验结果。 |
| 0.9.4 | 2026-11-23 | 增加同一 SHA 发布预演资格复用说明。 |
| 0.9.2 | 2026-10-08 | 发布日期统一为 2026-10-08，并按已发布状态表述；支持矩阵新增 Ubuntu 26.04 默认仓库的 NGINX 1.28.3 条目 |
| 0.9.2 | 2026-10-03 | 同步发布目标日期、中英文结构、迁移说明与完整验证命令 |
| 0.9.2 | 2026-09-30 | 将入口文档定稿为 v0.9.2 正式发布状态（发布日期与状态）。 |
| 0.9.2 | 2026-09-01 | 围绕 0.9.2 合同重组入口文档，并链接规范指南。 |

更早的 README 修改记录请查看 Git 历史。

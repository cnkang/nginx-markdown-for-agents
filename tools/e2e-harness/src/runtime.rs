//! Runtime directory preparation and scenario environment handles.
//!
//! Responsible for:
//! - creating an isolated runtime directory per scenario invocation;
//! - writing scenario-specific `nginx.conf`;
//! - creating log paths;
//! - exposing the scenario base URL and runtime handles.
//!
//! The module deliberately does not assume a single `load_module` layout.
//! In Reuse_Mode the harness adapts to the supplied binary; in Bootstrap_Mode
//! the harness prepares the layout through `bootstrap.rs`.

#![allow(dead_code)]

use anyhow::{Context, Result};
use std::path::{Path, PathBuf};

/// Execution mode for the harness.
#[derive(Clone, Debug)]
pub enum RuntimeMode {
    /// Reuse a prebuilt module-enabled NGINX binary.
    Reuse(PathBuf),
    /// Prepare a runnable runtime (directly or via bootstrap).
    Bootstrap,
}

impl RuntimeMode {
    /// Determine the runtime mode from an optional binary path.
    ///
    /// # Arguments
    ///
    /// * `nginx_bin` - Path supplied via `--nginx-bin` or `NGINX_BIN`.
    ///
    /// # Returns
    ///
    /// `Reuse` when a path is provided; `Bootstrap` otherwise.
    pub fn from_cli(nginx_bin: Option<PathBuf>) -> Self {
        match nginx_bin {
            Some(path) => RuntimeMode::Reuse(path),
            None => RuntimeMode::Bootstrap,
        }
    }

    /// Return the NGINX binary path if this is `RuntimeMode::Reuse`.
    pub fn nginx_bin(&self) -> Option<&Path> {
        match self {
            RuntimeMode::Reuse(p) => Some(p.as_path()),
            RuntimeMode::Bootstrap => None,
        }
    }

    /// Return `true` when operating in `RuntimeMode::Reuse`.
    pub fn is_reuse(&self) -> bool {
        matches!(self, RuntimeMode::Reuse(_))
    }
}

/// A prepared scenario runtime environment.
///
/// Holds paths and handles needed by scenario code without requiring
/// scenarios to rediscover global paths or reconstruct URLs ad hoc.
#[derive(Debug)]
pub struct ScenarioRuntime {
    /// Root directory for this scenario's runtime files.
    pub runtime_dir: PathBuf,
    /// Directory for scenario artifacts (logs, captures, reports).
    pub artifact_dir: PathBuf,
    /// Per-scenario artifact subdirectory.
    pub scenario_artifact_dir: PathBuf,
    /// Base URL for the NGINX listener (e.g. `http://127.0.0.1:8080`).
    pub base_url: String,
    /// Port the NGINX listener is bound to.
    pub port: u16,
    /// Port the upstream fixture backend is bound to.
    pub upstream_port: u16,
    /// Path to the NGINX binary (resolved from mode).
    pub nginx_bin: PathBuf,
}

impl ScenarioRuntime {
    /// Prepare a scenario runtime under `base_dir`.
    ///
    /// Creates the runtime directory tree and writes a minimal `nginx.conf`
    /// stub.  Actual NGINX startup is handled by `process.rs`.
    ///
    /// # Arguments
    ///
    /// * `scenario_name` - Used to name the scenario artifact subdirectory.
    /// * `base_dir` - Parent directory for the runtime tree.
    /// * `nginx_bin` - Resolved NGINX binary path.
    /// * `port` - NGINX listener port.
    /// * `upstream_port` - Upstream fixture port.
    ///
    /// # Returns
    ///
    /// A fully prepared `ScenarioRuntime` on success.
    pub fn prepare(
        scenario_name: &str,
        base_dir: &Path,
        nginx_bin: PathBuf,
        port: u16,
        upstream_port: u16,
    ) -> Result<Self> {
        let runtime_dir = base_dir.join("runtime");
        let artifact_dir = base_dir.join("artifacts");
        let scenario_artifact_dir = artifact_dir.join("scenarios").join(scenario_name);

        // Recreate the runtime/representation-cache directory so each
        // harness run starts with an empty cache: a leftover cache from a
        // previous run would replay a cached representation and break the
        // proxy_cache_miss_marker MISS assertion.
        let cache_dir = runtime_dir.join("representation-cache");
        if cache_dir.exists() {
            std::fs::remove_dir_all(&cache_dir)?;
        }
        std::fs::create_dir_all(&runtime_dir)?;
        std::fs::create_dir_all(runtime_dir.join("logs"))?;
        std::fs::create_dir_all(&scenario_artifact_dir)?;
        std::fs::create_dir_all(&cache_dir)?;

        // Write a minimal nginx.conf stub; scenarios may override this.
        let conf_path = runtime_dir.join("nginx.conf");
        if scenario_name == crate::scenarios::large_response::NAME {
            crate::scenarios::large_response::prepare_fixture(&runtime_dir)?;
        }
        let load_module = if matches!(
            scenario_name,
            "error-handling"
                | crate::scenarios::config_merge::NAME
                | crate::scenarios::large_response::NAME
                | crate::scenarios::streaming_failure_cache::NAME
        ) {
            prepare_native_module(&nginx_bin, &runtime_dir)?
        } else {
            String::new()
        };
        write_nginx_conf_stub(
            &conf_path,
            scenario_name,
            &nginx_bin,
            port,
            upstream_port,
            &load_module,
        )?;

        let base_url = format!("http://127.0.0.1:{port}");

        Ok(ScenarioRuntime {
            runtime_dir,
            artifact_dir,
            scenario_artifact_dir,
            base_url,
            port,
            upstream_port,
            nginx_bin,
        })
    }

    /// Path to the generated `nginx.conf`.
    pub fn nginx_conf(&self) -> PathBuf {
        self.runtime_dir.join("nginx.conf")
    }

    /// Path to the NGINX error log.
    pub fn error_log(&self) -> PathBuf {
        self.runtime_dir.join("nginx-error.log")
    }

    /// Path to the NGINX access log.
    pub fn access_log(&self) -> PathBuf {
        self.runtime_dir.join("nginx-access.log")
    }
}

/// Write an `nginx.conf` to `path`.
///
/// For the module-enabled scenarios (`brotli-streaming`, `encoding-chain`,
/// `metrics-endpoint`, `conditional-requests`, `auth-cache`,
/// `accept-negotiation`, `status-codes`, `error-handling`, and
/// `representation-validator-e2e`), produces a
/// module-enabled config with the routes needed by the scenario. For all
/// other scenarios, writes a minimal proxy stub.
///
/// # Arguments
///
/// * `path` - Destination path for the config file.
/// * `scenario_name` - Scenario name used to select config layout.
/// * `nginx_bin` - NGINX binary path (used to locate module .so).
/// * `port` - NGINX listener port.
/// * `upstream_port` - Upstream fixture port.
/// * `load_module` - Prepared module directive for the error-handling scenario.
fn write_nginx_conf_stub(
    path: &Path,
    scenario_name: &str,
    nginx_bin: &Path,
    port: u16,
    upstream_port: u16,
    load_module: &str,
) -> Result<()> {
    let runtime_dir = path
        .parent()
        .context("nginx.conf path does not have a parent runtime directory")?;
    let error_log = runtime_dir.join("nginx-error.log");
    let access_log = runtime_dir.join("nginx-access.log");
    let pid_path = runtime_dir.join("nginx.pid");
    let mut content = match scenario_name {
        "brotli-streaming" => brotli_nginx_conf(
            &error_log,
            &access_log,
            &pid_path,
            nginx_bin,
            port,
            upstream_port,
        ),
        "encoding-chain" => encoding_chain_nginx_conf(
            &error_log,
            &access_log,
            &pid_path,
            nginx_bin,
            port,
            upstream_port,
        ),
        "error-handling" => crate::scenarios::error_handling::nginx_conf(
            load_module,
            &error_log,
            &access_log,
            &pid_path,
            port,
            upstream_port,
        ),
        crate::scenarios::config_merge::NAME => {
            crate::scenarios::config_merge::nginx_conf(load_module, port, upstream_port)
        }
        crate::scenarios::large_response::NAME => {
            crate::scenarios::large_response::nginx_conf(load_module, port)
        }
        crate::scenarios::streaming_failure_cache::NAME => {
            crate::scenarios::streaming_failure_cache::nginx_conf(load_module, port, upstream_port)?
        }
        "metrics-endpoint" => metrics_nginx_conf(
            &error_log,
            &access_log,
            &pid_path,
            nginx_bin,
            port,
            upstream_port,
        ),
        "conditional-requests" => conditional_nginx_conf(
            &error_log,
            &access_log,
            &pid_path,
            nginx_bin,
            port,
            upstream_port,
        ),
        "representation-validator-e2e" => representation_validator_nginx_conf(
            &error_log,
            &access_log,
            &pid_path,
            runtime_dir,
            nginx_bin,
            port,
            upstream_port,
        ),
        "auth-cache" => auth_cache_nginx_conf(
            &error_log,
            &access_log,
            &pid_path,
            nginx_bin,
            port,
            upstream_port,
        ),
        "accept-negotiation" => accept_negotiation_nginx_conf(
            &error_log,
            &access_log,
            &pid_path,
            nginx_bin,
            port,
            upstream_port,
        ),
        "status-codes" => status_codes_nginx_conf(
            &error_log,
            &access_log,
            &pid_path,
            nginx_bin,
            port,
            upstream_port,
        ),
        _ => format!(
            "# Generated by e2e-harness — do not edit manually\n\
worker_processes 1;\n\
error_log {} info;\n\
pid {};\n\
events {{ worker_connections 64; }}\n\
http {{\n\
    access_log {};\n\
    upstream fixture_backend {{\n\
        server 127.0.0.1:{upstream_port};\n\
    }}\n\
    server {{\n\
        listen {port};\n\
        location / {{\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
    }}\n\
}}\n",
            error_log.display(),
            pid_path.display(),
            access_log.display(),
        ),
    };
    // Distribution builds can use absolute /var/lib/nginx temporary paths.
    // Override all HTTP temporary paths so an unprivileged scenario owns them.
    let mut temp_directives = String::new();
    for kind in ["client_body", "proxy", "fastcgi", "uwsgi", "scgi"] {
        let temp_path = runtime_dir.join(format!("{kind}-temp"));
        std::fs::create_dir_all(&temp_path)?;
        temp_directives.push_str(&format!("    {kind}_temp_path {};\n", temp_path.display()));
    }
    let http_start = content
        .find("http {\n")
        .context("generated NGINX config has no HTTP block")?
        + "http {\n".len();
    content.insert_str(http_start, &temp_directives);
    std::fs::write(path, content)?;
    Ok(())
}

fn auth_cache_nginx_conf(
    error_log: &Path,
    access_log: &Path,
    pid_path: &Path,
    nginx_bin: &Path,
    port: u16,
    upstream_port: u16,
) -> String {
    let load_module = find_module(nginx_bin)
        .map(|path| format!("load_module {};\n", path.display()))
        .unwrap_or_default();
    format!(
        "{load_module}worker_processes 1;\n\
error_log {} info;\n\
pid {};\n\
events {{ worker_connections 128; }}\n\
http {{\n\
    access_log {};\n\
    upstream fixture_backend {{ server 127.0.0.1:{upstream_port}; }}\n\
    server {{\n\
        listen 127.0.0.1:{port};\n\
        location /md/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_auth_policy allow;\n\
            markdown_auth_cookies session* auth_token PHPSESSID rememberme;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
        location /md-deny/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_auth_policy deny;\n\
            markdown_auth_cookies session* auth_token PHPSESSID rememberme;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
        location /md-off/ {{\n\
            markdown_filter off;\n\
            markdown_auth_policy allow;\n\
            markdown_auth_cookies session* auth_token PHPSESSID rememberme;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
    }}\n\
}}\n",
        error_log.display(),
        pid_path.display(),
        access_log.display(),
    )
}

fn accept_negotiation_nginx_conf(
    error_log: &Path,
    access_log: &Path,
    pid_path: &Path,
    nginx_bin: &Path,
    port: u16,
    upstream_port: u16,
) -> String {
    let load_module = find_module(nginx_bin)
        .map(|path| format!("load_module {};\n", path.display()))
        .unwrap_or_default();
    format!(
        "{load_module}worker_processes 1;\n\
error_log {} info;\n\
pid {};\n\
events {{ worker_connections 128; }}\n\
http {{\n\
    access_log {};\n\
    upstream fixture_backend {{ server 127.0.0.1:{upstream_port}; }}\n\
    server {{\n\
        listen 127.0.0.1:{port};\n\
        location /md/ {{\n\
            markdown_filter on;\n\
            markdown_accept strict;\n\
            markdown_streaming off;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
        location /force/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
        location /no-wildcard/ {{\n\
            markdown_filter on;\n\
            markdown_accept strict;\n\
            markdown_streaming off;\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
    }}\n\
}}\n",
        error_log.display(),
        pid_path.display(),
        access_log.display(),
    )
}

fn status_codes_nginx_conf(
    error_log: &Path,
    access_log: &Path,
    pid_path: &Path,
    nginx_bin: &Path,
    port: u16,
    upstream_port: u16,
) -> String {
    let load_module = find_module(nginx_bin)
        .map(|path| format!("load_module {};\n", path.display()))
        .unwrap_or_default();
    format!(
        "{load_module}worker_processes 1;\n\
error_log {} info;\n\
pid {};\n\
events {{ worker_connections 128; }}\n\
http {{\n\
    access_log {};\n\
    upstream fixture_backend {{ server 127.0.0.1:{upstream_port}; }}\n\
    server {{\n\
        listen 127.0.0.1:{port};\n\
        location /md/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
    }}\n\
}}\n",
        error_log.display(),
        pid_path.display(),
        access_log.display(),
    )
}

fn metrics_nginx_conf(
    error_log: &Path,
    access_log: &Path,
    pid_path: &Path,
    nginx_bin: &Path,
    port: u16,
    upstream_port: u16,
) -> String {
    let load_module = find_module(nginx_bin)
        .map(|path| format!("load_module {};\n", path.display()))
        .unwrap_or_default();
    format!(
        "{load_module}worker_processes 1;\n\
error_log {} info;\n\
pid {};\n\
events {{ worker_connections 128; }}\n\
http {{\n\
    access_log {};\n\
    upstream fixture_backend {{ server 127.0.0.1:{upstream_port}; }}\n\
    server {{\n\
        listen 127.0.0.1:{port};\n\
        location /md/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation off;\n\
            markdown_limits conversion_memory=64m conversion_timeout=10s;\n\
            markdown_error_policy pass;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
        location = /markdown-metrics {{ markdown_metrics; }}\n\
    }}\n\
}}\n",
        error_log.display(),
        pid_path.display(),
        access_log.display(),
    )
}

fn conditional_nginx_conf(
    error_log: &Path,
    access_log: &Path,
    pid_path: &Path,
    nginx_bin: &Path,
    port: u16,
    upstream_port: u16,
) -> String {
    let load_module = find_module(nginx_bin)
        .map(|path| format!("load_module {};\n", path.display()))
        .unwrap_or_default();
    format!(
        "{load_module}worker_processes 1;\n\
error_log {} info;\n\
pid {};\n\
events {{ worker_connections 128; }}\n\
http {{\n\
    access_log {};\n\
    upstream fixture_backend {{ server 127.0.0.1:{upstream_port}; }}\n\
    server {{\n\
        listen 127.0.0.1:{port};\n\
        location /md/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_limits conversion_memory=64m conversion_timeout=10s;\n\
            markdown_error_policy pass;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
        location /md-deny/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_auth_policy deny;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend;\n\
        }}\n\
        location = /markdown-metrics {{ markdown_metrics; }}\n\
    }}\n\
}}\n",
        error_log.display(),
        pid_path.display(),
        access_log.display(),
    )
}

fn representation_validator_nginx_conf(
    error_log: &Path,
    access_log: &Path,
    pid_path: &Path,
    runtime_dir: &Path,
    nginx_bin: &Path,
    port: u16,
    upstream_port: u16,
) -> String {
    let load_module = find_module(nginx_bin)
        .map(|path| format!("load_module {};\n", path.display()))
        .unwrap_or_default();
    let cache_dir = runtime_dir.join("representation-cache");
    format!(
        "{load_module}worker_processes 1;\n\
error_log {} info;\n\
pid {};\n\
events {{ worker_connections 128; }}\n\
http {{\n\
    proxy_cache_path {} keys_zone=representation_cache:1m \
        max_size=10m inactive=1m use_temp_path=off;\n\
    access_log {};\n\
    upstream fixture_backend {{ server 127.0.0.1:{upstream_port}; }}\n\
    server {{\n\
        listen 127.0.0.1:{port};\n\
        location = /representation-proxy {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_limits conversion_memory=64m conversion_timeout=10s;\n\
            markdown_error_policy pass;\n\
            markdown_auth_policy allow;\n\
            markdown_auth_cookies session* auth_token PHPSESSID rememberme;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend/md/html;\n\
        }}\n\
        location = /representation-source-only {{\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend/md/html;\n\
        }}\n\
        location = /representation-cache {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_limits conversion_memory=64m conversion_timeout=10s;\n\
            markdown_error_policy pass;\n\
            proxy_cache representation_cache;\n\
            proxy_cache_methods GET HEAD;\n\
            proxy_cache_valid 200 1m;\n\
            add_header X-Proxy-Cache $upstream_cache_status always;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend/md/html;\n\
        }}\n\
        location = /representation-internal {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_error_policy pass;\n\
            proxy_set_header Accept \"\";\n\
            try_files /representation-source-does-not-exist
                /representation-internal-target;\n\
        }}\n\
        location = /representation-internal-target {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_error_policy pass;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend/md/html;\n\
        }}\n\
        location = /representation-subrequest {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_error_policy pass;\n\
            auth_request /representation-subrequest-check;\n\
            auth_request_set $representation_subrequest_status \
                $upstream_status;\n\
            add_header X-Representation-Subrequest\n\
                $representation_subrequest_status always;\n\
            proxy_set_header Accept \"\";\n\
            proxy_pass http://fixture_backend/md/html;\n\
        }}\n\
        location = /representation-subrequest-check {{\n\
            internal;\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_cache_validation full;\n\
            markdown_error_policy pass;\n\
            proxy_set_header Accept \"\";\n\
            proxy_set_header If-None-Match \"\";\n\
            proxy_set_header If-Modified-Since \"\";\n\
            proxy_pass http://fixture_backend/md/html;\n\
        }}\n\
    }}\n\
}}\n",
        error_log.display(),
        pid_path.display(),
        cache_dir.display(),
        access_log.display(),
    )
}

fn encoding_chain_nginx_conf(
    error_log: &Path,
    access_log: &Path,
    pid_path: &Path,
    nginx_bin: &Path,
    port: u16,
    upstream_port: u16,
) -> String {
    let load_module = find_module(nginx_bin)
        .map(|path| format!("load_module {};\n", path.display()))
        .unwrap_or_default();
    format!(
        "{load_module}worker_processes 1;\n\
error_log {} info;\n\
pid {};\n\
events {{ worker_connections 1024; }}\n\
http {{\n\
    access_log {};\n\
    upstream fixture_backend {{ server 127.0.0.1:{upstream_port}; }}\n\
    server {{\n\
        listen 127.0.0.1:{port};\n\
        location /chain/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_auto_decompress on;\n\
            markdown_cache_validation off;\n\
            markdown_limits conversion_memory=64m conversion_timeout=30s;\n\
            markdown_error_policy pass;\n\
            proxy_http_version 1.1;\n\
            proxy_set_header Connection \"\";\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /chain-raw/ {{\n\
            markdown_filter off;\n\
            proxy_http_version 1.1;\n\
            proxy_set_header Connection \"\";\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /chain-stream/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming force;\n\
            markdown_auto_decompress on;\n\
            markdown_cache_validation off;\n\
            markdown_limits conversion_memory=64m conversion_timeout=30s;\n\
            markdown_error_policy pass;\n\
            proxy_http_version 1.1;\n\
            proxy_buffering off;\n\
            proxy_set_header Connection \"\";\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /chain-fail-closed/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_auto_decompress on;\n\
            markdown_cache_validation off;\n\
            markdown_limits conversion_memory=64m conversion_timeout=30s;\n\
            markdown_error_policy fail_closed;\n\
            proxy_http_version 1.1;\n\
            proxy_set_header Connection \"\";\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location = /markdown-metrics {{ markdown_metrics; }}\n\
    }}\n\
}}\n",
        error_log.display(),
        pid_path.display(),
        access_log.display(),
    )
}

fn brotli_nginx_conf(
    error_log: &Path,
    access_log: &Path,
    pid_path: &Path,
    nginx_bin: &Path,
    port: u16,
    upstream_port: u16,
) -> String {
    let load_module = find_module(nginx_bin)
        .map(|path| format!("load_module {};\n", path.display()))
        .unwrap_or_default();
    format!(
        "{load_module}worker_processes 1;\n\
error_log {} info;\n\
pid {};\n\
events {{ worker_connections 1024; }}\n\
http {{\n\
    access_log {};\n\
    upstream fixture_backend {{ server 127.0.0.1:{upstream_port}; }}\n\
    server {{\n\
        listen 127.0.0.1:{port};\n\
        location /streaming/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming force;\n\
            markdown_auto_decompress on;\n\
            markdown_cache_validation off;\n\
            markdown_limits conversion_memory=64m conversion_timeout=120s parser_timeout=120s\n\
                streaming_buffer=64m decompression_ratio=10000;\n\
            markdown_error_policy pass;\n\
            markdown_log_verbosity info;\n\
            proxy_http_version 1.1;\n\
            proxy_buffering off;\n\
            proxy_set_header Connection \"\";\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /cache-full/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_auto_decompress on;\n\
            markdown_cache_validation full;\n\
            markdown_limits conversion_memory=64m conversion_timeout=120s;\n\
            markdown_error_policy pass;\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /non-streaming/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming off;\n\
            markdown_auto_decompress on;\n\
            markdown_cache_validation off;\n\
            markdown_limits conversion_memory=64m conversion_timeout=120s;\n\
            markdown_error_policy pass;\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /auto-decompress-off/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming force;\n\
            markdown_auto_decompress off;\n\
            markdown_error_policy pass;\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /reject/ {{\n\
            markdown_filter on;\n\
            markdown_streaming off;\n\
            markdown_cache_validation off;\n\
            markdown_error_policy fail_closed;\n\
            markdown_limits decompressed_size=64k;\n\
            chunked_transfer_encoding on;\n\
            proxy_buffering off;\n\
            proxy_buffer_size 4k;\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /custom/ {{\n\
            markdown_filter on;\n\
            markdown_streaming off;\n\
            markdown_cache_validation off;\n\
            markdown_error_policy status 429;\n\
            markdown_limits decompressed_size=64k;\n\
            chunked_transfer_encoding on;\n\
            proxy_buffering off;\n\
            proxy_buffer_size 4k;\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /limit/ {{\n\
            markdown_filter on;\n\
            markdown_streaming force;\n\
            markdown_cache_validation off;\n\
            markdown_error_policy fail_closed;\n\
            markdown_limits decompressed_size=64k;\n\
            chunked_transfer_encoding on;\n\
            proxy_buffering off;\n\
            proxy_buffer_size 4k;\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /unframed/ {{\n\
            markdown_filter on;\n\
            markdown_streaming force;\n\
            markdown_cache_validation off;\n\
            markdown_error_policy status 503;\n\
            markdown_limits decompressed_size=64k;\n\
            chunked_transfer_encoding off;\n\
            proxy_buffering off;\n\
            proxy_buffer_size 4k;\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location /tight-budget/ {{\n\
            markdown_filter on;\n\
            markdown_accept force;\n\
            markdown_streaming force;\n\
            markdown_auto_decompress on;\n\
            markdown_cache_validation off;\n\
            markdown_limits conversion_memory=64m conversion_timeout=120s\n\
                streaming_buffer=64m decompressed_size=64k;\n\
            markdown_error_policy pass;\n\
            proxy_pass http://fixture_backend/;\n\
        }}\n\
        location = /markdown-metrics {{ markdown_metrics; }}\n\
    }}\n\
}}\n",
        error_log.display(),
        pid_path.display(),
        access_log.display(),
    )
}

fn find_module(nginx_bin: &Path) -> Option<PathBuf> {
    let bin_dir = nginx_bin.parent()?;
    let sibling = bin_dir.join("ngx_http_markdown_filter_module.so");
    if sibling.is_file() {
        return Some(sibling);
    }
    let lib = bin_dir
        .parent()
        .map(|prefix| prefix.join("lib/ngx_http_markdown_filter_module.so"))?;
    lib.is_file().then_some(lib)
}

fn prepare_native_module(nginx_bin: &Path, runtime_dir: &Path) -> Result<String> {
    // Keep the compatibility wrapper's MODULE_SO and install-prefix lookup.
    let helper =
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../lib/nginx_markdown_native_build.sh");
    let output = std::process::Command::new("bash")
        .args([
            "-c",
            "source \"$1\" && markdown_prepare_runtime_reuse \"$2\" \"$3\"",
            "--",
        ])
        .arg(helper)
        .arg(nginx_bin)
        .arg(runtime_dir)
        .output()
        .context("preparing the NGINX module")?;
    anyhow::ensure!(
        output.status.success(),
        "NGINX runtime setup failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    Ok(String::from_utf8(output.stdout)?)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    #[test]
    fn every_scenario_owns_its_http_temporary_paths() -> Result<()> {
        for scenario in [
            "smoke",
            "brotli-streaming",
            "encoding-chain",
            "metrics-endpoint",
            "conditional-requests",
            "representation-validator-e2e",
            "auth-cache",
            "accept-negotiation",
            "status-codes",
            "error-handling",
            crate::scenarios::config_merge::NAME,
            crate::scenarios::large_response::NAME,
            crate::scenarios::streaming_failure_cache::NAME,
        ] {
            let temp = tempfile::tempdir()?;
            let config = temp.path().join("nginx.conf");
            write_nginx_conf_stub(
                &config,
                scenario,
                Path::new("/usr/sbin/nginx"),
                18080,
                18081,
                "",
            )?;
            let content = std::fs::read_to_string(config)?;
            for kind in ["client_body", "proxy", "fastcgi", "uwsgi", "scgi"] {
                let owned_path = temp.path().join(format!("{kind}-temp"));
                assert!(owned_path.is_dir(), "{scenario}: {kind}");
                assert!(
                    content.contains(&format!("{kind}_temp_path {};", owned_path.display())),
                    "{scenario}: {kind}"
                );
            }
        }
        Ok(())
    }

    #[test]
    fn runtime_mode_from_cli_resolves_correctly() {
        let mode_some = RuntimeMode::from_cli(Some(PathBuf::from("/usr/bin/nginx")));
        assert!(mode_some.is_reuse());
        assert_eq!(mode_some.nginx_bin(), Some(Path::new("/usr/bin/nginx")));

        let mode_none = RuntimeMode::from_cli(None);
        assert!(!mode_none.is_reuse());
        assert!(matches!(mode_none, RuntimeMode::Bootstrap));
    }

    #[test]
    fn generated_nginx_conf_uses_runtime_log_and_pid_paths() -> Result<()> {
        let temp = tempfile::tempdir()?;
        let conf_path = temp.path().join("nginx.conf");

        write_nginx_conf_stub(
            &conf_path,
            "smoke",
            Path::new("/opt/nginx/sbin/nginx"),
            18080,
            18081,
            "",
        )?;

        let content = std::fs::read_to_string(&conf_path)?;
        assert!(content.contains(&format!(
            "error_log {} info;",
            temp.path().join("nginx-error.log").display()
        )));
        assert!(content.contains(&format!("pid {};", temp.path().join("nginx.pid").display())));
        assert!(content.contains(&format!(
            "access_log {};",
            temp.path().join("nginx-access.log").display()
        )));
        assert!(content.contains("listen 18080;"));
        assert!(content.contains("server 127.0.0.1:18081;"));
        Ok(())
    }

    #[test]
    fn scenario_runtime_creates_nginx_prefix_log_directory() -> Result<()> {
        let temp = tempfile::tempdir()?;

        let runtime = ScenarioRuntime::prepare(
            "smoke",
            temp.path(),
            PathBuf::from("/opt/nginx/sbin/nginx"),
            18080,
            18081,
        )?;

        assert!(runtime.runtime_dir.join("logs").is_dir());
        Ok(())
    }
}

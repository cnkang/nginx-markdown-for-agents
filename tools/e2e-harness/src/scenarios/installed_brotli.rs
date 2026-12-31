//! Standalone scenario for the short-lived, native package verifier.
//! The lifecycle driver bootstraps a disposable Debian container and installs
//! the module. Use its real NGINX on isolated loopback ports and a private PID.
use std::{fs, io, process::Command};

const ROOT: &str = "/opt/lifecycle/build";
const EXPECTED: &str = "f8619d452ed27332921aa1ccf0540f8d079d8cebb823af6476b6264005b4a0e1";

fn digest(path: &str) -> io::Result<String> {
    let out = Command::new("/usr/bin/sha256sum").arg(path).output()?;
    if !out.status.success() {
        return Err(io::Error::other("cannot hash response or fixture"));
    }
    Ok(String::from_utf8_lossy(&out.stdout)
        .chars()
        .take(64)
        .collect())
}

fn config() -> String {
    let mut conf = format!(
        r#"load_module /usr/lib/nginx/modules/ngx_http_markdown_filter_module.so;
daemon off;
master_process off;
pid /tmp/probe.pid;
error_log stderr notice;
events {{ worker_connections 128; }}
http {{
    access_log off;
    default_type text/html;
    server {{
        listen 127.0.0.1:19080;
        root {ROOT};
        location = /br {{ add_header Content-Encoding br; }}
        location = /gzip {{ add_header Content-Encoding gzip; }}
        location = /deflate {{ add_header Content-Encoding deflate; }}
    }}
"#
    );
    for (port, size, mode) in [
        (19081, 4, "off"),
        (19082, 1, "auto"),
        (19083, 4, "auto"),
        (19084, 16, "auto"),
        (19085, 16, "auto"),
        (19086, 4, "off"),
        (19087, 4, "off"),
        (19088, 4, "auto"),
        (19089, 4, "auto"),
        (19090, 4, "auto"),
        (19091, 4, "auto"),
    ] {
        let limit = match port {
            19085 => "markdown_limits streaming_buffer=32m;",
            19086 | 19090 => {
                "markdown_limits decompressed_size=64k; markdown_error_policy fail_closed;"
            }
            19087 => "markdown_limits decompression_ratio=8; markdown_error_policy status 429;",
            19088 => "markdown_limits decompressed_size=64k;",
            19089 => {
                "markdown_limits decompressed_size=64k; chunked_transfer_encoding off; markdown_error_policy status 503;"
            }
            19091 => "markdown_limits decompression_ratio=8; markdown_error_policy fail_closed;",
            _ => "",
        };
        conf.push_str(&format!(
            r#"    server {{
        listen 127.0.0.1:{port};
        markdown_filter on;
        markdown_streaming {mode};
        {limit}
        markdown_cache_validation ims_only;
        location = /metrics {{ markdown_metrics; }}
        location / {{
            proxy_pass http://127.0.0.1:19080;
            proxy_buffering off;
            proxy_buffers 8 32k;
            proxy_buffer_size {size}k;
        }}
    }}
"#
        ));
    }
    conf.push_str("}\n");
    conf
}

fn replay_counters() -> io::Result<[u64; 3]> {
    let reply = Command::new("/usr/bin/curl")
        .args([
            "-fsS",
            "--noproxy",
            "*",
            "--max-time",
            "10",
            "http://127.0.0.1:19082/metrics",
        ])
        .output()?;
    if !reply.status.success() {
        return Err(io::Error::other("cannot read replay metrics"));
    }
    let text = String::from_utf8_lossy(&reply.stdout);
    let value = |key: &str| {
        text.lines()
            .find_map(|line| line.strip_prefix(key))
            .and_then(|s| s.trim().parse::<u64>().ok())
            .ok_or_else(|| io::Error::other(format!("missing counter {key}")))
    };
    Ok([
        value(r#"nginx_markdown_conversion_attempts_total{engine="streaming"} "#)?,
        value(r#"nginx_markdown_conversion_deliveries_total{engine="streaming"} "#)?,
        value(
            r#"nginx_markdown_decompression_events_total{encoding="brotli",outcome="success",reason="ok"} "#,
        )?,
    ])
}

fn replay(port: u16, encoding: &str) -> io::Result<()> {
    if port != 19082 || encoding != "br" {
        return check(port, encoding);
    }
    let before = replay_counters()?;
    check(port, encoding)?;
    let after = replay_counters()?;
    eprintln!("streaming attempts, deliveries, Brotli success: {before:?} -> {after:?}");
    if !before
        .iter()
        .zip(after)
        .all(|(a, b)| a.checked_add(1) == Some(b))
    {
        return Err(io::Error::other("replay did not exercise streaming Brotli"));
    }
    Ok(())
}

fn check(port: u16, encoding: &str) -> io::Result<()> {
    let body = "/tmp/probe.body";
    let reply = Command::new("/usr/bin/curl")
        .args([
            "-fsS",
            "--noproxy",
            "*",
            "--retry",
            "3",
            "--retry-connrefused",
            "--max-time",
            "30",
            "-H",
            "Accept: text/markdown",
            "-D",
            "/tmp/probe.headers",
            "-o",
            body,
            "-w",
            "%{http_code} %{content_type}",
        ])
        .arg(format!("http://127.0.0.1:{port}/{encoding}"))
        .output()?;
    let http = String::from_utf8_lossy(&reply.stdout);
    let bytes = fs::metadata(body)?.len();
    let hash = digest(body)?;
    eprintln!("port={port} encoding={encoding} http={http} bytes={bytes} sha256={hash}");
    let headers = fs::read_to_string("/tmp/probe.headers")?;
    let encodings: Vec<_> = headers
        .lines()
        .filter_map(|line| line.split_once(':'))
        .filter(|(key, _)| key.eq_ignore_ascii_case("Content-Encoding"))
        .map(|(_, value)| value.trim())
        .collect();
    if port == 19084 && reply.status.success() && http == "200 text/html" {
        let original = format!("{ROOT}/{encoding}");
        if encodings == [encoding]
            && encoding != "identity"
            && bytes == fs::metadata(&original)?.len()
            && hash == digest(&original)?
        {
            eprintln!("complete compressed pass-through port={port} encoding={encoding}");
            return Ok(());
        }
        return Err(io::Error::other("unexpected or incomplete fallback"));
    }
    if !encodings.is_empty()
        || !reply.status.success()
        || http.split(';').next() != Some("200 text/markdown")
        || bytes != 3_898_799
        || hash != EXPECTED
    {
        return Err(io::Error::other("incomplete or unexpected Markdown"));
    }
    Ok(())
}

fn check_limits() -> io::Result<()> {
    for coding in ["br", "gzip", "deflate"] {
        for (port, protocol, expected) in [
            (19086, "--http1.1", "502"),
            (19087, "--http1.1", "429"),
            (19088, "--http1.1", "200"),
            (19089, "--http1.1", "503"),
            (19090, "--http1.0", "502"),
            (19090, "--http1.1", "200"),
            (19091, "--http1.1", "502"),
        ] {
            fs::write("/tmp/probe.body", b"")?;
            let result = Command::new("/usr/bin/curl")
                .args([
                    "-sS",
                    protocol,
                    "--noproxy",
                    "*",
                    "--max-time",
                    "15",
                    "-H",
                    "Accept: text/markdown",
                    "-o",
                    "/tmp/probe.body",
                    "-D",
                    "/tmp/probe.headers",
                    "-w",
                    "%{http_code}",
                ])
                .arg(format!("http://127.0.0.1:{port}/{coding}"))
                .output()?;
            let status = String::from_utf8_lossy(&result.stdout);
            let bytes = fs::metadata("/tmp/probe.body")?.len();
            let headers = fs::read_to_string("/tmp/probe.headers")?.to_ascii_lowercase();
            eprintln!(
                "limit port={port} {protocol} encoding={coding} status={status} bytes={bytes} curl={:?}",
                result.status.code()
            );
            let valid = if expected == "200" {
                matches!(result.status.code(), Some(18 | 56))
                    && headers.contains("transfer-encoding: chunked")
                    && headers.contains("content-type: text/markdown")
                    && bytes < 65536
            } else {
                result.status.success() && headers.contains("content-type: text/html")
            };
            if !valid || status != expected || bytes == 0 || headers.contains("content-encoding:") {
                return Err(io::Error::other(
                    "incorrect limit response or transfer completion",
                ));
            }
        }
    }
    check(19083, "br")
}

fn main() -> io::Result<()> {
    if digest(&format!("{ROOT}/identity"))?
        != "10c290095ccd4d2787c519f906d1c0126624f5e0bdfa1983a1e2bdbca11468a1"
    {
        return Err(io::Error::other("unexpected HTML input"));
    }
    let br = digest(&format!("{ROOT}/br"))?;
    eprintln!("br sha256={br}");
    if br != "7b5451fced9a73de66e53d0449064db77cb6444b1cff17d37be6acaebf156262" {
        return Err(io::Error::other("unexpected Brotli fixture"));
    }
    fs::write("/tmp/probe.conf", config())?;
    let mut nginx = Command::new("/usr/sbin/nginx")
        .args(["-c", "/tmp/probe.conf"])
        .spawn()?;
    let result = (19081..=19085).try_for_each(|port| {
        ["identity", "gzip", "deflate", "br"]
            .into_iter()
            .try_for_each(|encoding| replay(port, encoding))
    });
    let result = result.and_then(|_| check_limits());
    let _ = nginx.kill();
    nginx.wait()?;
    result?;
    println!(
        "streaming Brotli metrics +1, 21 limit checks, 17 complete Markdown bodies plus 4 default-budget checks, Markdown bytes=3898799 sha256={EXPECTED}"
    );
    Ok(())
}

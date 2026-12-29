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
    ] {
        conf.push_str(&format!(
            r#"    server {{
        listen 127.0.0.1:{port};
        markdown_filter on;
        markdown_streaming {mode};
        markdown_cache_validation ims_only;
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
    if !reply.status.success()
        || http.split(';').next() != Some("200 text/markdown")
        || bytes != 3_898_799
        || hash != EXPECTED
    {
        return Err(io::Error::other("incomplete or unexpected Markdown"));
    }
    Ok(())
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
    let result = (19081..=19084).try_for_each(|port| {
        ["identity", "gzip", "deflate", "br"]
            .into_iter()
            .try_for_each(|encoding| check(port, encoding))
    });
    let _ = nginx.kill();
    nginx.wait()?;
    result?;
    println!("16 complete bodies, 3898799 bytes each, sha256={EXPECTED}");
    Ok(())
}
